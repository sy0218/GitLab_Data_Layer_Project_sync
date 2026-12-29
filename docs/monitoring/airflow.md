# 🌀 `Airflow` / `rsync` 모니터링

> **`KubernetesExecutor` 로 운영하는 `Airflow` 의 스케줄러 / DAG 파싱 / DAG 실행 결과 / 태스크별 리소스와  
> DAG 코드를 각 노드에 맞추는 `rsync` 동기화를 관측하여 ↷  
> "배치가 제때 도는지와 장애 원인을 파악" 합니다.**

- 기준: `Airflow` `3.1.5` (`KubernetesExecutor`, `cncf-kubernetes` 프로바이더 `10.11.0`) / `statsd_exporter` `v0.31.0` / `Argo CD` `v3.5.4` / `Prometheus` `3.5.0` (OTLP 수신) / `OpenTelemetry` SDK `1.27` / 소스 + `dev` 클러스터 실측
- 검증일: `2026-11-17` (태스크 리소스 push `2026-12-02` / 알림 `AF5` · `AF6` `2026-12-29`)

---

## 1️⃣ `Airflow` 모니터링 목적

> **수집 `DAG` ( `Batch_Data_Collector` 등 )가 원천 데이터를 모아 `Kafka` `raw.*` 토픽에 넣습니다.  
> 태스크는 하나마다 워커 파드로 뜨고(장애 알림 `logwriterdetail` 만 `LocalExecutor` 로 스케줄러 파드 안에서 실행), DAG 코드는 이미지가 아니라 노드 폴더 ( `rsync` 로 노드에 동기 ) 에서 읽습니다.**

- DAG 코드의 원본은 `ap` 의 모노레포 체크아웃이라 **저장 = 바로 배포** 입니다.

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
| **장애 관측** | 스케줄러 멈춤, DAG 파일 깨짐, DAG 실행 실패, `Airflow` 컴포넌트 파드 비정상, 앱 상태 수집 끊김, 장애 알림 밀림, 코드 동기화 실패 감지 |

---

## 2️⃣ `Airflow` 모니터링 아키텍처

```text
Airflow (scheduler / dag-processor / 워커) ─UDP─▶ statsd-exporter ─┐  :9102   스케줄러 / 파싱 / 실행 결과 / 실행 시간
Argo CD 컨트롤러 ──────────────────────────────────────────────────┤  :8082   앱 상태 (airflow / airflow-rsync 가 Healthy 인가)
Alloy (cAdvisor) ──────────────────────────────────────────────────┘  :12345  `Airflow` 코어 파드 리소스
        │
        ▼
   Prometheus ◀── OTLP push ── 워커 파드(태스크 프로세스)   :9090   태스크 리소스 (실행 중 5초마다 + 끝날 때)
   60초마다 수집 / 시계열 저장
        │
        ▼
     Grafana
   대시보드 / 알림 규칙 7개
        │
        ▼
     Discord
   장애 발생 / 복구 알림
```

- `Airflow` 는 메트릭을 스스로 보냅니다 ( `StatsD` push ) → `Kafka` 처럼 exporter 가 물어보러 가는 구조가 아니라,
  **받아서 `Prometheus` 형식으로 바꿔 주는 `statsd-exporter`(Prometheus 공식, `Airflow` 공식 Helm 차트와 같은 도구 / 버전)** 를 `302-monitoring` 에 하나 둡니다.
- `rsync` 는 메트릭을 내지 않습니다 → readiness 가 "모든 노드 동기화 성공" 이라 실패하면 `Argo CD` 앱이 `Progressing` 이 됩니다.
  **`Argo CD` 의 `argocd_app_info` 하나로, 스크립트를 고치지 않고 봅니다.**
- 태스크별 리소스 → **태스크 프로세스가 스스로 보냅니다** ( `OTLP` push → `Prometheus` ).  
  실행 중 5초마다 + 끝날 때 한 번이라 몇 초짜리 태스크도 남고, OOM 처럼 강제로 죽어도 직전 5초 값까지 남습니다.
- 알림 규칙 / 대시보드는 파일로 `Grafana` 이미지에 포함하여 코드로 관리합니다.

---

## 3️⃣ `Airflow` 핵심 관측 항목

