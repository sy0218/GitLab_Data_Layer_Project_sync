# 301-elasticsearch

Elasticsearch 3노드 클러스터 — 클러스터 내부 전용 검색 엔진.
**Argo CD 앱 `elasticsearch`** — develop merge 후 GitLab CD 가 배포한다(`helm install/upgrade` 를 쓰지 않는다).

**장애는 쿠버네티스가 아니라 ES 자체 복제로 막는다** — 301-kafka·301-hadoop 과 같은 원칙이다.
hostNetwork(파드 IP = 노드 IP = publish 주소) + 정적 local PV(`elasticsearch-local`, Retain)로 파드 ↔ 노드 ↔ 디스크를 고정하고,
마스터 과반(3 중 2) + 인덱스 replica(기본 1)로 노드 1대 장애를 넘긴다. Longhorn 을 쓰지 않는 이유 — 복제를 ES 가 이미 하므로
스토리지 복제는 이중이고, 로컬 디스크가 더 빠르다.

| 오브젝트 | 이름 | 역할 |
|---|---|---|
| StatefulSet | `elasticsearch` (파드 `elasticsearch-0..2`) | master+data 3 — **hostNetwork**(9200/9300), `RollingUpdate`(readiness = green 이 게이트) |
| StorageClass | `elasticsearch-local` | 프로비저너 없음, `WaitForFirstConsumer`, `Retain` — 정적 local PV 전용. `Delete=false`(Argo 앱을 지워도 남는다) |
| PersistentVolume ×N | `elasticsearch-<노드>` | `/data/elasticsearch` 20Gi — **`claimRef` 로 PVC `data-elasticsearch-N` 에 미리 묶여** ordinal ↔ `nodeNames[N]` 고정. `Delete=false` |
| Service | `elasticsearch` | ClusterIP 9200 — 파드 안 소비자의 고정 진입점(엔드포인트 = 준비된 노드 IP). transport 는 노드 IP 직결이라 없다 |

설정 파일이 없다 — 점(.) 이름 env 가 곧 ES 설정이다. `discovery.seed_hosts` 는 values `nodeNames` → `global.nodes` IP 파생(`_helpers.tpl`,
표에 없는 이름은 렌더 실패), `node.name` = 파드 이름, `network.publish_host` = 노드 IP. 보안(xpack.security)은 꺼서 HTTP 평문이다 —
켜면 TLS·비밀번호 부트스트랩이 따라와 소비자 전부가 인증서를 들어야 한다.

이미지는 `data_pipeline/data_layer_elasticsearch/Dockerfile`(`elasticsearch:9.5.3` 재호스팅, `FROM` 한 줄).
태그 = 그 디렉토리 해시 12자리 — MR CI 가 빌드하고 CD 가 Argo 파라미터 `imageTag` 로 넣는다(`global.imageTag` 를 쓰지 않는다).

## 배포 = MR → merge → CD

```text
MR    : Elasticsearch:Hadolint · helm-lint · build   (같은 해시 태그가 Harbor 에 있으면 빌드 생략)
merge : Elasticsearch:deploy = green 확인 → Harbor 태그 확인 → argocd app set imageTag → sync → wait (롤링 완료까지)
```

```bash
# 차트 검증 (IaC 디렉토리 기준) — imageTag 는 스키마 required
HASH=$(sh ../.gitlab/scripts/dir-hash.sh ../data_pipeline/data_layer_elasticsearch)
helm lint 301-elasticsearch -f values.common.yaml --set-string imageTag=$HASH
helm template elasticsearch 301-elasticsearch -f values.common.yaml --set-string imageTag=$HASH | kubectl diff -f -   # 라이브와 대조
```

선행
- 노드 디렉토리 `/data/elasticsearch`(root:root 2770) — Ansible 저장소에서 `bin/start_elasticsearch_prereq.sh <Ansible 절대경로> all`
- 300-data-layer-base(네임스페이스) · 104-argocd + `argocd/elasticsearch.yaml` 등록
- 9200/9300 은 노드 전체에서 유일(`ss -lnt`). `vm.max_map_count` ≥ 262144(Ubuntu 24.04 기본 1048576 — 미달이면 부트스트랩 검사로 기동 거부)
- ES 가 없는 새 클러스터는 CD 의 '시작 전 green' 이 막는다 → 처음 한 번만 손으로:
  Harbor 에 `elasticsearch:<해시>` 확인 → `argocd app set elasticsearch --helm-set-string imageTag=$HASH` → `argocd app sync elasticsearch`
  (흐름·주의는 301-kafka README '첫 설치' 와 같다)

