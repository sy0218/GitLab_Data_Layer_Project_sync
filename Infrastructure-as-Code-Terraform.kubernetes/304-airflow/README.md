# 304-airflow

**Airflow 3 코어.** api-server / scheduler / dag-processor / triggerer(Deployment 4종) + 메타DB 초기화 Job.
executor 는 **KubernetesExecutor,LocalExecutor** — 첫 번째가 기본이라 태스크마다 파드가 뜨고, 장애 알림(`logwriterdetail`)만 LocalExecutor 로 scheduler 파드 안에서 돈다(2026-12-24, 아래 '장애 알림'). 메타DB 는 303-postgres 의 CNPG(`-rw`),
태스크 로그는 301-rustfs `s3://airflow-logs`, DAG·커스텀 패키지는 **노드 로컬 `repo.hostPath` 아래의 디렉토리들(`repo.dirs`)을
읽기 전용 hostPath 로 `AIRFLOW_HOME` 아래 같은 이름에 하나씩 마운트한다**(이미지에 굽지 않는다 —
Dockerfile 은 `requirements.txt` 설치 + LocalExecutor 워커 1줄 패치가 전부다).
**Argo CD 앱 `airflow`** — develop merge 후 GitLab CD 가 배포한다(`helm install/upgrade` 를 쓰지 않는다). 처음부터 Argo 로 설치해(2026-11-01) helm 릴리스 기록이 없다.
정본은 rsync 원본이고 노드의 것은 3노드에 뿌린 복제본이라 **지켜야 할 상태가 0 — 이 차트에는 PVC 가 없다.**
4종의 자유 스케줄도 그 덕이지만 무조건은 아니다: `type: Directory` 라 디렉토리가 없는 노드에서는 파드가 뜨지 않는다.

| 오브젝트 | 이름 | 역할 |
|---|---|---|
| Secret | `airflow-env` | `AIRFLOW__*` 설정 일체 + 메타DB DSN + Variable/Connection. 초기화 Job·코어 4종·태스크 파드가 공유 — sync-wave 0 |
| ConfigMap | `airflow-pod-template` | KubernetesExecutor 태스크 파드 원형 (키 `pod_template.yaml`) — sync-wave 0 |
| Job | `airflow-init` | `db migrate` + 초기 관리자 계정 + 장애 보고 계정(300 Secret `FAILURE_REPORT_*`, role User — 엔진이 `logwriterdetail` DAG 실행에만 쓴다) + Pool `failure_report`(2) — **Argo Sync 훅(wave 1)**: 설정 뒤·코어 앞에서 돌고, 성공해야 다음 wave 로 넘어간다. sync 마다 다시 돈다 |
| Deployment + Service + Ingress | `airflow-apiserver` | 브라우저 UI/REST(`http://data-layer-airflow`) 이자 내부 Execution API(:8080) — Service 0 / Deployment·Ingress 2 |
| Deployment | `airflow-scheduler` | 태스크 파드를 찍는 주체 + LocalExecutor 워커(장애 알림) — 코어 4종 중 유일하게 원형을 마운트 (wave 2) |
| Deployment | `airflow-dag-processor` | DAG 파싱 전담(파싱 사고가 스케줄링 루프를 멈추지 않게) — **코드를 실제로 여는 유일한 상주 컴포넌트** (wave 2) |
| Deployment | `airflow-triggerer` | deferrable 오퍼레이터용 — 랩에서는 `replicas: 0` (wave 2) |

⚠ Service 이름 `airflow-apiserver` 와 그 포트는 **내부 계약**이다 —
`AIRFLOW__CORE__EXECUTION_API_SERVER_URL` 이 이 이름을 가리킨다. 외부(인그레스) 이름으로 바꾸면
파드 → VIP → 인그레스 → 파드로 우회해 인그레스 장애가 곧 태스크 정지가 된다.

## 설계 — Argo 로 Airflow 를 배포할 때 지킬 것

- **초기화 Job 은 Argo `Sync` 훅 + sync-wave** — 설정(Secret·ConfigMap·Service, wave 0) → `airflow-init`(wave 1) → 코어 4종·Ingress(wave 2).
  helm 시절의 `post-install,post-upgrade` 훅을 그대로 두면 Argo 는 PostSync 로 바꾸는데, PostSync 는 **앞 리소스가 전부 Healthy 된 뒤**에만 돈다
  (v3.5.4 gitops-engine `sync_context.go`). 코어는 migrate 전엔 Healthy 가 될 수 없어 서로 기다리다 600초 뒤 Degraded 로 sync 가 실패한다.
  PreSync 는 Secret `airflow-env` 보다도 먼저 돌아 첫 설치 땐 Secret 이 없고, 이후엔 옛 Secret 으로 migrate 한다 — 그래서 Sync 훅을 wave 사이에 끼운다.
  Airflow 공식 차트 문서도 Argo 에선 `argocd.argoproj.io/hook: Sync` 를 권한다(대가: sync 마다 migrate — 할 일이 없으면 수 초).
  덤: **migrate 가 실패하면 wave 2 로 넘어가지 않아 새 이미지가 깔리지 않고 옛 파드가 그대로 돈다.**
  ⚠ 훅 이름은 대소문자를 가린다 — `sync` 로 쓰면 Argo 가 훅으로는 인식하지만 단계가 없어 Job 을 **조용히 건너뛴다**(`sync_phase.go`).
