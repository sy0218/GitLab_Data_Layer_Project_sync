# 308-spark

**Spark on Kubernetes 의 작업 창구.** Spark 클러스터를 상주시키지 않는다 — workbench 파드 하나가 드라이버 자리이고,
executor 는 잡이 돌 때만 파드로 떴다가 끝나면 사라진다(`spark.master k8s://`, 리소스 관리자는 쿠버네티스 자신 — YARN 없음).
Iceberg 카탈로그는 303-postgres `iceberg_catalog`(JDBC), 데이터 파일은 301-hadoop HDFS — 307 warehouse 컨슈머(pyiceberg)가 쓰는 곳과 같다.
**Argo CD 앱 `spark`** — develop merge 후 GitLab CD 가 배포한다(`helm install/upgrade` 를 쓰지 않는다). 처음부터 Argo 로 설치해(2026-12-30) helm 릴리스 기록이 없다.

```text
kubectl exec (spark-sql · pyspark · spark-submit /opt/spark/jobs/*.py)
   ↓
spark-workbench 파드 = 드라이버 ── K8s API ──▶ executor 파드 ×N (잡 끝나면 삭제)
   ↓                                              ↓
303-postgres iceberg_catalog (JDBC)         301-hadoop hdfs://<nameservice>/warehouse
```

| 오브젝트 | 이름 | 역할 |
|---|---|---|
| Deployment | `spark-workbench` | replicas 1 · `nodeNames` 에 nodeAffinity · `RollingUpdate`(기본값). initContainer `prepare`(설정 생성 + 연결 확인) → 컨테이너 `workbench`(`sleep` 으로 대기) |
| ConfigMap | `spark-defaults` | `spark-defaults.conf` — 이미지·네임스페이스·executor 기본값·Iceberg 카탈로그(전부 global 파생). `checksum/spark-defaults` 로 롤아웃 |
| ConfigMap | `spark-hadoop-config` | `core-site.xml`/`hdfs-site.xml`(HDFS HA) — `prepare` 와 `workbench` 가 마운트한다(드라이버용). `checksum/hadoop-config` 로 롤아웃 |

## 설계 — Argo 로 배포할 때 지킬 것

- **순서 = sync-wave.** ConfigMap 2개(기본 0) → Deployment(1). 파드는 설정을 기동할 때 한 번만 복사하므로 ConfigMap 이 먼저 들어가야 한다.
  ConfigMap 적용이 실패하면 wave 1 로 넘어가지 않아 옛 파드가 그대로 남는다. 앱 단위 wave 는 `"2"`(301 hadoop · 303 postgres · 304-airflow-rsync(1) 다음 — app-of-apps 가 생길 때를 위한 값).
- **Healthy = initContainer `prepare` 통과.** 시작 전에 한 번만 할 일 둘을 본 컨테이너와 나눴다.
  1. 설정 생성 — `spark-defaults` 에 파드마다 다른 값(`spark.driver.host`·`spark.kubernetes.driver.pod.name`)과 DB 계정을 덧붙여 emptyDir `spark-conf` 에 쓴다.
  2. 연결 확인 — `spark-sql --master local[1]` 로 카탈로그 조회(jar · DB 계정 · 303) + `FsShell -test -d /warehouse`(301). executor 는 띄우지 않는다.

  실패하면 죽지 않고 10초마다 다시 시도한다 → 303·301 이 돌아오면 저절로 넘어간다. 600초(진행 기한)를 넘기면 Degraded → CD 실패, 옛 파드는 그대로다.
- **readiness·liveness 프로브가 없다.** `prepare` 가 성공해야 `workbench` 가 시작되므로 '실행 중 = Ready' 다. 확인을 주기적으로 돌리지 않는 이유는 매번 JVM 이 뜨고(약 8초)
  303 이 잠깐 끊긴 것만으로 Degraded 가 되기 때문이다. liveness 는 오탐 한 번에 도는 잡이 죽는다.
- **배포가 도는 잡을 끊지 않는다.** `RollingUpdate` 라 새 파드가 Ready 가 된 뒤 옛 파드가 내려가고, 옛 파드는 preStop 이 `java`(드라이버) 가 끝날 때까지 기다린다(최대 `terminationGracePeriodSeconds` 1800초).
  그동안 `kubectl exec deploy/spark-workbench` 는 새 파드로 간다. 도는 잡이 없으면 바로 끝난다. ⚠ 열어 둔 `pyspark`·`spark-sql` 세션도 java 라 기다리는 대상이다.