## 확인

```bash
argocd app get elasticsearch --show-params                    # Synced / Healthy + 주입된 imageTag
kubectl -n data-layer get pod,pv,pvc -l app.kubernetes.io/name=elasticsearch -o wide
curl -s '192.168.56.38:9200/_cluster/health?pretty'           # status green, number_of_nodes 3
curl -s '192.168.56.38:9200/_cat/nodes?v'                     # 셋 다 보이고 master(*) 는 하나
```

## 롤링 재기동 — CD 가 한다

설정·이미지가 바뀐 MR 을 merge 하면 CD 의 sync 만으로 `elasticsearch-2 → 1 → 0` 한 대씩 재기동된다.

| 시점 | 무엇이 막는가 |
|---|---|
| 시작 전 | CD 잡 — green 이 아니면 배포 중단 (STS 는 시작 전 상태를 보지 않는다) |
| 내릴 때 | preStop — 샤드 할당을 `primaries` 로 막고 `_flush` → 내려간 동안 replica 를 다른 노드로 재복사하지 않는다 |
| 새 파드 | readiness — 할당을 풀고 클러스터가 **green** 이 돼야 Ready → 그때서야 다음 파드 |
| 그 뒤 | 첫 green 을 본 파드는 yellow 까지 Ready 유지(`/tmp/seen-green`) — 다른 노드 장애로 전부 NotReady 가 되지 않게 |

- `terminationGracePeriodSeconds`(180) > preStop(curl 30 + 60초).
- 새 파드가 green 을 못 만들면 STS 가 그 자리에서 멈춘다(의도 — 다음 노드를 지키려고). CD 는 `ARGOCD_WAIT_TIMEOUT`(3600s)까지 기다린다.
  원인 확인: `curl -s '192.168.56.38:9200/_cluster/allocation/explain?pretty'` · `curl -s '192.168.56.38:9200/_cat/shards?v' | grep -v STARTED`

## 노드 장애

- 노드가 죽으면 그 파드는 옮겨 가지 않는다(PV 가 노드에 못박혀 Pending). 남은 2대가 마스터 과반을 유지하고 replica 가 primary 로
  승격해 서비스를 잇는다 — 상태는 yellow. 노드가 돌아오면 파드가 같은 디스크로 다시 붙고 green 이 된다.
- 2대가 동시에 죽으면 과반이 깨져 마스터 선출·쓰기가 멈춘다 — 3노드 설계의 한계.
- 인덱스 `number_of_replicas` 는 기본 1 을 유지한다 — 0 이면 노드 1대 장애가 곧 데이터 유실이다.

## 주의

- **helm 을 섞지 않는다** — 이관 전 helm 릴리스 기록(`helm ls` 의 `elasticsearch`)이 남아 있어, `helm uninstall` 하면 Argo 가 관리하는 오브젝트까지 지운다.
- 앱 삭제·재설치 — `argocd app delete elasticsearch` 는 STS·Service 를 지우지만 PV·StorageClass(`Delete=false`)와 PVC(STS 가 만든 것)는 남는다
  → 다시 sync 하면 같은 디스크에 붙는다. PV 가 `Released` 로 남으면 `claimRef.uid` 만 patch 로 비운다(301-kafka README 'PV 재사용').
- `nodeNames` 증설은 표 뒤에 붙이고 축소는 뒤에서 뺀다 — 그 노드에 디렉토리(Ansible)가 먼저 있어야 한다.
  `data.path` 는 Ansible `group_vars/elasticsearch.yml` 의 `elasticsearch_data_dir` 와 같은 커밋 규칙.
- `podManagementPolicy`·`serviceName` 은 불변 → `kubectl -n data-layer delete sts elasticsearch --cascade=orphan` 후 다시 sync
  (CD 재실행 또는 `argocd app sync elasticsearch`) — 파드는 재기동 없이 입양된다.
- `resources.requests`(250m / 1536Mi × 3)는 유지한다. 힙(values `heap`)을 올리면 같이 올린다 — limits 는 두지 않는다.