| 대상 | 장애 발생 시 영향 | 주요 메트릭 |
|---|---|---|
| **스케줄러** | 멈추면 어떤 DAG 도 새로 돌지 않음 | `airflow_scheduler_heartbeat` |
| **DAG 파일** | 깨지면 그 DAG 의 변경이 반영되지 않음 (UI 경고 말고는 조용함) | `airflow_dag_processing_import_errors` |
| **DAG 실행** | 실패하면 그 시간의 수집 데이터가 빠짐 | `airflow_dagrun_duration_failed_count{dag_id}` |
| **코어 파드** | API 서버가 죽으면 워커가 태스크를 시작하지 못함 | `argocd_app_info{name="airflow"}` |
| **장애 알림 태스크** | 밀리면 엔진 장애가 `Discord` 로 나가지 못함 | `airflow_pool_queued_slots` / `_scheduled_slots` (`pool_name="failure_report"`) |
| **코드 동기화** | 실패한 노드에 뜬 워커가 옛 코드로 돎 (조용함) | `argocd_app_info{name="airflow-rsync"}` |
| **태스크 리소스** | 워커에 limit 이 없어 무거운 태스크가 노드를 압박 | `airflow_task_memory_peak_bytes` / `_rss_bytes` / `_cpu_time_seconds_total` / `_cpu_cores` (`dag_id` / `task_id` / `run_id`) |

### 🤔 왜? 이렇게 관측하지?

| 관측 항목 | 설계 이유 |
|---|---|
| **DAG 실패 감지** | `ti_failures`는 일반적인 태스크 예외 실패를 모두 수집하지 못하므로 DAG 최종 실패 기준으로 감지 |
| **첫 실패 집계** | `statsd-exporter` 재시작 후 새로 생성되는 시계열도 실패 건수에 포함하도록 처리 |
| **파드 상태 확인** | `kube-state-metrics` 없이 Argo CD의 Application `Healthy` 상태를 활용. `rsync`는 Readiness 상태로 동기화 여부 확인 |
| **태스크 리소스 push** | 60초 수집으로는 몇 초짜리 워커 파드를 놓침 → 태스크가 끝날 때 커널이 기록한 최대 메모리(`ru_maxrss`) / CPU 시간을 직접 보냄. 강제 종료에 대비해 실행 중 5초마다도 보냄 |
| **큐 적체 감시** | 일반 태스크는 별도 알림 없이 대시보드에서 Pool 슬롯과 큐 상태를 확인. 장시간 대기 후 실패하는 경우 DAG 실패 알림으로 감지. 장애 알림 전용 Pool(`failure_report`)만 `AF6` 으로 알림 |
| **감시를 감시** | `AF4` / `R1` 은 `argocd_app_info` 가 끊기면 조용히 0(정상)이 됨 → 값이 들어오는지를 `AF5` 가 따로 확인 |

> **핵심: 스케줄러 → DAG 파일 → DAG 실행 ( `Airflow` 가 하는 일 ) 과 `Airflow` 컴포넌트 파드 → 코드 동기화 까지 연결해서 관측해야  
> 배치가 실제로 제때 도는지 판단할 수 있습니다.**

---

## 4️⃣ 수집 경로와 주의점 (`StatsD` / 태스크 리소스)

> `Airflow` 는 시작할 때 `StatsD` 주소를 **한 번만** 찾습니다. 못 찾으면 에러 한 줄만 남기고 재시작할 때까지 메트릭을 끕니다 (`사일런트 페일러`).  
> 그래서 받는 쪽(302)을 먼저 배포하고, 보내는 쪽(304)은 다음 MR 로 켰습니다.

```text
1. statsd-exporter Service (302) 가 먼저 떠 있다
2. Airflow 가 시작할 때 주소를 한 번 찾는다   statsd-exporter.data-layer.svc.cluster.local:9125
       └── 못 찾으면 → 재시작 전까지 메트릭 꺼짐 (에러 한 줄)
3. 이벤트마다 UDP 한 줄                       airflow.dagrun.duration.failed,dag_id=X:1500|ms
4. statsd-exporter 가 바꿔 둔다               airflow_dagrun_duration_failed_count{dag_id="X"}
5. Prometheus 가 60초마다 긁는다
```

> 태스크 리소스는 `StatsD` 를 거치지 않고 태스크가 `Prometheus` 로 바로 보냅니다 (`OTLP`, 2026-12-02).

```text
1. 태스크 시작 → on_execute_callback 이 OpenTelemetry 를 켠다     utils/task_metrics.py
2. 실행 중 5초마다 지금 메모리 / CPU 를 보낸다                   AIRFLOW_TASK_METRICS_INTERVAL (ConfigMap)
3. 끝날 때(atexit) 최대 메모리 / 총 CPU 시간을 한 번 더           정상 종료 = 커널 기록의 정확한 값
4. Prometheus 가 바로 저장 (--web.enable-otlp-receiver)           airflow_task_*{dag_id, task_id, run_id}
       └── OOM 같은 강제 종료 → 3번이 없다 → 2번의 마지막 값까지 남는다
```

