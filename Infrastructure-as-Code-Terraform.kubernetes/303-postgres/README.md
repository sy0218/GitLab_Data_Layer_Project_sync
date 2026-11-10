# 303-postgres

**플랫폼 PostgreSQL.** CloudNativePG(CNPG) Cluster 1개(인스턴스 2 — primary 1 + replica 1, values `instances`·`nodeNames`)로
메타 DB 3종(`airflow` / `data_layer` / `iceberg_catalog`)을 담는다.
**Argo CD 앱 `postgres`** — develop merge 후 GitLab CD 가 배포한다(`helm install/upgrade` 를 쓰지 않는다). 처음부터 Argo 로 설치해(2026-10-28) helm 릴리스 기록이 없다.
오퍼레이터·CRD 는 103-cnpg 가, 외부 VIP 대역은 102-ingress 가, 앱 계정 Secret 은 300 이 소유하고, 이 차트는 선언(CR)만 소유한다.

| 오브젝트 | 이름 | 역할 |
|---|---|---|
| Cluster (CNPG) | `data-layer-postgres` | PostgreSQL 16.15 + TimescaleDB 2.29.0, 인스턴스 2(s1·s2), 노드 강제 분산 — `Delete=false`·`Prune=false`(Argo 가 지우지 않는다) |
| Database (CNPG) | `data-layer-postgres-airflow` / `-iceberg-catalog` | `airflow` · `iceberg_catalog` DB 선언 (구 initdb.d/02 + POSTGRES_DB 승계) |
| Service | `data-layer-postgres-metrics` | 302-monitoring 스크랩용 (인스턴스 2개 전부, :9187) |
| Service | `data-layer-postgres-external` | 외부 접속용 LoadBalancer — MetalLB VIP `192.168.0.241:5432`, selector = 현재 primary |
| (300 소유) | Secret `data-layer-postgres-app-user` | 앱 계정(basic-auth) — CNPG 가 role 생성·비밀번호 동기화에 사용 |
| (오퍼레이터 생성) | `-rw` / `-ro` / `-r` Service, 파드 `-1..-2`, PVC, 인스턴스 SA/Role, PDB | 쓰기(primary) / 읽기(replica) / 전체 진입점 등 — 주인은 Cluster |

앱 DB(`data_layer`)와 스키마·테이블(`collect_job`·`realtime_source`·`data_lineage` 하이퍼테이블)은
Cluster 의 `bootstrap.initdb` + `postInitApplicationSQL` 이 빈 볼륨 최초 부트스트랩 1회에 만든다 —
구 `data_pipeline/data_layer_postgres/initdb.d/` 3종의 승계이며, **CNPG 는
`/docker-entrypoint-initdb.d/` 를 실행하지 않으므로** 그 스크립트 파일들은 compose 용 참고 문서로만 남았다.

## 설계 — Argo 로 CNPG 를 배포할 때 지킬 것

- **지킬 대상은 PVC 가 아니라 Cluster** — PVC 는 CNPG 가 만들고 주인(ownerReference)을 Cluster 로 건다.
  Cluster 가 지워지면 쿠버네티스가 PVC 까지 지우고 `local-path` 는 reclaim Delete 라 DB 3개가 함께 사라진다(백업도 없다).
  그래서 Cluster 에 `Delete=false`(Argo 앱 삭제가 지우지 않는다) + `Prune=false`(`clusterName` 변경·파일 삭제로 git 에서 빠져도 Prune sync 가 지우지 않는다).
- **sync-wave 없음** — 파드·PVC·`-rw/-ro/-r` Service 의 순서는 오퍼레이터가 Cluster 하나를 보고 지킨다.
  Database CR 은 primary 안의 instance manager 가 처리해서 Cluster 보다 먼저 만들어져도 기다리기만 한다.
- **role 기본값을 그대로 적는다**(`connectionLimit: -1`·`inherit: true`) — CRD 기본값이 `managed.roles` 항목에 채워지는데
  Argo 는 CR 안의 리스트를 통째로 비교해서 git(6키) ≠ live(8키) 로 계속 OutOfSync 가 된다.
  CNPG 를 올린 뒤 OutOfSync 가 다시 뜨면 `argocd app diff postgres` 로 새 기본값을 찾아 같은 방식으로 적는다.
