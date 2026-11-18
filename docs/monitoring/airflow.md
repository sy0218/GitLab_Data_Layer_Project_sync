# 🌀 `Airflow` / `rsync` 모니터링

> **`KubernetesExecutor` 로 운영하는 `Airflow` 의 스케줄러 / DAG 파싱 / DAG 실행 결과 / 태스크별 리소스와  
> DAG 코드를 3노드에 맞추는 `rsync` 동기화를 관측하여 ↷ "배치가 제때 도는지와 장애 원인을 파악" 합니다.**

- 기준: `Airflow` `3.1.5` (`KubernetesExecutor`, `cncf-kubernetes` 프로바이더 `10.11.0`) / `statsd_exporter` `v0.31.0` / `Argo CD` `v3.5.4` / 소스 + `dev` 클러스터 실측
- 검증일: `2026-11-17`

---

## 1️⃣ `Airflow` 모니터링 목적

> **수집 DAG(`Batch_Data_Collector` 등)가 원천 데이터를 모아 `Kafka` `raw.*` 토픽에 넣습니다.  
> 태스크는 하나마다 워커 파드로 뜨고, DAG 코드는 이미지가 아니라 노드 폴더(`rsync` 로 3노드에 맞춤)에서 읽습니다.**

- DAG 코드의 원본은 `ap` 의 모노레포 체크아웃이라 **저장 = 바로 배포** 입니다 → 깨진 파일도 그대로 들어옵니다.

```text
DAG 파일 저장 (ap 체크아웃)
   │ inotify → rsync (airflow-rsync → s1 / s2)
   ▼
dag-processor ── 파싱 ──▶ 메타DB (PostgreSQL)
                               │
scheduler ── 실행할 태스크 ──▶ 워커 파드 (태스크 1개 = 파드 1개, 아무 노드)
                               │ API 서버(Execution API)로 시작 / 상태 보고
                               ▼
                           수집 결과 → Kafka raw.* / 태스크 로그 → RustFS
```

> **즉, 스케줄러 / DAG 파일 / API 서버 / 코드 동기화 중 하나만 깨져도 → 배치가 안 돌거나, 옛 코드로 돌거나, 조용히 실패합니다.  
> 따라서 다음 세 가지 관점에서 관측성을 확보합니다. ↷**

| 구분 | 관측 목적 |
|---|---|
| **상태 관측** | 스케줄러 / dag-processor / API 서버 / `rsync` 가 정상 동작하는지 확인 |
| **동작 관측** | DAG 파싱 주기 / 실행기 슬롯 / DAG 와 태스크 실행 시간 / 태스크별 `CPU` 와 메모리 추적 |
| **장애 관측** | 스케줄러 멈춤, DAG 파일 깨짐, DAG 실행 실패, 코어 파드 비정상, 코드 동기화 실패 감지 |

---

## 2️⃣ `Airflow` 모니터링 아키텍처

```text
Airflow (scheduler / dag-processor / 워커) ─UDP─▶ statsd-exporter ─┐  :9102   스케줄러 / 파싱 / 실행 결과 / 실행 시간
Argo CD 컨트롤러 ──────────────────────────────────────────────────┤  :8082   앱 상태 (airflow / airflow-rsync 가 Healthy 인가)
Alloy (cAdvisor) ──────────────────────────────────────────────────┘  :12345  코어 파드 / 워커 파드(태스크) 리소스
        │
        ▼
   Prometheus
   60초마다 수집 / 시계열 저장
        │
        ▼
     Grafana
   대시보드 / 알림 규칙 5개
        │
        ▼
     Discord
   장애 발생 / 복구 알림
```

- `Airflow` 는 메트릭을 스스로 보냅니다(`StatsD` push) → `Kafka` 처럼 exporter 가 물어보러 가는 구조가 아니라,
  **받아서 `Prometheus` 형식으로 바꿔 주는 `statsd-exporter`(Prometheus 공식, `Airflow` 공식 Helm 차트와 같은 도구 / 버전)** 를 `302-monitoring` 에 하나 둡니다.
  - 하나만 두는 이유 → `Airflow` 파드는 노드에 고정이 아니라, 노드마다 받으면 파드가 옮겨 갈 때 옛 노드에 마지막 값(게이지)이 남습니다.
  - `dag_id` / `task_id` 는 `STATSD_INFLUXDB_ENABLED` 로 메트릭 이름 뒤에 붙여 보내고, `statsd-exporter` 가 라벨로 바꿉니다.
