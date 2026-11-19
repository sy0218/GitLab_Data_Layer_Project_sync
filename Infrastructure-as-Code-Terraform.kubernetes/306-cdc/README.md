# 306-cdc

**Kafka Connect(Debezium).** 소스 RDB 4종(400-test-rdb)의 변경로그를 `raw.*` 토픽으로 흘리는 워커 묶음.
상태(커넥터 설정·오프셋·상태)는 전부 Kafka 내부 토픽이라 파드에 디스크도 고정 ID 도 없다 → PVC 없는 Deployment ×N.
**Argo CD 앱 `cdc`** — develop merge 후 GitLab CD 가 배포한다(`helm install/upgrade` 를 쓰지 않는다). 처음부터 Argo 로 설치해(2026-11-19) helm 릴리스 기록이 없다.

| 오브젝트 | 이름 | 역할 |
|---|---|---|
| Deployment | `cdc-connect` | 워커 `replicas`(2) 개, 노드당 1개(required podAntiAffinity). podIP 를 광고해 비리더가 리더로 포워딩한다. `RollingUpdate`(기본값) |
| Service | `cdc-connect` | REST(`global.kafka.connectPort`) — **이름·포트가 300 의 `KAFKA_CONNECT_URL` 과 계약** |

## 설계 — Argo 로 배포할 때 지킬 것

- **태그 = Dockerfile 하나의 해시**(`.gitlab/scripts/cdc-tag.sh`, 차트 로컬 `imageTag`, 스키마 `^[0-9a-f]{12}$`). 이미지 폴더 `data_pipeline/data_layer_debezium` 에
  커넥터 등록 예시(`connect_json/` 4개 — 관리 화면 'CDC 등록'에 붙여넣는 원본, 이미지에 안 들어간다)가 같이 있어서 폴더 해시(`dir-hash.sh`)를 쓰면 JSON 만 고쳐도 재빌드·워커 롤링이다.
  `.gitlab/rules.yml` 의 `changes-cdc` 도 Dockerfile + 이 차트뿐이라 JSON 만 바뀐 커밋엔 파이프라인이 돌지 않는다.
  ⚠ Dockerfile 에 COPY 를 더하면 `cdc-tag.sh` 와 `changes-cdc` 를 같이 바꾼다(어긋나면 태그가 바뀌어도 빌드·배포가 안 돌거나 그 반대).
- **Harbor 이름 `kafka-connect` ≠ 앱 이름 `cdc`.** `.gitlab/ci/cdc.yml` 의 `APP_IMAGE_NAME` 이 `kafka-connect` 여야 한다(CD 는 같은 `.cdc:image` 를 물려받는다).
  `cdc` 로 두면 CI 는 전부 초록인데 `cdc:<태그>` 를 만들고, 차트는 `kafka-connect:<태그>` 를 찾아 ImagePullBackOff → 600초 뒤 Degraded 가 된다(304-airflow-rsync 의 `rsync` 와 같은 함정).
- **Healthy = readiness `/health`(그룹 합류).** 이미지의 Kafka 4.2 `/health`(KIP-1017)는 워커 스레드가 직접 답해서, 내부 토픽을 끝까지 읽고 Connect 그룹에
  합류한 뒤에야 200 이다(그 전엔 10초 기다렸다 503). `/connectors` 는 쓰지 않는다 — 메모리의 설정 사본을 바로 읽어 합류 전에도 200 이라,
  2026-11-19 리허설에서 새 워커가 합류하기 1.3초 전에 Ready 가 되어 옛 워커가 먼저 내려갔다. startupProbe 는 `/`(REST 열림) 10초 × 30 = 최악 5분 < 600초(진행 기한 → Degraded).
  그래서 CD 앞뒤 확인(green 스크립트)이 없다 — 지킬 쿼럼이 없고(상태는 Kafka 에 있다) `argocd app wait --health` 가 곧 green.
- **롤링 = `RollingUpdate` 기본값(25%/25%).** replicas 2 면 '1개 더 띄우기 허용, 먼저 내리기 0' 이 된다. 노드당 1개 규칙이라 새 파드는 비어 있는 세 번째 노드에
  먼저 뜨고, 합류(Ready)한 뒤 옛 파드가 내려가면 그 노드에 두 번째 새 파드가 뜬다(2026-11-19 25초). preStop 은 없다 — Ingress 뒤가 아니고
  REST 를 부르는 건 305 의 CDC 화면뿐이다(리허설 중 Service 요청 35번 실패 0).