- **이미지 태그 = 빌드 입력 3파일 해시**(`Dockerfile` · `Dockerfile.dockerignore` · `requirements.txt` → `.gitlab/scripts/airflow-tag.sh`, 예: `f937409a03f6`).
  `data_layer_airflow/` 에는 DAG 코드와 `airflow.env`(git 미추적 값 원천 문서)가 같이 있어서 공용 `dir-hash.sh`(폴더 전체)를 쓰면
  DAG 만 고쳐도 재빌드·롤링이 일어나고, 손으로 계산하면 git 에 없는 파일까지 섞여 CI 와 값이 달라진다. `.gitlab/rules.yml` 의 `changes-airflow` 도 같은 3파일 + 차트라
  **DAG 만 바뀐 커밋엔 파이프라인이 돌지 않는다**(COPY 를 늘리면 스크립트·rules 를 같은 커밋에).
- **pip 설치에 `apache-airflow==${AIRFLOW_VERSION}` 을 함께 적는다**(베이스 ENV = 3.1.5) — 의존성이 Airflow 를 몰래 올리거나 내리면
  sync 마다 도는 초기화 Job 이 메타DB 를 그 버전으로 migrate 해 버린다(되돌리기 어렵다). 고정해 두면 충돌은 MR 빌드 실패로 끝난다.
- **readiness 가 곧 green** — CD 잡에 앞뒤 상태 확인 스크립트가 없다(지킬 쿼럼이 없고, 앞 검사는 고장 난 airflow 를 고치는 배포까지 막는다).
  - api-server: `/api/v2/monitor/health` — 인증 없음, 상태는 본문에만 적고 HTTP 는 늘 200 → "요청을 받을 수 있다"까지만 본다(DB 장애로 api-server 를 재시작시키지 않는다).
  - scheduler: `:8974/health` — **이 파드**의 scheduler heartbeat 가 살아 있어야 200(DB 에 못 붙어도 503).
  - dag-processor · triggerer: **startupProbe** `airflow jobs check --job-type <DagProcessorJob|TriggererJob> --local` — 첫 heartbeat 전엔 Ready 가 아니다.
    readiness 가 아닌 이유는 Service 가 없어 막을 트래픽이 없고, 검사(파이썬 + Airflow import + DB 조회)가 무거워 첫 성공까지만 돌리면 되기 때문이다.
    예산 10초 간격 · 실패 18번 — 검사가 매번 30초를 다 써도 9분 < Deployment 600초(Degraded).
- **롤링** — api-server 는 RollingUpdate(새 파드 Ready 뒤 옛 파드 종료 → UI 무중단), scheduler · dag-processor · triggerer 는 Recreate(중복 실행 방지 →
  잠깐 스케줄 공백, 이미 떠 있는 태스크 파드는 계속 돈다).
- **보호할 PVC 가 없다** — 앱을 지워도 메타DB(303)·로그(RustFS)·코드(노드 hostPath)는 그대로라 `Delete=false` 를 둘 대상이 없다.

이미지는 `data_pipeline/data_layer_airflow/Dockerfile`(`apache/airflow:3.1.5` + `requirements.txt` — Oracle·MSSQL 프로바이더·FAB·confluent-kafka·minio 클라이언트).
태스크 원격 로그(`s3://`)를 올리는 amazon 프로바이더와 ssh·sftp·postgres 프로바이더는 베이스에 들어 있다.

## 배포 = MR → merge → CD

```text
MR    : Airflow:Hadolint · helm-lint · build   (태그 = 빌드 입력 3파일 해시, 같은 태그가 Harbor 에 있으면 빌드 생략)
merge : Airflow:deploy = Harbor 태그 확인 → argocd app set imageTag → sync(wave 0 → 초기화 Job → 코어) → wait --health
```

```bash
# 차트 검증 (IaC 디렉토리 기준) — imageTag 는 스키마 required (^[0-9a-f]{12}$)
TAG=$(sh ../.gitlab/scripts/airflow-tag.sh ../data_pipeline/data_layer_airflow)
helm lint 304-airflow -f values.common.yaml --set-string imageTag=$TAG
helm template airflow 304-airflow -f values.common.yaml --set-string imageTag=$TAG | kubectl apply --dry-run=server -f -   # 어노테이션 따옴표·프로브 들여쓰기는 lint 가 못 잡는다
helm template airflow 304-airflow -f values.common.yaml --set-string imageTag=$TAG | kubectl diff -f -                      # 라이브와 대조
```

- 대기 예산: 초기화 Job 은 DB 대기 300초 < `activeDeadlineSeconds` 480 < `ARGOCD_WAIT_TIMEOUT` 900(sync), 코어는 600초 안에 Ready 가 안 되면 Degraded → wait 즉시 실패.
  900 은 sync·wait 각각 → 잡 timeout 40m.
- CD 는 이 차트 경로(`304-airflow/**`)나 이미지 3파일이 바뀐 merge 에서만 돈다. `values.common.yaml` 만 바뀐 merge 는 `argocd app sync airflow` 로 직접 반영한다.
  **DAG 코드는 배포가 아니다** — 아래 '코드 반영'(rsync).
- 초기화 Job 은 sync 마다 새로 만들어진다(`BeforeHookCreation`) → `kubectl logs job/airflow-init` 은 마지막 sync 의 로그다. 두 번째부터는 migrate 할 게 없고
  계정 생성은 `airflow already exist in the db` 로 끝나는 게 정상이다.