- `rsync` 는 메트릭을 내지 않습니다 → readiness 가 "모든 노드 동기화 성공" 이라 실패하면 `Argo CD` 앱이 `Progressing` 이 됩니다.
  **`Argo CD` 의 `argocd_app_info` 하나로, 스크립트를 고치지 않고 봅니다.**
- 태스크별 리소스 → 워커 파드의 `dag_id` / `task_id` 라벨은 `pause` 컨테이너에만 실려서, `Alloy` 에 라벨 키 2개를 더하고 파드 이름으로 이어 붙입니다.
- 알림 규칙 / 대시보드는 파일로 `Grafana` 이미지에 포함하여 코드로 관리합니다.

---

## 3️⃣ `Airflow` 핵심 관측 항목

| 대상 | 장애 발생 시 영향 | 주요 메트릭 |
|---|---|---|
| **스케줄러** | 멈추면 어떤 DAG 도 새로 돌지 않음 | `airflow_scheduler_heartbeat` |
| **DAG 파일** | 깨지면 그 DAG 의 변경이 반영되지 않음 (UI 경고 말고는 조용함) | `airflow_dag_processing_import_errors` |
| **DAG 실행** | 실패하면 그 시간의 수집 데이터가 빠짐 | `airflow_dagrun_duration_failed_count{dag_id}` |
| **코어 파드** | API 서버가 죽으면 워커가 태스크를 시작하지 못함 | `argocd_app_info{name="airflow"}` |
| **코드 동기화** | 실패한 노드에 뜬 워커가 옛 코드로 돎 (조용함) | `argocd_app_info{name="airflow-rsync"}` |
| **태스크 리소스** | 워커에 limit 이 없어 무거운 태스크가 노드를 압박 | `container_memory_working_set_bytes` + `pause` 컨테이너의 `dag_id` / `task_id` |

### 🤔 왜? 이렇게 관측하지?

| 관측 관점 | 확인해야 하는 이유 |
|---|---|
| **실패는 태스크가 아니라 DAG 실행으로 본다** | `Airflow` `3.1.5` 의 `ti_failures` 는 워커 파드가 죽는 등 스케줄러가 처리한 비정상 종료만 셈 → 태스크가 예외로 실패하는 흔한 경우는 메트릭이 없음 |
| **첫 실패도 센다** | `statsd-exporter` 가 다시 뜨면 시계열이 비었다가 첫 실패 때 1 로 새로 생김 → 단순 `increase()` 는 0 으로 봄. 전체 재부팅이 잦아 `unless offset` 으로 새 시계열도 셈 |
| **파드 상태는 `Argo CD` 로 본다** | `kube-state-metrics` 가 없음 → `Argo CD` 가 이미 계산한 앱 Healthy 를 그대로 수집. `rsync` 는 readiness 가 동기화 결과라 이것 하나로 충분 |
| **태스크 리소스는 `pause` 라벨로 잇는다** | 파드 라벨은 `pause` 컨테이너에만 실리고 실제 태스크 컨테이너(`base`)에는 없음 → 파드 이름으로 붙여야 태스크 이름이 나옴 |
| **큐 정체는 따로 알리지 않는다** | `queued` 가 600초를 넘으면 `Airflow` 가 다시 시도하고, 끝내 실패하면 DAG 실패(`AF3`)로 잡힘 → 대시보드(풀 슬롯)로만 봄 |

> **핵심: 스케줄러 → DAG 파일 → DAG 실행(`Airflow` 가 하는 일)과 코어 파드 → 코드 동기화(돌아가는 바탕)까지 연결해서 관측해야  
> 배치가 실제로 제때 도는지 판단할 수 있습니다.**

---

## 4️⃣ 수집 경로와 주의점 (`StatsD` / 태스크 리소스)

> `Airflow` 는 시작할 때 `StatsD` 주소를 **한 번만** 찾습니다. 못 찾으면 에러 한 줄만 남기고 재시작할 때까지 메트릭을 끕니다(조용함).  
> 그래서 받는 쪽(302)을 먼저 배포하고, 보내는 쪽(304)은 다음 MR 로 켰습니다.