| 주의 항목 | 핵심 내용 |
|---|---|
| **StatsD 설정 유지** | `STATSD_INFLUXDB_ENABLED` 를 제거하면 `dag_id`가 메트릭 이름에 포함되어 DAG별 실패 알림이 정상 동작하지 않을 수 있음 |
| **실행 시간 집계** | 실행 시간은 Summary의 `quantile` 값으로 확인. 값이 사라지는 구간은 `NaN` 처리와 계단선 표시로 보완 |
| **태스크 리소스 수집** | `OTLP` 로 받은 값에는 '끝났다' 표식이 없어 마지막 값이 5분 동안 이어짐 → 패널은 `max_over_time(…[$__interval])` 로 실제 점만 표시. 강제 종료는 마지막 5초 값까지 |
| **LocalExecutor 태스크 메모리** | 스케줄러에서 fork 되어 부모 메모리를 안고 시작 → 시작 시점 값을 뺀 증가분만 기록 (라벨 `executor="local"`, 워커 파드는 `executor="k8s"` 로 프로세스 전체) |
| **실행기 지표 이름** | 실행기가 둘이면 이름 뒤에 실행기 이름이 붙음(`airflow_executor_open_slots_LocalExecutor`). 옛 이름은 `statsd-exporter` 에 마지막 값으로 멈춰 남으므로 쓰지 않음 |
| **Exporter 재시작** | `statsd-exporter`는 메트릭을 메모리에 저장하므로 재시작 시 카운터가 초기화됨. 알림 규칙에서 카운터 초기화와 신규 시계열을 고려해야 함 |

---

## 5️⃣ `Grafana` 대시보드 및 알림

### 📊 대시보드 구성

| 구분 | 주요 관측 항목 |
|---|---|
| **🎯 한눈에** | 알림과 같은 식 → 스케줄러 / `import` 에러 / 실패한 DAG / `Airflow` 앱 / 밀린 장애 알림 / 코드 동기화 / 수집(`statsd-exporter`) / 앱 상태 수집(`Argo CD`) / DAG 개수 / 실행 중 태스크 |
| **⏱ 스케줄러 / 실행기** | `heartbeat` / 실행기별 슬롯(`KubernetesExecutor` · `LocalExecutor`) / 풀 슬롯(`queued` 가 오래 남으면 워커 파드가 못 뜨는 중) / 스케줄러 한 바퀴 시간 / 슬롯 부족 태스크 |
| **📄 DAG 파싱** | `import` 에러와 DAG 개수 / 전체 파싱 시간 / 파일별 마지막 파싱 후 경과 |
| **▶️ DAG 실행** | DAG 성공 / 실패(5분 막대) / DAG 실행 시간(실행마다) |
| **🧮 태스크별 리소스** | 태스크 메모리 / `CPU` (5초마다 + 끝날 때) / 태스크 실행 시간(실행마다) / 실행마다 최대·평균 메모리, `CPU` 시간, 평균·최대 코어 표 |
| **🔁 앱 상태 / 📦 리소스** | `Argo CD` 앱 상태 이력(`Healthy` / `Progressing` / `Degraded`) / 코어 `CPU` / 메모리 / 가동 시간 |

### 🚨 장애 알림 규칙

| 알림 | 감지 조건 | 대기 시간 | 등급 |
|---|---|---|---|
| **AF1** | Scheduler Heartbeat 3분 이상 미수신 | 2분 | Critical |
| **AF2** | DAG 파일 파싱 및 Import 오류 발생 | 2분 | Warning |
| **AF3** | 최근 1시간 내 DAG 실행 실패 | 즉시 | Warning |
| **AF4** | Argo CD의 `airflow` 앱이 `Healthy` 상태가 아님 | 10분 | Warning |
| **AF5** | Argo CD의 앱 상태 지표(`argocd_app_info`)가 들어오지 않음 | 5분 | Warning |
| **AF6** | 장애 알림 전용 Pool(`failure_report`)에 태스크가 밀려 있음 | 5분 | Warning |
| **R1** | Argo CD의 `airflow-rsync` 앱이 `Healthy` 상태가 아님 | 10분 | Warning |

### ⚠️ 알림별 확인 사항

- **AF1**: Airflow 장애뿐 아니라 StatsD 수집 경로 장애도 감지 가능. 대시보드의 `수집` 상태가 `없음`이면 수집 경로부터 확인
- **AF2**: Airflow가 DAG 파일로 인식한 파일의 Import 오류만 감지
- **AF3**: DAG별 실패를 감지하며, 최근 1시간 기준으로 알림 유지. 실패한 Worker Pod는 삭제하지 않아 별도 조회 가능
- **AF4 / R1**: 배포 및 재시작 중 발생하는 일시적인 상태 변화는 제외하도록 10분 대기
  - `AF4` → Airflow 컴포넌트 상태 확인. `API` 서버가 멈춘 동안의 엔진 장애 보고는 엔진 로그(`failure report`)에만 남음
  - `R1` → rsync 로그에서 `FAIL <IP>`로 동기화 실패 노드 확인
