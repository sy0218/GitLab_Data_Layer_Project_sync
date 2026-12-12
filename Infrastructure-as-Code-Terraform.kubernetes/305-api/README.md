# 305-api

**data-layer-api.** 한 프로세스가 `/`(관리 화면)와 `/api`(REST, X-API-Key)를 서빙한다.
상태는 파드 밖(PostgreSQL · RustFS)에 있어 PVC 없는 Deployment 하나다.
**Argo CD 앱 `api`** — develop merge 후 GitLab CD 가 배포한다(`helm install/upgrade` 를 쓰지 않는다). 처음부터 Argo 로 설치해(2026-11-19) helm 릴리스 기록이 없다.

| 오브젝트 | 이름 | 역할 |
|---|---|---|
| Deployment | `data-layer-api` | replicas 1 고정(스키마 `const`) — `/quality/apply` 가 매퍼 파드를 delete 하므로 둘이 동시에 처리하면 같은 매퍼를 두 번 죽인다. `RollingUpdate` + preStop 10초(무중단) |
| Service | `data-layer-api` | ClusterIP `port`(8090). 이름이 외부 호스트명과 같다(파드 안은 CoreDNS, PC 는 hosts → VIP) |
| Ingress | `data-layer-api` | `http://<global.hosts.api>` — 업로드 상한·응답 대기 어노테이션은 `ingress.*` |

## 설계 — Argo 로 배포할 때 지킬 것

- **빌드 컨텍스트 = `data_pipeline` 전체.** Dockerfile 이 자기 폴더(`data_layer_api`)뿐 아니라 cdm 공용 모듈(루트 `.py` 7개 · `data_layer_mappers` 3개)·
  관리 화면(`data_layer_frontend/html`)·프로세서 목록(`data_layer_airflow/processor`)까지 COPY 한다. 공용 빌드 스크립트 `.gitlab/scripts/build-app-image.sh` 의
  `APP_BUILD_CONTEXT`(기본 = Dockerfile 폴더 — 다른 앱은 그대로)로 컨텍스트만 상위 폴더로 넘긴다. `.dockerignore` 도 그 루트(`data_pipeline/.dockerignore`)의 것을 읽는다.
- **태그 = Dockerfile 이 COPY 하는 입력 + `data_pipeline/.dockerignore` 의 해시**(`.gitlab/scripts/api-tag.sh`, 차트 로컬 `imageTag`, 스키마 `^[0-9a-f]{12}$`).
  폴더 해시(`dir-hash.sh`)로는 안 된다 — `data_layer_api` 만 해시하면 공용 모듈·화면 변경이 태그에 안 잡히고, `data_pipeline` 전체를 해시하면 DAG 하나만 고쳐도 재빌드·롤링이다.
  `__pycache__`·`*.pyc` 는 빼서 서버에서 손으로 계산한 값이 CI 체크아웃(추적 파일만)과 같다.
  ⚠ **입력 목록 = Dockerfile COPY = `api-tag.sh` 의 `INPUTS` = `.gitlab/rules.yml` 의 `changes-api`** — 하나를 바꾸면 셋 다 바꾼다(어긋나면 태그가 바뀌어도 빌드·배포가 안 돌거나 그 반대).
- **Healthy = startupProbe(첫 Ready 전 DB `SELECT 1`) + readiness(`/health`).** `/health` 는 DB 를 보지 않아(늘 200) DB 비밀번호가 틀려도 Ready 였다 —
  startupProbe 가 앱의 settings 그대로(`python -c` 로 `settings.db_url` + `connect_timeout` 5) DB 에 붙어 본다. 통과한 뒤엔 다시 돌지 않아 평소 DB 순단
  (switchover 약 3초)에 Ready 가 흔들리지 않는다. 10초 × 30 = 최악 5분 < 600초(진행 기한 → Degraded). 그래서 CD 앞뒤 확인(green 스크립트)이 없다 —
  지킬 쿼럼이 없고 앞 검사는 고장 난 API 를 고치는 배포까지 막는다(neo4j·airflow 와 같은 결정). `argocd app wait --health` 가 곧 green.
  ⚠ 명령은 `python` / `-c` / 코드 **세 항목**이다 — 한 문자열로 묶으면 helm lint·서버 dry-run 이 모두 통과하는데 실제로는 그런 실행 파일이 없어 영영 NotReady(600초 뒤 Degraded).