- **`primaryUpdateMethod: switchover`** — 기본값 `restart` 는 primary 를 제자리에서 재시작·재생성하고, 그동안 Argo(v3.5.4 내장 판정)가
  Cluster 를 Degraded("Primary instance is being restarted …")로 봐서 `argocd app wait` 가 정상 롤링 도중에 실패한다.
  switchover 는 replica 교체 → 따라잡은 replica 승격 → 옛 primary 교체 순서라 phase 가 Progressing 만 거치고, 쓰기 중단은 승격하는 몇 초다.
  대가: 이미지와 `postgresql.parameters` 를 **한 번에** 바꾸면 웹훅이 거부한다 → MR 을 나눈다.
- **readiness = `streaming`(maximumLag 16Mi)** — 기본(pg_isready)은 복제가 끊긴 replica 도 Ready 다. streaming 이면 primary 에 스트리밍으로 붙어
  받은 WAL 을 16Mi(WAL 세그먼트 1개) 안으로 재생해야 Ready → 오퍼레이터는 전 파드가 Ready 여야 롤링을 이어 가므로 **따라잡은 replica 로만 switchover** 한다.
  primary 는 항상 통과, startup 은 기본값(startup 까지 streaming 이면 오래 따라잡을 때 startDelay 3600초를 넘겨 재시작된다).
- **이미지 태그 = `<PG 버전>-<디렉토리 해시>`**(예: `16.15-7ff9ffc677b8`) — CNPG 는 태그 앞 숫자를 PG 버전으로 읽는다.
  해시만 쓰면 글자로 시작할 땐 웹훅이 "invalid version tag" 로 거부하고, 숫자로 시작할 땐 그 숫자를 메이저로 오인해 메이저 업그레이드를 시도한다.
  PG 버전은 `.gitlab/scripts/postgres-tag.sh` 가 Dockerfile `FROM postgres:<버전>-…` 에서 읽는다(버전은 Dockerfile 한 곳).
  스키마가 `^X.Y-<해시 12자리>$` 를 강제해 FROM 을 `postgres:17-bookworm` 같은 움직이는 태그로 바꾸면 MR CI 가 막는다.

이미지는 `data_pipeline/data_layer_postgres/Dockerfile`(`postgres:16.15-bookworm` + TimescaleDB 2.29.0, postgres UID 26).
태그가 디렉토리 전체의 해시라 **compose 용 `initdb.d/` 만 고쳐도 새 태그 → switchover 롤링이 한 번 일어난다.**

## 배포 = MR → merge → CD

```text
MR    : Postgres:Hadolint · helm-lint · build   (태그 = <PG 버전>-<해시>, 같은 태그가 Harbor 에 있으면 빌드 생략)
merge : Postgres:deploy = Harbor 태그 확인 → argocd app set imageTag → sync → wait --health → postgres-green.sh
```

```bash
# 차트 검증 (IaC 디렉토리 기준) — imageTag 는 스키마 required, CR 이라 서버 dry-run 까지 (helm template 은 CNPG 웹훅을 거치지 않는다)
TAG=$(sh ../.gitlab/scripts/postgres-tag.sh ../data_pipeline/data_layer_postgres)
helm lint 303-postgres -f values.common.yaml --set-string imageTag=$TAG
helm template postgres 303-postgres -f values.common.yaml --set-string imageTag=$TAG | kubectl apply --dry-run=server -f -
helm template postgres 303-postgres -f values.common.yaml --set-string imageTag=$TAG | kubectl diff -f -   # 라이브와 대조
```

- **CD 잡의 상태 확인은 배포 뒤에만** — 앞에서 검사하면 고장 난 postgres 를 고치는 배포까지 막는다(replica 가 이미 끊겨 있으면 CNPG 가 switchover 를 미루고 primary 를 건드리지 않는다).
  뒤에는 `.gitlab/scripts/postgres-green.sh` 가 Cluster phase healthy · Ready = `spec.instances` · **인스턴스 파드 전부가 이번 태그로 Ready** 를 본다.
  Argo 의 Cluster 헬스는 phase 글자만 보고 generation 비교가 없어서, sync 직후 오퍼레이터가 반응하기 전의 옛 healthy 로 `app wait` 가 바로 통과할 수 있기 때문이다(첫 확인도 10초 뒤).
- 대기 예산: `ARGOCD_WAIT_TIMEOUT` 900(sync·wait 각각) + green 30회 × 10초 → 잡 timeout 40m.
- **남는 한계** — `max_connections` 처럼 재시작이 필요한 파라미터를 바꾸면 replica 가 "Applying configuration"(Argo Degraded)을 남겨 `app wait` 가 실패로 끝날 수 있다.
  롤링은 계속되므로 `kubectl -n data-layer get cluster` 가 healthy 로 돌아온 뒤 deploy 잡을 Retry 한다.
