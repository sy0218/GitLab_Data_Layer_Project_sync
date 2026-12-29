# 302-monitoring

모니터링 3종 — 수집(Alloy) → 저장·질의(Prometheus) → 화면(Grafana). 여기에 Airflow 가 보내는 StatsD 를 받는 statsd-exporter 하나.
Airflow 태스크가 보내는 리소스(OTLP push)는 Prometheus 가 직접 받는다(`--web.enable-otlp-receiver`, 2026-12-02).
**Argo CD 앱 `monitoring`** — develop merge 후 GitLab CD 가 배포한다(`helm install/upgrade` 를 쓰지 않는다). 처음부터 Argo 로 설치해(2026-10-27) helm 릴리스 기록이 없다.

| 구성 | 오브젝트 (sync-wave) | 역할 |
|---|---|---|
| Alloy | DaemonSet `alloy` (2) | 노드마다 1개(hostNetwork :12345, privileged), 서버(node)·컨테이너(cadvisor) 메트릭 노출. 설정 `alloy-config` |
| Prometheus | PVC `prometheus-data` (0) · Deployment `prometheus` + Service + Ingress (1) | 스크랩·저장·질의 + OTLP 수신(`/api/v1/otlp/v1/metrics` — Airflow 태스크 리소스). `nodeNames` s1, UI `http://data-layer-prometheus`(무인증). 설정 `prometheus-config` |
| Grafana | PVC `grafana-data` (0) · Deployment `grafana` + Service + Ingress (2) | 대시보드 + 알림(→ Discord, 아래 '알림'). `nodeNames` s2, `http://data-layer-grafana`. 데이터소스 `grafana-datasource` |
| statsd-exporter | Deployment `statsd-exporter` + Service (2) | Airflow 가 UDP 로 보내는 StatsD 를 받아 Prometheus 형식으로 노출(:9102). 받는 주소 = `global.statsd`(UDP 9125). 공식 `prom/statsd-exporter` 미러, 설정은 실행 인자뿐 |

선행
- 300-data-layer-base — 네임스페이스, Grafana 계정(공용 Secret `GF_SECURITY_ADMIN_*`)·Discord 웹훅(공용 Secret `DISCORD_WEBHOOK_URL` — 비면 Grafana 가 기동하지 못한다, 아래 '알림')·`GRAFANA_URL`(공용 ConfigMap), Prometheus `kubernetes_sd` 가 쓰는 권한(ClusterRoleBinding).
  권한이 없으면 파드는 정상 기동한 채 `/targets` 만 **조용히** 빈다 — readiness 로는 못 잡는다(아래 '확인').
- 100-base — StorageClass `longhorn`(`Immediate` — wave 0 PVC 가 파드 없이 혼자 Bound 된다).
- **노드 inotify 한도** — Ansible `user_open_files` 롤(`fs.inotify.max_user_instances` 512). 커널 기본 128 은 root 가 containerd-shim(컨테이너마다)·kubelet·
  컨트롤플레인으로 거의 다 써서, Alloy 의 cAdvisor 가 `inotify_init: too many open files` 로 기동하지 못한다(아래 '첫 설치').
- 노드마다 포트 12345 가 비어 있어야 한다(Alloy 가 hostNetwork 라 노드 포트를 그대로 쓴다).
- 102-ingress — LAN 노드 라벨 `data-layer.io/lan`(metallb 수집 잡이 `lan` 라벨로 붙인다 → 알림 A3 와 MetalLB 대시보드가 쓴다).
- 103-cnpg + 303-postgres — Service 이름 `data-layer-postgres-{metrics,rw,external}`(postgres · postgres-svc 수집 잡의 정규식 → 알림 P1~P6 와 PostgreSQL 대시보드가 쓴다).
  없어도 Prometheus·Grafana 는 뜨지만 대상이 0 이라 P1(primary 없음)·P6(엔드포인트 없음)·P4(오퍼레이터 없음)가 울린다.
- 301-kafka — 브로커 파드 라벨 `app=kafka` + 포트 이름 `metrics`(kafka-jmx 수집 잡) · Service `kafka-exporter` 의 `metrics` 포트(kafka-exporter 수집 잡) → 알림 K1~K6 · L1~L3 와 Kafka 대시보드가 쓴다.
  없어도 Prometheus·Grafana 는 뜨지만 대상이 0 이라 K1(브로커 3대 빠짐)·K2(Active 컨트롤러 없음)·K6(Schema Registry 없음)이 울린다.
- 304-airflow — Secret `airflow-env` 의 `AIRFLOW__METRICS__STATSD_*`(보내는 쪽, 주소 = `global.statsd`) → 알림 AF1~AF3 와 Airflow 대시보드가 쓴다.
  **이 차트(statsd-exporter Service)가 먼저 떠 있어야 한다** — Airflow 는 시작할 때 한 번만 주소를 찾고, 못 찾으면 재시작할 때까지 메트릭을 조용히 끈다(아래 '알림').
- 104-argocd + `argocd/monitoring.yaml` 등록. Argo CD 컨트롤러의 `metrics` 포트(8082, NetworkPolicy 가 모든 네임스페이스에 열어 둔다)를 argocd 수집 잡이 긁는다 → 알림 AF4·R1.

## 설계

- **sync-wave: ConfigMap·PVC(0) → Prometheus(1) → Grafana·Alloy(2)** — Argo 는 앞 wave 가 Healthy 가 돼야 다음 wave 를 만든다.
  - Prometheus 가 Grafana 보다 먼저 — Grafana 의 데이터소스다. Prometheus 가 고장(예: prometheus.yml 오류 → 600초 뒤 Degraded)이면
    sync 가 wave 1 에서 실패해 Grafana(Recreate — 건드리면 화면도 끊긴다)를 그대로 둔다.
  - Alloy 는 마지막 — 아무도 Alloy 를 기다리지 않는다(Prometheus 가 pull, Service 없음). 그리고 Argo 에서 DaemonSet 은 **Degraded 가 없고
    Progressing 으로만 남는다** — 앞 wave 에 두면 Alloy 가 한 노드에서 막힐 때 Prometheus·Grafana 배포까지 타임아웃까지 붙잡힌다.
    마지막 wave 는 적용하면 sync 가 끝나고, 완료 확인은 CD 의 `argocd app wait --health` 가 한다.
- **PVC 에 `Delete=false`** — 템플릿 PVC 라 Argo 가 직접 관리한다. `argocd app delete`(기본 연쇄)가 같이 지우면 longhorn reclaimPolicy 가 Delete 라
  화면에서 만든 대시보드(grafana.db)와 보관 메트릭이 사라진다.
