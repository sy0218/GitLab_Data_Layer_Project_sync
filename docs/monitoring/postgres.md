# 🐘 `PostgreSQL` / `CNPG` 모니터링

> **`CNPG` 로 운영하는 `PostgreSQL` 의 쓰기 가능 여부, 복제(HA) 상태 및 앱 접속 경로를 관측하여 ↷  
> "시스템의 가용성과 장애 원인을 파악" 합니다.**

- 기준: `CloudNativePG` `1.30.0` (차트 `0.29.0`) / `PostgreSQL` `16.15` / 인스턴스 2 (`primary` + `replica`) / 소스 + `dev` 클러스터 실측
- 검증일: `2026-11-10`

---

## 1️⃣ `PostgreSQL` 모니터링 목적

> **클러스터 안의 앱(`Airflow` / 수집기 / `Spark` `Iceberg` 카탈로그)은 모두 `data-layer-postgres-rw` 로,  
> 클러스터 밖은 `MetalLB` VIP `192.168.0.241` 로 `PostgreSQL` 에 접속합니다.**

- 두 `Service` 모두 `primary` 파드로만 보내고, `primary` 가 죽으면 `CNPG` 오퍼레이터가 `replica` 를 승격(`failover`)합니다.

```text
클러스터 안 앱                         클러스터 밖
   │ data-layer-postgres-rw              │ 192.168.0.241:5432 (-external)
   └─────────────────┬───────────────────┘
                     ▼
              primary (쓰기)  ── 스트리밍 복제 ──▶  replica (대기)
                     ▲                                │
                     └──────── CNPG 오퍼레이터 ────────┘
                         primary 장애 시 replica 를 승격
```

> **즉, primary / 복제 / 접속 경로 / 오퍼레이터 중 하나만 깨져도 → 쓰기가 실패하거나 "장애 때 넘겨받을 곳이 없는" 상태가 됩니다.  
> 따라서 다음 세 가지 관점에서 관측성을 확보합니다. ↷**

| 구분 | 관측 목적 |
|---|---|
| **상태 관측** | primary / replica / 오퍼레이터가 정상 동작하는지 확인 |
| **동작 관측** | switchover / failover 로 primary 가 바뀌는 과정과 `Service` 가 새 `primary` 를 따라가는지 추적 |
| **장애 관측** | 쓰기 불가, 복제 끊김, 디스크 / 접속 수 포화 감지 |

---

## 2️⃣ `PostgreSQL` 모니터링 아키텍처

```text
PostgreSQL 인스턴스 2개 ──┐   :9187  역할 / 복제 / 슬롯 / 접속 / WAL
CNPG 오퍼레이터 ──────────┤   :8080  살아 있는지
Service EndpointSlice ────┤   -rw / -external 이 지금 보내는 파드
Alloy ────────────────────┘   노드 루트 디스크 (데이터 위치)
        │
        ▼
   Prometheus
   60초마다 수집 / 시계열 저장
        │
        ▼
     Grafana
   대시보드 / 알림 규칙 6개
        │
        ▼
     Discord
   장애 발생 / 복구 알림
```

- 수집 잡은 3개입니다 → `postgres`(인스턴스 메트릭) / `cnpg-operator` / `postgres-svc`(`Service` 엔드포인트)
  - **모두 `Kubernetes Service Discovery` 로 자동 탐색하므로 파드가 바뀌어도 수집 설정을 고칠 필요가 없습니다.**
- `CNPG` 차트의 `PodMonitor` / 대시보드는 끄고, `302-monitoring` 의 `Prometheus` 가 직접 수집합니다.
- 알림 규칙 / 대시보드는 파일로 `Grafana` 이미지에 포함하여 코드로 관리합니다.

---

## 3️⃣ `PostgreSQL` 핵심 관측 항목