- CD 는 이 차트 경로(`303-postgres/**`)나 이미지 디렉토리가 바뀐 merge 에서만 돈다. `values.common.yaml` 만 바뀐 merge 는 `argocd app sync postgres` 로 직접 반영한다.

선행
- 103-cnpg — CRD·오퍼레이터(없으면 "no matches for kind Cluster").
- 300-data-layer-base — 네임스페이스 + Secret `data-layer-postgres-app-user`(없으면 bootstrap 실패).
- 102-ingress — VIP 풀 `postgres-vip`(`externalIp` 와 같은 값).
- 104-argocd + `argocd/postgres.yaml` 등록.
- Ansible 노드 선행은 없다 — `local-path` 가 노드 디렉토리(`/opt/local-path-provisioner`, 루트 fs)를 스스로 만든다.

### 첫 설치 (클러스터에 PostgreSQL 이 없을 때 — 손으로 1회)

CD 에 시작 전 검사가 없어 Application 만 등록돼 있으면 첫 merge 의 CD 가 설치까지 한다. 그래도 부트스트랩 SQL·streaming readiness·switchover 를
merge 전에 보려고 neo4j·monitoring 과 같은 절차로 MR 단계에서 손으로 설치했다(흐름은 301-kafka README '첫 설치'). 명령은 저장소 루트 기준이다.

```bash
# 1) MR CI 통과 → Harbor 에 이미지가 있어야 다음으로
TAG=$(sh .gitlab/scripts/postgres-tag.sh data_pipeline/data_layer_postgres)
curl -s -o /dev/null -w '%{http_code}\n' "http://data-layer-harbor:80/api/v2.0/projects/data-layer/repositories/postgres/artifacts/$TAG"   # 200

# 2) Application 등록 — develop 에 아직 차트가 없어 ComparisonError 가 정상
kubectl apply -f Infrastructure-as-Code-Terraform.kubernetes/argocd/postgres.yaml

# 3) 잠시 feature 브랜치를 보게 하고 파라미터 → 첫 sync (initdb → primary → join → replica 가 따라잡으면 Healthy)
argocd app set postgres --revision <feature 브랜치> --helm-set-string imageTag=$TAG
argocd app sync postgres --timeout 900
argocd app wait postgres --health --timeout 900

# 4) merge 전에 develop 으로 되돌린다 — 안 되돌리면 merge 때 브랜치가 지워진 뒤 CD 의 app set 검증이 실패한다
argocd app set postgres --revision develop --validate=false      # develop 엔 아직 차트가 없어 이번만 검증을 끈다

# 5) MR merge → CD 가 같은 매니페스트를 sync 해 파드 재시작 없이 이어받는다
```

2026-10-28 이 절차로 설치했다(MR !35, 시각 UTC — CNPG 이벤트·Argo 컨트롤러 로그).

```text
[첫 설치]  14:44:29 sync ─ VIP .241 할당 ─ 14:44:30 primary(-1) initdb ─ 14:44:57 replica(-2) join ─ 14:45:30 Healthy        (61초)
[리허설]   14:49:02 restartedAt ─ replica(-2) 교체 ─ 14:49:14 switchover 시작 ─ 14:49:16.9 -2 가 primary ─ 14:49:26 옛 primary(-1) 교체 ─ 14:49:40 Healthy   (38초)
[merge CD] 14:58 sync = 리소스 전부 unchanged · 파드 재시작 0 · green 통과
```

- Argo 헬스 전이는 Progressing ↔ Healthy 뿐 — **Degraded 0**(switchover 설계가 실제로 막았다). 쓰기 중단은 약 3초(targetPrimary 14:49:14.1 → 새 primary 14:49:16.9).
  replica 가 Ready(= 스트리밍 따라잡음)가 된 뒤에야 switchover 가 시작됐다. 옛 primary 의 startup probe 실패(500) 이벤트 1건은 강등하는 동안 잠깐 난 것이고 곧 교체됐다.
- 함께 확인한 것: `argocd app diff` 차이 0(role 기본값 명시가 통했다), DB 3·테이블 3(소유자 `data_layer`)·timescaledb 2.29.0·hypertable `data_lineage`,
  streaming replay_lag 2ms, Prometheus `postgres` 잡 2개 up(전체 13), green 을 실제 Argo 출력으로 손 실행해 GREEN.

## 확인