- **롤링 = `RollingUpdate` + preStop 10초.** replicas 1 이라 기본값(25%/25%)이 '1개 더 띄우기 허용, 0개로 줄이기 금지' 가 되어 새 파드가 Ready 가 된 뒤에야
  옛 파드를 내린다. preStop 이 없으면 옛 파드가 SIGTERM 즉시 연결을 닫는데 ingress-nginx 는 엔드포인트가 갱신될 때까지 몇 초 동안 옛 파드로 보내
  502·지연이 난다(2026-11-19 리허설: 160번 중 3번 실패 → preStop 뒤 200번 중 0번). preStop 은 쿠버네티스 내장 `sleep`(이미지의 sleep 바이너리에 기대지 않는다),
  10초 < `terminationGracePeriodSeconds`(기본 30) — 대기 뒤 uvicorn 이 처리 중인 요청을 마치고 내려간다.
- **차트 안 순서 없음(sync-wave 없음).** 먼저 끝나야 할 설정·PVC·Job 이 없다(공용 ConfigMap/Secret 은 300 = 다른 릴리스). Service → Deployment → Ingress 는
  Argo 기본 순서(kind)다. 앱 단위 wave 는 `"2"`(쓰는 스토어 303 postgres · 301 rustfs · 301 kafka(1) 다음 — app-of-apps 가 생길 때를 위한 값).
- **`Delete=false` 없음** — PVC 가 없고 상태는 DB·RustFS 에 있다. 앱을 지워도 데이터는 그대로다.

## 배포 = MR → merge → CD

```bash
# 차트 검증 (IaC 디렉토리 기준) — imageTag 는 스키마 required (^[0-9a-f]{12}$)
TAG=$(sh ../.gitlab/scripts/api-tag.sh ../data_pipeline/data_layer_api)
helm lint 305-api -f values.common.yaml --set-string imageTag=$TAG
helm template api ./305-api -f values.common.yaml --set-string imageTag=$TAG | kubectl apply --dry-run=server -f -
```

- MR CI(`.gitlab/ci/api.yml`) — Hadolint · helm-lint · build(`api:<입력 해시>`, 컨텍스트 `data_pipeline`, 이미 있으면 생략). `rules.yml` `changes-api` = 빌드 입력 14경로 + 이 차트 —
  루트 공용 모듈·`data_layer_mappers` 3파일·processor 만 바뀌어도 API 가 재빌드·배포된다(이미지에 들어가서). 반대로 DAG·다른 매퍼 모듈·`.env`·`config/` 는 걸리지 않는다.
- merge CD(`.gitlab/cd/api.yml`) — Harbor 에 태그 확인(없으면 아무것도 안 바꾸고 중단) → `app set imageTag` → `app sync --revision <merge SHA>` → `app wait --health`.
  예산: 600초 안에 Ready 가 안 되면 Degraded → wait 즉시 실패(옛 파드는 그대로 서비스), `ARGOCD_WAIT_TIMEOUT` 900 은 sync·wait 각각 → 잡 timeout 40m.
- `values.common.yaml` 만 바뀐 merge 는 CD 가 안 돈다 → `argocd app sync api` 로 직접 반영한다.

### 첫 설치 (클러스터에 없을 때 — 손으로 1회)

CD 에 시작 전 검사가 없어 Application 만 등록돼 있으면 첫 merge 의 CD 가 설치까지 한다. 그래도 첫 기동과 롤링을 merge 전에 보려고
다른 앱과 같은 절차로 MR 단계에서 손으로 설치했다. 명령은 저장소 루트 기준이다.