선행
- 300-data-layer-base — 네임스페이스 + `data-layer-env`·`data-layer-secrets`(envFrom — 없으면 CreateContainerConfigError) + 파드 생성 권한.
- 303-postgres — 메타DB `airflow`(Database CR). 없으면 초기화 Job 이 300초 대기하다 실패하고 코어는 깔리지 않는다.
- 301-rustfs — 버킷 `airflow-logs`(버킷 Job 이 만든다). 없으면 태스크는 돌아도 로그 업로드만 실패한다.
- Ansible `airflow_repo_prereq` — 스케줄 가능한 **모든 노드**에 `/data_layer_project/data_pipeline/data_layer_airflow`(root:root 0755 — ap 은 모노레포 체크아웃 그 자체) + 코드 rsync
  (`bin/start_airflow_repo_prereq.sh /data_layer_project/Infrastructure-as-Code-Ansible all`). 컨테이너는 UID 50000 으로 **읽기만** 하므로 쓰기 권한은 주지 않는다.
- 104-argocd + `argocd/airflow.yaml` 등록.

### 첫 설치 (클러스터에 Airflow 가 없을 때 — 손으로 1회)

CD 에 시작 전 검사가 없어 Application 만 등록돼 있으면 첫 merge 의 CD 가 설치까지 한다. 그래도 훅 순서·startupProbe·태스크 실행을
merge 전에 보려고 neo4j·monitoring·postgres 와 같은 절차로 MR 단계에서 손으로 설치했다. 명령은 저장소 루트 기준이다.

```bash
# 1) MR CI 통과 → Harbor 에 이미지가 있어야 다음으로
TAG=$(sh .gitlab/scripts/airflow-tag.sh data_pipeline/data_layer_airflow)
curl -s -o /dev/null -w '%{http_code}\n' "http://data-layer-harbor:80/api/v2.0/projects/data-layer/repositories/airflow/artifacts/$TAG"   # 200

# 2) Application 등록 — develop 에 아직 차트가 없어 ComparisonError 가 정상
kubectl apply -f Infrastructure-as-Code-Terraform.kubernetes/argocd/airflow.yaml

# 3) 잠시 feature 브랜치를 보게 하고 파라미터 → 첫 sync (Secret·ConfigMap·Service → 초기화 Job → 코어)
argocd app set airflow --revision <feature 브랜치> --helm-set-string imageTag=$TAG
argocd app sync airflow
argocd app wait airflow --health --timeout 900

# 4) merge 전에 develop 으로 되돌린다 — 안 되돌리면 merge 때 브랜치가 지워진 뒤 CD 의 app set 검증이 실패한다
argocd app set airflow --revision develop --validate=false      # develop 엔 아직 차트가 없어 이번만 검증을 끈다

# 5) MR merge → CD 가 같은 매니페스트를 sync 해 파드 재시작 없이 이어받는다 (초기화 Job 만 다시 돈다)
```

2026-11-01 이 절차로 설치했다(MR !37, 시각 UTC — 리소스 생성 시각·파드 조건·Argo 동기화 이력).

```text
[MR CI]    setup 10s · Hadolint 8s · helm-lint 8s · build 35s → Harbor airflow:f937409a03f6 (618MiB)
[첫 설치]  05:20:51 sync ─ wave 0 Secret·ConfigMap·Service ─ 05:20:53 초기화 Job ─ 05:21:10 migrate(테이블 생성) ─ 05:21:15 관리자 계정
           ─ 05:21:18 Job 완료 = 같은 초에 wave 2 Deployment 4·Ingress 생성 (sync 27초)
           ─ Ready: dag-processor 05:21:30 · api-server 05:21:40 · scheduler 05:21:50          재시작 0 · CrashLoop 0
[리허설]   05:29:24 같은 커밋 다시 sync ─ 05:29:41 끝: 초기화 Job 만 새로, 코어 파드 그대로
[merge CD] 05:31:24 sync ─ Job 재실행(airflow already exist) ─ 05:31:41 끝: Deployment generation 1 그대로 · 재시작 0 (deploy 잡 28초)
```

- helm 시절엔 post-* 훅이라 신규 설치 때 코어가 스키마 없는 메타DB 를 보고 CrashLoopBackOff 를 돌다 Job 뒤에 회복했다 — 그 단계가 사라졌다.
- 함께 확인한 것: `airflow version` 3.1.5 · 계정 `airflow`(Admin) · DAG 3개 paused · import 에러 0 · `/api/v2/monitor/health` 3종 healthy(triggerer 는 0개라 null)
  · 로그인 토큰 201(틀린 비밀번호 401) · 수집 DAG 1회 실행(collect_job 0건이라 수집·발행 없음) → 워커 파드 → success →
  `s3://airflow-logs/dag_id=…/attempt=1.log` 업로드 → api-server 가 그 원본을 읽어 표시 → 다시 pause.

## 확인