- **차트 안 순서 없음(sync-wave 없음).** 먼저 끝나야 할 설정·PVC·Job 이 없다(브로커 주소는 300 = 다른 릴리스). 앱 단위 wave 는 `"2"`(301 kafka(1) 다음 — app-of-apps 가 생길 때를 위한 값).
- **`Delete=false` 없음** — PVC 가 없고 상태는 Kafka 내부 토픽 3종에 있다. 앱을 지워도 커넥터 설정·오프셋은 남는다.

## 배포 = MR → merge → CD

```bash
# 차트 검증 (IaC 디렉토리 기준) — imageTag 는 스키마 required (^[0-9a-f]{12}$)
TAG=$(sh ../.gitlab/scripts/cdc-tag.sh ../data_pipeline/data_layer_debezium)
helm lint 306-cdc -f values.common.yaml --set-string imageTag=$TAG
helm template cdc ./306-cdc -f values.common.yaml --set-string imageTag=$TAG | kubectl apply --dry-run=server -f -
```

- MR CI(`.gitlab/ci/cdc.yml`) — Hadolint · helm-lint · build(`kafka-connect:<Dockerfile 해시>`, 컨텍스트 = Dockerfile 폴더, 이미 있으면 생략).
  베이스(`quay.io/debezium/connect:3.5.2.Final`)가 압축 925MiB 라 첫 빌드가 79초 걸렸다.
- merge CD(`.gitlab/cd/cdc.yml`) — Harbor 에 태그 확인(없으면 아무것도 안 바꾸고 중단) → `app set imageTag` → `app sync --revision <merge SHA>` → `app wait --health`.
  예산: 600초 안에 Ready 가 안 되면 Degraded → wait 즉시 실패(옛 파드는 그대로), `ARGOCD_WAIT_TIMEOUT` 900 은 sync·wait 각각 → 잡 timeout 40m.
- `values.common.yaml` 만 바뀐 merge 는 CD 가 안 돈다 → `argocd app sync cdc` 로 직접 반영한다.

### 첫 설치 (클러스터에 없을 때 — 손으로 1회)

CD 에 시작 전 검사가 없어 Application 만 등록돼 있으면 첫 merge 의 CD 가 설치까지 한다. 그래도 첫 기동과 롤링을 merge 전에 보려고
다른 앱과 같은 절차로 MR 단계에서 손으로 설치했다. 명령은 저장소 루트 기준이다.

```bash
# 1) MR CI 통과 → Harbor 에 이미지가 있어야 다음으로
TAG=$(sh .gitlab/scripts/cdc-tag.sh data_pipeline/data_layer_debezium)
curl -s -o /dev/null -w '%{http_code}\n' "http://data-layer-harbor:80/api/v2.0/projects/data-layer/repositories/kafka-connect/artifacts/$TAG"   # 200

# 2) Application 등록 — develop 에 아직 차트가 없어 ComparisonError 가 정상 (Argo CLI 가 만료면 argocd relogin --grpc-web)
kubectl apply -f Infrastructure-as-Code-Terraform.kubernetes/argocd/cdc.yaml

# 3) 잠시 feature 브랜치를 보게 하고 파라미터 → 첫 sync (startupProbe / → readiness /health → Healthy)
argocd app set cdc --revision <feature 브랜치> --helm-set-string imageTag=$TAG
argocd app sync cdc --timeout 900
argocd app wait cdc --health --timeout 900

# 4) merge 전에 develop 으로 되돌린다 — 안 되돌리면 merge 때 브랜치가 지워진 뒤 CD 의 app set 검증이 실패한다
argocd app set cdc --revision develop --validate=false      # develop 엔 아직 차트가 없어 이번만 검증을 끈다

# 5) MR merge → CD 가 같은 매니페스트를 sync 해 파드 재시작 없이 이어받는다
```

2026-11-19 이 절차로 설치했다(MR !67, 시각 UTC — 이벤트·파드 로그·Argo 이력·GitLab 파이프라인). 같은 MR 에서 차트·Dockerfile·커넥터 JSON 을 처음 git 에 넣었다(전에는 미추적).