```bash
# 1) MR CI 통과 → Harbor 에 이미지가 있어야 다음으로
TAG=$(sh .gitlab/scripts/api-tag.sh data_pipeline/data_layer_api)
curl -s -o /dev/null -w '%{http_code}\n' "http://data-layer-harbor:80/api/v2.0/projects/data-layer/repositories/api/artifacts/$TAG"   # 200

# 2) Application 등록 — develop 에 아직 차트가 없어 ComparisonError 가 정상 (Argo CLI 가 만료면 argocd relogin --grpc-web)
kubectl apply -f Infrastructure-as-Code-Terraform.kubernetes/argocd/api.yaml

# 3) 잠시 feature 브랜치를 보게 하고 파라미터 → 첫 sync (startupProbe DB 확인 → readiness → Healthy)
argocd app set api --revision <feature 브랜치> --helm-set-string imageTag=$TAG
argocd app sync api --timeout 900
argocd app wait api --health --timeout 900

# 4) merge 전에 develop 으로 되돌린다 — 안 되돌리면 merge 때 브랜치가 지워진 뒤 CD 의 app set 검증이 실패한다
argocd app set api --revision develop --validate=false      # develop 엔 아직 차트가 없어 이번만 검증을 끈다

# 5) MR merge → CD 가 같은 매니페스트를 sync 해 파드 재시작 없이 이어받는다
```

2026-11-19 이 절차로 설치했다(MR !65, 시각 UTC — 이벤트·Argo 이력·GitLab 파이프라인). 같은 MR 에서 빌드 입력 50파일을 처음 git 에 넣었다(전에는 미추적).

```text
[MR CI]     setup 10s · Hadolint 9s · helm-lint 9s · build 29s → Harbor api:0c81cb44eddc (78.4MiB, 15:48:02)
[첫 설치]   15:49:04 sync(6cff43f) ─ 이미지 pull 1.6초 ─ 15:49:06 시작 ─ 15:49:15 Ready(+9초) · startupProbe 실패 0 · 재시작 0
[확인]      /health · 관리 화면 200 · 키 없음 401 · /api/jobs [] (DB) · 프로세서 2 · 대시보드 4 (hostAliases) · 토픽 16 · config 버킷 · 틀린 비밀번호 probe exit 1
[리허설 1]  15:51:02 rollout restart ─ 15:51:13 새 파드 Ready = 같은 초 옛 파드 SIGTERM ─ /health 0.5초 간격 160번 중 3번 실패(502 1 · 응답 없음 2)
[preStop]   16:00:22 sync(a6411ed) ─ preStop sleep 10초 추가 (MR CI build 9초 = 이미지 있음 → 생략)
[리허설 2]  16:01:51 rollout restart ─ 16:02:02 새 파드 Ready = 같은 초 옛 파드 종료 시작(preStop 10초) ─ 200번 전부 200
[merge CD]  16:07:37 sync(a95e9b3, gitlab-ci) ─ 리소스 3개 unchanged · 파드 그대로 · 재시작 0 (deploy 잡 13초)
```

- `rollout restart` 는 git 에 없는 재시작 어노테이션만 붙여 Argo 가 OutOfSync 로 보지 않는다(리허설 뒤에도 Synced/Healthy).
- DQ 적용(`/quality/apply`)·CDC 화면은 307 매퍼·306 Kafka Connect 가 아직 없어 대상이 없다 — 설치 확인에서 뺐다.

## 확인

