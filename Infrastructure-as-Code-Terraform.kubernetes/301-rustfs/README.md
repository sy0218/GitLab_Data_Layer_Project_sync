# 301-rustfs

RustFS 3노드 클러스터 — 클러스터 내부 전용 S3 오브젝트 스토리지.
**Argo CD 앱 `rustfs`** — develop merge 후 GitLab CD 가 배포한다(`helm install/upgrade` 를 쓰지 않는다). 처음부터 Argo 로 설치해(2026-10-25) helm 릴리스 기록이 없다.

담는 것은 셋이다 — 버킷 `config`(토픽 설정·코드사전·스키마, 305·307 이 읽는다) · `airflow-logs`(304 태스크 로그, 30일 만료) · `harbor-backup`(Harbor 이미지 tar — 아래 'Harbor 이미지 백업').
**데이터 레이크가 아니다** — Iceberg 데이터 파일은 301-hadoop HDFS(`ICEBERG_WAREHOUSE`)에 쓴다. 내용물은 Git 에서 다시 시드할 수 있는 설정, 만료되는 로그, Harbor 에서 다시 뜰 수 있는 이미지 백업이라
재구성 비용이 낮다는 것이 아래 설계(3노드 고정, 풀 단위 증설)의 전제다. 선정 근거는 오브젝트 스토리지 ADR(장애 가용성 우선 — SeaweedFS·Garage 대신).

**장애는 쿠버네티스가 아니라 RustFS 의 erasure coding 으로 막는다** — 301-kafka·301-hadoop·301-elasticsearch 와 같은 원칙(앱이 스스로 복제 → 정적 local PV)이다.
객체를 데이터 2조각 + 패리티 1조각(**EC 2+1**)으로 나눠 노드마다 하나씩 두고, 아무 2조각으로 원본을 복원한다.
1.0.3 소스 기준 드라이브 3개의 규칙은 기본 parity 1 · 쓰기 쿼럼 2 · 잠금 쿼럼 2(3 중 과반) → **노드 1대 장애에도 읽기·쓰기가 이어지고, 2대면 멈춘다.**
공식 문서의 '최소 4대'는 운영 표준(EC 12+4 등)의 권장이지 코드 제한이 아니다.

| 오브젝트 | 이름 | 역할 |
|---|---|---|
| StatefulSet | `rustfs` (파드 `rustfs-0..2`) | 노드당 드라이브 1개 = EC 세트 하나. **파드 네트워크**, `Parallel` + `RollingUpdate`(readiness `/health/ready` 가 게이트) + `minReadySeconds` 30 |
| Service | `rustfs-headless` | 노드끼리 서로를 찾는 고정 DNS(`rustfs-N.rustfs-headless.<ns>.svc.cluster.local`) — `publishNotReadyAddresses: true` |
| Service | `rustfs` | 클라이언트 진입점 ClusterIP 9000 = `global.objstore.endpoint` (Ready 파드로만 보낸다) |
| StorageClass | `rustfs-local` | 프로비저너 없음, `WaitForFirstConsumer`, `Retain` — 정적 local PV 전용. `Delete=false`(Argo 앱을 지워도 남는다) |
| PersistentVolume ×3 | `rustfs-<노드>` | `/data/rustfs` 20Gi — **`claimRef` 로 PVC `data-rustfs-N` 에 미리 묶여** ordinal ↔ `nodeNames[N]` 고정. `Delete=false` |
| Job (PostSync 훅) | `rustfs-buckets` | `global.objstore.buckets` 전부 생성 + ILM 만료(`expireDays`) — 매 sync 마다 돌고, 성공하면 사라진다 |

## 설계

- **노드 3 × 드라이브 1 (스키마가 `nodeNames` 3개로 고정)** — RustFS 는 풀(pool) 단위로만 늘어난다. 기존 풀의 드라이브 수를 바꾸면 기동하지 못하므로
  4대째는 '노드 추가' 가 아니라 새 풀 설계다. 노드당 디렉토리를 둘로 나눠 6드라이브를 만들어도 같은 디스크라 장애 범위는 그대로고 공간만 2배로 든다.
