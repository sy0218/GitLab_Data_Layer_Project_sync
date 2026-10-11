# 301-hadoop

HDFS HA 클러스터 — Iceberg 데이터 레이크(`hdfs://<nameservice>/warehouse`)의 저장소. **Argo CD 로 배포한다**(Application `hadoop`).

**장애는 쿠버네티스가 아니라 HDFS 자체 HA 로 막는다** — 301-kafka·301-elasticsearch 와 같은 원칙이다.
hostNetwork(파드 IP = 노드 IP) + 정적 local PV(`hadoop-local`, Retain)로 파드 ↔ 노드 ↔ 디스크를 고정하고,
NameNode Active/Standby(ZKFC 자동 전환) + JournalNode 과반(3 중 2) + ZooKeeper 과반 + 블록 복제(3)로 노드 1대 장애를 넘긴다.

| 오브젝트 | 이름 | 역할 |
|---|---|---|
| StatefulSet | `hadoop-zookeeper` (×3) | HA 상태·Active 선출 쿼럼. 2181/2888/3888/7000 |
| StatefulSet | `hadoop-journalnode` (×3) | NameNode edit log 공유(QJM). 8485/8480 |
| StatefulSet | `hadoop-namenode` (×2, 컨테이너 `namenode` + `zkfc`) | Active/Standby — `nn<ordinal>`, ap·s1. 8020/9870 + ZKFC 8019 |
| StatefulSet | `hadoop-datanode` (×3) | 블록 저장. 9866/9867/9864 |
| ConfigMap | `hadoop-config` | `core-site.xml` · `hdfs-site.xml` — 데몬 넷과 hook Job 이 같은 파일을 읽는다. 파드 템플릿 `checksum/hadoop-config` |
| ConfigMap | `hadoop-zookeeper-config` | `zoo.cfg` — 나눈 이유는 hdfs 설정 변경이 ZooKeeper 재기동으로 번지지 않게. `checksum/zookeeper-config` |
| StorageClass | `hadoop-local` | 프로비저너 없음, `WaitForFirstConsumer`, `Retain` — 정적 local PV 전용 |
| PersistentVolume ×11 | `hadoop-<구성요소>-<노드>` | `/data/hadoop-*` — **`claimRef` 로 PVC `data-hadoop-<구성요소>-N` 에 미리 묶여** ordinal ↔ `global.hadoop.<구성요소>.nodeNames[N]` 고정 |
| Job (PostSync 훅) | `hadoop-dirs` | `/warehouse` 를 `global.hadoop.warehouse.user` 소유로 멱등 생성(+ `hadoop.extraDirs`) |

Service 는 없다 — 클라이언트는 hdfs-site 의 NameNode 주소(노드 IP)로 직접 붙는다. 주소·포트·nameservice 는 전부 `values.common.yaml` 의 `global.hadoop` · `global.nodes` 파생이다(`_helpers.tpl` 의 `nodeIp` · `addrList`).

## 설정

- core-site/hdfs-site/zoo.cfg 는 ConfigMap 을 **subPath 로 파일만** 덮어쓴다 — 디렉토리째 마운트하면 배포본 `log4j.properties`·`logback.xml` 이 가려진다.
- 파드마다 다른 값(`dfs.ha.namenode.id=nn<ordinal>` · `dfs.datanode.hostname=<노드 IP>`)은 ConfigMap 에 두지 않고 기동 명령의 `-D` 로 넘긴다. ZooKeeper `myid` 는 데이터 디렉토리에 기동 스크립트가 쓴다.
- 펜싱은 `shell(/bin/true)` — 이중 Active 의 edit 쓰기는 QJM 의 epoch 가 막는다.
- HDFS 슈퍼유저는 이미지 사용자 `hadoop`(uid 1000). 인증은 simple — `HADOOP_USER_NAME` 이 곧 사용자다(307·308 은 `warehouse`).

## 이미지 · 배포