```bash
argocd app get postgres --show-params                                        # Synced / Healthy + imageTag
kubectl -n data-layer get cluster,database                                  # healthy · READY 2 / APPLIED true 2개
kubectl -n data-layer get pods -l cnpg.io/cluster=data-layer-postgres -o wide -L cnpg.io/instanceRole   # s1·s2 에 하나씩
P=$(kubectl -n data-layer get cluster data-layer-postgres -o jsonpath='{.status.currentPrimary}')
kubectl -n data-layer exec $P -c postgres -- psql -U postgres -c "SELECT application_name, state, replay_lag FROM pg_stat_replication;"   # streaming 1줄
kubectl -n data-layer exec $P -c postgres -- psql -U postgres -d data_layer -c '\dt data_pipeline.*'   # collect_job / realtime_source / data_lineage
timeout 3 bash -c '</dev/tcp/192.168.0.241/5432' && echo "VIP .241:5432 열림"

# CD 와 같은 green (저장소 루트에서)
CI_PROJECT_DIR=$PWD GITLAB_SCRIPTS_DIR=$PWD/.gitlab/scripts APP_IMAGE_DIR=$PWD/data_pipeline/data_layer_postgres \
APP_IMAGE_TAG_SCRIPT=postgres-tag.sh ARGOCD_APP=postgres POSTGRES_GREEN_RETRIES=1 sh .gitlab/scripts/postgres-green.sh
```

떠 있는 동안의 감시는 302 가 한다 — 대시보드 `PostgreSQL · CNPG 모니터링`(uid `data-layer-postgres`) + 알림 P1~P6(폴더 `PostgreSQL` → Discord).
판정·대응은 `RUNBOOK.md`, 무엇을 왜 보는지와 알림 시험 기록은 `docs/monitoring/postgres.md`(저장소 루트).

## 일상 운영

```bash
# 계획된 switchover = 롤링 재시작 (replica 교체 → switchover → 옛 primary 교체 — Argo 는 Progressing 만 거친다)
#   kubectl cnpg restart 와 같은 방식 — 이 어노테이션은 git 에 없어 Argo 가 diff 로 보지 않고, 남아 있어도(지워도) 롤링은 없다
kubectl -n data-layer annotate cluster data-layer-postgres kubectl.kubernetes.io/restartedAt="$(date -u +%FT%TZ)" --overwrite
argocd app wait postgres --health --timeout 900

# failover 스모크 테스트 — primary 를 지워 승격을 본다 (Argo 는 "Failing over" = Degraded 로 보인다 → CD 와 겹치지 않게)
kubectl -n data-layer get pods -l cnpg.io/instanceRole=primary
kubectl -n data-layer delete pod <현재 primary>
kubectl -n data-layer get cluster data-layer-postgres -w     # Failing over → healthy 복귀 관찰

# 사람 접속 — 클러스터 밖에서는 VIP, 안에서는 Service DNS
psql "host=192.168.0.241 port=5432 dbname=data_layer user=data_layer"
```

- `instances`·`resources` 변경은 MR → CD 로 안전하다(오퍼레이터가 수렴).
  **`storage.storageClass` 는 첫 설치 후 변경 불가**(PVC 불변) — 바꾸려면 재부트스트랩이다.
- 이미지 변경(Dockerfile) = PostgreSQL/TimescaleDB 업그레이드 — replica 부터 갈고 primary 는 switchover. 확장 버전이 움직이면
  `ALTER EXTENSION timescaledb UPDATE` 를 superuser 로 별도 실행해야 한다.
  FROM 의 **메이저**(16 → 17)를 바꾸면 CNPG 가 오프라인 메이저 업그레이드(pg_upgrade)를 시작한다 → 별도 계획을 세운 뒤에.
- 백업/PITR 은 이 차트 범위 밖이다 — **향후 과제**: CNPG barman 플러그인 + S3 호환 객체 스토리지(301-rustfs) 예약 백업.
  레플리카는 장비 장애만 막지, 잘못된 DELETE 는 두 인스턴스에 그대로 복제된다.
- 장애 판정·대응은 [RUNBOOK.md](RUNBOOK.md).

## values 계약

- `global.*` 은 **이 차트에 없다** — 저장소 루트 `values.common.yaml` 이 유일한 정의처다(Argo 앱의 `valueFiles: ../values.common.yaml`).
  여기서 쓰는 것은 `namespace` · `harborRegistry` · `postgres.*`(clusterName·port·schema·databases) ·
  `secrets.postgresUser` 다.
- **`postgres.*` 가 공통값인 이유**: 300 이 같은 값으로 접속 문자열(`COLLECTOR_DB_*`·`PLATFORM_PG_DSN`·
  `ICEBERG_CATALOG_URI`)을 조립한다. 클러스터 이름 하나에서 `<clusterName>-rw.<ns>.svc.cluster.local` 이
  파생되므로 주소 복사본이 없다.