- **파드 네트워크(hostNetwork 아님)** — Kafka·HDFS·ES 는 클라이언트가 '노드가 광고한 주소' 로 다시 붙어서 노드 IP 가 필요했다.
  S3 클라이언트는 Service 하나로만 붙고 노드끼리는 headless DNS 로 찾으므로 노드 포트를 점유하지 않는다(파드 IP 가 바뀌어도 이름은 그대로다).
- **`publishNotReadyAddresses: true`** — 각 노드는 동료를 찾아야 Ready 가 되는데, 기본값이면 DNS 가 Ready 파드만 공개해 3대가 서로를 기다리다 영원히 NotReady 다.
- **`Parallel`** — K8s 안에서는 orchestrated 모드라(`KUBERNETES_SERVICE_HOST` 로 감지) 동료가 다 모일 때까지 기다린다. 한 대씩 띄우면 첫 대가 혼자 기다리다 교착된다.
- **readiness `/health/ready`** = 자기 드라이브 + 공유 잠금 쿼럼 + 쓰기 쿼럼 + IAM. 피어 전체 검사는 기본 꺼짐이라 1대가 죽어도 남은 2대는 Ready 를 유지한다.
  **liveness 는 동료와 무관한 `/health`** 다 — 쿼럼은 동료 상태라, liveness 로 쓰면 동료 장애가 멀쩡한 파드의 재시작으로 번진다(2대가 빠지면 남은 1대까지 재시작 루프).
- **`minReadySeconds: 30`** — 돌아온 노드가 빠진 동안 놓친 쓰기를 MRF 큐(부분 쓰기 기록)로 채우는 시간. Ready 직후에 다음 노드를 내리지 않는다.
- **`limits.memory` 1Gi — 이 저장소의 유일한 limits** — ADR 부하 시험 때 프로세스가 10GB 넘게 컸다. 파드 1개 OOM 은 EC 가 흡수하지만, 노드 메모리가 바닥나면
  같은 노드의 Kafka·etcd 가 흔들린다. RustFS 는 cgroup `memory.max` 를 읽어 메모리 기반 설정을 그 안에 맞춘다.

### env — 기본형 envFrom 이 아닌 이유

서버가 `RUSTFS_*` 접두 env 를 설정으로 해석하므로 공용 ConfigMap 을 통째로 넣지 않고 필요한 것만 적는다(301-neo4j 와 같은 문서화된 예외).

| env | 값 | 이유 |
|---|---|---|
| `RUSTFS_VOLUMES` | `http://rustfs-{0...2}.rustfs-headless.<ns>.svc.cluster.local:9000/data` | 세트를 이루는 드라이브 전부. `{0...N}` 은 RustFS 가 펼친다(N = 노드 수 − 1) |
| `RUSTFS_LOCAL_ENDPOINT_HOST` | `$(POD_NAME).rustfs-headless.<ns>.svc.cluster.local` | 위 목록 중 어느 것이 '나' 인지 — hostname 첫 마디로 추측하는 동작은 호환용이라 명시한다 |
| `RUSTFS_STORAGE_CLASS_STANDARD` | `EC:1` | 드라이브 3개의 기본값과 같지만 '노드 1대 장애 허용' 이라는 의도를 남긴다 |
| `RUSTFS_CONSOLE_ENABLE` | `false` | 내부 전용 — 관리는 파드 안 `mc` |
| `RUSTFS_OBS_LOG_DIRECTORY` | `""` | **빈 값이 핵심** — 지우면 이미지 기본값 `/logs` 파일로 가서 `kubectl logs` 가 빈다 |
| `RUSTFS_ACCESS_KEY` / `RUSTFS_SECRET_KEY` | 공용 Secret 의 `CDM_OBJSTORE_*` (secretKeyRef) | 루트 자격증명 = 클라이언트 자격증명. 규칙(3자·8자 이상)은 300 스키마가 강제한다 |