```text
[MR CI]     setup 10s · Hadolint 10s · helm-lint 9s · build 79s → Harbor kafka-connect:23cd26007550 (925MiB, 11:57:52)
[첫 설치]   11:59:22 sync(606b923) ─ pull 8~10초 ─ 시작 뒤 11·19초에 Ready (ap·s1) · 재시작 0 · startupProbe 실패 1번씩(REST 열리기 전 첫 검사)
[확인]      connect-configs(1)/offsets(25)/status(5) RF 3 compact · /connectors [] · 플러그인 MySQL / PostgreSQL / SQL Server / Oracle · 305 /api/cdc/connect ok:true
[리허설 1]  12:04:26 rollout restart ─ 새 파드가 빈 노드(s2)에 먼저 ─ 36초 완료 · Service 요청 35번 실패 0
            readiness /connectors → 두 번째 새 파드 Ready 12:04:59.65 < 그룹 합류 12:05:00.98 → 그 사이에 옛 파드 종료 시작
[/health]   12:24:08 sync(568f020) ─ readiness 를 /health 로 → 이 sync 의 롤링 25초: 합류 12:24:19.2 → Ready → 옛 파드 종료 / 합류 31.2 → Ready 32 → 옛 파드 종료
[merge CD]  12:27:36 sync(1b0482b, gitlab-ci) ─ 리소스 2개 unchanged · 파드 그대로 · 재시작 0 (deploy 잡 13초)
```

- `rollout restart` 는 git 에 없는 재시작 어노테이션만 붙여 Argo 가 OutOfSync 로 보지 않는다(리허설 뒤에도 Synced/Healthy).
- 커넥터 0개(400-test-rdb 미설치)로 설치했다 — 워커 교체 때 커넥터가 멈추는 시간(아래 '주의')은 아직 재지 않았다.

## 확인

```bash
argocd app get cdc --show-params                                            # Synced / Healthy + imageTag
kubectl -n data-layer get deploy,svc,pod -l app=cdc-connect -o wide          # 2/2 · 서로 다른 노드 · RESTARTS 0
kubectl -n data-layer exec deploy/cdc-connect -- curl -s localhost:8083/health              # {"status":"healthy",...} = 그룹 합류 완료 (readiness 와 같은 경로)
kubectl -n data-layer exec deploy/cdc-connect -- curl -s localhost:8083/connectors          # 등록된 커넥터
kubectl -n data-layer exec deploy/cdc-connect -- curl -s localhost:8083/connector-plugins   # Debezium 커넥터 클래스
kubectl -n data-layer exec kafka-0 -- /opt/kafka/bin/kafka-groups.sh --bootstrap-server localhost:9092 --list   # cdc-connect (Classic / connect) — kafka-consumer-groups.sh 에는 안 나온다
```

## 일상 운영

```bash
# 손으로 다시 배포 — 최근 deploy 잡 Retry 또는 (helm 을 섞지 않는다)
argocd app sync cdc

# 롤링 리허설 — 새 파드가 빈 노드에 먼저 뜨고, 그룹 합류(/health 200) 뒤에 옛 파드가 내려가야 한다
kubectl -n data-layer get pod -l app=cdc-connect -o wide -w                 # 다른 터미널에서 지켜보기
kubectl -n data-layer rollout restart deploy/cdc-connect
kubectl -n data-layer rollout status deploy/cdc-connect --timeout=600s
```

- **커넥터 등록·삭제는 관리 화면(305 '수집 › CDC 등록') 또는 REST** — 차트가 하지 않는다. 등록 JSON 원본은 `data_pipeline/data_layer_debezium/connect_json/*.json`
  (비밀번호는 `${CDC_SOURCE_DB_PASSWORD}` 플레이스홀더 — 붙여넣을 때 사람이 채운다, 값은 400-test-rdb 의 `secrets.cdcSourceDbPassword`).
- **브로커 표(`global.kafka.brokers`)가 바뀌면** 300 upgrade 후 `kubectl -n data-layer rollout restart deploy/cdc-connect` —
  `BOOTSTRAP_SERVERS` 는 공용 ConfigMap 의 `configMapKeyRef` 라 파드를 다시 만들기 전엔 갱신되지 않는다(다른 릴리스라 checksum 이 없다).