- 나머지 최상위 키 — 이 차트가 소유한 값(`instances`·`nodeNames`·`storage`·`externalIp`).
  **`imageTag` 는 values.yaml 에 없다** — CD 가 Argo 파라미터로 `<PG 버전>-<디렉토리 해시>` 를 넣는다(`global.imageTag` 를 쓰지 않는다).
- `values.schema.json` 이 필수 키·형식(`imageTag` = `^[0-9]+\.[0-9]+-[0-9a-f]{12}$`)을 렌더 시점에 강제한다.

### 이 차트가 만들지 않는 것

- **Secret `<clusterName>-app-user`** (CNPG 가 role 생성·비밀번호 관리에 쓰는 입력) — 300-data-layer-base 가 만든다.
  인증 정보의 소유자가 그 차트이기 때문이다. 별도 오브젝트인 이유는 CNPG 가 `kubernetes.io/basic-auth` 타입의
  `username`/`password` 키를 요구해서다(공용 `data-layer-secrets` 는 Opaque 라 그대로 못 쓴다).
  값은 같은 `global.secrets` 에서 오므로 두 곳이 어긋날 수 없다.

### 클러스터 밖 값과의 커플링 (바꿀 때 같은 커밋에서 함께)

- `global.postgres.clusterName` → 302-monitoring `prometheus-config.yaml` 의 keep regex
  (`data-layer-postgres-metrics;metrics`)와 304 의 `postgres_host` 가 이 이름에서 나온다.
  302 의 postgres-svc 잡 정규식(`data-layer-postgres-(rw|external)`), Grafana 알림 `postgres.yaml` P6 와
  대시보드 `postgres.json` 의 `service="data-layer-postgres-rw"` 도 같은 이름이다 → 바꾸면 수집 대상이 0 이 되어 P1·P6 가 울린다.
  (300 의 접속 호스트는 복사본이 아니라 같은 값에서 파생된다.)
- `externalIp` → 102-ingress 의 `postgres_vip` (IPAddressPool `postgres-vip`)와 같은 값.
- 차트 경로·이미지 디렉토리 → `argocd/postgres.yaml` 의 `source.path` · `.gitlab/rules.yml` 의 `changes-postgres` ·
  `.gitlab/ci/postgres.yml` 의 `.postgres:image`(cd/postgres.yml 도 이것을 extends 한다).

### 규칙 예외 2건 (문서화된 의도)

1. **오퍼레이터가 클러스터별 ServiceAccount/Role/RoleBinding 을 `data-layer` 에 자동 생성한다** —
   '권한 오브젝트는 300 의 ClusterRoleBinding 하나' 규칙의 예외다. 우리가 만드는 것이 아니라
   오퍼레이터 소유물이고, 지우면 인스턴스가 API 서버를 못 불러 클러스터가 멈춘다.
2. **`enableServiceLinks: false` 를 넣을 수 없다** — 파드 템플릿을 오퍼레이터가 소유한다
   (CNPG 1.30 에 해당 필드 없음, upstream issue #6234). CNPG 엔트리포인트는 Service env 를
   읽지 않아 실피해는 없다.

### 계정 권한 — superuser 를 끊었다

구 Ansible 롤은 `data_layer` 를 SUPERUSER 로 만들었지만, 여기서는 **owner 권한만** 준다
(`managed.roles` 의 `superuser: false`). 3개 DB 전부 이 계정이 owner 라 Airflow `db migrate`·
pyiceberg 자체 DDL·`create_hypertable` 모두 통과하고, superuser 가 필요한 `CREATE EXTENSION` 은
부트스트랩이 미리 해 둔다(`IF NOT EXISTS` 는 NOTICE 로 끝난다). 임시 관리 작업은
`kubectl -n data-layer exec -it <현재 primary> -c postgres -- psql -U postgres` (local peer).

## 주의

- 변경은 MR → merge → CD 가 반영한다 — `helm install/upgrade/uninstall` 을 섞지 않는다(수동은 CD 잡 재실행 또는 `argocd app set/sync`).
- Argo 앱을 지워도 Cluster 는 남는다(`Delete=false`) — 지워지는 건 `kubectl delete cluster data-layer-postgres` 뿐이고,
  그러면 **PVC 까지 지워져 데이터가 사라진다**(local-path reclaim Delete, 백업 없음).
- 이미지와 `postgresql.parameters` 를 한 MR 에서 같이 바꾸지 않는다(switchover 방식이라 웹훅이 거부한다).
- `instances` 를 늘리면 `nodeNames` 도 함께 확보해야 한다(required anti-affinity — 후보 노드가 없으면 Pending).