`command: ["/usr/bin/rustfs"]` 로 이미지 entrypoint 를 우회한다(공식 차트와 같다). 서명 리전은 검사하지 않는다(s3s `expected_region` 미설정) — 304 의 `region_name` us-east-1 은 형식상의 값이다.

이미지는 `data_pipeline/data_layer_rustfs/Dockerfile` — 공식 `rustfs/rustfs:1.0.3` 에 `pgsty/mc` 의 정적 `mc` 를 다단계로 복사한다(`RUN mc --version` 이 빌드 단계에서 실행 가능 여부를 확인).
태그 = 그 디렉토리 해시 12자리 — MR CI 가 빌드하고 CD 가 Argo 파라미터 `imageTag` 로 넣는다(`global.imageTag` 를 쓰지 않는다).

## 배포 = MR → merge → CD

```text
MR    : RustFS:Hadolint · helm-lint · build   (같은 해시 태그가 Harbor 에 있으면 빌드 생략)
merge : RustFS:deploy = rustfs-green.sh → Harbor 태그 확인 → argocd app set imageTag → sync → wait (롤링 + 버킷 Job 까지) → rustfs-green.sh
```

```bash
# 차트 검증 (IaC 디렉토리 기준) — imageTag 는 스키마 required
HASH=$(sh ../.gitlab/scripts/dir-hash.sh ../data_pipeline/data_layer_rustfs)
helm lint 301-rustfs -f values.common.yaml --set-string imageTag=$HASH
helm template rustfs 301-rustfs -f values.common.yaml --set-string imageTag=$HASH | kubectl diff -f -   # 라이브와 대조
```

- `rustfs-green.sh` = 노드별 `/health/ready` 200 + `/minio/health/cluster` 200(쓰기 쿼럼 + 배타 잠금). 노드 주소는 이 차트 렌더의 `RUSTFS_VOLUMES` 에서 펼친다.
  **시작 전 green 이 핵심이다** — 롤링은 1대를 일부러 내리므로, 이미 1대가 빠진 채 시작하면 2대 정지가 된다.
- 렌더 검사 둘: `global.objstore.endpoint` 가 `http://rustfs.<ns>.svc.cluster.local:<ports.api>` 와 다르면 fail, `nodeNames` 가 `global.nodes` 에 없으면 fail.
- 이 차트 경로(`301-rustfs/**`)만 바뀐 MR 도 CD 가 돈다 — 이미지·STS 가 그대로면 파드는 재시작하지 않고 버킷 Job 만 다시 돈다(멱등).

선행
- 노드 디렉토리 `/data/rustfs`(root:root 2770) — Ansible 저장소에서 `bin/start_rustfs_prereq.sh <Ansible 절대경로> all`.
  컨테이너는 uid 10001 + 보조 그룹 0(`fsGroup: 0`)으로 쓴다. `data.path` 는 `group_vars/rustfs.yml` 의 `rustfs_data_dir` 와 같은 커밋 규칙.
- 300-data-layer-base — 네임스페이스 + 공용 Secret `data-layer-secrets` 의 `CDM_OBJSTORE_ACCESS_KEY/SECRET_KEY`.
- 104-argocd + `argocd/rustfs.yaml` 등록.

### 첫 설치 (클러스터에 RustFS 가 없을 때 — 손으로 1회)

CD 의 시작 전 green 이 떠 있는 RustFS 를 요구하므로 빈 클러스터에서는 merge 해도 막힌다 → 첫 설치만 MR 단계에서 손으로 한다.
흐름·주의는 301-kafka README '첫 설치' 와 같고 이미지가 하나다. 명령은 저장소 루트 기준이다.