| 대상 | 장애 발생 시 영향 | 주요 메트릭 (`cnpg_` 생략) |
|---|---|---|
| **Primary** | 쓰기 불가 (앱 데이터 저장 실패) | `pg_replication_in_recovery` (0 = primary), `collector_up` |
| **Replica / 복제** | 장애 때 넘겨받을 `replica` 가 없고, `primary` 에 `WAL` 이 쌓임 | `pg_replication_slots_active` (HA 슬롯), `pg_stat_replication_replay_diff_bytes` |
| **접속 경로 (Service)** | `primary` 가 살아 있어도 앱이 못 붙거나, `replica` 로 붙어 쓰기 실패 | `up{job="postgres-svc"}` (`Service` → 파드) |
| **CNPG 오퍼레이터** | `DB` 는 돌지만 자동 `failover` / 복구 / 설정 변경 불가 | `up{job="cnpg-operator"}` |
| **디스크** | 꽉 차면 `PostgreSQL` 정지 | `node_filesystem_avail_bytes{mountpoint="/"}` (Alloy) |
| **접속 수** | `max_connections`(200)을 다 쓰면 새 접속 실패 | `backends_total`, `pg_settings_setting{name="max_connections"}` |

### 🤔 왜? 이렇게 관측하지?

| 관측 관점 | 확인해야 하는 이유 |
|---|---|
| **primary 는 값으로 고른다** | 파드의 `role` 라벨은 `Prometheus` 가 파드 라벨 변경을 바로 다시 읽지 않아 switchover 뒤 늦게 바뀔 수 있음 → `PostgreSQL` 이 직접 답하는 `in_recovery` 값을 봄 |
| **복제는 슬롯으로 본다** | replica 가 죽으면 복제 지연은 잴 대상이 없어 0 으로 보임 → primary 의 HA 슬롯이 비활성이 되는 것이 진짜 신호. `max_slot_wal_keep_size=-1` 이라 그동안 WAL 이 끝없이 쌓임 |
| **디스크는 노드를 본다** | `local-path` 는 PVC 크기(40Gi)를 지키지 않음 → 실제 한도는 노드 루트 디스크(145G, `Kafka` / `ES` / `HDFS` / `RustFS` 와 공유) |
| **접속 경로는 Service 를 본다** | primary 가 NotReady 면 `Service` 엔드포인트가 비고, 라벨이 틀리면 replica 로 보냄 → DB 만 봐서는 알 수 없음 |
| **오퍼레이터를 따로 본다** | failover 를 하는 주체라, 오퍼레이터가 없을 때 primary 가 죽으면 넘김이 일어나지 않음 |

> **핵심: 쓰기 가능(primary) → 넘겨받을 준비(복제) → 앱이 실제로 가는 길(`Service`) → 자동 복구 주체(오퍼레이터)까지 연결해서 관측해야  
> `PostgreSQL` 의 실질적인 가용성을 판단할 수 있습니다.**

---

## 4️⃣ `Service` 엔드포인트 관측

> `Service` 는 셀렉터(`cnpg.io/instanceRole=primary`) + `Ready` 여부로 파드를 고르는 규칙입니다.  
> 그래서 "떠 있는지" 보다 **"지금 어느 파드로 보내는지"** 를 봅니다.

```text
EndpointSlice (Kubernetes 가 셀렉터 + Ready 로 계속 갱신)
        │
        ├── -rw / -external Service 만
        ├── Ready 엔드포인트만
        └── 주소 파드IP:5432 → 파드IP:9187 (메트릭 포트)
        │
        ▼
  postgres-svc 수집 잡 → 샘플은 버리고 up 만 남김
  up{service="data-layer-postgres-rw", pod="data-layer-postgres-2"}
  = "rw Service 가 지금 -2 파드로 보낸다"
        │
        ▼
  pod 기준으로 in_recovery == 0(primary)과 맞춰 봄 → 알림 P6
```

- 정상 = `-rw` 엔드포인트가 primary 1개 → `|엔드포인트 수 − 1| + primary 가 아닌 엔드포인트 수 = 0`
- `EndpointSlice` 는 `Service` 쪽에서 갱신되므로 파드 라벨이 늦게 반영되는 문제가 없습니다.
- `-external`(.241)의 엔드포인트가 비면 `MetalLB` 가 VIP 를 거두므로 `MetalLB` `A1` 도 같이 울립니다(네트워크 쪽 / DB 쪽).

---

## 5️⃣ `Grafana` 대시보드 및 알림

### 📊 대시보드 구성