이미지는 `data_pipeline/data_layer_hadoop/Dockerfile`(Hadoop 3.4.3 + ZooKeeper 3.9.5). **태그는 `global.imageTag` 가 아니라 차트 로컬 `imageTag`** —
MR CI 가 그 디렉토리 해시(12자리)로 빌드·push 하고, develop merge 후 CD 잡(`.gitlab/cd/hadoop.yml`)이 Argo 파라미터로 넣는다.

```
CD 잡: hdfs-green.sh (배포 전) → Harbor 태그 확인 → argocd app set imageTag → sync → wait --health → hdfs-green.sh (배포 후)
```

`.gitlab/scripts/hdfs-green.sh` 는 ZooKeeper(leader 1 + follower) · NameNode HA(Active 1 + Standby) · DataNode 수 · Missing/UnderReplicated 0 ·
세이프모드 off · JournalNode 동기화를 본다 — 주소는 이 차트 ConfigMap 렌더에서 꺼낸다.

```bash
# 검증 (이 디렉토리의 부모 기준) — imageTag 는 required 라 해시를 직접 넣는다
HASH=$(sh ../.gitlab/scripts/dir-hash.sh ../data_pipeline/data_layer_hadoop)
helm lint 301-hadoop -f values.common.yaml --set-string imageTag=$HASH

# 수동 배포가 필요하면 → CD 잡과 같은 3단계 (helm install/upgrade 를 쓰지 않는다)
argocd app set  hadoop --helm-set-string imageTag=$HASH
argocd app sync hadoop
argocd app wait hadoop --health
```

- **`--set-string` 필수** — 스키마가 없어서 `--set` 으로 숫자뿐인 해시를 넣으면 이미지가 `hadoop:%!s(int64=…)` 로 깨진다.
- 선행: 300-data-layer-base, 노드 디렉토리(`bin/start_hadoop_prereq.sh <Ansible 절대경로> all` — `/data/hadoop-*` root:root 2770), 포트는 노드 전체에서 유일(`ss -lnt`).
- 첫 기동은 nn0 이 JournalNode 를 기다렸다 format(`clusterId` `CID-data-layer` — 데이터가 있으면 변경 금지), nn1 은 bootstrapStandby 를 재시도한다(그동안의 에러 로그는 정상).

## 확인

```bash
argocd app get hadoop --show-params                                         # Synced / Healthy + imageTag
kubectl -n data-layer get pod,pvc -l app.kubernetes.io/name=hadoop -o wide  # 11 파드 Running (NameNode 2/2)
kubectl -n data-layer exec hadoop-namenode-0 -c namenode -- hdfs haadmin -getAllServiceState
CI_PROJECT_DIR=.. HDFS_EXPECTED_DN=3 HDFS_GREEN_RETRIES=1 sh ../.gitlab/scripts/hdfs-green.sh   # 이 디렉토리의 부모 기준
```

Web UI: `http://192.168.56.38:9870` · `http://192.168.56.39:9870`.

## 롤링 (설정·이미지 변경 반영)

**`RollingUpdate` + Argo sync-wave** — ZooKeeper(0) → JournalNode(1) → NameNode(2) → DataNode(3) 순서로, 앞 wave 가 Healthy 가 돼야 다음이 시작한다.
STS 안에서는 큰 번호부터 한 대씩 — 클러스터 전체에서 한 번에 1파드만 내려간다. **다음 파드로 넘어가는 기준은 readinessProbe** 다
(JN·NN·DN 은 첫 Ready 뒤 `/tmp/seen-ready` 로 포트만 본다).

| 구성요소 | 다음으로 넘어가는 기준 | 왜 |
|---|---|---|
| ZooKeeper | `srvr` 의 Mode 가 leader/follower | 쿼럼에 다시 합류해야 다음 대를 내려도 과반이 남는다 |
| JournalNode | 자기 `TxnsWritten` > 0 — 0 이면 `hdfs dfsadmin -rollEdits` 로 로그 롤을 한 번 강제 | 재기동한 JN 은 새 segment 전까지 쓰기를 거부하는데 NameNode 는 다음 쓰기 전까지 모른다 → NameNode 쪽 상태만 보면 한가할 때 바로 통과해 다음 JN 에서 과반이 깨지고 Active NameNode 가 죽는다 |
| NameNode | HA 상태(active/standby) + 세이프모드 off | preStop 이 Active 면 `haadmin -failover` 로 상대에게 넘기고, ZKFC preStop 이 넘어갈 때까지(최대 45초) 기다린다 |
| DataNode | NameNode 전부에 RUNNING + 블록 보고 + Active 기준 Missing/UnderReplicated 0 | 내려가 있던 동안 쓴 블록의 사본이 채워져야 다음 대를 내린다 |