```bash
# 1) MR CI 통과 → Harbor 에 이미지가 있어야 다음으로 (없이 sync 하면 ImagePullBackOff)
HASH=$(sh .gitlab/scripts/dir-hash.sh data_pipeline/data_layer_rustfs)
curl -s -o /dev/null -w '%{http_code}\n' "http://data-layer-harbor:80/api/v2.0/projects/data-layer/repositories/rustfs/artifacts/$HASH"   # 200

# 2) Application 등록 — develop 에 아직 차트가 없어 ComparisonError 가 정상
kubectl apply -f Infrastructure-as-Code-Terraform.kubernetes/argocd/rustfs.yaml

# 3) 잠시 feature 브랜치를 보게 하고 파라미터 → 첫 sync (3대 동시 기동 → PostSync 버킷 Job)
argocd app set rustfs --revision <feature 브랜치> --helm-set-string imageTag=$HASH
argocd app sync rustfs --timeout 3600

# 4) 아래 '확인' 뒤 300 을 올려 공용 CDM_OBJSTORE_ENDPOINT 가 rustfs 를 가리키게 한다
helm upgrade data-layer-base ./Infrastructure-as-Code-Terraform.kubernetes/300-data-layer-base -f Infrastructure-as-Code-Terraform.kubernetes/values.common.yaml -n default

# 5) merge 전에 develop 으로 되돌린다 — 안 되돌리면 merge 때 브랜치가 지워진 뒤 CD 의 app set 검증이 실패한다
argocd app set rustfs --revision develop --validate=false      # develop 엔 아직 차트가 없어 이번만 검증을 끈다

# 6) MR merge → CD 가 같은 매니페스트를 sync 해 파드 재시작 없이 이어받는다 → 아래 '버킷' 의 config 시드
```

2026-10-25 이 절차로 설치했다 — 3대가 같은 초에 생성돼 12초 만에 모두 Ready, 1대 재시작 리허설(RUNBOOK §2 — rustfs-2 가 빠진 동안 읽기·쓰기 성공,
다시 만들어진 파드는 11초 만에 Ready), merge 뒤 CD 가 파드 재시작 없이 인수, config 시드 12개.

## 확인

```bash
argocd app get rustfs --show-params                                  # Synced / Healthy + 주입된 imageTag
kubectl -n data-layer get pod -l app=rustfs -o wide                  # rustfs-0@ap · rustfs-1@s1 · rustfs-2@s2, 모두 1/1
kubectl -n data-layer get pvc -l app.kubernetes.io/name=rustfs       # data-rustfs-0..2 Bound
kubectl get pv -l app.kubernetes.io/name=rustfs                      # rustfs-ap · rustfs-s1 · rustfs-s2 Bound

# 노드별 Ready + 쓰기 쿼럼 — CD 의 rustfs-green.sh 와 같은 확인 (노드에선 클러스터 DNS 가 안 풀려 파드 안에서, 이미지에 curl 포함)
kubectl -n data-layer exec rustfs-0 -- sh -c 'for i in 0 1 2; do curl -s -o /dev/null -w "rustfs-$i ready %{http_code}\n" http://rustfs-$i.rustfs-headless.data-layer.svc.cluster.local:9000/health/ready; done; curl -s -o /dev/null -w "cluster write %{http_code}\n" http://127.0.0.1:9000/minio/health/cluster'

kubectl -n data-layer logs rustfs-0 --tail=20                        # 내용이 보여야 한다 (비어 있으면 로그가 /logs 파일로 가고 있다)
```

사람이 S3 로 붙을 때는 port-forward 뿐이다(NodePort·Ingress 없음): `kubectl -n data-layer port-forward svc/rustfs 9000:9000` → `http://127.0.0.1:9000`.

## 버킷 (Job 이 만든다 — config 의 내용물 시드만 손으로 한 번)