- **`workbench` 에 리소스 요청이 있다**(250m / 1536Mi). BestEffort 면 메모리 부족 때 드라이버가 먼저 쫓겨나고 executor 도 같이 죽는다.
- **태그 = `data_pipeline/data_layer_spark` 폴더 해시**(`dir-hash.sh`, 차트 로컬 `imageTag`, 스키마 `^[0-9a-f]{12}$`). 드라이버와 executor 가 같은 `imageTag` 를 쓴다(버전이 어긋나지 않는다).
  `spark_jobs/` 는 hostPath 라 태그에도 `.gitlab/rules.yml` 의 `changes-spark` 에도 없다 → 잡 코드만 바뀐 커밋엔 빌드·배포가 없다.
- **CD 앞뒤 상태 확인(green)·`Delete=false` 없음** — 지킬 쿼럼도 PVC 도 없다. `argocd app wait --health` 가 곧 green.

## 배포 = MR → merge → CD

```bash
# 차트 검증 (IaC 디렉토리 기준) — imageTag 는 스키마 required (^[0-9a-f]{12}$)
TAG=$(sh ../.gitlab/scripts/dir-hash.sh ../data_pipeline/data_layer_spark)
helm lint 308-spark -f values.common.yaml --set-string imageTag=$TAG
helm template spark ./308-spark -f values.common.yaml --set-string imageTag=$TAG | kubectl apply --dry-run=server -f -
```

- MR CI(`.gitlab/ci/spark.yml`) — Hadolint · helm-lint · build(`spark:<폴더 해시>`, 이미 있으면 생략).
- merge CD(`.gitlab/cd/spark.yml`) — Harbor 에 태그 확인(없으면 아무것도 안 바꾸고 중단) → `app set imageTag` → `app sync --revision <merge SHA>` → `app wait --health`.
- `values.common.yaml` 만 바뀐 merge 는 CD 가 안 돈다 → `argocd app sync spark` 로 직접 반영한다.

### 첫 설치 (클러스터에 없을 때 — 손으로 1회)

첫 기동을 merge 전에 보려고 다른 앱과 같은 절차로 MR 단계에서 설치했다. 명령은 저장소 루트 기준이다.

```bash
# 1) MR CI 통과 → Harbor 에 이미지가 있어야 다음으로
TAG=$(sh .gitlab/scripts/dir-hash.sh data_pipeline/data_layer_spark)
curl -s -o /dev/null -w '%{http_code}\n' "http://data-layer-harbor:80/api/v2.0/projects/data-layer/repositories/spark/artifacts/$TAG"   # 200

# 2) Application 등록 — develop 에 아직 차트가 없어 ComparisonError 가 정상 (Argo CLI 가 만료면 argocd relogin --grpc-web)
kubectl apply -f Infrastructure-as-Code-Terraform.kubernetes/argocd/spark.yaml

# 3) 잠시 feature 브랜치를 보게 하고 파라미터 → 첫 sync
argocd app set spark --revision <feature 브랜치> --helm-set-string imageTag=$TAG
argocd app sync spark --timeout 900
argocd app wait spark --health --timeout 900

# 4) executor · HDFS 쓰기는 prepare 가 보지 않는다 → 실제 잡으로 확인
kubectl -n data-layer exec deploy/spark-workbench -- spark-submit /opt/spark/jobs/smoke.py 2>/dev/null | grep rows     # rows = 10

# 5) merge 전에 develop 으로 되돌린다 — 안 되돌리면 merge 때 브랜치가 지워진 뒤 CD 의 app set 검증이 실패한다
argocd app set spark --revision develop --validate=false      # develop 엔 아직 차트가 없어 이번만 검증을 끈다

# 6) MR merge → CD 가 같은 매니페스트를 sync 해 파드 재시작 없이 이어받는다
```

2026-12-30 이 절차로 설치했다(MR !109, 시각 UTC — Argo 이력·파드 상태·GitLab 파이프라인). 같은 MR 에서 차트·Dockerfile·`smoke.py` 를 처음 이 저장소에 커밋했다(전에는 미추적).