`hadoop-dirs` 는 PostSync 훅이라 STS 가 전부 Healthy 가 된 뒤에 돈다 → **`argocd app sync` 가 롤링 전체를 기다린다**
(스크립트 720s < `activeDeadlineSeconds` 900 < CD 의 `ARGOCD_WAIT_TIMEOUT`).

## 노드 장애

- 노드가 죽으면 그 파드는 옮겨 가지 않는다(PV 가 노드에 못박혀 Pending). 남은 NameNode·JN 2대·ZK 2대·DataNode 2대로 서비스를 잇는다.
  Active NameNode 의 노드면 ZKFC 가 Standby 를 승격한다. 노드가 돌아오면 같은 디스크로 다시 붙는다.
- 같은 구성요소 2대가 동시에 죽으면(JN·ZK 과반, NameNode 둘 다) HDFS 가 멈춘다 — 3노드 설계의 한계.

## 주의

- **helm 을 섞지 않는다** — `helm install/upgrade/uninstall` 금지(수동은 위 `argocd app set/sync`). 이관 전 helm 릴리스 기록(`sh.helm.release.v1.hadoop.*`)이
  남아 있어 `helm uninstall` 을 하면 Argo 가 관리하는 오브젝트까지 지운다. `argocd/hadoop.yaml` 을 다시 `kubectl apply` 하면 imageTag 파라미터가 지워진다 → 최근 deploy 잡 Retry.
- PV·StorageClass 는 `argocd.argoproj.io/sync-options: Delete=false` — Argo 앱을 지워도 남는다. PVC(volumeClaimTemplates)도 남는다 →
  **재설치 전에 PVC 를 먼저 지운다**(`kubectl -n data-layer delete pvc -l app.kubernetes.io/name=hadoop` — Retain 이라 디스크 데이터는 그대로).
  PV 가 `Released` 로 남으면 `claimRef.uid` 만 patch 로 비운다(301-kafka README 'PV 재사용'). 완전 초기화는 모든 노드의 `/data/hadoop-*` 를 비운다.
- `podManagementPolicy`·`volumeClaimTemplates` 는 불변 → `kubectl delete sts <이름> --cascade=orphan` 후 다시 sync.
- 라이브에 helm 으로 들어간 필드의 **종류**가 바뀌는 변경(예: probe `tcpSocket` → `exec`)은 Argo(kubectl apply)가 옛 필드를 못 지워
  `may not specify more than 1 handler type` 으로 sync 가 실패한다 — 이관 때 helm upgrade 로 먼저 맞췄다. 같은 일이 생기면 `--cascade=orphan` 후 sync.
- `nodeNames` 증설은 표 뒤에 붙이고 축소는 뒤에서 뺀다 — 그 노드에 디렉토리(Ansible)가 먼저 있어야 한다. NameNode 는 2대 고정(`nn0`/`nn1`, preStop 이 `1 - ORD` 로 상대를 고른다).
  노드 디렉토리 경로와 `dfs.datanode.data.dir.perm=770` 은 Ansible `group_vars/hadoop.yml`(경로 · `hadoop_data_mode: '2770'`)과 같은 커밋.
- `hadoop.dirs: {}` 키는 지우지 말 것(Job 이 `.Values.hadoop.dirs.resources` 를 참조). `extraDirs` 에서 항목을 빼도 HDFS 의 디렉토리는 남는다.
- `resources.requests` 는 주석 처리(BestEffort) — 메모리가 모자라면 values 의 JVM `heap` 부터 조정한다.