버킷 이름은 `values.common.yaml` 의 **`global.objstore.buckets`** 가 정본이다(`config` → 300 `CDM_OBJSTORE_BUCKET`, `airflowLogs` → 304 `REMOTE_BASE_LOG_FOLDER` — 같은 global 에서 오므로 어긋날 수 없다).
PostSync 훅 Job `rustfs-buckets` 가 매 sync 마다 그 전부를 `mc mb -p` 로 만들고, ILM 만료는 이 차트의 values `expireDays`(키 = global 키, 현재 `airflowLogs: 30`)로 건다 — global 에 없는 키를 적으면 렌더가 실패한다.
ILM 은 `ilm import`(통째 교체)라 재실행해도 규칙이 쌓이지 않고, `expireDays` 에서 뺀 버킷은 규칙을 지운다. global 에서 버킷을 빼도 Job 은 버킷을 지우지 않는다.
버킷 이름을 바꾸면 새 빈 버킷이 생길 뿐 객체는 옮겨지지 않는다(`config` 는 아래 시드를 다시). 대기 예산: Job 스크립트 420s < `activeDeadlineSeconds` 480 < CD `ARGOCD_WAIT_TIMEOUT` 3600.

`config` 의 내용물(공용 코드사전 `config/_codes.yaml` · 토픽 설정 `config/topics/*.yaml` · Avro `schemas/*.avsc` · DQ 규칙 `schemas/raw/*.schema.json`)은 Job 몫이 아니다.
레포의 `data_pipeline/config/`·`schemas/` 가 시드이고, 버킷 안 키는 레포 상대경로 그대로다(`objstore.py` 의 `TOPIC_CONFIG_PREFIX`·`CODES_KEY`·`RAW_SCHEMA_PREFIX`).
없으면 매퍼는 기동을 거부하고 collector DAG 은 "토픽 설정이 비어있음" 으로 죽는다 — 조용한 빈 설정을 두지 않는 설계다.

```bash
# mc 설정은 쓰기 가능한 /tmp 에 둔다 (이미지 사용자 uid 10001) — 파드가 다시 뜨면 alias 를 다시 만든다
kubectl -n data-layer exec rustfs-0 -- sh -c 'MC_CONFIG_DIR=/tmp/.mc mc alias set local http://127.0.0.1:9000 "$RUSTFS_ACCESS_KEY" "$RUSTFS_SECRET_KEY"'
kubectl -n data-layer exec rustfs-0 -- env MC_CONFIG_DIR=/tmp/.mc mc ls local                       # Job 이 만든 airflow-logs/ · config/

# 시드 — 레포 상대경로를 키로 그대로 쓴다. 파드 디스크를 거치지 않고 mc pipe 로 파일마다 버킷에 흘려 넣는다
cd /data_layer_project/data_pipeline
for f in config/*.yaml config/topics/*.yaml schemas/*.avsc schemas/raw/*.schema.json; do
  kubectl -n data-layer exec -i rustfs-0 -- env MC_CONFIG_DIR=/tmp/.mc mc pipe "local/config/$f" < "$f"
done
kubectl -n data-layer exec rustfs-0 -- env MC_CONFIG_DIR=/tmp/.mc mc ls -r local/config             # config/… · config/topics/… · schemas/… · schemas/raw/… (2026-12-03 토픽별 전환 뒤 19개)
kubectl -n data-layer exec rustfs-0 -- env MC_CONFIG_DIR=/tmp/.mc mc ilm rule ls local/airflow-logs # 만료 30일 규칙 1개
```

- 재실행은 안전하다(`mc pipe` 는 같은 키를 레포 사본으로 덮는다).
  ⚠ UI(DQ 규칙 편집 등)로 버킷을 고친 뒤 다시 시드하면 레포 사본이 이긴다 — 레포에 먼저 반영할 것.

## Harbor 이미지 백업 (`harbor-backup` 버킷)

Harbor 는 s2 한 노드(local-path PVC)에만 있다 — 그 노드·디스크를 잃으면 이미지도 잃는다. RustFS 는 EC 2+1 로 3노드에 나눠 담으므로
Harbor 이미지를 OCI tar 로 여기에 둔다. 업스트림 이미지가 사라져도(2026-10 quay 의 MinIO) 다시 빌드하지 않고 되돌린다.