```text
[MR CI]     setup 9s · Hadolint 8s · helm-lint 8s · build 25s → Harbor spark:20a888dd9377 (670MiB, 12:10:52)
[첫 설치]   12:13:24 sync(7b4ec72) ConfigMap 2개 → 12:13:26 Deployment ─ prepare 12:13:31~37 (6초) → 12:13:38 Ready · 재시작 0
[smoke]     executor 2개(둘 다 ap) · 쓰기 → 읽기 → PURGE · exitCode 0 · 끝난 뒤 executor 파드 0
[merge CD]  12:24:02 sync(b4498a8, gitlab-ci) ─ 파드 그대로 · 재시작 0 (deploy 잡 14초)
[code-sync] 12:24:25 서버 체크아웃이 spark_jobs 폴더를 지웠다 다시 만듦 → 파드 안 /opt/spark/jobs 가 빈 폴더 → 파드 삭제 1번으로 해결 (아래 '주의')
```

- 확인 실패 경로는 배포 전에 같은 베이스 이미지의 임시 컨테이너로 봤다 — Postgres 가 죽어 있으면 통과하지 않고 재시도, 살아난 뒤 9초에 통과.
- 아직 재지 않은 것 — s1·s2 에서 뜬 executor, 잡이 도는 중의 실제 롤링(preStop 대기는 임시 컨테이너로만 확인).

## 확인

```bash
argocd app get spark --show-params                                          # Synced / Healthy + imageTag
kubectl -n data-layer get deploy,pod -l app=spark-workbench -o wide          # 1/1 · RESTARTS 0 (Init:0/1 이면 prepare 가 확인 중)
kubectl -n data-layer logs deploy/spark-workbench -c prepare | tail -1       # [prepare] OK
kubectl -n data-layer exec deploy/spark-workbench -- ls /opt/spark/jobs      # smoke.py …
```

## 사용

```bash
kubectl -n data-layer exec -it deploy/spark-workbench -- spark-sql                          # SHOW NAMESPACES IN cdm;
kubectl -n data-layer exec -it deploy/spark-workbench -- pyspark
kubectl -n data-layer exec deploy/spark-workbench -- spark-submit /opt/spark/jobs/smoke.py  # 카탈로그·HDFS·executor 를 한 번에 검증
kubectl -n data-layer get pod -l spark-role=executor -w                                     # 잡 도는 동안만 보인다
```

- 잡 코드는 ap 의 `jobs.hostPath`(모노레포 체크아웃 안)에 저장하면 끝(304-airflow-rsync → 다른 노드). 재빌드도 배포도 없다.
- Spark 로그는 stderr, 잡이 `print` 한 결과는 stdout 이다 → 결과만 보려면 `2>/dev/null`.
- executor 크기는 잡마다 덮어쓴다 — `spark-submit --conf spark.executor.instances=4 --conf spark.executor.memory=4g ...`.
- exec 세션이 끊기면 드라이버가 죽고 executor 도 따라 정리된다 — 긴 잡은 `nohup ... &`.
- `smoke.py` 는 테스트 테이블 `cdm.smoke.t` 를 만들어 10건을 쓰고 읽은 뒤 지운다. HDFS 에는 빈 폴더(`/warehouse/smoke/t`)만 남는다.

## values 계약

- `global.*` 은 이 차트에 없다 — 루트 `values.common.yaml` 이 정의처다(`-f values.common.yaml`). 쓰는 것: `namespace` · `harborRegistry` · `nodes` ·
  `hadoop`(nameservice · ports.namenodeRpc · namenode.nodeNames · warehouse) · `postgres`(clusterName · port · databases.icebergCatalog).
- **`imageTag` 는 `global` 이 아니라 차트 로컬**이고 values.yaml 에도 없다 — CD 가 Argo 파라미터로 넣는다(로컬 lint/template 은 위 '배포' 처럼 `--set-string`).
  기본값을 두지 않는 이유: 있으면 CD 가 태그를 못 넣었을 때 옛 태그로 조용히 렌더된다. `global.imageTag` 는 쓰지 않는다(이제 400 만 쓴다).