- **readiness = 'Argo 가 Healthy 라고 하면 실제로 동작'** — 각 버전 소스로 확인한 판정 기준이다.

  | 대상 | 프로브 | 이유 |
  |---|---|---|
  | Prometheus | readiness `/-/ready` · liveness `/-/healthy` | v3.5.0: `/-/ready` 는 TSDB(WAL 재생)가 열리고 prometheus.yml 로드가 성공한 뒤에만 200 — 설정이 틀리면 프로세스가 종료한다. `/-/healthy` 는 항상 200 → WAL 재생이 길어도 재시작하지 않는다 |
  | Grafana | readiness `/api/health`(10초) | v12.0.2: HTTP 응답 + DB `SELECT 1`(실패 503). 60초 간격이면 떠도 최대 1분 늦게 Ready, 고장이 나도 6분 뒤에야 빠진다 |
  | Alloy | startup cadvisor 경로(5초 × 24) → readiness node 경로(10초 × 3) · liveness `/-/ready` | v1.17.0: HTTP 서버가 설정 로드 **전에** 뜬다 → `/-/healthy` 는 로드 전에도 200(컴포넌트 0개)이라 못 쓴다. 컴포넌트 경로는 로드 전·이름이 안 맞으면 404 → Prometheus 가 긁는 경로 2개가 실제로 응답해야 Ready |

  Alloy 는 Service 가 없어 readiness 가 트래픽이 아니라 **DaemonSet 롤링(노드 하나씩)과 Argo Healthy** 에만 쓰인다. 초기 로드가 실패하면 Alloy 는 종료한다
  → Ready 가 안 되고 롤링은 첫 노드에서 멈춘다(나머지 노드는 옛 버전 그대로).
- **이미지 태그는 4개(`imageTags.alloy/prometheus/grafana/statsdExporter`)** — 각 소스 디렉토리 해시라 대시보드만 바뀌면 Grafana 만 재기동된다(`global.imageTag` 를 쓰지 않는다).
- **statsd-exporter 는 노드마다가 아니라 1개** — Airflow 파드는 노드 고정이 없어, 노드마다 받으면 파드가 옮겨 갈 때 옛 노드에 마지막 게이지 값(예: import 에러 1)이 남는다.
  Service 하나에 포트 둘(Airflow → `statsd` UDP 9125 / Prometheus → `metrics` TCP 9102, kafka-exporter 와 같은 endpoints 수집). 이미지 ENTRYPOINT 에 `args` 만 넘긴다(TCP 수신은 빈 값으로 끔).
  `global.statsd.host` 가 이 Service 의 FQDN 과 다르면 렌더가 fail 한다(301-rustfs 와 같은 검사) — Airflow 가 엉뚱한 곳으로 보내는 것을 렌더 때 막는다.

**수집/스크랩 설정의 소유자는 이미지가 아니라 이 차트의 ConfigMap 이다.**
alloy·prometheus 이미지는 `FROM` 한 줄(Harbor 경유 목적)이라 설정 변경에 재빌드·새 태그가 필요 없다.
설정과 파드가 같은 앱이라 checksum 어노테이션이 걸려 있다 — 설정을 고친 merge 의 CD sync 가 그대로 롤아웃한다:

| ConfigMap | 내용 | 소비자 | 롤아웃 트리거 |
|---|---|---|---|
| `alloy-config` | config.alloy | DaemonSet `alloy` | `checksum/config` |
| `prometheus-config` | prometheus.yml | Deployment `prometheus` | `checksum/config` |
| `grafana-datasource` | datasource.yml | Deployment `grafana` | `checksum/datasource` |

checksum 은 렌더 결과 전체라 **ConfigMap 템플릿의 주석만 고쳐도 롤아웃된다**(Prometheus·Grafana 는 Recreate 라 짧게 끊긴다).

Grafana 대시보드 JSON 과 알림 설정(규칙 / 연락처 / 정책)은 이미지에 굽는다(`data_pipeline/data_layer_grafana/provisioning/{dashboards,alerting}`) — values 에서 파생될 값이 없는 순수 콘텐츠라서다(웹훅 URL 만은 300 공유 Secret 에서 env 로 받는다).
고치면 grafana 디렉토리 해시가 바뀌어 MR CI 가 새 태그를 빌드하고, merge 후 CD 가 Grafana 만 재기동한다.
반대로 데이터소스는 URL 이 prometheus Service 의 네임스페이스·포트에서 파생되므로 ConfigMap 이 소유한다
(이미지에 구우면 `prometheus.port` 를 바꿔도 따라오지 않는 복사본이 된다).

## 알림 (Grafana → Discord)

규칙·연락처·정책은 전부 **Grafana 이미지에 구운 파일**이다(`data_pipeline/data_layer_grafana/provisioning/alerting/`) — Alertmanager 가 없어 Grafana 알림을 쓴다.
화면에서는 읽기 전용이고, 바꾸려면 파일을 고쳐 MR 을 올린다(대시보드와 같은 경로 → merge 후 Grafana 만 재기동).

| 파일 | 내용 |
|---|---|
| `metallb.yaml` | 101-metallb 규칙 6개(폴더 `MetalLB`, 1분 평가) — 식(A)은 값만 내고 threshold(C)가 판정한다 |
| `postgres.yaml` | 103-cnpg + 303-postgres 규칙 6개(폴더 `PostgreSQL`, 1분 평가) — 제목 앞 `P1`~`P6` 는 설명끼리 서로 가리키는 번호 |
| `kafka.yaml` | 301-kafka 규칙 9개(폴더 `Kafka`, 1분 평가) — K1~K6 클러스터 상태 / L1~L3 데이터 흐름(305~308 배포 전엔 값이 없어 조용하다) |
| `airflow.yaml` | 304-airflow · 304-airflow-rsync 규칙 7개(폴더 `Airflow`, 1분 평가) — AF1~AF6 Airflow(StatsD · Argo 앱 상태) / R1 코드 동기화 |
| `contactpoints.yaml` | 연락처 `discord` = **webhook + `payload.template`**(Discord JSON 을 직접 만든다), 해제 알림도 보낸다 |
| `policies.yaml` | 모든 알림 → `discord`. 30초 모아 보내고, 묶음에 새 알림이 더해지면 5분 간격, 계속 울리면 6시간마다 다시 |