- 커넥터 JSON 만 고친 커밋은 파이프라인이 돌지 않는다(태그·rules 에 없다) — 이미 등록된 커넥터는 REST(화면)로 따로 고친다.

## values 계약

- `global.*` 은 이 차트에 없다 — 루트 `values.common.yaml` 이 정의처다(`-f values.common.yaml`).
  쓰는 것: `namespace` · `harborRegistry` · `kafka.connectPort`.
- **`imageTag` 는 `global` 이 아니라 차트 로컬**이고 values.yaml 에도 없다 — CD 가 Argo 파라미터로 넣는다(로컬 lint/template 은 위 '배포' 처럼 `--set-string`).
  기본값을 두지 않는 이유: 있으면 CD 가 태그를 못 넣었을 때 옛 태그로 조용히 렌더된다. `global.imageTag` 는 쓰지 않는다(307·308 은 계속 쓴다).
- 브로커 주소는 values 로 복사하지 않는다 — 공용 ConfigMap 의 `KAFKA_BOOTSTRAP` 을 `configMapKeyRef` 로 읽는다.
- `storageTopics` 3종이 Connect 의 유일한 상태 저장소다. 이름을 바꾸면 커넥터가 사라진 것처럼 보이거나(config)
  스냅샷을 다시 뜬다(offset). `replicationFactor` 는 브로커 수(3) 이하여야 한다.
- **`replicas` 는 2 를 유지한다** — 노드가 3개고 노드당 1개 규칙(required podAntiAffinity)이라, 3 으로 올리면 롤링 때 새 파드가 갈 노드가 없어
  Pending → 600초 뒤 Degraded 로 롤링이 멈춘다(2026-11-19 빈 파드로 재현). 올리려면 strategy 를 `maxSurge 0` / `maxUnavailable 1` 로 같이 바꾼다(롤링 중 잠깐 하나 준다).
- `heapOpts` 가 없으면 스크립트가 `-Xmx2G` 를 박는다.
- **`resources.requests` 는 당분간 주석 처리** — 304-airflow 와 같은 임시 조치. 여유가 생기면 푼다.
- startupProbe(`/` 10초 × 30)·readiness(`/health`)·liveness(`/` 60초 × 6)는 values 가 아니라 템플릿 고정이다.

### 이 차트가 만들지 않는 것

- 공용 ConfigMap/Secret(`KAFKA_BOOTSTRAP` · `KAFKA_CONNECT_URL`) — 300-data-layer-base.
- 내부 토픽 3종 — Connect 가 첫 기동 때 스스로 만든다(RF = `replicationFactor`, compact, 파티션 config 1 · offset 25 · status 5).
- 커넥터 — 관리 화면 또는 REST. 소스 DB 는 400-test-rdb.
- PVC — 없다.

## 주의

- **Argo 앱이라 `helm install/upgrade/uninstall` 대상이 아니다** — 앱을 지워도(`argocd app delete`) 내부 토픽(커넥터 설정·오프셋)은 Kafka 에 그대로 남아,
  다시 설치하면 같은 커넥터가 이어서 돈다. 처음부터 다시 하려면 커넥터를 REST(화면)로 먼저 지운다.
- **워커 교체(배포·롤링) 때 커넥터가 잠깐 멈출 수 있다** — 나간 워커의 태스크는 `scheduled.rebalance.max.delay.ms`(기본 5분) 동안 다른 워커에 배정되지 않는다
  (돌아올 워커를 기다리는 설정인데 쿠버네티스 롤링에선 옛 워커가 돌아오지 않는다). 오프셋부터 이어서 따라잡아 유실은 없고 지연만이다.
  커넥터가 생긴 뒤 리허설로 재고, 길면 env `CONNECT_SCHEDULED_REBALANCE_MAX_DELAY_MS` 로 줄인다(아직 재지 않음).
- 옛 파드가 `Error` 로 끝나는 건 JVM 이 SIGTERM 에 0 이 아닌 코드로 종료해서다 — 재시작 0 이면 정상(종료에 2초).
- 커넥터 JSON 이 git 에 있다(공개 저장소) — 비밀번호를 직접 적지 않는다(플레이스홀더 유지).