```bash
argocd app get airflow --show-params                                          # Synced / Healthy + imageTag
kubectl -n data-layer get deploy,job,svc,ing -l app.kubernetes.io/name=airflow
kubectl -n data-layer get pods -l app.kubernetes.io/name=airflow -o wide        # 코어 3(triggerer 0) Ready · 재시작 0, airflow-init Completed
kubectl -n data-layer logs job/airflow-init                                   # 마지막 sync 의 migrate + 계정 로그
curl -s http://data-layer-airflow/api/v2/monitor/health                       # metadatabase · scheduler · dag_processor = healthy

A="kubectl -n data-layer exec deploy/airflow-scheduler -c scheduler --"
$A airflow version                                                            # 3.1.5 (Dockerfile 의 FROM 과 같아야 한다)
$A airflow users list                                                         # airflow / Admin
$A airflow dags list                                                          # DAG 3개
$A airflow dags list-import-errors                                            # No data found
kubectl -n data-layer exec rustfs-0 -- sh -c 'export MC_CONFIG_DIR=/tmp/.mc; mc alias set l http://127.0.0.1:9000 "$RUSTFS_ACCESS_KEY" "$RUSTFS_SECRET_KEY" >/dev/null; mc ls -r l/airflow-logs | tail'   # 태스크 로그
```

- 초기화 Job 의 계정 생성은 `|| echo "이미 존재하는 계정 — 건너뜀"` 이라 다른 이유로 실패해도 Job 은 성공한다 — 첫 설치 뒤엔 `airflow users list` 로 계정을 본다.

## 감시 (302 모니터링)

Airflow 가 메트릭을 **StatsD 로 스스로 보낸다** — Secret `airflow-env` 의 4줄(`AIRFLOW__METRICS__STATSD_ON` · `_HOST` · `_PORT` · `_INFLUXDB_ENABLED`, 주소는 `global.statsd`)을
코어와 워커 파드(같은 Secret 을 envFrom)가 읽고, 302 의 statsd-exporter 가 받아 Prometheus 형식으로 바꾼다.
대시보드 `data-layer-airflow` + 알림 AF1~AF6 · R1(`docs/monitoring/airflow.md`, 302 README '알림').

| 알림 | 무엇을 보나 |
|---|---|
| AF1 스케줄러 멈춤 (critical) | `airflow_scheduler_heartbeat` 가 3분 동안 안 늚 |
| AF2 DAG 파일 import 에러 | `airflow_dag_processing_import_errors` > 0 |
| AF3 DAG 실행 실패 | `airflow_dagrun_duration_failed_count{dag_id}` — 최근 1시간, DAG 마다 |
| AF4 Airflow 파드 비정상 | Argo 앱 `airflow` 가 Healthy 아님 10분(api-server·scheduler·dag-processor NotReady) |
| AF5 앱 상태 수집 끊김 | AF4·R1 이 보는 `argocd_app_info` 가 5분 동안 안 들어옴 |
| AF6 장애 알림 밀림 | Pool `failure_report` 의 queued + scheduled > 0 이 5분 |

```bash
# 이 차트가 보내고 있는지 (실행 중 프로세스의 설정)
kubectl -n data-layer exec deploy/airflow-scheduler -- airflow config get-value metrics statsd_on          # True
kubectl -n data-layer logs deploy/airflow-scheduler | grep -i "could not configure statsclient"            # 아무것도 없어야 한다
curl -s 'http://data-layer-prometheus/api/v1/query?query=rate(airflow_scheduler_heartbeat[3m])'            # 0 보다 커야 한다
```

- **302 의 statsd-exporter 가 먼저 있어야 한다** — Airflow 3.1.5 는 첫 메트릭 때 주소를 한 번만 찾고, 못 찾으면 재시작할 때까지 메트릭을 조용히 끈다
  (`airflow/stats.py` — `socket.gaierror` 면 `NoStatsLogger`). 그래서 302(받는 쪽)와 이 차트(보내는 쪽)는 다른 MR 로 켰다(2026-11-16).
- **실패 알림은 `ti_failures` 가 아니라 DAG 실행 결과로 건다** — 3.1.5 의 `ti_failures` 는 스케줄러가 처리한 비정상 종료(워커 파드가 죽는 등)에서만 올라가고,
  태스크가 예외로 끝나는 흔한 실패는 워커 → API 서버 경로라 메트릭이 없다. 태스크 단위 결과는 `task.duration`(워커가 성공·실패 모두 보냄)과 대시보드로 본다.
- **AF2 는 Airflow 가 DAG 파일로 인정한 파일만 본다** — `dag_discovery_safe_mode`(기본 True)라 `airflow` 와 `dag` 글자가 없는 파이썬 파일은 읽지도 않는다.
- **태스크별 CPU·메모리는 StatsD 가 아니라 태스크가 직접 OTLP 로 보낸다**(2026-12-02) — DAG `default_args` 의 `on_execute_callback`(`utils/task_metrics.py`)이 실행 중
  `AIRFLOW_TASK_METRICS_INTERVAL`(5초)마다 + 끝날 때 302 Prometheus 로 push(주소 `AIRFLOW_TASK_METRICS_ENDPOINT` — 둘 다 300 `global.env` → 워커 파드 envFrom, `job="airflow-task"`).
  정상 종료는 끝날 때의 정확한 최대 메모리·총 CPU 시간, OOM 같은 강제 종료는 마지막 5초 값까지 남는다. 그 전엔 302 Alloy 가 pause 컨테이너의 `dag_id`·`task_id` 라벨로 이어 붙였는데
  수집이 60초라 1분 넘게 도는 태스크만 보였다.

```bash
curl -s http://data-layer-prometheus/api/v1/query --data-urlencode 'query=count by (__name__) (last_over_time({job="airflow-task"}[1h]))'   # airflow_task_* 4개 (태스크가 돈 뒤)
```

## 장애 알림 (`logwriterdetail` — LocalExecutor)