| 규칙 | 뜻 | for | 등급 |
|---|---|---|---|
| A1 VIP 가 나갈 길 없음 | 할당된 VIP 중 주인이 없거나 주인 노드의 LAN NIC 가 끊긴 것 | 1m | critical |
| A2 VIP 주인 2대 이상 | split-brain(LAN 노드가 둘 이상일 때만 생긴다) | 3m | critical |
| A3 넘겨받을 수 없는 LAN 노드 | LAN 노드의 speaker 다운 또는 LAN NIC 끊김 | 5m | warning |
| A4 Controller 없음 | 새 VIP 할당과 MetalLB 설정 변경이 막힘(지금 VIP 는 유지) | 5m | warning |
| A5 설정 거부 | 잘못된 CR 이 들어와 이전 설정으로 동작 중 | 5m | warning |
| A6 할당·처리 실패 | AllocationFailed 등(`metallb_k8s_client_update_errors_total` 증가) | 0s | warning |
| P1 쓸 수 있는 primary 없음 | 살아 있고(`collector_up=1`) `in_recovery=0` 인 인스턴스가 0개 → 앱 쓰기 실패 | 2m | critical |
| P2 replica 가 붙어 있지 않음 | primary 의 HA 슬롯(`_cnpg_*`) 비활성 → 넘겨받을 replica 없음 + WAL 누적(`max_slot_wal_keep_size=-1`) | 5m | warning |
| P3 데이터 디스크 85% 넘음 | PostgreSQL 이 있는 노드의 루트 디스크(`/`) — local-path 는 PVC 40Gi 를 지키지 않는다 | 10m | warning |
| P4 오퍼레이터 없음 | CNPG 오퍼레이터 up 0 → failover·복구가 멈추고 웹훅(failurePolicy=Fail) 때문에 Cluster 변경이 거부된다 | 5m | warning |
| P5 접속 수 80% 넘음 | 인스턴스별 접속 수 / `max_connections`(200) | 5m | warning |
| P6 rw Service 가 primary 를 안 가리킴 | `-rw` 의 Ready 엔드포인트가 primary 1개가 아님(엔드포인트 없음 / replica) — `postgres-svc` 잡이 멈춰도 울린다 | 5m | critical |
| K1 브로커 빠짐 | JMX 가 응답하는 브로커가 3대보다 적음(파드가 SD 에서 사라져도 센다) — 노드 고정이라 다른 노드로 옮겨 가지 않는다 | 2m | warning |
| K2 Active 컨트롤러가 1개가 아님 | `activecontrollercount` 합 ≠ 1 → 쿼럼을 잃으면(3대 중 2대 이상 빠짐) 리더 선출·토픽 생성·브로커 등록이 멈춘다 | 2m | critical |
| K3 리더 없는 파티션 | `offlinepartitionscount` > 0 → 그 파티션 읽기·쓰기 실패 | 2m | critical |
| K4 복제 부족 파티션 | 브로커 3대가 다 응답하는데 URP > 0 — `min.insync.replicas=1` 이라 Kafka 가 쓰기를 막지 않는다(브로커가 빠져 생긴 URP 는 K1 몫) | 10m | warning |
| K5 노드 디스크 85% 넘음 | Kafka 브로커가 있는 노드의 루트 디스크(`/`) — local PV 는 10Gi 를 지키지 않는다(s1·s2 는 P3 와 같이 울린다) | 10m | warning |
| K6 Schema Registry 없음 | Kafka 그룹 `schema-registry` 의 멤버 0 — kafka-exporter 가 죽어도 울린다 | 5m | warning |
| L1 컨슈머가 30분 안에 못 따라잡음 | lag ÷ 최근 5분 처리 속도 > 1800초(커밋이 멈추면 `+Inf`) — 커밋한 그룹 전부, `dlq-replay-*` 만 제외 | 10m | warning |
| L2 처리 실패 DLQ 유입 | `dlq*`(dlq.raw 제외)에 최근 1시간 메시지 > 0 — 1시간 창이라 마지막 메시지 1시간 뒤 해제 | 0s | warning |
| L3 입력 불량 비율 5% 넘음 | 최근 1시간 `dlq.raw` ÷ `raw.*` > 5%(불량 10건 미만이면 계산 안 함) | 0s | warning |
| AF1 스케줄러 멈춤 | 스케줄러 heartbeat 가 3분 동안 안 늘어남 → 어떤 DAG 도 새로 돌지 않는다(statsd-exporter 가 죽어도 울린다) | 2m | critical |
| AF2 DAG 파일 import 에러 | dag-processor 가 읽지 못한 DAG 파일 > 0 — 체크아웃 저장 = 바로 배포라 깨진 파일이 그대로 들어온다 | 2m | warning |
| AF3 DAG 실행 실패 | 최근 1시간 안에 실패로 끝난 DAG 실행(DAG 마다 따로) — 1시간 창이라 1시간 뒤 해제 | 0s | warning |
| AF4 Airflow 파드 비정상 | Argo 앱 `airflow` 가 Healthy 아님 → api-server·scheduler·dag-processor 중 NotReady(API 서버가 죽으면 워커가 태스크를 못 시작한다) | 10m | warning |
| AF5 앱 상태 수집 끊김 | `argocd_app_info` 가 airflow / airflow-rsync 중 하나라도 들어오지 않음 → AF4·R1 이 조용히 멈춘 상태(앱 이름을 바꿔도 울린다) | 5m | warning |
| AF6 장애 알림 밀림 | Pool `failure_report` 의 queued + scheduled > 0 → 엔진 장애 보고는 들어왔는데 Discord 로 못 나감 | 5m | warning |
| R1 코드 동기화 실패 | Argo 앱 `airflow-rsync` 가 Healthy 아님 → readiness(전 노드 동기화 성공)가 깨짐 = 실패한 노드의 워커가 옛 코드로 돈다 | 10m | warning |

웹훅 URL 이 들어오는 길:

```text
values.common.secret.yaml  global.secrets.discordWebhookUrl   ← 저장소 밖(.gitignore, 2026-12-19) → 새면 Discord 에서 웹훅을 다시 만들고 여기만 바꾼다
  ↓ helm upgrade data-layer-base (300 은 사람이 올린다)
Secret data-layer-secrets  DISCORD_WEBHOOK_URL
  ↓ envFrom (Grafana 가 기동할 때만 읽는다)
contactpoints.yaml  url: $DISCORD_WEBHOOK_URL            ← Grafana 가 프로비저닝 때 환경변수로 치환
  ↓
CI/CD 알림과 같은 Discord 채널 → 웹훅 이름 "Grafana 짱짱이"가 봇 이름으로 보인다
```

- **`type: discord` 를 쓰지 않는 이유** — Discord 연동은 링크 카드의 url 에 Grafana 자기 주소(`http://data-layer-grafana/alerting/list`)를 넣는다.
  점 없는 호스트라 Discord 가 `400 {"embeds": ["0"]}` 로 거절했다(2026-11-07 Grafana 로그). 이 링크를 끄는 설정이 없어서
  webhook 연락처의 사용자 정의 페이로드(`coll.Dict` / `data.ToJSON`)로 링크 없는 embed 를 만든다.
- **프로비저닝 파일의 문자열은 Grafana 가 환경변수로 치환한다** — 그래서 `$DISCORD_WEBHOOK_URL` 이 동작하고, 반대로 템플릿 변수의 `$` 는 `$$` 로 적는다(`$$color` → `$color`).
- **URL 이 비면 알림 프로비저닝이 실패해 Grafana 가 기동하지 못한다** — 300 스키마가 Discord 웹훅 형식을 강제하고, 300 upgrade 를 Grafana 배포보다 먼저 한다.
  템플릿 오류는 기동을 막지 않고 그 알림 전송만 실패한다.
- **규칙의 고정 라벨은 `subsystem`** — `component` 로 두면 metallb 메트릭의 `component`(controller / speaker) 라벨을 덮어써서 A6 의 두 결과가 한 인스턴스로 합쳐진다(2026-11-07 시험에서 발견).
- 규칙이 기대는 값 — `lan="true"`(102 LAN 노드 라벨 → metallb 수집 잡), LAN NIC 이름 `eth0`(= 102 `lan_interface`, A1·A3 와 대시보드 변수 `lan_if`).
- **PostgreSQL 규칙은 primary 를 `role` 라벨이 아니라 `in_recovery` 값으로 고른다** — Prometheus 3.5.0 SD 는 파드 phase 가 바뀔 때만 대상을 다시 읽어서
  (라벨 변경은 무시, resync 꺼짐) switchover 뒤 `role` 이 늦게 바뀐다. P3 의 `mountpoint="/"` 는 local-path 경로가 노드 루트 디스크라서다.