```text
① statsd-exporter Service (302) 가 먼저 떠 있다
② Airflow 가 시작할 때 주소를 한 번 찾는다   statsd-exporter.data-layer.svc.cluster.local:9125
       └── 못 찾으면 → 재시작 전까지 메트릭 꺼짐 (에러 한 줄)
③ 이벤트마다 UDP 한 줄                       airflow.dagrun.duration.failed,dag_id=X:1500|ms
④ statsd-exporter 가 바꿔 둔다               airflow_dagrun_duration_failed_count{dag_id="X"}
⑤ Prometheus 가 60초마다 긁는다
```

| 주의 | 이유 |
|---|---|
| `STATSD_INFLUXDB_ENABLED` 를 빼지 않는다 | 빼면 `dag_id` 가 라벨이 아니라 메트릭 이름에 섞여 `AF3` 가 DAG 별로 울리지 않음 |
| 실행 시간은 요약값(`quantile`)으로 본다 | 요약값은 실행 뒤 약 10분이면 `NaN` → `>= 0` 으로 거르고 계단선으로 다음 실행까지 이어 봄 (`increase` 평균은 첫 실행을 못 봄) |
| 태스크 리소스는 1분 넘게 도는 태스크부터 | 수집 간격이 60초라 몇 초짜리 태스크는 원리상 안 보임 (태스크 실행 시간은 `StatsD` 라 짧아도 보임) |
| `statsd-exporter` 는 값을 메모리에만 든다 | 재시작하면 카운터가 처음부터 → `Prometheus` 가 reset 으로 처리하고, 알림 식은 새 시계열도 셈 |

---

## 5️⃣ `Grafana` 대시보드 및 알림

### 📊 대시보드 구성

| 구분 | 주요 관측 항목 |
|---|---|
| **🎯 한눈에** | 알림과 같은 식 → 스케줄러 / `import` 에러 / 실패한 DAG / `Airflow` 앱 / 코드 동기화 / 수집(`statsd-exporter`) / DAG 개수 / 실행 중 태스크 |
| **⏱ 스케줄러 / 실행기** | `heartbeat` / 실행기 슬롯 / 풀 슬롯(`queued` 가 오래 남으면 워커 파드가 못 뜨는 중) / 스케줄러 한 바퀴 시간 / 슬롯 부족 태스크 |
| **📄 DAG 파싱** | `import` 에러와 DAG 개수 / 전체 파싱 시간 / 파일별 마지막 파싱 후 경과 |
| **▶️ DAG 실행** | DAG 성공 / 실패(5분 막대) / DAG 실행 시간(실행마다) |
| **🧮 태스크별 리소스** | 태스크 메모리 / `CPU` / 태스크 실행 시간(실행마다) |
| **🔁 앱 상태 / 📦 리소스** | `Argo CD` 앱 상태 이력(`Healthy` / `Progressing` / `Degraded`) / 코어 `CPU` / 메모리 / 가동 시간 |

### 🚨 장애 알림 규칙

| 알림 | 감지 조건 | 대기 (`for`) | 등급 |
|---|---|---|---|
| **`AF1`** | 스케줄러 `heartbeat` 가 3분 동안 안 늘어남 (`statsd-exporter` 가 죽어도 울림) | 2m | Critical |
| **`AF2`** | 읽지 못한 DAG 파일이 있음 (`import` 에러) | 2m | Warning |
| **`AF3`** | 최근 1시간 안에 실패로 끝난 DAG 실행이 있음 (DAG 마다 따로) | 0s | Warning |
| **`AF4`** | `Argo CD` 가 보는 `airflow` 앱이 `Healthy` 가 아님 (API 서버 / 스케줄러 / dag-processor NotReady) | 10m | Warning |
| **`R1`** | `Argo CD` 가 보는 `airflow-rsync` 앱이 `Healthy` 가 아님 (한 노드 이상 동기화 실패) | 10m | Warning |