| 구분 | 주요 관측 항목 |
|---|---|
| **🎯 한눈에** | 알림과 같은 식 → primary 없음 / 현재 primary / 안 붙은 replica / rw 이상 / 데이터 디스크 / 오퍼레이터 / 접속 사용률 |
| **🔁 복제 / HA** | 역할 이력 / `Service` → 파드 / HA 슬롯 / 복제 지연 · 슬롯이 붙잡은 WAL |
| **💾 디스크 / WAL** | 노드 / 사용률 / WAL 디렉토리 크기 / DB 크기 |
| **🔌 접속 / 트랜잭션** | 접속 사용률 / DB 별 접속 수 / 가장 긴 트랜잭션 |
| **⚙️ 오퍼레이터 / 📦 리소스** | 오퍼레이터 Up / CPU / 메모리 / `PostgreSQL` 가동 시간 (재시작) |

### 🚨 장애 알림 규칙

| 알림 | 감지 조건 | 대기 (`for`) | 등급 |
|---|---|---|---|
| **`P1`** | 쓰기 가능한 primary 없음 (살아 있고 `in_recovery=0` 인 인스턴스 0개) | 2m | Critical |
| **`P2`** | replica 가 primary 와 연결되지 않음 (primary 의 HA 슬롯 비활성) | 5m | Warning |
| **`P3`** | `PostgreSQL` 데이터가 있는 노드의 루트 디스크 85% 초과 | 10m | Warning |
| **`P4`** | 정상 응답하는 `CNPG` 오퍼레이터가 0개 | 5m | Warning |
| **`P5`** | 인스턴스 접속 수가 `max_connections` 의 80% 초과 | 5m | Warning |
| **`P6`** | 앱이 쓰는 `data-layer-postgres-rw` 가 primary 1개를 가리키지 않음 (엔드포인트 없음 / replica 를 가리킴) | 5m | Critical |

- `P1` 2m → 정상 failover(수십 초) + 수집 1주기는 넘기고, failover 가 안 될 때만 울립니다.
- `P6` 5m → switchover 때 옛 수집 대상이 약 2분 남는 겹침을 넘깁니다.
- 도입 전 15일 데이터로 식을 되돌려 평가했을 때, `Prometheus` 가 꺼져 있던 시간을 빼면 `P1` ~ `P5` 는 한 번도 울리지 않았습니다(오탐 없음).

---

## 6️⃣ 알림 검증 결과

> **검증 기준: 2026-11-10 (KST) / `dev` 클러스터**

- 쓰기를 멈추지 않고 발생시킬 수 있는 `P4` / `P2` 를 통해 `Discord` 까지 알림 전달을 검증했습니다.

### P4. `CNPG` 오퍼레이터 없음

```text
00:56:36  오퍼레이터 replicas 0
00:58:52  Pending               ← 옛 수집 대상이 약 1.5분 남았다 사라진 뒤
01:03:53  Firing                ← 대기 5분
01:04:23  Discord FIRING        ← 중단 7분 47초 뒤
01:04:29  replicas 1
01:05:44  Normal
01:09:14  Discord RESOLVED      ← 묶음 간격 5분에 맞춰
```

### P2. Replica 가 Primary 와 연결되지 않음

```text
01:09:14  replica(-1) 펜싱 (cnpg.io/fencedInstances)
01:10:15  HA 슬롯 비활성
01:11:00  Pending
01:16:00  Firing                ← 대기 5분
01:16:31  Discord FIRING        ← 펜싱 7분 17초 뒤
01:16:31  펜싱 해제
01:18:01  Normal                ← replica 다시 스트리밍
01:21:31  Discord RESOLVED
```

- `P4`: 오퍼레이터 중단 감지 및 `Discord FIRING` / `RESOLVED` 전달 확인
- `P2`: 복제 끊김 감지 및 복구 알림 전달 확인
- 두 시험 동안 primary(-2)는 Ready 를 유지했고, `P1` / `P6` / `MetalLB` 알림의 오탐은 없었습니다.

> **`P1` / `P3` / `P5` / `P6`: `dev` 환경에서 실제로 발생시키면 쓰기가 멈추거나 디스크를 채워야 하므로 알림 식의 값만 확인했습니다.  
> (`P6` 는 엔드포인트 없음 / replica 를 가리킴 / 둘 다 가리킴을 기존 시계열로 흉내 내 `1` / `1` / `2` 확인)**

---