- **규칙 uid 는 파일끼리도 겹치면 안 된다** — 같은 uid 면 Grafana 12.0.2 가 에러 없이 앞 규칙을 폴더·그룹까지 덮어쓴다(파일 이름 순으로 읽는다).
  새 파일을 metallb.yaml 복사로 시작했다면 uid 6개를 꼭 바꾼다.
- **Kafka 규칙의 `3` 은 브로커 수**(values.common.yaml `global.kafka.brokers` 개수) → 브로커를 늘리면 K1·K4 도 같이 바꾼다.
  컨트롤러 메트릭은 `activecontrollercount` 만 Active 1대가 1 을 내고, `offline`·`fenced`·`activebroker` 수는 3대가 같은 값을 각자 낸다 → max 로 본다(kafka-green.sh 는 합하지만 0 과 비교해 무관).
- **L 규칙은 이름 규칙에 기댄다** — 컨슈머 그룹 전부(커밋하고 끝나는 dlq_replay 의 `dlq-replay-*` 만 제외) / DLQ = `dlq` 로 시작 / 원천 = `raw.` 로 시작
  → 305~308 이 올라와 그룹·토픽이 생기면 규칙을 고치지 않아도 감시가 시작된다. `dlq.raw` 는 원천 품질 위반이라 건수가 아니라 비율(L3)로 본다.
  kafka-exporter v1.7.0 은 커밋이 없는 파티션의 lag 을 -1 로 내서(kafka_exporter.go 634~636) 합은 `lag_sum`(−1 제외)으로 본다.
  L1 은 커밋이 멈추면 `+Inf` 다 — Grafana 12.0.2 는 이 값으로도 판정·전송한다(`__values__` 주석만 빠진다, compat.go 41~46).
  트랜잭션 프로듀서가 없어(idempotence 만) 따라잡으면 lag 이 정확히 0 이다 → 트랜잭션을 켜면 커밋 마커 때문에 lag 1 이 남아 L1 이 계속 울리니 최소 건수를 둔다.
  `--group` 을 주고 디버깅한 그룹은 오프셋 보존(기본 7일) 동안 lag 이 쌓여 L1 이 울린다 → 다 쓰면 `kafka-consumer-groups.sh --delete --group <이름>`
  (`--group` 없는 기본 console-consumer 는 auto commit 을 끄고 시작해 lag 이 생기지 않는다).
- **Airflow 메트릭은 수집 순서에 기댄다** — statsd-exporter Service 가 먼저 있어야 한다. Airflow 3.1.5 는 첫 메트릭 때 주소를 한 번만 찾고(`airflow/stats.py` 38~45 —
  `socket.gaierror` 면 `NoStatsLogger`), statsd 클라이언트는 그때 정한 IP 로만 보낸다 → Service 를 지웠다 다시 만들면(ClusterIP 가 바뀜) Airflow 코어를 재시작해야 다시 들어온다(그동안 AF1).
- **AF3 는 `ti_failures` 가 아니라 DAG 실행 결과(`dagrun.duration.failed`, 스케줄러가 냄)로 본다** — 3.1.5 의 `ti_failures` 는 `handle_failure`(taskinstance.py 1524) ←
  scheduler_job_runner.py 1012(실행기가 알린 비정상 종료 — 워커 파드가 죽는 경우 등)에서만 올라가고, 태스크가 예외로 끝나는 흔한 실패는 워커 → API 서버 경로라 메트릭이 없다.
  DAG 실행 메트릭의 라벨은 `dag_id` + `run_type` 이라 식은 `sum by (dag_id)` 다.
- **새 시계열의 첫 이벤트는 `increase()` 가 0 으로 본다** — statsd-exporter 가 다시 뜨면(전체 재부팅이 잦다) 시계열이 비었다가 첫 실패 때 1 로 새로 생긴다.
  AF3 와 대시보드 'DAG 성공 / 실패' 는 `(increase(x[창]) > 0) or (x unless x offset 창)` 으로 새 시계열도 센다(`> 0` 이 없으면 `or` 가 0 을 남겨 뒤쪽이 버려진다).
  실행 시간 패널은 요약값 `quantile="0.5"` 를 `>= 0` 으로 거른다 — 요약값은 마지막 관측 약 10분 뒤 `NaN` 이 된다(2026-11-18 패널 수정).
- **AF2 는 Airflow 가 DAG 파일로 인정한 파일만 본다** — `dag_discovery_safe_mode`(기본 True)라 `airflow` 와 `dag` 글자가 둘 다 없는 파일은 읽지도 않아 import 에러도 없다(시험 첫 시도에서 확인). 실제 DAG 파일엔 항상 있다.
- **AF4·R1 은 Argo 앱 이름(`airflow` / `airflow-rsync`)을 식에 박아 둔다** — Argo 앱 이름을 바꾸거나 argocd 수집이 끊기면 조용히 0 이 된다 → AF5 가 두 앱의 값이 들어오는지 따로 본다(2026-12-29). kube-state-metrics 가 없어 파드 Ready 는 Argo 의 `argocd_app_info` 로 본다
  (롤아웃이 끝난 뒤의 NotReady 는 Degraded 가 아니라 Progressing → `health_status!="Healthy"`).

```bash
# 프로비저닝 확인 → starting … → finished … (Failed 가 없어야 한다)
kubectl -n data-layer logs deploy/grafana | grep -E "provision alerting|Failed to provision"

# 웹훅 URL 교체 → values.common.secret.yaml 을 고친 뒤
helm upgrade data-layer-base ./300-data-layer-base -f values.common.yaml -f values.common.secret.yaml -n default
kubectl -n data-layer delete pod -l app=grafana     # env 는 기동 때만 읽는다. spec 을 안 바꿔 Argo drift 가 없다
```

연락처 시험은 Alerting → Contact points → discord → **Test**. 실제 알림의 마지막 전송 시각·오류는
`/api/alertmanager/grafana/config/api/v1/receivers` 의 `lastNotifyAttempt` 에 남는다(관리자 계정 필요, Test 는 남지 않는다).

시험 기록(2026-11-07, UTC) — dev 에서 안전하게 일으킬 수 있는 A6·A4 만. Discord 전송은 위 전송 기록에서 4번 모두 오류 없음:

```text
A6 할당·처리 실패
  11:08:47  IP 를 지정하지 않은 LB Service 생성 → 11:08:57 AllocationFailed "no available IPs"
  11:09:38  Firing (controller 인스턴스만, speaker 는 Normal)        ← 생성 51초 뒤
  11:09:55  Discord FIRING
  11:10:18  Service 삭제
  11:18:41  Normal (식이 '최근 10분 증가량'이라 약 10분 뒤)
  11:19:55  Discord RESOLVED (묶음 간격 5분 눈금에 맞춰 나간다)
A4 Controller 없음
  11:20:02  controller replicas 0
  11:21:23  Pending (수집 대상이 사라져 값 0)
  11:26:25  Firing (for 5m)
  11:26:51  Discord FIRING                                            ← 줄이고 6분 49초 뒤
  11:27:05  replicas 1 → 11:27:17 Ready → 11:27:37 Normal
  11:31:51  Discord RESOLVED
그동안 A1 은 내내 0 (할당 수를 1시간 기억 → controller 가 없어도 거짓 알림이 없다), VIP 주인은 두 VIP 모두 ap 그대로
```