- `AF1` 2m → `liveness` 재시작(약 2분)은 넘깁니다. 대시보드 `수집` 칸이 `없음` 이면 `Airflow` 가 아니라 수집 통로 문제입니다.
- `AF2` 는 `Airflow` 가 DAG 파일로 인정한 파일만 봅니다 → `dag_discovery_safe_mode` 라 `airflow` 와 `dag` 글자가 없는 파일은 아예 읽지 않습니다(실제 DAG 파일엔 항상 있음).
- `AF3` 는 1시간 창이라 한 번 울리고 1시간 뒤 해제됩니다(`Kafka` `L2` 와 같은 방식). 실패한 워커 파드는 지우지 않아 `kubectl -n data-layer get pods -l dag_id=<DAG>` 로도 볼 수 있습니다.
- `AF4` / `R1` 10m → 배포 / 재시작 중의 잠깐 `Progressing` 과 `rsync` 의 30초 재시도는 넘깁니다. `R1` 이 울리면 `rsync` 로그의 `FAIL <IP>` 가 실패한 노드입니다.

---

## 6️⃣ 알림 검증 결과

> **검증 기준: 2026-11-16 ~ 17 (KST) / `dev` 클러스터**

- 운영 데이터를 건드리지 않고 일으킬 수 있는 `AF3` / `AF2` / `R1` / `AF1` 을 통해 `Discord` 까지 알림 전달을 검증했습니다(전송 8번, 실패 0).

### AF3. DAG 실행 실패 (+ 태스크 리소스)

```text
23:51:53  시험 DAG 저장 (300MB 를 잡고 3분 뒤 일부러 실패)
23:53:11  워커 파드 Running (ap) → 대시보드 태스크 메모리 475MiB (300MB + 실행기)
23:56:53  DAG 실행 실패 메트릭
23:57:09  Firing                ← 첫 실패(새 시계열)를 unless offset 이 잡음
23:57:39  Discord FIRING
00:57:02  Normal                ← 1시간 창이 지나서
00:57:32  Discord RESOLVED
```

### AF2. DAG 파일 import 에러

```text
00:03:04  깨진 DAG 파일 저장 (from airflow.sdk import dag + 없는 모듈)
00:04:01  Pending
00:06:02  Firing                ← 대기 2분
00:06:32  Discord FIRING → 파일 삭제
00:06:47  import 에러 0
00:07:03  Normal
00:11:35  Discord RESOLVED      ← 묶음 간격 5분에 맞춰
```

### R1. 코드 동기화 실패

```text
00:11:36  s2 dags 폴더 chattr +i + 프로브 파일 저장
00:11:51  rsync 파드 NotReady   ← 로그 OK .39 / FAIL .40
00:12:21  Argo airflow-rsync Progressing
00:22:57  Firing                ← 대기 10분
00:23:27  Discord FIRING
00:23:28  chattr -i
00:23:43  rsync 파드 Ready      ← 재시도 30초 안에
00:24:59  Normal
00:28:31  Discord RESOLVED
```

### AF1. 스케줄러 멈춤

```text
00:28:31  scheduler replicas 0
00:31:02  Pending               ← heartbeat 3분 창이 빈 뒤
00:33:03  Firing                ← 대기 2분
00:33:34  Discord FIRING → replicas 1
00:34:20  scheduler Ready
00:35:05  Normal
00:38:37  Discord RESOLVED
```

- `AF3` / `AF2` / `R1` / `AF1`: 장애 감지 및 `Discord FIRING` / `RESOLVED` 전달 확인
- `AF3` 시험에서 대시보드 `DAG 실패 (5분)` = 1, 태스크 메모리 / `CPU` 패널이 시험 태스크 이름(`zz_alert_test_fail / hold_memory_then_fail`)으로 값을 냈습니다.
- 첫 `AF2` 시도는 `airflow` / `dag` 글자가 없는 파일이라 읽히지 않았습니다 → DAG 파일 모양으로 바꿔 다시 확인했습니다.
- 시험 중 대시보드 실행 시간 패널(`increase` 평균)이 첫 실행을 못 보는 문제를 찾아 요약값(`quantile`) 식으로 고쳤습니다(2026-11-18).
- 끝 상태: 규칙 5개 정상 / 시험 DAG 와 파일과 워커 파드 없음 / `s2` 잠금 해제 / `Argo` `airflow` 와 `airflow-rsync` `Synced` / `Healthy`

> **`AF4`: `R1` 과 같은 식(`argocd_app_info`)이라 `R1` 시험으로 경로를 확인했고,  
> 코어 파드를 일부러 10분 넘게 NotReady 로 만드는 시험은 하지 않았습니다.**

---