```bash
# ap 에서 root, 저장소 루트(/data_layer_project) 기준 — ctr(containerd)로 pull·export, 업로드는 파드 안 mc
sh data_pipeline/scripts/harbor_backup.sh backup                      # 지금 파드가 쓰는 Harbor 이미지 전부 (이미 있는 이름:태그 는 건너뜀)
sh data_pipeline/scripts/harbor_backup.sh backup kafka:781e3f00fd47   # 하나만
sh data_pipeline/scripts/harbor_backup.sh list                        # <이름>/<태그>.tar

# 복원 — Harbor 를 다시 설치한 뒤(200-harbor apply). 인자가 없으면 버킷 전부
HARBOR_PASSWORD=<harbor_admin_password> sh data_pipeline/scripts/harbor_backup.sh restore
```

- 대상은 **지금 클러스터 파드가 쓰는 이미지**다 — 배포하지 않은 차트의 이미지는 들어가지 않으므로 새로 배포한 뒤 다시 돌린다.
  태그는 불변이라 같은 이름:태그 는 한 번만 올린다. 만료 없음 — 옛 태그는 쌓이니 지금 파드가 안 쓰는 것만 `mc rm` 으로 사람이 정리한다.
- `mc pipe` 는 rustfs 파드 안에서 돌아 메모리 상한(1Gi)을 서버와 나눠 쓴다 → 기본 파트 528MiB 대신 `--part-size 16MiB`(스크립트 고정).
  2026-10-25 시험(임시 버킷): kafka-exporter 10MiB · schema-registry 1.9GB(30초) — 받은 tar 를 import 한 다이제스트가 Harbor 와 같았고,
  1.9GB 업로드 때 anon 143MiB · OOM 0(cgroup 이 상한에 닿은 것은 회수 가능한 page cache). restore 의 Harbor push 는 아직 돌려 보지 않았다.
- 용량: tar 합계 × 1.5(EC 2+1)를 3노드가 나눠 진다 — 2026-10-25 에 파드가 쓰는 이미지 7개 약 3.7GiB → 노드당 약 1.9GiB.
  PV 의 20Gi 는 표기일 뿐 실제 한도는 노드 파일시스템이다(같은 날 여유 107~346GB).
- ⚠ rustfs 이미지도 Harbor 에서 온다 — Harbor 가 없는 동안에도 떠 있는 파드와 같은 노드 재기동은 노드 캐시(IfNotPresent)로 돌지만,
  노드를 다시 설치해 캐시가 없으면 뜨지 못한다 → Harbor 복원은 RustFS 가 떠 있는 동안 먼저 한다.

## 롤링 재기동 — CD 가 한다

이미지 태그(디렉토리 해시)나 STS 템플릿이 바뀐 merge 는 CD 의 sync 한 번으로 `rustfs-2 → 1 → 0` 한 대씩 재기동된다.

| 시점 | 무엇이 막는가 |
|---|---|
| 시작 전 | CD 잡 `rustfs-green.sh` — 3대 Ready + 쓰기 쿼럼이 아니면 배포 중단 (STS 는 시작 전 상태를 보지 않는다) |
| 내린 동안 | EC 2+1 — 남은 2대가 읽기·쓰기를 잇는다 |
| 새 파드 | readiness `/health/ready` — 자기 드라이브 + 잠금·쓰기 쿼럼 + IAM 이 돼야 Ready |
| 그 뒤 | `minReadySeconds` 30 — Ready 가 30초 유지돼야 다음 파드로 (놓친 쓰기를 MRF 큐가 채우는 시간) |
| 끝난 뒤 | CD 잡 `rustfs-green.sh` 한 번 더 |

새 파드가 Ready 가 되지 않으면 STS 는 그 자리에서 멈춘다(의도 — 다음 노드를 지키려고). CD 는 `ARGOCD_WAIT_TIMEOUT`(3600s)까지 기다린다 → [RUNBOOK.md](RUNBOOK.md) §5.