```bash
argocd app get api --show-params                                        # Synced / Healthy + imageTag
kubectl -n data-layer get deploy,svc,ing,pod -l app=data-layer-api -o wide   # 1/1 · RESTARTS 0 · Ingress ADDRESS 192.168.0.240
curl -s http://data-layer-api/health                                    # {"status":"ok"}
KEY=$(kubectl -n data-layer get secret data-layer-secrets -o jsonpath='{.data.DATA_LAYER_API_KEY}' | base64 -d)
curl -s -H "X-API-Key: $KEY" http://data-layer-api/api/jobs             # DB 조회 (키가 없으면 401)
curl -s -H "X-API-Key: $KEY" http://data-layer-api/api/jobs/options     # 프로세서 목록 = 이미지에 넣은 processor
curl -s -H "X-API-Key: $KEY" http://data-layer-api/api/monitoring/dashboards   # Grafana 대시보드 = 파드 안에서 hostAliases 로 이름이 풀린다
curl -s -H "X-API-Key: $KEY" http://data-layer-api/api/mappers          # 매퍼 8개 · enabled / Ready = SA 로 Deployment · 파드를 읽는다
```

## 일상 운영

```bash
# 손으로 다시 배포 — 최근 deploy 잡 Retry 또는 (helm 을 섞지 않는다)
argocd app sync api

# 롤링 리허설 — 0.5초마다 /health 를 부르며 재시작 → 전부 200 이어야 한다 (preStop 이 빠지면 몇 번 502)
( for i in $(seq 1 120); do printf '%s ' "$(curl -s -o /dev/null -m 2 -w '%{http_code}' http://data-layer-api/health)"; sleep 0.5; done; echo ) &
kubectl -n data-layer rollout restart deploy/data-layer-api
kubectl -n data-layer rollout status deploy/data-layer-api --timeout=300s; wait

# DB 실패 경로 — startupProbe 와 같은 명령을 틀린 비밀번호로 → exit 1 이어야 한다
kubectl -n data-layer exec deploy/data-layer-api -- env COLLECTOR_DB_PASSWORD=wrong python -c \
  "from sqlalchemy import create_engine, text; from data_layer_api.settings import settings; create_engine(settings.db_url, connect_args={'connect_timeout': 5}).connect().execute(text('SELECT 1'))"; echo "exit=$?"
```

- **코드 변경 = MR → merge → CD** — 빌드 입력이 바뀌면 새 태그 → 롤링. 프로세서 추가(`data_layer_airflow/processor`)도 API 재빌드다 —
  Airflow 는 저장 즉시(304-airflow-rsync) 새 프로세서를 쓰지만, 관리 화면의 목록은 이미지 안 사본(`/app/airflow_processor`)이라 merge·배포 뒤에 바뀐다.
- 300 의 ConfigMap/Secret 을 바꾸면(다른 릴리스라 checksum 이 없다) `kubectl -n data-layer rollout restart deploy/data-layer-api` — env 는 시작할 때만 읽는다.
- **DQ 적용 중에는 merge 하지 않는다** — `/quality/apply` 는 동기 요청이라 최대 240초가 걸린다. 배포가 옛 파드를 내리면 preStop 10초 + grace 안에 끝나지 않은 적용은 끊긴다
  (이미 지운 매퍼는 다시 뜨지만 남은 토픽은 적용되지 않는다).
- **매퍼 ON/OFF**(`PUT /api/mappers/<모듈>` — 관리 화면 '데이터 처리 › 매퍼 엔진')는 매퍼 Deployment 를 scale(0 / 1)만 하고 바로 응답한다.
  DQ 적용과 달리 파드 종료·기동을 기다리지 않아 타임아웃 사슬과 무관하다. Argo 가 되돌리지 않는 조건은 307 README '매퍼 ON/OFF'.

## values 계약

- `global.*` 은 이 차트에 없다 — 루트 `values.common.yaml` 이 정의처다(`-f values.common.yaml`).
  쓰는 것: `namespace` · `harborRegistry` · `ingressClassName` · `hosts.api` · `hosts.grafana` · `ingressVip` · `postgres.clusterName`.
- **`imageTag` 는 `global` 이 아니라 차트 로컬**이고 values.yaml 에도 없다 — CD 가 Argo 파라미터로 넣는다(로컬 lint/template 은 위 '배포' 처럼 `--set-string`).
  기본값을 두지 않는 이유: 있으면 CD 가 태그를 못 넣었을 때 옛 태그로 조용히 렌더된다. `global.imageTag` 는 쓰지 않는다(306·307·308 은 계속 쓴다).