- **AF5**: 울리는 동안 `AF4` / `R1` 은 동작하지 않음. Airflow 자체는 정상일 수 있어 `argocd-application-controller` 부터 확인. 두 앱의 이름이 바뀌어도 울림
- **AF6**: 장애 보고가 한꺼번에 몰린 경우는 5분 대기로 제외. 스케줄러가 멈추면 값도 멈추므로 `AF1` 을 먼저 확인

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
  (이때는 `Alloy` 라벨 방식이었고, 2026-12-02 에 태스크 push 로 바꿨습니다 → 아래 7️⃣)
- 첫 `AF2` 시도는 `airflow` / `dag` 글자가 없는 파일이라 읽히지 않았습니다 → DAG 파일 모양으로 바꿔 다시 확인했습니다.
- 시험 중 대시보드 실행 시간 패널(`increase` 평균)이 첫 실행을 못 보는 문제를 찾아 요약값(`quantile`) 식으로 고쳤습니다(2026-11-18).
- 끝 상태: 규칙 5개 정상 / 시험 DAG 와 파일과 워커 파드 없음 / `s2` 잠금 해제 / `Argo` `airflow` 와 `airflow-rsync` `Synced` / `Healthy`

> **`AF4`: `R1` 과 같은 식(`argocd_app_info`)이라 `R1` 시험으로 경로를 확인했고,  
> 코어 파드를 일부러 10분 넘게 NotReady 로 만드는 시험은 하지 않았습니다.**

### AF5 / AF6. 앱 상태 수집 끊김 / 장애 알림 밀림 (2026-12-29)

- 배포 전 임시 `Grafana`(같은 버전 / 같은 `Prometheus`, 웹훅은 가짜 주소)에 규칙 파일을 넣어 확인했습니다.
- 규칙 7개 모두 정상(`Normal`) / 식만 장애 상황으로 바꾼 사본 2개(지표 없음, 3건 밀림)는 `Firing`
- 배포 뒤 `AF6` 은 전용 Pool(`failure_report`)을 0 으로 막아 `Discord` 까지 확인했습니다 (전송 2번, 실패 0). `AF5` 의 `Discord` 전달은 시험하지 않았습니다 (전달 경로는 같습니다).

```text
16:31:43  Pool 0 + 장애 보고 1건 → 태스크 scheduled 에서 멈춤
16:33:04  Pending
16:37:57  Firing                ← 대기 5분
16:38:27  Discord FIRING
16:38:33  Pool 2 복구 → 1초 뒤 밀린 장애 알림 전송 성공
16:40:05  Normal
16:43:28  Discord RESOLVED
```

---

## 7️⃣ 태스크 리소스 push 검증 결과

> **검증 기준: 2026-12-02 (KST) / `dev` 클러스터**

- 바꾼 이유: `Prometheus` 가 60초마다 긁는 방식으로는 몇 초 만에 끝나는 워커 파드가 한 번도 안 잡혔습니다 (최근 6시간 태스크 파드 시계열 0개).

### ① 실제 DAG (`Batch_Data_Collector`, 정상 종료)

```text
00:42:51  수동 실행 (logical date 12-01 22:30 → 22시 잡이 잡힘)
00:42:59  fetch_active_jobs 0.37초 → 끝날 때 1점      최대 162.2MiB / CPU 0.31초
00:43:06  execute_collection_job 1.2초 → 끝날 때 1점  최대 193.7MiB / CPU 0.41초
01:00:00  정시 실행에서도 fetch_active_jobs 가 들어옴   최대 161.3MiB
```

### ② 5초 주기 (임시 DAG — 24초 동안 2초마다 20MB 를 늘림)

```text
00:44:07  지금 204MiB / 최대 204MiB
00:44:12  244 / 244          ← 실행 중 5초마다
00:44:17  304 / 304
00:44:22  344 / 344          ← 여기서 강제 종료됐다면 이 값까지 남는다
00:44:26  144 / 384          ← 끝날 때: 메모리를 다 풀어도 최대는 그대로
```

- 같은 작업에서 DAG 파싱도 가볍게 했습니다 → postgres provider / minio import 를 쓰는 함수 안으로 옮겨 `collector_dag.py` 파싱 0.17 → 0.10초 (새로 읽는 모듈 210 → 92).
- 끝 상태: 임시 DAG 과 시험 CSV 는 지움 / 예전 `Alloy` `dag_id` / `task_id` 라벨 수집은 걷어 냄 / 대시보드 🧮 줄을 새 지표로 바꿈

---