설정 변경 없이 재기동만 필요하면 green 을 먼저 보고 `rollout restart` 를 쓴다(Argo UI 의 Restart 와 같다 — 같은 RollingUpdate·readiness 게이트를 탄다):

```bash
kubectl -n data-layer exec rustfs-0 -- sh -c 'for i in 0 1 2; do curl -sf -o /dev/null http://rustfs-$i.rustfs-headless.data-layer.svc.cluster.local:9000/health/ready || exit 1; done' \
  && kubectl -n data-layer rollout restart statefulset rustfs
kubectl -n data-layer rollout status statefulset rustfs
```

## 노드 장애

- 노드가 죽으면 그 파드는 옮겨 가지 않는다(PV 가 노드에 못박혀 Pending). 남은 2대가 EC 2+1 로 읽기·쓰기를 잇는다.
- 노드가 돌아오면 파드가 같은 디스크로 다시 붙고, 빠진 동안의 쓰기는 MRF 큐와 백그라운드 heal(1.0.3 기본 켜짐)이 채운다.
- **2대가 동시에 빠지면 쓰기·잠금 쿼럼(2)이 깨져 멈춘다** — 3노드 설계의 한계. 노드가 돌아오면 같은 디스크로 다시 모여 풀린다.
- 1대 재시작 리허설 · 2대 정지 · 디스크 교체 · 노드 교체 절차 → [RUNBOOK.md](RUNBOOK.md)

## 주의

- **helm 을 섞지 않는다** — Argo 가 `helm template` 으로 렌더해 적용하므로 `helm ls` 에 rustfs 릴리스가 없다. 수동 배포는 CD 잡 재실행 또는 `argocd app set/sync`.
- 앱 삭제·재설치 — `argocd app delete rustfs`(기본 연쇄)는 STS·Service 를 지우지만 PV·StorageClass(`Delete=false`)와 PVC(STS 가 만든 것)는 남는다
  → 다시 '첫 설치' 를 하면 같은 디스크에 붙어 데이터가 이어진다. PV 가 `Released` 로 남으면 `claimRef.uid` 만 patch 로 비운다(RUNBOOK §6).
- `nodeNames` 는 3개 고정이다 — 노드를 바꿔 끼우는 것은 RUNBOOK §4(같은 ordinal 을 다른 노드로), 노드 수 변경은 새 풀 설계.
- `podManagementPolicy`·`serviceName` 은 불변 → `kubectl -n data-layer delete sts rustfs --cascade=orphan` 후 다시 sync(CD 재실행 또는 `argocd app sync rustfs`) — 파드는 재기동 없이 입양된다.
- `global.objstore.endpoint` 는 이 차트 Service 이름·`ports.api` 와 같은 커밋으로 바꾼다(어긋나면 렌더 fail). 바꾼 뒤에는 `helm upgrade data-layer-base` + 읽는 워크로드(304·305·307) 재기동.
- `values.common.yaml` 의 `global.objstore` 만 바꾼 MR 은 `.gitlab/rules.yml` 의 rustfs 경로에 안 걸려 CD 가 돌지 않는다 → merge 뒤 green 을 보고 `argocd app sync rustfs` 를 손으로(새 버킷은 Job 이 만든다).
- **자격증명(`global.secrets.objstoreAccessKey/SecretKey`)은 롤링으로 못 바꾼다** — 1.0.3 은 노드 간 RPC 서명 키를 루트 자격증명에서 만든다(`RUSTFS_RPC_SECRET` 이 없을 때).
  섞인 상태에선 새 파드가 동료와 말을 못 해 롤링이 멈춘다 → 3대 동시 재시작(짧은 정지)으로 바꾼다(RUNBOOK §7).
- `resources`(requests 100m/256Mi, limits.memory 1Gi)는 유지한다. OOMKilled 가 보이면 limits 를 올리되 노드 MemAvailable 을 먼저 본다.