엔진 장애 보고를 Discord 로 보내는 태스크만 `@task(executor="LocalExecutor", pool="failure_report")` 로 scheduler 파드 안에서 돈다
— 파드 기동 약 7초가 사라져 전체 중앙값 8.33 → 1.41초(2026-12-24, `docs/insights/airflow_failure_report.md` 5-2).

- **태스크에 적은 실행기가 `executor` 값에 없으면 DAG 이 import 에러가 난다** — 실행기를 뺄 때는 DAG 을 먼저 고친다(DAG 은 저장 = 배포).
- **워커는 1회용이다** — 3.1.5 의 LocalExecutor 는 워커를 재사용해 한 번 쓴 워커가 약 100MiB 를 계속 쥔다(설정 없음) → Dockerfile 이 빌드 때 `local_executor.py` 의
  `_run_worker` 루프 끝에 `return` 을 넣는다. Airflow 를 올려 그 줄을 못 찾으면 **빌드가 실패한다** → 새 버전의 소스를 보고 패치를 다시 맞춘다.
- **⚠ Discord 웹훅을 바꾸면 scheduler 도 재시작한다** — scheduler 의 env 는 파드가 뜰 때 값이라 옛 웹훅으로 계속 보낸다(`kubectl -n data-layer delete pod -l app=airflow-scheduler`).
- env `AIRFLOW_TASK_METRICS_LOCAL` 은 scheduler 에만 둔다 — `task_metrics.py` 가 LocalExecutor 태스크임을 아는 표식이다(메모리는 물려받은 양을 뺀 증가분, 라벨 `executor="local"`).
  Airflow 가 쓰는 `AIRFLOW_IS_K8S_EXECUTOR_POD` 를 대신 넣지 않는다(scheduler 의 로그 동작이 바뀐다).

## 일상 운영

- **DAG 반영에 배포는 없다** — 코드 수정 → 3노드 rsync → `dagRefreshInterval`(30초) 안에 재스캔이다(아래 '코드 반영').
  `dags`·`collector`·`publisher`·`utils` 는 2026-12-02 부터 git 추적이라 **체크아웃에서 브랜치를 바꾸는 것도 반영이다**(304-airflow-rsync README '주의') — 고친 뒤엔 커밋까지 해야 merge 때 code-sync 가 막히지 않는다.
- **`requirements.txt`·Dockerfile 변경 = MR → merge** — MR CI 가 새 태그로 빌드하고, merge CD 가 sync 하면 초기화 Job 이 새 이미지로 먼저 migrate 한 뒤 코어가 롤링된다.
  Airflow 를 올릴 때도 `FROM` 한 줄이면 된다(pip 고정은 베이스 ENV `AIRFLOW_VERSION` 을 따라간다) — 프로바이더 버전은 그 버전의 공식 constraints 에 맞춘다.
- values(예: `parallelism`)·템플릿 변경 = merge → CD sync → `checksum/*` 어노테이션이 바뀐 파드만 롤아웃(`rollout restart` 불필요).
- 손으로 다시 배포할 땐 최근 deploy 잡 Retry 또는 `argocd app sync airflow`(helm 을 섞지 않는다).
- 성공한 태스크 파드는 사라지고 **실패한 파드는 남는다**(`DELETE_WORKER_PODS_ON_FAILURE=False`) — `kubectl logs` 로 원인을 본 뒤 직접 지운다.
- `parallelism`(10) × 태스크 파드 requests(128Mi)가 클러스터에 실제로 필요한 메모리다 — 넘치면 태스크가 실행되는 대신 Pending 으로 쌓인다.
- DAG 은 생성 시 paused 다(`DAGS_ARE_PAUSED_AT_CREATION`) — 운영 시작은 사람이 UI 나 `airflow dags unpause <dag_id>` 로 연다.

```bash
kubectl -n data-layer get pods -l app.kubernetes.io/component=worker          # 실행 중인 태스크 파드
```

### 코드 반영 — 3노드 rsync (재빌드가 아니다)

원본은 ap 의 모노레포 체크아웃 `/data_layer_project/data_pipeline/data_layer_airflow`(ap 에서는 원본이 곧 마운트 대상), 목적지는 노드마다 같은 경로다
(양쪽 끝의 `/` 를 빠뜨리면 `--delete` 가 한 단계 안쪽에 트리를 다시 만든다).
상시 동기화는 Argo 앱 `airflow-rsync`(304-airflow-rsync Sync Pod) 몫이다 — ap 원본을 inotify 로 감시해 저장 5초 뒤 s1·s2 로 rsync, 실패하면 30초마다 재시도.
아래 Ansible·손 rsync 는 Sync Pod 를 쓸 수 없을 때의 수동 보조다. 2026-11-01 경로를 `/project/...` 에서 지금 위치로 옮겼다
(브랜치 sync 때 초기화 Job 13초 → scheduler·dag-processor 만 재생성, api-server 그대로 · merge CD 는 초기화 Job 만 재실행).

정본은 Ansible 롤이다 — 손으로 칠 때도 옵션을 줄이지 않는다(아래 ⚠ 가 이유다).