A1·A2·A3 는 dev 에서 일으키면 실제 VIP 장애라(Grafana 접속도 .240) 식 논리만 확인했다 → LAN 노드를 늘린 뒤 운영 리허설(speaker 파드 삭제 / LAN 케이블 / 7946 차단)에서 본다.

시험 기록(2026-11-10, **KST**) — 쓰기를 멈추지 않고 일으킬 수 있는 P4·P2 만. 상태는 Grafana `/metrics`(인증 없음)의
`grafana_alerting_alerts{state}` 와 `grafana_alerting_notification_latency_seconds_count`(전송 횟수)로 봤다 — 관리자 계정 없이 시험할 수 있다. Discord 전송 4번, 오류 0:

```text
P4 오퍼레이터 없음
  00:56:36  kubectl -n cnpg-system scale deploy cloudnative-pg --replicas=0
  00:58:07  식 = 1 (옛 수집 대상이 약 1.5분 남았다 사라짐) → 00:58:52 Pending
  01:03:53  Firing (for 5m)
  01:04:23  Discord FIRING                                            ← 줄이고 7분 47초 뒤
  01:04:29  replicas 1 → 01:05:29 식 = 0 → 01:05:44 Normal
  01:09:14  Discord RESOLVED (묶음 간격 5분 눈금)
P2 replica 가 붙어 있지 않음 (replica -1 펜싱 — primary 를 펜싱하면 failover 없이 쓰기가 멈춘다)
  01:09:14  kubectl -n data-layer annotate cluster data-layer-postgres cnpg.io/fencedInstances='["data-layer-postgres-1"]'
  01:10:15  HA 슬롯 비활성(식 = 1) → 01:11:00 Pending
  01:16:00  Firing (for 5m)
  01:16:31  Discord FIRING → 펜싱 해제(annotate … cnpg.io/fencedInstances-)
  01:17:16  식 = 0 → 01:18:01 Normal (replica 다시 스트리밍)
  01:21:31  Discord RESOLVED
그동안 primary(-2)는 1/1 그대로 → P1·P6·MetalLB 알림 오탐 없음. 끝 상태 = 오퍼레이터 1/1 · Cluster healthy 2/2 · 펜싱 없음 · 슬롯 active
```

P1·P3·P5·P6 은 dev 에서 일으키면 쓰기가 멈추거나 디스크를 채워야 해서 식 값만 확인했다
(P6 는 엔드포인트 없음 / replica 를 가리킴 / 둘 다를 기존 시계열로 흉내 내 1 / 1 / 2).

시험 기록(2026-11-11, **KST**) — 데이터를 망가뜨리지 않고 일으킬 수 있는 L2·K6·L1·K1. 상태는 Grafana rules API(`/api/prometheus/grafana/api/v1/rules`, 익명으로 읽힌다)와
`/metrics` 의 `grafana_alerting_notifications_total{integration="webhook"}`(전송 수)로 봤다. Discord 전송 8번, 실패 0.
`grafana_alerting_alerts_received_total` 은 울리고 있는 알림을 1분마다 다시 넘겨 계속 늘어나므로 전송 수로 쓰면 안 된다:

```text
L2 처리 실패 DLQ 유입 (시험 토픽 dlq-alert-test2 — 진짜 DLQ 는 dlq_replay 대상이라 쓰지 않는다)
  00:31:58  1건 (exporter 가 이 토픽을 0 으로 2번 수집한 뒤 → 첫 수집부터 1 이면 증가가 안 보인다)
  00:33:43  Firing (for 0s) → 00:34:13 Discord FIRING
  00:42:17  토픽 삭제 (해제는 1시간 창이 지나야 한다)
  01:32:46  Normal → 01:34:16 Discord RESOLVED
K6 Schema Registry 없음
  00:30:27  kubectl -n data-layer scale deploy schema-registry --replicas=0
  00:31:42  Pending → 00:36:43 Firing (for 5m)
  00:37:13  Discord FIRING → replicas 1                              ← 줄이고 6분 46초 뒤
  00:38:46  Normal → 00:42:16 Discord RESOLVED (묶음 간격 5분 눈금)
L1 컨슈머가 30분 안에 못 따라잡음 (시험 토픽 test.alert-lag2 + 그룹 alert-test2)
  00:30:26  kafka-console-consumer.sh --group alert-test2 --max-messages 1 → 닫을 때 커밋
  00:42:18  1건 더 넣고 방치 → 00:43:03 식 = +Inf (커밋이 멈춤)
  00:53:34  Firing (for 10m) → 00:54:04 Discord FIRING
  00:54:05  kafka-consumer-groups.sh --delete --group alert-test2 → 00:55:35 Normal
  00:59:05  Discord RESOLVED
K1 브로커 빠짐
  00:59:06  kubectl -n data-layer scale sts kafka --replicas=2 → 00:59:09 kafka-2 정상 종료
  01:01:39  Pending (사라진 수집 대상의 시계열이 약 2주기 남는다) → 01:03:40 Firing (for 2m)
  01:04:10  Discord FIRING → replicas 3 → 01:04:30 kafka-2 Ready · Normal
  01:09:00  Discord RESOLVED
그동안 K2·K3 은 그대로(Active 컨트롤러 kafka-0). K4 는 00:59:39 · 01:04:45 에 1분씩 Pending → for 10m 이 막았다
(빠질 때는 사라진 kafka-2 의 up 이 1주기 남고, 돌아올 때는 따라잡는 중 URP 39 가 한 번 찍힌다).
끝 상태 = 브로커 3/3 · URP 0 · Fenced 0 · 리더 32/33/34 · Schema Registry 1/1 · 시험 토픽·그룹 없음 · Argo kafka Synced
```

K2·K3·K4·K5 는 dev 에서 일으키면 쿼럼을 잃거나 디스크를 채워야 해서 식 값만 확인했다.
L3 는 진짜 `dlq.raw` 에 넣으면 dlq_replay 대상이 되므로 가짜 값으로만 확인했다(불량 12 / 입력 100 → 0.12, 불량 5 → 계산 안 함, 입력 0 → +Inf).

시험 기록(2026-11-16~17, **KST**) — AF3·AF2·R1·AF1. 상태·전송 수는 Kafka 때와 같은 방법(rules API + `/metrics` 의
`grafana_alerting_notification_latency_seconds_count`)으로 봤다. Discord 전송 8번, 실패 0. 시험 DAG·파일은 체크아웃(= 운영 원본)에 잠깐 두고 지웠다:

```text
AF3 DAG 실행 실패 (시험 DAG zz_alert_test_fail — @once, 300MB 를 잡고 180초 뒤 raise)
  23:51:53  DAG 파일 저장 → 23:52:54 DAG 4개 → unpause → 23:53:11 워커 파드 Running(ap)
  23:53:51  대시보드 '태스크 메모리' = 475MiB (300MB + 태스크 실행기) · CPU 패널도 값 있음 → pause 라벨 조인 확인
  23:56:53  dagrun.duration.failed 메트릭 → 23:57:09 Firing (첫 실패 = 새 시계열을 unless offset 이 잡음)
  23:57:39  Discord FIRING · 'DAG 실패 (5분)' 패널 1 → DAG pause · 파일 삭제
  00:57:02  Normal (1시간 창) → 00:57:32 Discord RESOLVED
AF2 DAG 파일 import 에러
  23:57:41  airflow / dag 글자가 없는 깨진 파일 → 5분 동안 import 에러 0 (safe mode 가 아예 안 읽음)
  00:03:04  `from airflow.sdk import dag` + 없는 모듈로 바꿈 → 00:04:01 Pending → 00:06:02 Firing (for 2m)
  00:06:32  Discord FIRING → 파일 삭제 → 00:06:47 에러 0 → 00:07:03 Normal
  00:11:35  Discord RESOLVED (묶음 간격 5분 눈금)
R1 코드 동기화 실패 (304-airflow-rsync README '일상 운영' 의 재시도 리허설과 같은 방법)
  00:11:36  ssh s2 chattr +i <repoPath>/dags + ap 에 프로브 파일
  00:11:51  rsync 파드 NotReady (로그 OK .39 / FAIL .40) → 00:12:21 Argo Progressing → 00:13:07 Pending
  00:22:57  Firing (for 10m) → 00:23:27 Discord FIRING
  00:23:28  chattr -i → 00:23:43 Ready (retrySeconds 30 안에) · s2 에 프로브 반영 → 00:24:59 Normal
  00:28:31  Discord RESOLVED
AF1 스케줄러 멈춤
  00:28:31  kubectl -n data-layer scale deploy airflow-scheduler --replicas=0 (Argo 는 잠깐 OutOfSync)
  00:31:02  Pending (heartbeat 3분 창이 빈 뒤) → 00:33:03 Firing (for 2m)
  00:33:34  Discord FIRING → replicas 1 → 00:34:20 Ready → 00:35:05 Normal
  00:38:37  Discord RESOLVED
끝 상태 = 규칙 normal 39 · ap/s1/s2 dags 원래 3파일 · s2 lsattr 에 i 없음 · 시험 DAG 기록 삭제 · 워커 파드 0 · Argo airflow / airflow-rsync / monitoring Synced
```

AF4 는 R1 과 같은 식(`argocd_app_info`)이라 R1 시험으로 경로를 확인했다(코어 파드를 일부러 10분 넘게 NotReady 로 만들지 않았다).
AF5·AF6(2026-12-29)은 임시 Grafana 에서 식을 장애 상황으로 바꾼 사본이 Firing 되는 것을 확인했고, 배포 뒤 AF6 은 Pool `failure_report` 를 0 으로 막아 Discord 까지 확인했다(보고 16:31:43 → FIRING 16:38:27 → 복구 뒤 RESOLVED 16:43:28, 실패 0). AF5 의 Discord 전달은 미시험.
시험 중 대시보드 '평균 실행 시간 (6시간)' 패널이 첫 실행을 못 보는 것을 찾아(옛 식 range 결과가 전부 NaN) '실행 시간 (실행마다)' 로 고쳤다(2026-11-18).

## 배포 = MR → merge → CD

```text
MR    : Monitoring:Hadolint · helm-lint · build   (이미지 4종 — 같은 해시 태그가 Harbor 에 있으면 빌드 생략)
merge : Monitoring:deploy = Harbor 태그 4개 확인 → argocd app set imageTags.* → sync (wave 0 → 1 → 2) → wait --health
```

```bash
# 차트 검증 (IaC 디렉토리 기준) — imageTags 4개는 스키마 required
SETS=$(for d in alloy prometheus grafana; do echo "--set-string imageTags.$d=$(sh ../.gitlab/scripts/dir-hash.sh ../data_pipeline/data_layer_$d)"; done)
SETS="$SETS --set-string imageTags.statsdExporter=$(sh ../.gitlab/scripts/dir-hash.sh ../data_pipeline/data_layer_statsd_exporter)"
helm lint 302-monitoring -f values.common.yaml $SETS
helm template monitoring 302-monitoring -f values.common.yaml $SETS | kubectl diff -f -   # 라이브와 대조
```

- 이미지 표(`<helm 파라미터>:<Harbor 이미지>:<소스 디렉토리>`)는 `.gitlab/ci/monitoring.yml` 의 `.monitoring:images` 하나 — lint·build·deploy 가 같은 표를 본다.
- **CD 잡에 앞뒤 상태 확인이 없다** — 지킬 쿼럼이 없고, 시작 전 검사는 고장 난 모니터링을 고치는 배포까지 막는다.
  readiness 가 실제 동작을 보므로 `app wait --health` 가 곧 확인이다(`/targets` 가 비는 경우만 예외 — '확인').
- 대기 예산: Deployment 는 600초 안에 Ready 가 안 되면 Degraded(`progressDeadlineSeconds` 기본값) → wait 즉시 실패.
  DaemonSet(Alloy)은 Degraded 가 없어 `ARGOCD_WAIT_TIMEOUT` 900(sync·wait 각각 → 잡 40m)까지 기다린 뒤 실패한다.
- CD 는 이 차트 경로나 이미지 디렉토리(`data_pipeline/data_layer_{alloy,prometheus,grafana,statsd_exporter}`)가 바뀐 merge 에만 돈다.
  `values.common.yaml` 만 바뀐 경우(호스트명·스크랩 주기·메트릭 경로)는 CD 가 돌지 않으니 `argocd app sync monitoring` 으로 반영한다.

### 첫 설치 (2026-10-27)

CD 에 시작 전 검사가 없어 Application 만 등록돼 있으면 첫 merge 의 CD 가 설치까지 한다. 그래도 첫 기동을 merge 전에 보려고
neo4j 와 같은 절차로 MR 단계에서 손으로 설치했다(흐름은 301-kafka README '첫 설치'). 명령은 저장소 루트 기준이다.

```bash
# 1) MR CI 통과 → Harbor 에 태그 3개가 있어야 다음으로 (200)
for d in alloy prometheus grafana; do
  curl -s -o /dev/null -w "$d %{http_code}\n" "http://data-layer-harbor/api/v2.0/projects/data-layer/repositories/$d/artifacts/$(sh .gitlab/scripts/dir-hash.sh data_pipeline/data_layer_$d)"
done

# 2) Application 등록 — develop 에 아직 차트가 없어 ComparisonError 가 정상
kubectl apply -f Infrastructure-as-Code-Terraform.kubernetes/argocd/monitoring.yaml

# 3) feature 브랜치와 태그 3개를 한 명령으로 (app set 은 바꾼 설정으로 렌더해 검증한다) → 첫 sync
argocd app set monitoring --revision <feature 브랜치> $(for d in alloy prometheus grafana; do echo "--helm-set-string imageTags.$d=$(sh .gitlab/scripts/dir-hash.sh data_pipeline/data_layer_$d)"; done)
argocd app sync monitoring
argocd app wait monitoring --health --timeout 900

# 4) merge 전에 develop 으로 되돌린다 — 안 되돌리면 merge 때 브랜치가 지워진 뒤 CD 의 app set 검증이 실패한다
argocd app set monitoring --revision develop --validate=false

# 5) MR merge → CD 가 같은 매니페스트를 sync 해 파드 재시작 없이 이어받는다
```