- **DB 계정은 300 의 Secret `<postgres.clusterName>-app-user`(basic-auth) 에서 `secretKeyRef` 로 받는다** —
  `COLLECTOR_DB_USER/PASSWORD`. CNPG 가 role 비밀번호를 관리하는 바로 그 Secret 이라 공용 Opaque 에 사본이 없다.
  나머지 접속값(`COLLECTOR_DB_HOST/PORT/NAME/SCHEMA`)은 공용 ConfigMap 의 envFrom 이다.
- **`global.ingressVip` → 파드 `hostAliases`.** CoreDNS 는 노드 `/etc/hosts` 를 보지 않아 파드가 `GRAFANA_URL`
  의 호스트명을 못 푸는데, Grafana 대시보드 목록은 이 API 가 서버사이드로 읽는다(브라우저가 직접 부르면 CORS).
  102-ingress `ingress_vip` · Ansible `ingress_vip` 와 글자 그대로 같아야 한다.
- `port` 하나가 containerPort · Service · Ingress 백엔드 · `DATA_LAYER_API_PORT` 에 들어간다.
- `ingress.proxyReadTimeout`(300) 은 DQ '적용' 상한(드레인 180 + 재기동 대기 60 = 240초)보다 커야 한다 —
  300 의 `DATA_QUALITY_RESTART_DRAIN_TIMEOUT` · 307 의 `mapper.terminationGracePeriodSeconds` 와 한 사슬이다.
- startupProbe(10초 × 30 · timeout 10)·preStop(10초)은 values 가 아니라 템플릿 고정이다 — 600초(진행 기한)와 grace(30초) 안에 들어가야 하는 값이라서.
- **`resources.requests` 는 당분간 주석 처리** — 노드 여유가 없다(304-airflow 와 같은 임시 조치). 여유가 생기면 푼다.
- 권한: `serviceAccountName` 없음 → default SA. 매퍼 파드 조회/삭제 · 매퍼 Deployment 조회/scale 권한은 300 의 ClusterRoleBinding 하나가 준다.

### 이 차트가 만들지 않는 것

- 공용 ConfigMap/Secret · DB 계정 Secret · ClusterRoleBinding — 300-data-layer-base.
- `data_pipeline.collect_job`·`realtime_source` 테이블 — 303-postgres 의 `postInitApplicationSQL`.
- DQ 적용 · 매퍼 ON/OFF 대상 매퍼(307)·Kafka Connect(306) — 없으면 그 화면은 대상이 없다고 나온다(API 는 정상).
- 매퍼 replicas 를 Argo 비교에서 빼는 설정 — `argocd/pipeline.yaml`(307 앱). 없으면 끈 매퍼를 다음 307 배포가 다시 켠다.
- PVC — 없다. 지켜야 할 상태가 0 이다.

## 주의

- **Argo 앱이라 `helm install/upgrade/uninstall` 대상이 아니다** — 앱을 지워도(`argocd app delete`) 데이터는 DB·RustFS 에 그대로고, 화면·API 만 내려간다. 훅이 없어 남는 것도 없다.
- 빌드 입력이 git 추적이다(2026-11-18 `feat(api)` 커밋부터). 그중 `data_layer_airflow/processor` 는 Airflow 가 hostPath 로 읽는 운영 원본(모노레포 체크아웃)이기도 하다 —
  이 체크아웃에서 브랜치를 바꿀 때 processor 내용이 다르면 그 내용이 그대로 Airflow 에 퍼진다(304-airflow-rsync README '주의').
- `data_pipeline/.env` 는 `.gitignore` 에 없다 — 빌드 입력을 커밋할 때 `git add data_pipeline` 처럼 폴더째 넣지 않는다(공개 저장소).
- 관리 화면(`/`)은 인증이 없다 — 사설망 전제다. REST(`/api/*`)만 `X-API-Key` 를 본다(`/health` 는 무인증).