```bash
# 권장: 롤이 소유한 제외 목록·옵션을 그대로 쓴다 (group_vars/airflow.yml)
bin/start_airflow_repo_prereq.sh /data_layer_project/Infrastructure-as-Code-Ansible sync

# 손으로 할 때 — 위 롤과 같은 옵션이다 (ap 에서 실행)
for n in ap s1 s2; do
  rsync -a --delete --delay-updates --delete-delay --chmod=Da+rx,Fa+r \
    --exclude '.git/' --exclude 'logs/' --exclude '__pycache__/' --exclude '*.pyc' \
    --exclude '*.env' --exclude '.env*' \
    /data_layer_project/data_pipeline/data_layer_airflow/ root@$n:/data_layer_project/data_pipeline/data_layer_airflow/
done
kubectl -n data-layer logs deploy/airflow-dag-processor --tail=20   # 30초 안에 재스캔 로그
```

- ⚠ **`*.env` 를 빼지 말 것.** `airflow.env` 는 Secret `airflow-env` 의 값 원천 문서(fernet 키·메타DB·데이터 노드 SSH 비밀번호)다.
  파드는 그 값을 Secret 으로 받으므로 노드에 사본이 있을 이유가 없고, 한 번 흘리면 3노드 디스크에 평문으로 남는다.
- ⚠ **`--chmod=Da+rx,Fa+r` 를 빼지 말 것.** `-a` 는 원본의 모드를 그대로 옮긴다 — 원본 루트가 `0700` 이면
  노드의 디렉토리도 `0700` 이 되어 Ansible 이 준 `0755` 를 조용히 되돌리고, UID 50000 이 진입조차
  못 해 **파드는 뜨는데 DAG 만 0개**가 된다(`0600` 인 파일도 같은 식으로 사라진다). `a+rx`/`a+r` 은 더하기만 한다.
- ⚠ **`--delay-updates` 를 빼지 말 것.** dag-processor 가 30초마다 폴더를 훑는데 기본 rsync 는 파일을
  하나씩 갈아 끼우므로, 절반만 동기화된 순간을 파싱하면 **DAG 이 잠깐 통째로 사라진다**(그 창에 걸린
  스케줄은 그대로 유실된다). `--delay-updates` 는 전송을 다 받은 뒤 한꺼번에 옮겨 그 창을 없앤다.
  더 확실히 하려면 옆 디렉토리에 받고 심볼릭 링크를 갈아 끼운다 — 다만 그 방식을 쓰면 **마운트를 링크가
  아니라 부모 디렉토리로 잡아야** 컨테이너가 링크를 따라간다. 링크 자체를 마운트하면 컨테이너 안에서는
  깨진 링크로 보인다 — `dirs` 의 각 이름이 곧 마운트 대상이므로 링크로 갈아 끼우는 방식과는 맞지 않는다.
- ⚠ **전 노드에 마쳐야 끝난 것이다.** 태스크 파드는 자기가 스케줄된 노드의 디렉토리를 읽으므로 일부
  노드만 동기화된 동안에는 파서와 실행 주체가 서로 다른 코드를 볼 수 있다 — 같은 이미지를 쓴다는 사실은
  파이썬 환경만 보장하지 코드를 보장하지 않는다.
- `requirements.txt` 가 바뀌었으면 rsync 로 끝나지 않는다 — 패키지는 이미지 안에 있으므로 MR → merge(위 '일상 운영')로 새 태그를 배포한다.

### DAG 가 0개다 (진단 순서)

```bash
# ① 노드에 경로가 있는가 — 없으면 파드가 아예 못 뜬다(Pending / hostPath type check failed)
for n in ap s1 s2; do ssh root@$n "stat -c '%n %U:%G %a' /data_layer_project/data_pipeline/data_layer_airflow"; done   # root:root 755
# ② UID 50000 이 읽을 수 있는가 — 0755 면 읽기는 되지만 rsync 가 원본의 좁은 모드를 옮겨 올 수 있다
kubectl -n data-layer exec deploy/airflow-dag-processor -- ls /opt/airflow/dags
# ③ rsync 가 그 노드까지 갔는가 — 파드가 어느 노드에 떴는지부터 본다
kubectl -n data-layer get pod -l app=airflow-dag-processor -o wide
for n in ap s1 s2; do ssh root@$n 'ls /data_layer_project/data_pipeline/data_layer_airflow/dags | wc -l'; done
kubectl -n data-layer get pod -l app=airflow-rsync; kubectl -n data-layer logs deploy/airflow-rsync --tail=4   # Sync Pod 1/1 + 노드별 OK 인가
# ④ DAGS_FOLDER·PYTHONPATH 가 마운트와 맞는가 — 둘 다 airflowHome 파생이라 어긋나면 누군가 경로를 박은 것이다
kubectl -n data-layer exec deploy/airflow-dag-processor -- printenv AIRFLOW__CORE__DAGS_FOLDER PYTHONPATH
kubectl -n data-layer logs deploy/airflow-dag-processor --tail=50   # 파싱/import 에러는 여기에만 남는다
```

## values 계약

- `global.*` 은 **이 차트에 없다** — 저장소 루트 `values.common.yaml` 이 유일한 정의처다
  (`-f values.common.yaml`). 여기서 쓰는 것은 `namespace` · `harborRegistry` · `ingressClassName` · `hosts.airflow` ·
  `postgres.clusterName`/`port`/`databases.airflow`·`collector` · `secrets.postgresUser`/`postgresPassword`/`collectorCryptoKey` ·
  `objstore.endpoint`/`buckets.airflowLogs` · `secrets.objstoreAccessKey`/`objstoreSecretKey` · `kafka.brokers`/`ports.client` · `statsd.host`/`port` 다.
  `statsd.*` 는 302 statsd-exporter Service 의 FQDN·UDP 포트와 같은 원본이다(어긋나면 302 렌더가 fail) — 바꾸면 코어가 재시작돼야 새 주소로 보낸다.