(2026-11-16 statsd-exporter 가 더해져 이미지는 4종이다 — 다시 설치한다면 1)·3) 에 `statsd-exporter` / `imageTags.statsdExporter`(`data_layer_statsd_exporter`)도 넣는다.)

이 절차로 설치한 기록:

```text
+0s    wave 0  PVC 2개 생성
+3s    wave 1  Prometheus 생성 (PVC Bound 대기)
+25s           Prometheus Ready
+33s   wave 2  Grafana · Alloy 생성 (Prometheus Ready 확인 뒤) → sync 작업 끝 (33초)
+43s           Alloy s1 · s2 Ready
+70s           Grafana Ready (첫 기동 DB 준비)
+23m           Alloy ap Ready — 노드 inotify 한도 상향 뒤 (그 전 재시작 9번)
merge          CD sync 5초, 리소스 전부 unchanged → 파드 재시작 없이 인수
```

ap 의 Alloy 만 `inotify_init: too many open files` 로 CrashLoopBackOff 였다 — ap(control-plane, 파드가 가장 많음)에서 root 가 inotify 인스턴스
128 중 126 을 쓰고 있어(containerd-shim 79 · systemd 8 · kubelet 7 · controller-manager 7 · apiserver 6 …) cAdvisor 를 만들지 못했고,
초기 로드 실패라 Alloy 가 종료했다. Ansible `user_open_files` 로 3노드를 512 로 올리자 다음 재시작에서 Ready 가 됐다.
그동안 Prometheus·Grafana 는 정상이었고(Alloy 가 마지막 wave), 앱은 Degraded 가 아니라 Progressing 으로 남아 있었다.

## 접속 주소

내부 Service 주소(서버 간 호출)와 외부 Ingress 주소(브라우저)는 역할이 다르니 섞지 않는다:

| 용도 | 주소 | 소비자 |
|---|---|---|
| 내부 질의 | `http://prometheus.data-layer.svc.cluster.local:9090` | Grafana 데이터소스 |
| 내부 Grafana | `http://grafana.data-layer.svc.cluster.local:3000` | 없음 — 305-api 도 아래 외부 주소를 쓴다(표 아래 예외) |
| StatsD 수신 | `statsd-exporter.data-layer.svc.cluster.local:9125`(UDP) = `global.statsd` | 304-airflow 코어 · 워커 파드 |
| 외부 Prometheus | `http://data-layer-prometheus` | 브라우저 (디버깅 UI, 무인증) |
| 외부 Grafana | `http://data-layer-grafana` | 브라우저 / iframe · 305-api 서버사이드 대시보드 조회(파드 안에선 `hostAliases`) |

인그레스로 열었다고 내부 호출(데이터소스 등)을 외부 이름으로 바꾸면 안 된다 — 그 이름은 파드 안에서 해석되지 않는다.
예외는 305-api 하나다 — `GRAFANA_URL`(외부 주소) 하나를 서버사이드 대시보드 조회와 화면 iframe 주소에 같이 쓰므로, 파드에 `hostAliases`(`global.ingressVip`)로 이름을 심어
.240 Ingress 를 거쳐 부른다. 그래서 Ingress 가 죽으면 관리 화면의 대시보드 목록도 실패한다(305 README 'values 계약').

## values 계약

- `global.*` 은 **이 차트에 없다** — 저장소 루트 `values.common.yaml` 이 유일한 정의처다(`-f values.common.yaml`).
  여기서 쓰는 것은 `namespace`(300 소유) · `harborRegistry` · `ingressClassName` · `hosts.grafana`/`hosts.prometheus` · `alloy.*MetricsPath` · `prometheus.scrapeInterval` · `statsd.host`/`statsd.port` 이다.
  `statsd.*` 는 304-airflow 도 같은 값을 읽는다(보내는 주소) — 바꾸면 302 Service 와 Airflow env 가 같이 바뀌고, Airflow 코어가 재시작돼야 새 주소를 쓴다.
- `imageTags.*` 는 차트 로컬 값이고 values.yaml 에 없다 — CD 가 Argo 파라미터로 넣는다. 직접 helm 을 쓸 때도 `--set-string`
  (숫자뿐인 해시를 `--set` 으로 넣으면 int 가 되어 스키마 위반).
- `hosts.grafana` 는 300 의 `GRAFANA_URL` 과 같은 값에서 온다. Grafana 자신의 `GF_SERVER_ROOT_URL` 은 이 차트가
  그 키를 `configMapKeyRef` 로 번역해 넣는다(300 에 사본 키 없음) — Ingress 주소와 Grafana 가 믿는 자기 주소가 어긋날 수 없다.
- `alloy.*MetricsPath` — config.alloy 컴포넌트 이름과 결합된 경로. Prometheus 스크랩 경로와 Alloy 프로브(startup = cadvisor, readiness = node)가
  같은 값을 본다 → 컴포넌트 이름만 바꾸고 경로를 안 바꾸면 Alloy 가 Ready 가 안 돼 롤링이 첫 노드에서 멈춘다.
- 스크랩 잡 10개(alloy-node · alloy-cadvisor · kafka-exporter · kafka-jmx · postgres · cnpg-operator · metallb · postgres-svc · statsd-exporter · argocd) 전부 kubernetes_sd 다.
  statsd-exporter 잡은 kafka-exporter 와 같은 모양(`role: endpoints`, Service `statsd-exporter` 의 `metrics` 포트만 — 같은 Service 의 UDP `statsd` 포트는 제외).
  argocd 잡은 `argocd` 네임스페이스의 application-controller 파드 `metrics` 포트(8082 — metrics Service 가 없다)를 긁고 `metric_relabel` 로 `argocd_app_info` 하나만 남긴다(나머지 약 700줄은 버림).
  Airflow 태스크 리소스는 스크랩이 아니라 push 다 — 태스크 프로세스(`data_layer_airflow/utils/task_metrics.py`)가 실행 중 `AIRFLOW_TASK_METRICS_INTERVAL`(5초)마다 + 끝날 때
  Prometheus 의 OTLP 수신(`--web.enable-otlp-receiver`, `/api/v1/otlp/v1/metrics` — 주소 = 300 `AIRFLOW_TASK_METRICS_ENDPOINT`)으로 보낸다(`job="airflow-task"`).
  OTLP 로 받은 값엔 staleness 표식이 없어 마지막 값이 lookback 5분 동안 이어진다 → 패널은 `max_over_time(…[$__interval])` 로 실제 점만 그린다.
  2026-11-16 의 Alloy `allowlisted_container_labels` `dag_id`·`task_id`(pause 컨테이너 라벨을 파드 이름으로 잇기)는 60초 수집이라 몇 초짜리 워커 파드를 못 봐서 2026-12-02 에 걷어 냈다.
  postgres-svc 잡은 `role: endpointslice` 로 303 의 `-rw`·`-external` Service 의 Ready 엔드포인트만 골라 그 파드의 9187 을 긁고 샘플은 전부 버린다
  → `up{service, pod}` 만 남아 'Service 가 지금 이 파드로 보낸다' 가 된다(알림 P6 · 대시보드 'Service → 파드'). EndpointSlice 는 Service 쪽에서 갱신돼 파드 라벨 지연이 없다.
  kafka-jmx 잡은 파드 라벨 `app=kafka` + 포트 이름 `metrics` 로 301-kafka 브로커 파드(:9404)를 발견한다 — static 타깃도, 복사본 값도 없다(instance = 파드 이름 kafka-N).
  JMX 규칙(301 `files/jmx-exporter.yaml`)은 `type=…,name=*` 만 잡아 BrokerTopicMetrics 에 topic 라벨이 없다 → 토픽별 값(유입·DLQ·lag)은 kafka-exporter 로 본다.
  metallb 잡은 `metallb-system` 의 포트 이름 `metricshttps`(9120)를 HTTPS + SA 토큰으로 긁는다(controller 1 + 노드마다 speaker). `attach_metadata.node` 로
  102 의 LAN 노드 라벨(`data-layer.io/lan`)을 `lan` 라벨로 붙인다 → VIP 를 받을 수 있는 노드의 speaker 만 `lan="true"`.