- **접속 주소는 파생값**: 카탈로그 URI 는 `<clusterName>-rw.<ns>.svc.cluster.local:<port>/<icebergCatalog>`, warehouse 는 `hdfs://<nameservice><warehouse.path>`,
  NameNode 주소는 `global.nodes` 표에서 IP 를 찾는다(`_helpers.tpl`). `nodeNames` 도 같은 표로 실존 검사 — 없는 이름은 렌더가 막는다(아니면 Pending 으로 조용히 멈춘다).
- `catalog`(`cdm`)는 `iceberg_tables.catalog_name` 키다 — `data_pipeline/cdm_consumer_warehouse/iceberg.py` 의 `SqlCatalog("cdm")` 과 **같은 커밋 규칙**. 다르면 서로의 테이블이 안 보인다.
- `jobs.hostPath` 는 304-airflow `repo.hostPath` 아래여야 304-airflow-rsync 가 3노드에 맞춘다(원본은 ap). hostPath `type: Directory` 라 없는 노드에서는 파드가 뜨지 않는다.
- DB 계정은 값에 없다 — 300 이 소유한 Secret `<clusterName>-app-user` 를 `prepare` 만 `secretKeyRef` 로 받아 설정 파일에 쓴다(`SPARK_CONF_DIR=/tmp/spark-conf`). `workbench` 의 env 에는 없지만 그 파일에는 있다.

### 이 차트가 만들지 않는 것

- Spark 클러스터(master/worker) · Spark Operator · YARN — 없다. executor 파드는 드라이버가 K8s API 로 만든다(권한은 300 의 ClusterRoleBinding, 기본 SA).
- Service · Ingress · PVC · hook — 없다.

## 주의

- **Argo 앱이라 `helm install/upgrade/uninstall` 대상이 아니다** — 앱을 지워도(`argocd app delete`) 테이블(303·301)과 노드의 잡 코드는 그대로 남고 창구만 사라진다.
- **`/opt/spark/jobs` 가 비어 보이면 파드를 지워 새로 띄운다**(`kubectl -n data-layer delete pod -l app=spark-workbench`). hostPath 는 기동할 때의 폴더를 붙잡는데,
  ap 의 원본은 git 체크아웃이라 `spark_jobs` 가 없는 커밋으로 옮겼다 돌아오면 git 이 폴더를 지웠다 새로 만든다 → 이름은 같아도 파드는 지워진 옛 폴더를 본다(2026-12-30 첫 merge 때 발생).
- `spark_jobs/` 의 마지막 파일을 지우지 않는다 — git 은 빈 폴더를 저장하지 않아 폴더가 사라지고, `type: Directory` 라 다음에 뜨는 파드가 멈춘다.
- `prepare` 가 확인을 통과하지 못하는 동안에는 새 파드의 `workbench` 에 exec 할 수 없다 → 이유는 `logs -c prepare` 로 본다.
- `spark.kubernetes.driver.pod.name` 이 workbench 파드 이름으로 박혀 있다(executor 의 ownerReference). `--deploy-mode cluster` 로 낼 일이 있으면 그 conf 를 다른 이름으로 덮어써야 한다.
- `spark.kubernetes.hadoop.configMapName` 은 cluster 모드에서만 executor 까지 전달된다(Spark 3.5.9 소스 — client 모드인 이 창구의 executor 파드에는 `spark-hadoop-config` 가 마운트되지 않는다).
  Iceberg 는 드라이버의 Hadoop 설정을 태스크에 실어 보내 문제가 없다(smoke 통과). executor 에서 HDFS 를 직접 여는 코드를 쓰면 이 점을 먼저 본다.
- 이미지는 Spark 3.5 ↔ `iceberg-spark-runtime-3.5_2.12` 한 쌍이다(`data_pipeline/data_layer_spark/Dockerfile`). Spark 를 올리면 jar 도 같이 간다.
- Iceberg 카탈로그 테이블(`iceberg_tables` 등)은 먼저 붙는 쪽이 만든다 — pyiceberg 0.11 과 Spark JdbcCatalog 기본(V0) 스키마가 같아 어느 쪽이 먼저여도 된다.
  `jdbc.schema-version=V1` 은 켜지 말 것(pyiceberg 모델에 없는 컬럼).