- **`imageTag` 는 차트 로컬 값이고 values.yaml 에 없다**(스키마 required `^[0-9a-f]{12}$`) — CD 가 Argo 파라미터로 빌드 입력 3파일 해시를 넣는다.
  `global.imageTag` 는 쓰지 않으며, `helm lint/template` 에도 `--set-string imageTag=<해시>` 가 필요하다(`--set` 으로 숫자뿐인 해시를 주면 스키마 string 위반).
- **`repo.hostPath` / `repo.dirs` / `airflowHome` 은 이 차트 소유다.** `dirs` 의 이름 하나가
  `<repo.hostPath>/<이름>` → `<airflowHome>/<이름>` 마운트 하나가 된다(compose 시절 볼륨과 같은 모양).
  `repo.hostPath` 는 Ansible `airflow_repo_prereq` 가 만드는 디렉토리와 **글자 그대로 같아야** 하고
  (301-kafka 의 `kafka.data.path` ↔ `kafka_prereq` 와 같은 결), `airflowHome` 은
  `AIRFLOW__CORE__DAGS_FOLDER`(`<airflowHome>/dags`)·`PYTHONPATH` 의 단일 출처다 — Secret 이 이 값에서
  파생시키므로 경로를 따로 적지 않는다(어긋날 방법을 없앤다).
- ⚠ **`airflowHome`(`/opt/airflow`) 자체는 마운트하지 않는다.** AIRFLOW_HOME 은 airflow 가 `airflow.cfg`
  와 `logs/` 를 쓰는 자기 홈이라, `readOnly` 로 통째로 덮으면 이미지가 넣어 둔 것이 가려지고 기동조차
  하지 못한다. compose 도 같은 이유로 하위 디렉토리만 각각 붙였다.
- ⚠ **`dirs` 에 `logs` 를 넣지 말 것** — 로그는 RustFS 로 나가므로 마운트가 필요 없고, `readOnly` 로
  덮으면 dag-processor 가 `/opt/airflow/logs` 에 못 써서 CrashLoop 이 된다. `config`·`plugins` 도 원본에
  없는 디렉토리라 넣으면 `type: Directory` 에 걸려 파드가 아예 뜨지 않는다(compose 는 없으면 빈
  디렉토리를 만들어 줬지만 hostPath 는 만들어 주지 않는다).
- Airflow 전용 시크릿(`fernetKey`·`apiSecretKey`·`jwtSecret`·`admin*`·`dataNodePassword`)은 이 차트 소유다 — 다른 차트가
  쓰지 않는다. 공유되는 자격증명만 `global.secrets` 에 있다(개발 평문 규약은 300 과 같다).
- **`_helpers.tpl` 에는 값 '변환'이 끼는 조합만 둔다** — `postgresHost`(clusterName+namespace →
  rw Service FQDN) · `sqlAlchemyConn`(계정·포트·DB → DSN, 비밀번호 urlquery) · `kafkaBootstrap`(브로커 표 × client 포트) 셋뿐이다.
  그 외는 전부 템플릿에 직접 명시한다 — 이미지 주소(레지스트리+태그 단순 연결)·라벨·envFrom 도
  헬퍼로 감싸지 않는다: 헬퍼로 한 겹 감싸면 값을 확인하려고 파일을 왕복해야 하고 얻는 것이 없다.
- **코드 마운트는 네 곳이다** — dag-processor(파일을 여는 유일한 상주 컴포넌트) · 태스크 파드 원형
  (직렬화본이 아니라 DAG '파일'을 다시 파싱한다) · scheduler(LocalExecutor 태스크가 이 파드 안에서
  DAG 파일을 읽는다) · triggerer(커스텀 Trigger 클래스가 `PYTHONPATH` 로 잡힐 자리). **api-server 에는
  붙이지 않는다** — UI 의 Code 탭은 메타DB 의 직렬화본을 읽으므로 파일이 필요 없고, 붙이면 노출면만 넓어진다.
- 값 하나가 여러 자리에 들어가는 곳: `global.airflow.apiserverPort` → containerPort · Service · Ingress 백엔드 ·
  Execution API URL / `global.hosts.airflow` → Ingress host · `AIRFLOW__API__BASE_URL` · 300 의
  `AIRFLOW_UI_URL`. 어긋나면 로그인 화면까지는 뜨는데 인증 직후 리다이렉트가 튄다.
- **DAG 이 읽는 Variable/Connection 도 이 차트가 만든다** — Secret `airflow-env` 의 `AIRFLOW_VAR_*`/`AIRFLOW_CONN_*`
  (env 백엔드는 메타DB 보다 먼저 조회되므로 초기화 Job 순서와 무관하다). Variable 4종(`collector_crypto_key`·
  `collector_db_query`·`collector_kafka_config`·`collector_snapshot_config`)과 Connection 4종(`collector_db`·
  `collector_kafka`·`data_node_ssh`·로그용 `objstore_logs`)이며, 비파생 값은 values 의 `collector.*`/`secrets.dataNodePassword`,
  접속값은 global 파생(`collector_db` 호스트 = `airflow.postgresHost`, `collector_kafka` = `airflow.kafkaBootstrap`,
  크립토 키 = `global.secrets.collectorCryptoKey`)이다 — 구 `scripts/airflow.conf` + `register_airflow_*.sh` 의 승계.
  ⚠ `cdc_seed_loader` 의 `cdc_mysql`/`cdc_oracle`/`cdc_postgres`/`cdc_mssql` 은 여기 없다(400-test-rdb 자격증명) — UI 에서 등록한다.