- `values.schema.json` 이 필수 키·형식(호스트명 밑줄 금지, 태그 12자리 해시 등)을 렌더 시점에 강제한다.
- 값 변경 = values 수정 → MR → merge → CD. kubectl 로 직접 고치지 않는다(다음 sync 가 덮는다).

## 확인

```bash
argocd app get monitoring --show-params                       # Synced / Healthy + 태그 4개
kubectl -n data-layer get pod -l 'app in (alloy,prometheus,grafana,statsd-exporter)' -o wide   # alloy 는 노드마다 1개

# 수집 대상 — 잡별 up 수 (첫 수집은 scrapeInterval 60초 뒤)
curl -s http://data-layer-prometheus/api/v1/targets | python3 -c "
import sys, json, collections
c = collections.Counter((t['labels']['job'], t['health']) for t in json.load(sys.stdin)['data']['activeTargets'])
for (job, h), n in sorted(c.items()): print(f'{job:16} {h:7} {n}')"

curl -s http://data-layer-grafana/api/health                  # {"database": "ok", ...}
for ip in 192.168.56.38 192.168.56.39 192.168.56.40; do       # Alloy — hostNetwork 라 노드IP:12345
  echo "$ip $(curl -s -o /dev/null -w '%{http_code}' http://$ip:12345/-/ready)"
done
```

2026-10-27 기준 수집 대상은 alloy-node 3 · alloy-cadvisor 3 · kafka-jmx 3 · kafka-exporter 1 · cnpg-operator 1 = 11개 모두 up 이다
(postgres 잡은 303 이 아직 설치되지 않아 대상이 0개). 2026-10-28 303 설치 뒤로는 postgres 2개(primary·replica)가 더해져 13개다. 2026-11-07 metallb 잡(controller 1 + speaker 3)이 더해져 17개다.
2026-11-10 postgres-svc 잡(`-rw` 1 + `-external` 1 — 둘 다 primary)이 더해져 19개다. 2026-11-11 Kafka 대시보드·알림은 기존 kafka-jmx · kafka-exporter 잡을 그대로 써서 19개 그대로다.
2026-11-16 statsd-exporter 1 + argocd 1 이 더해져 21개다. Airflow 메트릭(`airflow_*`)은 304 가 보내기 시작한 뒤부터 들어온다 — 수집 통로만 따로 볼 때는 UDP 한 줄을 보내 본다:

```bash
kubectl -n data-layer exec deploy/airflow-scheduler -- python -c 'import socket; socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(b"statsd_smoke_test,dag_id=smoke:1|c", ("statsd-exporter.data-layer.svc.cluster.local", 9125))'
kubectl -n data-layer exec deploy/statsd-exporter -- wget -qO- localhost:9102/metrics | grep smoke   # statsd_smoke_test{dag_id="smoke"} 1 (exporter 재시작 전까지 남는다, 무해)
```

2026-12-02 OTLP 수신을 켰다 — push 라 수집 대상(잡) 수는 21개 그대로다. 받는 쪽과 태스크가 보낸 지표:

```bash
curl -s http://data-layer-prometheus/api/v1/status/flags | grep -o '"web.enable-otlp-receiver":"[a-z]*"'   # "true"
# 태스크가 한 번 돈 뒤 → airflow_task_memory_rss_bytes · _memory_peak_bytes · _cpu_time_seconds_total · _cpu_cores + target_info
# (count_over_time 은 이름을 떼어 라벨셋이 겹쳐 에러 → last_over_time)
curl -s http://data-layer-prometheus/api/v1/query --data-urlencode 'query=count by (__name__) (last_over_time({job="airflow-task"}[1h]))'
```

## 주의

- 변경은 MR → merge → CD 가 반영한다 — `helm install/upgrade/uninstall` 을 섞지 않는다(수동은 CD 잡 재실행 또는 `argocd app set/sync`).
- Argo 앱을 지워도 PVC 두 개는 남는다(`Delete=false`) — 지워지는 건 `kubectl delete pvc` 뿐이고, 그러면 longhorn reclaimPolicy 가 Delete 라
  화면에서 만든 대시보드와 보관 메트릭이 함께 삭제된다. 지우기 전에 대시보드는 JSON export 를 받아 이미지 provisioning 에 넣는다.
- 노드를 새로 만들거나 늘리면 Ansible `user_open_files` 를 먼저 돌린다 — 없으면 컨테이너가 많은 노드에서 Alloy 만 CrashLoop 한다.
- 알림 파일(`provisioning/alerting/`)이 깨지면 Grafana 가 기동하지 못한다 → 되돌리기는 `argocd app set monitoring --helm-set-string imageTags.grafana=<이전 태그>` + `argocd app sync monitoring`, 그다음 MR revert.
- Alloy DaemonSet 에 `maxSurge` 를 켜지 않는다 — hostNetwork 라 새 파드와 옛 파드가 같은 노드 포트 12345 를 두고 부딪친다(기본 maxUnavailable 1 이 옛 파드를 먼저 내린다).
- `configmap-alloy.yaml` 의 목록은 닫는 `]` 가 다음 줄이면 마지막 항목에도 쉼표가 필요하다 — 빠지면 Alloy 가 설정을 못 읽어 롤링이 첫 노드에서 멈추는데,
  CI helm-lint 는 ConfigMap 안의 문자열이라 통과시킨다 → 커밋 전에 `kubectl -n data-layer exec -i ds/alloy -- /bin/alloy validate /dev/stdin < <렌더한 config.alloy>`(prometheus.yml 은 promtool 로).
- statsd-exporter 는 값을 메모리에만 든다 — 재시작하면 카운터가 처음부터다(Prometheus 가 reset 으로 처리). Service 를 지웠다 다시 만들면 Airflow 코어도 재시작한다(위 '알림').