- **`resources.requests` 는 당분간 주석 처리돼 있다**(코어 4종 + 초기화 Job; 태스크 파드 원형의 128Mi 는 그대로).
  노드 여유가 없어(ap CPU 95%, s1 메모리 96% 요청) api-server 의 1Gi 가 어느 노드에도 들어가지 않아서다 —
  301-hadoop 과 같은 임시 조치이고 대가는 BestEffort QoS(메모리 압박 시 먼저 evict)다. 여유가 생기면 주석을 푼다.
- `values.schema.json` 이 필수 키·형식을 렌더 시점에 강제한다 — 구 "default 없는 변수 = tfvars 강제" 승계.

### 이 차트가 만들지 않는 것

- **공용 `data-layer-env` / `data-layer-secrets`** (300 소유). Terraform 판 Secret 에 있던
  `CDM_OBJSTORE_*` 4키와 `CDM_TZ` 는 **뺐다** — 공용 오브젝트가 이미 같은 값을 주므로 두 벌을 두면
  조용히 갈라진다. envFrom 순서가 `data-layer-env` → `data-layer-secrets` → `airflow-env` 라
  키가 겹치면 Airflow 자체 설정이 이긴다.
- **ServiceAccount / RBAC** — 300 의 ClusterRoleBinding 하나가 default SA 에 권한을 준다
  (scheduler 가 태스크 파드를 만들고 지우는 근거).
- **메타DB `airflow`** — 303-postgres 의 Database CR 이 만든다. **로그 버킷 `airflow-logs`** — 301-rustfs 의 버킷 Job 이 만든다.

### Terraform 에서 사라진 것

| 구 장치 | 지금 (Helm 차트 + Argo) |
|---|---|
| `image_tag_slug` (Job 이름에 태그를 박아 불변 spec 을 우회) | 훅 삭제 정책 `BeforeHookCreation` — 다음 sync 직전에 Argo 가 옛 Job 을 지우고 새로 만든다 |
| `computed_fields` (Job 라벨은 서버가 채운다고 선언) | 불필요 — 렌더 결과를 적용할 뿐 서버가 채운 필드를 대조하지 않는다 |
| `depends_on` (Secret/ConfigMap → 워크로드) | sync-wave 0 → 2 |
| `depends_on` (init Job → 코어 4종) | **Sync 훅 wave 1** — Job 이 **성공해야** 코어(wave 2)를 적용한다(구 `depends_on` 은 '먼저 생성'까지였다). helm 시절의 post-* 훅은 순서가 뒤집혀 있었다 |
| `outputs.tf` | `templates/NOTES.txt` |
| `secrets.auto.tfvars` | `values.yaml` 의 `secrets.*` + `values.common.yaml` 의 `global.secrets` |
| `nonsensitive(sha256(...))` 해시 local | `checksum/airflow-env`(scheduler 는 `checksum/pod-template` 추가) = 렌더 결과 `sha256sum` |

## 주의

- **helm 을 섞지 않는다** — `helm install/upgrade/uninstall` 대신 merge(CD) 또는 `argocd app sync airflow`. Argo 는 `helm template` 으로 렌더하므로 `helm ls` 에 나오지 않는다.
- **실행 '중' 태스크의 라이브 로그는 UI 에 보이지 않는다**(워커 로컬 파일이라 업로드 후에야 나타난다)
  — 그 사이에는 `kubectl logs` 를 쓴다.
- 원격 로그는 베이스 이미지에 든 amazon 프로바이더(`S3TaskHandler`)가 올린다 — 베이스를 바꾸면 `s3://` 로그가 붙는지 다시 본다(빠지면 에러 없이 로그만 사라진다).
- `secret-airflow-env.yaml`·`configmap-pod-template.yaml` 은 `checksum/*` 의 원본이라 **주석만 고쳐도** 렌더 결과가 바뀌어 다음 sync 에 코어가 롤링된다.
- 앱 삭제(`argocd app delete airflow`)는 코어·Secret·Service·Ingress 를 지운다 — PVC 가 없어 메타DB(303)·로그(RustFS)·코드(hostPath)는 그대로 남는다.
  초기화 Job 은 훅이라 남아 있을 수 있다 → `kubectl -n data-layer delete job airflow-init`.
- `triggerer.replicas: 0` 은 랩 메모리 절약용 임시값이다. deferrable 오퍼레이터를 쓰기 시작하면 1 로
  올린다(startupProbe 는 이미 들어 있다) — 아니면 태스크가 영원히 deferred 에 머문다.
- `AIRFLOW__METRICS__STATSD_INFLUXDB_ENABLED` 를 빼지 않는다 — 빼면 `dag_id`·`task_id` 가 라벨이 아니라 메트릭 이름에 섞여 AF3 가 DAG 마다 울리지 않고 태스크 패널이 빈다(에러는 없다).
- 302 statsd-exporter Service 를 지웠다 다시 만들면(ClusterIP 가 바뀜) 이 차트의 코어를 재시작해야 메트릭이 다시 들어온다 — Airflow 가 시작할 때 정한 IP 로만 보낸다(그동안 AF1).
