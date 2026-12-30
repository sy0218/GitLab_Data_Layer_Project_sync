# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 저장소 개요

kubeadm 3노드 랩 클러스터 위에 **플랫폼은 Terraform 스택, 워크로드는 Helm 차트**로 쌓는 IaC 저장소.
클러스터: ap=192.168.56.38(control-plane) · s1=192.168.56.39 · s2=192.168.56.40 — k8s v1.34.4, containerd 2.2.1, Cilium 1.20.1(kube-proxy 대체, host-only NIC eth1).
도구 핀: Terraform 1.15.8 / Helm 3.19.0 / Argo CD v3.5.4(차트 argo-cd 10.10.1) / 프로바이더 kubernetes 2.38.0 · helm 3.2.0 · harbor 3.10.21 · time 0.14.2. 노드 정본은 Ansible `host.yml` 의 `ansible_host`.

- **Terraform 은 100~200 여섯 스택뿐**(100-base · 101-metallb · 102-ingress · 103-cnpg · 104-argocd · 200-harbor). **300 이후는 전부 Helm 차트** 15개
  (300 · 301-elasticsearch/hadoop/kafka/rustfs/neo4j · 302 · 303 · 304-airflow · 304-airflow-rsync · 305 · 306 · 307 · 308-spark · 400).
- **배포 경로는 둘** — 기본은 사람이 `helm install/upgrade`. `argocd/<앱>.yaml` 에 Application 이 있는 차트(**현재 301-elasticsearch · 301-hadoop · 301-kafka · 301-rustfs · 301-neo4j · 302-monitoring · 303-postgres · 304-airflow · 304-airflow-rsync · 305-api · 306-cdc · 307-pipeline · 308-spark**)만 Argo CD 가 배포하고, sync 는 develop merge 후 GitLab CD 잡이 건다(아래 'Argo CD').
- 이 디렉토리는 GitLab 모노레포 `gitlab.com/sw444149/data_layer_project`(기본 브랜치 `develop`)의 하위 디렉토리다. CI/CD 정의는 저장소 루트 `.gitlab-ci.yml` · `.gitlab/`(`ci/` · `cd/` · `scripts/` · `rules.yml`).
- 이미지(`build_and_push.sh` 의 27종 — 단 Argo 앱 이미지 — elasticsearch·hadoop·kafka 4종(kafka·schema-registry·kafka-ui·kafka-exporter)·rustfs·neo4j·monitoring 4종(alloy·prometheus·grafana·statsd-exporter)·postgres·airflow·rsync·api·kafka-connect·pipeline 6종(cdm-mapper·cdm-consumer-rdb/graph/warehouse·cdm-lineage-consumer·tcp-socket-collector)·spark — 은 MR CI 가 디렉토리 해시 태그로 따로 빌드, postgres 만 `<PG 버전>-<해시>`, airflow 는 빌드 입력 3파일만의 해시, api 는 Dockerfile 이 COPY 하는 입력만의 해시 — 빌드 컨텍스트가 `data_pipeline` 전체라서, kafka-connect 는 Dockerfile 하나만의 해시 — 폴더에 커넥터 JSON 이 같이 있어서, pipeline 6종은 이미지마다 Dockerfile 이 COPY 하는 입력만의 해시 — 공용 모듈을 나눠 쓰고 컨텍스트가 `data_pipeline` 전체라서)와 값 원천 문서(`.env` · `data_layer_airflow/airflow.env`)는 같은 모노레포의 `data_pipeline/`(서버 체크아웃 `/data_layer_project/data_pipeline`) 소유. 매니페스트·env 조립은 이 저장소 몫.
  노드 선행작업(디렉토리·hosts·containerd 레지스트리 신뢰·Longhorn OS 준비·inotify 한도)은 같은 모노레포의 `Infrastructure-as-Code-Ansible/`(`/data_layer_project/Infrastructure-as-Code-Ansible` — 2026-10-27 이관, 옛 `/project/...`·GitHub 는 보관용) 담당.
- **공통값의 단일 출처는 루트 `values.common.yaml` 의 `global.*`** — `namespace` `harborRegistry`(`data-layer-harbor:80`) `imageTag`(`v0.1.0`) `ingressClassName` `nodes` `kafka` `hadoop` `alloy` `prometheus` `statsd` `airflow`
  `postgres` `objstore` `neo4jBoltUri` `hosts` `ingressVip` `env` `secrets`. 차트 values.yaml 에는 `global` 이 없고 **모든 helm 명령에 `-f values.common.yaml`** 을 붙인다(300 만 `-f values.common.secret.yaml` 도 — 아래 '시크릿')
  (안 주면 `values.schema.json` 이 렌더 전에 막는다 — 스키마가 없는 301-hadoop 만 `nil pointer evaluating ... .hadoop` 으로 죽는다).
- 스토어 위치: **Kafka = 301-kafka**(STS, hostNetwork, 오퍼레이터 없음) · **HDFS = 301-hadoop**(HA, hostNetwork — Iceberg 데이터 레이크 `/warehouse`) · **오브젝트 스토리지 = 301-rustfs**(RustFS STS 3 · EC 2+1, ClusterIP `rustfs`, 버킷 `config`·`airflow-logs`·`harbor-backup`)
  · **Neo4j = 301-neo4j**(ClusterIP, `global.neo4jBoltUri`=`bolt://neo4j.data-layer.svc.cluster.local:7687`) · **Elasticsearch = 301-elasticsearch**(STS, hostNetwork — 소비자 없음) · **PostgreSQL = 103-cnpg + 303-postgres**(CNPG)
  · **Spark = 308-spark**(작업 창구 파드 하나, 클러스터 없음). 전부 K8s 안이다.
- 파이프라인은 300 의 공용 ConfigMap `data-layer-env` 로 붙는데 **접속 주소는 값이 아니라 파생값**이다 — `KAFKA_BOOTSTRAP`(`global.kafka.brokers` × `ports.client` 노드 IP 목록 — 브로커는 Service 가 없다) ·
  `KAFKA_BOOTSTRAP_PLAINTEXT` · `SCHEMA_REGISTRY_URL` · `KAFKA_CONNECT_URL` · `AIRFLOW_API_URL`(`airflow-apiserver` + `global.airflow.apiserverPort` — 엔진 장애 보고) · `COLLECTOR_DB_HOST`/`PLATFORM_PG_DSN`(`global.postgres.clusterName` → CNPG `-rw` FQDN) · `CDM_OBJSTORE_ENDPOINT/BUCKET`(`objstore.endpoint`·`objstore.buckets.config`) ·
  `ICEBERG_WAREHOUSE`(`hdfs://<nameservice>/warehouse`)·`ICEBERG_CATALOG_URI/DB_NAME` · `PLATFORM_NEO4J_URI` · `KAFKA_UI_URL`·`AIRFLOW_UI_URL`·`GRAFANA_URL`. 주소 문자열을 values 에 복사하지 않는다.
  주소가 아닌 값 키(토픽 이름·튠 노브·버킷 안 오브젝트 경로 등 59개)는 `global.env` 에 키 이름 그대로 둔다 — 300 템플릿에 값을 적지 않는다(아래 'Helm 차트 규약').
- **설정 ConfigMap 은 그것을 읽는 차트가 소유한다** — 301-hadoop `hadoop-config`·`hadoop-zookeeper-config`, 301-kafka `kafka-config`·`kafka-jmx-exporter`, 302 `alloy-config`·`prometheus-config`·`grafana-datasource`, 304 `airflow-pod-template`, 304-airflow-rsync `airflow-rsync-script`,
  307 `hdfs-client-config`, 308 `spark-defaults`·`spark-hadoop-config`. 300 은 공용 `data-layer-env`·Secret 만 소유한다. **301-elasticsearch·308-spark 는 공용 ConfigMap/Secret 을 아예 읽지 않는다.**

## 스택: 번호 디렉토리 = 독립 스택 (번호 = 적용 순서, 제거는 역순, 같은 301 끼리는 순서 무관)

### 플랫폼 — Terraform (100~200, 각자 state)

- `100-base` — local-path-provisioner 0.0.37(**기본 StorageClass**) + Longhorn 1.11.3(복제 2, `/data/longhorn`). `longhorn` 을 쓰는 것은 노드를 옮겨 다니는 단일 인스턴스(301-neo4j · 302 prometheus/grafana)뿐.
  `local-path` 는 200-harbor(PVC 5개) · 303(복제는 CNPG 가) · 400. 301-kafka/hadoop/elasticsearch/rustfs 는 프로비저너 없는 자기 StorageClass + 정적 local PV.
  **`nodeDownPodDeletionPolicy: delete-both-statefulset-and-deployment-pod`** 는 301-neo4j·302 노드 장애 페일오버의 전제라 지우지 말 것. 노드 OS 선행은 Ansible `longhorn_prereq`.
- `101-metallb` — MetalLB 0.16.1 차트만. **VIP 풀은 갖지 않는다**(`IPAddressPool`/`L2Advertisement` 는 이 차트가 만드는 CRD 라 같은 스택에 두면 첫 `plan` 이 타입을 못 찾는다). ⚠ `frrk8s.enabled = false` 필수(기본 `true` 면 노드마다 FRR 컨테이너).
- `102-ingress` — VIP 풀 둘(`ingress-vip` .240 · `postgres-vip` .241, /32 + `autoAssign: false` + L2Advertisement) + ingress-nginx 4.15.1(replicaCount `ingress_replicas`(1), `externalTrafficPolicy: Local`).
  **VIP 후보 = LAN 노드 라벨 `data-layer.io/lan=true`** — `kubernetes_labels` 가 `lan_nodes`(지금 `["ap"]`, 빈 목록은 validation 이 막는다)마다 붙이고, L2Advertisement nodeSelector(+ `interfaces` = `lan_interface` eth0)와 ingress-nginx nodeSelector 가 같은 라벨을 본다(ETP=Local 이라 ingress 파드가 있는 LAN 노드만 .240 을 받는다).
  s1·s2 는 ap 위 VM 이라 LAN NIC 가 없다 → dev 는 VIP 넘김 없음. 운영은 `lan_nodes` 를 늘리고 `ingress_replicas` ≥ 2 + 노드 분산(anti-affinity) — 노드를 추가하면 해시 순서상 그 노드가 1등인 VIP 가 옮겨간다(고정 없음).
  **101 apply 후에만 plan 통과.** `helm_release` 와 L2Advertisement 는 라벨에, `helm_release` 는 CR 두 개에도 `depends_on`(라벨보다 먼저 바뀌면 후보 0대 → VIP 철회 / 풀이 없으면 EXTERNAL-IP 를 영영 못 받아 timeout). VIP 요청은 `metallb.io/loadBalancerIPs` 어노테이션. Ingress 오브젝트는 각 앱 차트 소유.
  `kubernetes_manifest` + `templatefile` 을 쓰는 곳은 이 스택(MetalLB CR)뿐.
- `103-cnpg` — CloudNativePG **오퍼레이터+CRD 만**(차트 0.29.0 = 오퍼레이터 1.30.0, ns `cnpg-system`). Cluster/Database CR 은 303 소유 → "103 apply 후에만 303 첫 sync 가능"(`helm template` 은 CRD 를 검증하지 않는다).
  오퍼레이터 이미지는 차트 기본(ghcr.io) — Harbor 대상이 아니다. PodMonitor/Grafana 대시보드는 꺼 둔다(302 는 hand-rolled Prometheus, CRD 없음).
- `104-argocd` — Argo CD **설치만**(argo-cd 10.10.1 = v3.5.4, ns `argocd`). Application 은 `argocd/` 소유(아래 'Argo CD'). 프로바이더 helm + time. 이미지는 차트 기본(외부) — Harbor 대상이 아니다(103 과 같다).
  클러스터 전체가 HTTP 라 `server.insecure` + `configs.cm.url` 을 `http://` 로 명시, UI 는 차트가 만드는 Ingress(`argocd_host` = `data-layer-argocd`, `ingressClassName` 은 `nginx` 하드코딩) — 200 과 함께 '노출은 앱 차트 소유' 규약의 예외. dex·notifications 끔(SSO 없음, 알림은 GitLab).
  CD 계정 `gitlab-ci` = `apiKey` 만(UI 로그인 불가), RBAC `get`·`sync`·`update`(`update` 는 `argocd app set` 파라미터 주입용, `delete` 없음). 토큰은 GitLab CI/CD 변수 `ARGOCD_AUTH_TOKEN`(저장소에 없다), 서버 주소·옵션은 `.gitlab-ci.yml` `ARGOCD_SERVER`/`ARGOCD_OPTS`(`--grpc-web --plaintext`).
  `time_static.argocd_admin_pw` → `argocdServerAdminPasswordMtime` 을 해시가 바뀔 때만 갱신(비우면 차트가 렌더 시각을 넣어 upgrade 마다 admin 세션이 끊긴다). Application 용 health 커스터마이즈는 app-of-apps 의 sync-wave 가 앞 앱 Healthy 를 기다리게 하려는 것(루트 앱은 아직 없다).
  `terraform_data.argocd_cli` 가 실행 머신 `/usr/local/bin/argocd` 에 서버와 같은 버전(`app_version`) CLI 를 받는다(curl·GitHub 접근 필요, 차트 버전이 바뀔 때만 — 지웠으면 `apply -replace=terraform_data.argocd_cli`).
  ⚠ admin 비밀번호 bcrypt 해시(`argocd_admin_password_hash`, sensitive)가 `terraform.tfvars`(커밋 대상)에 있다 — '시크릿은 `secrets.auto.tfvars`' 규칙과 어긋난 채 미결.
- `200-harbor` — goharbor 차트 1.18.4(Harbor 2.14, HTTP). `expose.type: ingress` — Service·Ingress 를 차트가 만들고 push 필수 어노테이션 넷(`proxy-body-size: "0"` · `proxy-request-buffering: "off"` · `proxy-read/send-timeout` 600 · `ssl-redirect: "false"`)을 values 에 둔다
  ("노출은 앱 차트 소유" 규약의 예외 — 104 와 둘). 프로바이더 둘(helm · harbor — `data-layer` 프로젝트 public). `externalURL`(`http://data-layer-harbor`)은 접속 주소와 일치해야 push 가 된다.
  컴포넌트 7개 전부 `harbor_node_name`(**s2**) 에 nodeSelector(PVC 5개가 local-path 라 어차피 노드 고정, 약 41Gi). `terraform_data.core_probe_relax` 가 apply 뒤 `kubectl patch` 로 core probe 완화(실행 머신에 kubectl 필요, revision 마다 재실행).
  `secrets.auto.tfvars`(`harbor_admin_password`)를 쓰는 유일한 스택 — Ansible `buildkit_registry_password` 와 같아야 한다.
  **이미지 백업은 RustFS `harbor-backup` 버킷의 OCI tar** — `data_pipeline/scripts/harbor_backup.sh backup`(ap 에서 수동, ctr 로 pull·export → 파드 안 `mc pipe`; 지금 파드가 쓰는 Harbor 이미지만, 같은 이름:태그 는 건너뜀) / `restore`(`HARBOR_PASSWORD`, push 는 미실행).
  업로드 파트는 `--part-size 16MiB` 고정 — mc 기본 528MiB 파트는 rustfs 파드 안 메모리(limits 1Gi)에 쌓인다. RustFS 이미지도 Harbor 에서 오므로 Harbor 복원은 RustFS 가 떠 있는 동안.

### 워크로드 — Helm 차트 (300 이후, 릴리스 네임스페이스 `data-layer`)

- `300-data-layer-base` — **ns `data-layer` + ConfigMap `data-layer-env`(78키) + Secret `data-layer-secrets`(Opaque 11키 — Discord 웹훅 `DISCORD_WEBHOOK_URL` · 장애 보고 계정 `FAILURE_REPORT_USERNAME/PASSWORD` 포함) + Secret `<clusterName>-app-user`(basic-auth, `cnpg.io/reload`) + ClusterRoleBinding `data-layer-default-admin` 의 소유자.**
  워크로드·이미지·values.yaml 없음(전부 `global`). ConfigMap 78키 = `global.env` 59키(`range` 로 키 이름 그대로) + global 원본에서 조립·참조하는 19키, Secret 은 `global.secrets`(300 만 읽는 6개는 저장소 밖 `values.common.secret.yaml` — 아래 '시크릿'). `_helpers.tpl` 6종(`svcSuffix` · `kafkaBootstrap` · `kafkaBootstrapPlaintext` · `postgresHost` · `postgresDsn` · `icebergCatalogUri`).
  ⚠ release 는 **`-n default`**(`data-layer` 는 이 차트가 만든다 — `--create-namespace` 는 "already exists" 충돌). ⚠ `helm uninstall` = **네임스페이스째 삭제**. 값 변경 후 소비 워크로드 재기동은 사람이(다른 릴리스라 checksum 없음).
- `301-hadoop` — **Argo CD 로 배포**(Application `hadoop` — helm 으로 install/upgrade 하지 않는다). HDFS HA: ZooKeeper ×3 · JournalNode ×3 · NameNode ×2(+ZKFC) · DataNode ×3 = STS 4종이 `templates/hadoop-statefulset.yaml` 한 파일. hostNetwork(Service 없음) + 정적 local PV `hadoop-local` 11개(`claimRef` 로 ordinal ↔ `global.hadoop.<구성요소>.nodeNames[N]` 고정, NameNode 는 ap·s1).
  `Parallel` + **`RollingUpdate`** + Argo sync-wave ZooKeeper(0) → JournalNode(1) → NameNode(2) → DataNode(3) = 클러스터 전체에서 한 번에 1파드. **readiness 가 롤링 게이트**(JN·NN·DN 은 첫 Ready 뒤 `/tmp/seen-ready` 로 포트만): ZK = `srvr` Mode leader/follower · JN = 자기 `TxnsWritten` > 0(0 이면 `dfsadmin -rollEdits` 강제 — 재기동한 JN 은 새 segment 전까지 쓰기를 거부하는데 NameNode 쪽 상태만 보면 한가할 때 바로 통과해 다음 JN 에서 과반이 깨진다) · NN = HA 상태 + 세이프모드 off(preStop: Active 면 `haadmin -failover`, ZKFC preStop 이 넘어갈 때까지 대기) · DN = NameNode 전부 RUNNING + 블록 보고 + Missing/UnderReplicated 0.
  ConfigMap 2종 `hadoop-config`(core-site·hdfs-site — 데몬과 hook Job 공용) · `hadoop-zookeeper-config`(zoo.cfg)를 **subPath** 로 파일만 덮어쓴다(배포본 log4j/logback 유지) + `checksum/hadoop-config`·`checksum/zookeeper-config`. 파드별 값(`dfs.ha.namenode.id` · `dfs.datanode.hostname`)은 기동 명령의 `-D`. `_helpers.tpl` 2종(`nodeIp` · `addrList`). PV·StorageClass 는 `argocd.argoproj.io/sync-options: Delete=false`.
  **`imageTag` 는 차트 로컬 값**(values.yaml 에 없음, 템플릿 `required` — 스키마가 없어 `--set-string` 필수: `--set` 으로 숫자뿐인 해시를 넣으면 `hadoop:%!s(int64=…)`). `data_pipeline/data_layer_hadoop` 디렉토리 해시를 CD 가 Argo 파라미터로 넣고, CD 잡은 배포 앞뒤로 `.gitlab/scripts/hdfs-green.sh`(ZK·HA·DN·블록·세이프모드·JN — 주소는 ConfigMap 렌더에서).
  노드 디렉토리 `/data/hadoop-*` 는 Ansible `hadoop_prereq` 가 root:root **2770**(s2 의 namenode 디렉토리는 의도적으로 빈 채) — 차트의 `dfs.datanode.data.dir.perm=770` 과 한 쌍. `clusterId`(`CID-data-layer`)는 데이터가 있으면 변경 금지.
  hook Job `hadoop-dirs` 가 `/warehouse` 를 `global.hadoop.warehouse.user` 소유로 멱등 생성 — Argo 에선 **PostSync**(STS 전부 Healthy 뒤)라 `argocd app sync` 가 롤링 전체를 기다린다(720s < 900 < `ARGOCD_WAIT_TIMEOUT`). 추가 경로는 `hadoop.extraDirs`, `hadoop.dirs: {}` 키는 지우지 말 것(Job 이 참조).
  소비자는 307 warehouse 컨슈머(libhdfs)와 308-spark. `resources.requests` 주석 처리. NOTES.txt · values.schema.json 없음(README 있음). ⚠ 지워도 PVC 는 남는다 → 재설치 전 삭제.
- `301-kafka` — **Argo CD 로 배포**(Application `kafka` — helm 으로 install/upgrade 하지 않고, 처음부터 Argo 로 설치해 helm 릴리스 기록도 없다). STS `kafka` + schema-registry · kafka-ui(Ingress `global.hosts.kafkaUi`) · kafka-exporter. **오퍼레이터 없음**(Strimzi 는 hostNetwork 미지원). 장애는 Kafka 복제(RF 3)로 — hostNetwork(광고 주소 = 노드 IP) + 정적 local PV `kafka-local`(data 10Gi + metadata 2Gi).
  **브로커 ID = ordinal = `global.kafka.brokers` 인덱스**, `claimRef` 로 kafka-N 은 brokers[N] 에만. 앞 `controllers`(3)개가 controller+broker 겸용(정적 쿼럼) → 증설은 표 뒤에, 축소는 뒤에서.
  `Parallel` + **`RollingUpdate`** + **readiness = ① 클러스터 URP 0 + ② 쿼럼 따라잡음**(첫 Ready 뒤 `/tmp/seen-ready` 로 포트만, 이미지에 curl 이 없어 bash `/dev/tcp`).
  ① `kafka-topics.sh --describe --under-replicated-partitions` 성공 + 빈 출력(실패해도 출력이 비므로 `|| exit 1` 필수). ② 겸용 노드(ordinal < `CONTROLLERS`)만 `kafka-metadata-quorum.sh describe --replication` 의 내 행이 Leader/Follower + Lag ≤ 5(리더가 0.5초마다 NoOp 을 써서 0 고정은 지연만 늘린다). 안쪽 `timeout` 12 + 12 < `timeoutSeconds` 30. JMX 에 raft Lag 메트릭이 없어 Lag 는 readiness 에서만 본다.
  Argo sync-wave 브로커(0) → schema-registry·kafka-exporter(1) → kafka-ui(2) → 토픽 Job(PostSync). PV·StorageClass 는 `Delete=false`. 2026-10-17 롤링 검증: kafka-2 → 1 → 0 각각 앞 브로커 Ready 와 같은 초에 다음 삭제, 46초.
  **`imageTags.{kafka,schemaRegistry,kafkaUi,kafkaExporter}` 는 차트 로컬 값**(values.yaml 에 없음, 스키마 required `^[0-9a-f]{12}$`, `global.imageTag` 안 씀) — `data_pipeline/data_layer_kafka*` 4개 디렉토리 해시를 CD 가 Argo 파라미터로 넣고(이미지 표 `.gitlab/ci/kafka.yml` 의 `.kafka:images`), CD 잡은 배포 앞뒤로 `.gitlab/scripts/kafka-green.sh`(노드IP:9404 JMX 합산 — Active 컨트롤러 1·Fenced 0·Offline 0·URP 0, 주소는 차트 렌더에서).
  이미지 디렉토리에는 Dockerfile 만(운영 CLI 는 `data_pipeline/scripts/kafka/`) — 태그가 디렉토리 해시라서. Dockerfile 은 `USER 0`/`USER 1000:1000`(hadolint 2.15.1 DL3066, apache/kafka 의 appuser = 1000:1000).
  ConfigMap `kafka-config`(`server.properties.tpl`)·`kafka-jmx-exporter`(`files/jmx-exporter.yaml`) + `checksum/*`(주석까지 해시 → Argo sync 로 롤링). 힙·javaagent 는 기동 스크립트 안 `export`(env 로 옮기면 exec 한 CLI JVM — readiness 의 CLI 포함 — 이 9404 를 다시 열어 죽는다).
  **브로커 Service 없음**(STS `serviceName` 도 생략). 토픽 16종은 hook Job `kafka-topics` — Argo 에선 PostSync(780s < 900 < `ARGOCD_WAIT_TIMEOUT`). 노드 디렉토리 `/data/kafka-broker`·`/data/kafka-controller`(root:root 2770)는 Ansible `kafka_prereq` = `global.kafka.data/metadata.path`.
  ⚠ 클러스터에 없던 차트라 첫 설치는 손으로 1회(아래 'Argo CD' 첫 설치). 앱을 지워도 PV·SC(`Delete=false`)·PVC(STS 소유)가 남아 재설치 시 그대로 붙는다. 브로커를 줄이면 `kafka-cluster.sh unregister --id N` 전까지 Fenced 로 남아 kafka-green 이 막는다. 노드 교체는 표 변경 후 PV·ConfigMap 만 부분 sync(README '노드 장애') — 전체 sync 는 살아 있는 브로커부터 롤링한다.
  schema-registry 의 `SCHEMA_REGISTRY_CUB_KAFKA_MIN_BROKERS`(=브로커 수)는 `_schemas` 가 RF 1 로 굳는 사고 방지 — 지우지 말 것.
  감시 = 302 `kafka-jmx`(노드IP:9404, instance = 파드 이름) · `kafka-exporter` 잡 → 대시보드 `data-layer-kafka` + 알림 K1~K6 · L1~L3(`docs/monitoring/kafka.md`). JMX 규칙(`files/jmx-exporter.yaml`)은 `type=…,name=*` 만 잡아 BrokerTopicMetrics 에 topic 라벨이 없다 → 토픽별 값은 kafka-exporter. 규칙을 바꾸면 브로커 3대가 롤링되니 대시보드·알림 때문에 고치지 않는다.
- `301-rustfs` — **Argo CD 로 배포**(Application `rustfs` — 처음부터 Argo 로 설치해 helm 릴리스 기록이 없다, 2026-10-25). 클러스터 내부 S3(`config` 설정·스키마, `airflow-logs` Airflow 태스크 로그 — ILM `expireDays.airflowLogs` 30, `harbor-backup` Harbor 이미지 tar — 만료 없음) — 데이터 레이크가 아니다(오브젝트 스토리지 ADR: 장애 가용성 우선으로 SeaweedFS·Garage 대신 선정).
  STS `rustfs` ×`len(nodeNames)`(**3 고정, 스키마** — 풀 단위로만 늘어나 드라이브 수를 바꾸면 기동하지 못한다, 증설은 새 풀) + 정적 local PV `rustfs-local`(`/data/rustfs` 20Gi, `claimRef` 로 rustfs-N ↔ nodeNames[N]) + **파드 네트워크**(hostNetwork 아님 — 노드끼리는 headless `rustfs-headless` 의 고정 DNS, 클라이언트는 ClusterIP `rustfs`:9000 하나로만 붙는다).
  **EC 2+1**(`storageClassStandard: EC:1` 명시 — 1.0.3 소스: 드라이브 3개의 기본 parity 1, 쓰기 쿼럼 2·잠금 쿼럼 2) → 노드 1대 장애에도 읽기·쓰기 유지, 2대면 정지. 공식 문서의 '최소 4대'는 운영 표준(EC 12+4) 권장이지 코드 제한이 아니다.
  `Parallel`(K8s 안에선 orchestrated 모드로 동료를 끝까지 기다림) + `RollingUpdate` + readiness `/health/ready`(드라이브 + **공유 잠금 쿼럼**·쓰기 쿼럼 + IAM — 피어 전체 검사는 기본 꺼짐이라 1대가 죽어도 남은 2대는 Ready) + `minReadySeconds` 30(돌아온 노드가 놓친 쓰기를 MRF 큐로 채울 시간) + liveness `/health`(동료 무관) + startup 5분. headless 의 `publishNotReadyAddresses: true` 가 없으면 3대가 서로를 못 찾아 교착.
  `command: /usr/bin/rustfs`(이미지 entrypoint 우회 — 공식 차트와 같음) + env `RUSTFS_VOLUMES=http://rustfs-{0...N}.rustfs-headless…:9000/data` · `RUSTFS_LOCAL_ENDPOINT_HOST=$(POD_NAME).rustfs-headless…`(hostname 추측은 호환용이라 명시) · `RUSTFS_CONSOLE_ENABLE=false` · `RUSTFS_OBS_LOG_DIRECTORY=""`(빈 값이 핵심 — 지우면 이미지 기본 `/logs` 파일로 가서 kubectl logs 가 빈다) · 루트 자격증명 `RUSTFS_ACCESS_KEY/SECRET_KEY` ← 공용 `CDM_OBJSTORE_*` secretKeyRef(규칙 3자·8자 이상 — 300 스키마가 강제). 서명 리전은 검사하지 않는다(s3s `expected_region` 미설정).
  **`limits.memory` 1Gi = 이 저장소의 유일한 limits**(ADR 부하 때 10GB+ 관측 — 파드 1개 OOM 은 EC 가 흡수, 노드 메모리 고갈은 같은 노드의 Kafka·etcd 를 흔든다; RustFS 는 cgroup `memory.max` 를 읽는다). 렌더 검사 둘: `global.objstore.endpoint` ≠ `http://rustfs.<ns>.svc.cluster.local:<ports.api>` 면 fail, `nodeNames` 가 `global.nodes` 에 없으면 fail.
  **`imageTag` 는 차트 로컬 값**(스키마 required `^[0-9a-f]{12}$`) — `data_pipeline/data_layer_rustfs`(공식 `rustfs/rustfs:1.0.3` + `pgsty/mc` 의 정적 `mc` 다단계 복사, `RUN mc --version` 가드) 디렉토리 해시. CD 잡은 배포 앞뒤로 `.gitlab/scripts/rustfs-green.sh`(렌더의 `RUSTFS_VOLUMES` 에서 노드 주소를 펼쳐 노드별 `/health/ready` + `/minio/health/cluster`) — 1대가 이미 빠진 채 롤링을 시작하면 2대 정지가 된다.
  hook Job `rustfs-buckets`(PostSync, 같은 이미지의 `mc` — `MC_CONFIG_DIR=/tmp/.mc`)가 `global.objstore.buckets` 전부 `mb -p` + ILM(`ilm import` = 통째 교체; 420s < 480 < `ARGOCD_WAIT_TIMEOUT` 3600; global 에 없는 `expireDays` 키는 렌더 실패). `config` 내용물 시드는 `mc pipe` 수동(README '버킷'). 노드 디렉토리는 Ansible `rustfs_prereq`(root:root 2770 — uid 10001 + fsGroup 0). PV·SC 는 `Delete=false`, PVC 는 STS 소유 → 앱을 지워도 데이터가 남는다.
  판정·장애 절차는 `RUNBOOK.md`. ⚠ 자격증명 교체는 롤링으로 못 한다 — 1.0.3 은 노드 간 RPC 서명 키를 루트 자격증명에서 만든다(`RUSTFS_RPC_SECRET` 미설정 시) → 300 upgrade 뒤 3대 동시 재시작(RUNBOOK §7).
- `301-neo4j` — **Argo CD 로 배포**(Application `neo4j` — 처음부터 Argo 로 설치해 helm 릴리스 기록이 없다, 2026-10-25). Deployment 1(`Recreate`) + PVC `neo4j-data`(`longhorn` 20Gi) + ClusterIP `neo4j`(bolt 7687 / http 7474). Ingress 없음(Browser 는 port-forward).
  Community 라 앱 복제 없음 → Longhorn 복제 + `tolerationSeconds` 60(100-base 의 `nodeDownPodDeletionPolicy` 가 페일오버 전제). 페일오버 검증·판정은 `RUNBOOK.md`(301-minio 에서 옮김 — 노드 장애로는 미실행, ap 비우기는 `cordon` 후 파드 삭제).
  Argo sync-wave PVC(0) → Service·Deployment(1) — PVC 의 Healthy = Bound 이고 `longhorn` 이 `Immediate` 라 파드 없이 Bound 된다(`WaitForFirstConsumer` 면 교착). **PVC 에 `Delete=false`** — STS 소유가 아닌 템플릿 PVC 라 앱 삭제(기본 연쇄)가 지우면 reclaim Delete 로 데이터 소실.
  **readiness = 첫 Ready 전 `cypher-shell -a bolt://127.0.0.1:<bolt> … 'RETURN 1'`**(`PLATFORM_NEO4J_*`, 안쪽 `timeout` 20 < `timeoutSeconds` 30) → `/tmp/seen-ready` 뒤 bash `/dev/tcp` 포트만 — 5.26.30 은 기본 DB 기동이 실패해도 Bolt 를 연다(TCP 로는 못 쓰는 DB 가 Ready).
  seen-ready 라 `ALTER USER` 를 먼저 해도 떠 있는 파드는 Ready 유지, 재기동한 파드는 그때의 Secret 으로 다시 쿼리한다. startup·liveness 는 TCP(liveness 에 인증을 넣으면 비밀번호 불일치 때 재시작 루프).
  **`imageTag` 는 차트 로컬 값**(스키마 required `^[0-9a-f]{12}$`) — `data_pipeline/data_layer_neo4j`(`neo4j:5.26.30-community` FROM 한 줄) 디렉토리 해시. **CD 잡에 앞뒤 상태 확인이 없다**(지킬 쿼럼이 없고 시작 전 검사는 복구 배포를 막는다 — readiness 가 쿼리라 `app wait --health` 가 곧 green).
  `ARGOCD_WAIT_TIMEOUT` 900(sync·wait 각각 → 잡 40m) > `progressDeadlineSeconds` 600(넘으면 Degraded → wait 즉시 실패). 2026-10-25 첫 설치: PVC Bound 3초 뒤 Deployment 생성, 재시작 리허설 12초 만에 Ready, merge CD 는 재시작 없이 인수.
  env 는 `secretKeyRef`(`PLATFORM_NEO4J_USER/PASSWORD` → `NEO4J_AUTH`); **`global.secrets.neo4jUser` 는 `"neo4j"` 고정**(아니면 렌더 `fail`). 비밀번호는 빈 볼륨 첫 기동에만 반영(이후는 `ALTER USER`). `ports.bolt` ↔ `global.neo4jBoltUri` 같은 커밋.
  소비자는 307 graph 컨슈머(300 `PLATFORM_NEO4J_*` 경유) — URI 변경 시 `helm upgrade data-layer-base` + graph 컨슈머 재기동은 사람이. hook 없음. `resources.requests` 유지(메모리 2Gi = heap+pagecache 와 함께 조정). ⚠ `kubectl delete pvc neo4j-data` = 데이터 소실.
- `301-elasticsearch` — **Argo CD 로 배포**(301-hadoop · 301-kafka · 301-rustfs · 301-neo4j 와 다섯, Application `elasticsearch` — helm 으로 install/upgrade 하지 않는다). STS `elasticsearch` ×`len(nodeNames)`(ap/s1/s2), hostNetwork(9200/9300) + 정적 local PV `elasticsearch-local`(`/data/elasticsearch` 20Gi, Retain, `claimRef` 고정) + ClusterIP `elasticsearch`:9200 만. `Parallel` + required podAntiAffinity.
  **`RollingUpdate`(hostNetwork 3차트 모두 — readiness 가 게이트)** — readinessProbe 가 green 을 요구해 새 파드가 green 이 돼야 다음 파드로 넘어간다. preStop 이 `cluster.routing.allocation.enable=primaries` + `_flush`(내려간 동안 replica 재복사 방지), 새 파드 readiness 가 첫 green 전에 해제. `terminationGracePeriodSeconds`(180) > preStop. 시작 전 green 은 STS 가 안 보므로 CD 잡이 검사한다.
  **`imageTag` 는 차트 로컬 값이고 values.yaml 에 없다**(스키마 `required`, `^[0-9a-f]{12}$`) — `data_pipeline/data_layer_elasticsearch` 디렉토리 해시를 CD 가 Argo 파라미터로 넣는다. `global.imageTag` 를 안 쓰고, `helm lint/template` 에도 `--set-string imageTag=<해시>` 필수.
  ConfigMap 없음(점 이름 env 가 곧 설정, `xpack.security.enabled=false`). 장애는 ES 복제(마스터 과반 + replica 1 — `number_of_replicas` 0 금지)로, 파드는 노드를 옮기지 않는다. 노드 디렉토리는 Ansible `elasticsearch_prereq`(root:root 2770) = values `data.path`.
  **소비 차트 없음**(300 에 관련 키 없음). hook 없음. `resources.requests` 유지. ⚠ 지워도 PVC 는 남는다 → 재설치 전 삭제.
- `302-monitoring` — **Argo CD 로 배포**(Application `monitoring` — 처음부터 Argo 로 설치해 helm 릴리스 기록이 없다, 2026-10-27). alloy(DaemonSet, hostNetwork :12345, privileged) + prometheus(`nodeNames` s1) + grafana(`nodeNames` s2, Ingress `global.hosts.grafana`/`prometheus`), 둘 다 `Recreate` + `longhorn` PVC(`Delete=false`) + statsd-exporter(Deployment 1 + Service — Airflow 가 보내는 StatsD 수신, 2026-11-16).
  Argo sync-wave ConfigMap·PVC(0) → Prometheus(1, Grafana 의 데이터소스) → Grafana·Alloy(2) — **DaemonSet 은 Argo 에서 Degraded 가 없고 Progressing 으로만 남아** 앞 wave 에 두면 다른 배포를 타임아웃까지 붙잡으므로 마지막.
  readiness(버전별 소스 확인): Prometheus `/-/ready`(TSDB + 설정 로드 뒤 200) · Grafana `/api/health`(DB `SELECT 1`, 10초) · Alloy startup = cadvisor 경로 → readiness = node 경로(HTTP 서버가 설정 로드 **전에** 떠서 `/-/healthy` 는 로드 전에도 200 — 컴포넌트 경로는 로드 전·이름 불일치면 404). Alloy 는 Service 가 없어 readiness 는 롤링·Argo Healthy 용.
  ConfigMap 3종 + `checksum/config`(alloy·prometheus)·`checksum/datasource`(grafana) → merge 후 Argo sync 만으로 롤아웃(alloy·prometheus 이미지는 `FROM` 한 줄; Grafana 이미지에는 대시보드 JSON + 알림 프로비저닝). 스크랩 잡 10개(alloy-node · alloy-cadvisor · kafka-exporter · kafka-jmx · postgres · cnpg-operator · metallb · postgres-svc · statsd-exporter · argocd) 전부 kubernetes_sd — neo4j/elasticsearch/spark/rustfs 잡은 없다.
  postgres-svc 잡은 `role: endpointslice` 로 303 `-rw`·`-external` 의 Ready 엔드포인트만 골라 그 파드의 9187 을 긁고 `metric_relabel` 로 샘플을 전부 버린다(`up{service, pod}` = 'Service 가 지금 이 파드로 보낸다' → 알림 P6).
  **primary 판정에 `role`(파드 라벨 `cnpg.io/instanceRole`) 라벨을 쓰지 않는다** — Prometheus 3.5.0 SD 는 파드 phase 가 바뀔 때만 대상을 다시 읽어(라벨 변경 무시, resync 꺼짐) switchover 뒤 `role` 이 늦게 바뀐다 → 규칙·대시보드는 `cnpg_pg_replication_in_recovery` 값으로 고른다.
  metallb 잡은 `metallb-system` 포트 `metricshttps`(9120)를 HTTPS(자체 서명 → `insecure_skip_verify`) + SA 토큰(없으면 401)으로 긁고, `honor_labels`(announced 의 자체 `node` 라벨 유지) + `attach_metadata.node` 로 102 의 LAN 노드 라벨을 `lan="true"` 로 붙인다.
  **알림 = Grafana 파일 프로비저닝**(`data_pipeline/data_layer_grafana/provisioning/alerting/` — 이미지에 구움, 화면에선 읽기 전용): 101-metallb 규칙 6개(폴더 `MetalLB`) + 103-cnpg/303-postgres 규칙 6개(폴더 `PostgreSQL`, 제목 앞 P1~P6) + 301-kafka 규칙 9개(폴더 `Kafka`, K1~K6 클러스터 / L1~L3 데이터 흐름) + 304 규칙 7개(폴더 `Airflow`, AF1~AF6 Airflow / R1 코드 동기화 — AF5 는 AF4·R1 이 보는 `argocd_app_info` 가 끊겼는지, AF6 은 장애 알림 Pool 밀림), 1분 평가 → 연락처 `discord` = **type webhook + `payload.template` 으로 Discord JSON 을 직접 만든다**(type discord 는 embed url 에 root URL `http://data-layer-grafana/alerting/list` 를 넣어 Discord 가 400 `{"embeds": ["0"]}` — 점 없는 호스트, 끄는 설정 없음) → 정책(모든 알림 → discord, 30s / 5m / 6h, CI/CD 와 같은 채널·웹훅 이름 "Grafana 짱짱이").
  웹훅 URL = 300 공유 Secret `DISCORD_WEBHOOK_URL`(envFrom, 기동 때만 읽음) → 비면 알림 프로비저닝 실패 = **Grafana 기동 실패**라 300 upgrade 가 Grafana 배포보다 먼저. 프로비저닝 문자열은 환경변수로 치환된다 → 템플릿 변수의 `$` 는 `$$`. 템플릿 오류는 기동을 막지 않고 그 알림 전송만 실패. 규칙 고정 라벨은 `subsystem`(`component` 로 두면 metallb 메트릭의 `component` 를 덮어써 A6 의 controller / speaker 결과가 한 인스턴스로 합쳐진다 — 2026-11-07 시험에서 발견).
  **규칙 uid 는 파일끼리도 겹치면 안 된다** — 같은 uid 면 Grafana 12.0.2 가 에러 없이 앞 규칙을 폴더·그룹까지 덮어쓴다(`UpdateAlertRule`, 파일 이름 순) → 새 규칙 파일을 기존 파일 복사로 시작하면 uid 부터 바꾼다.
  Kafka 규칙: 컨트롤러 메트릭은 `activecontrollercount` 만 Active 1대가 1, `offline`·`fenced`·`activebroker` 수는 3대가 같은 값을 각자 낸다 → max. **L 규칙은 이름 규칙(그룹 전부 − `dlq-replay-*` / `dlq*` / `raw.*`)에 기대** 305~308 의 새 그룹·토픽을 규칙 수정 없이 본다 — L1 = lag ÷ 5분 처리 속도(커밋이 멈추면 `+Inf`, Grafana 12.0.2 는 이 값으로도 판정·전송), kafka-exporter v1.7.0 은 커밋 없는 파티션 lag 을 -1 로 내서 합은 `lag_sum`. 트랜잭션 프로듀서가 없어 lag 이 정확히 0 으로 돌아온다(켜면 커밋 마커로 lag 1 이 남아 L1 오탐 → 최소 건수 필요).
  대시보드 provider 는 `disableDeletion: false` — 이미지에서 JSON 을 빼면 Grafana DB 에서도 지운다(2026-11-09 cnpg·노드·옛 Kafka 대시보드를 지우고 metallb·postgres 2종만 남김 → 2026-11-11 새 `kafka.json` 으로 3종 → 2026-11-16 `airflow.json` 으로 4종).
  **`imageTags.{alloy,prometheus,grafana,statsdExporter}` 는 차트 로컬 값**(스키마 required `^[0-9a-f]{12}$`, `global.imageTag` 안 씀) — `data_pipeline/data_layer_{alloy,prometheus,grafana,statsd_exporter}` 디렉토리 해시(이미지 표 `.gitlab/ci/monitoring.yml` 의 `.monitoring:images`). **CD 잡에 앞뒤 상태 확인이 없다**(지킬 쿼럼이 없고 readiness 가 실제 동작을 본다 — 단 SD 권한이 없어 `/targets` 가 비는 건 못 잡는다).
  `ARGOCD_WAIT_TIMEOUT` 900(sync·wait 각각 → 잡 40m) — Deployment 는 600초 뒤 Degraded 로 즉시 실패, DaemonSet 이 막히면 wait 는 타임아웃까지 간다. `values.common.yaml` 만 바뀐 merge 는 CD 가 안 돌아 `argocd app sync monitoring` 으로 반영.
  grafana 만 `envFrom` + `GF_SERVER_ROOT_URL` ← `GRAFANA_URL` configMapKeyRef. 300 이 먼저 있어야 한다(SD 권한 없으면 `/targets` 가 **조용히** 빈다). **노드 선행 = Ansible `user_open_files`(inotify 인스턴스 512)** — 커널 기본 128 은 root(컨테이너마다 containerd-shim 등)가 거의 다 써서 cAdvisor 가 `inotify_init: too many open files` 로 기동 실패(2026-10-27 첫 설치 때 ap).
  **Airflow 수집 = statsd-exporter + argocd 잡 + OTLP 수신** — statsd-exporter 는 공식 `prom/statsd-exporter` 미러(`args` 만, TCP 수신 끔)를 **노드마다가 아니라 1개**(Airflow 파드는 노드 고정이 없어 노드마다 받으면 옛 노드에 게이지가 남는다), Service 하나에 `statsd` UDP 9125(Airflow) + `metrics` TCP 9102(endpoints 수집, kafka-exporter 와 같은 모양).
  `global.statsd.host` 가 Service FQDN 과 다르면 렌더 fail(301-rustfs 식). argocd 잡 = `argocd` ns application-controller 파드 `metrics`(8082, NetworkPolicy 가 모든 ns 에 열어 둠)에서 `argocd_app_info` 만 keep → AF4·R1(kube-state-metrics 없음).
  **태스크 리소스 = Prometheus OTLP 수신**(`--web.enable-otlp-receiver`, `/api/v1/otlp/v1/metrics`) — 태스크 프로세스(`data_layer_airflow/utils/task_metrics.py`, DAG `default_args` 의 `on_execute_callback`)가 실행 중 `AIRFLOW_TASK_METRICS_INTERVAL`(5초)마다 + 끝날 때(OTel 이 atexit 에 걸고 Airflow `supervisor._fork_main` 의 `exit()` 가 돌린다) 지금·최대 메모리·CPU 시간·코어를 push(`job="airflow-task"`, 라벨 `dag_id`·`task_id`·`run_id`·`map_index`).
  정상 종료 = 커널 기록의 정확한 최대값(`ru_maxrss`), OOM 같은 강제 종료 = 마지막 5초 값까지. 비정상 종료 태스크의 실패 콜백은 dag-processor 가 대신 돌려 그 프로세스 값이 섞이므로 워커 파드 env `AIRFLOW_IS_K8S_EXECUTOR_POD` 로 거른다. OTLP 값엔 staleness 표식이 없어 lookback 5분 동안 남는다 → 패널은 `max_over_time(…[$__interval])`.
  2026-11-16 의 Alloy `allowlisted_container_labels` `dag_id`·`task_id`(pause 컨테이너 라벨을 파드 이름으로 잇기)는 60초 수집이라 몇 초짜리 태스크를 못 봐서 2026-12-02 에 걷어 냈다.
  Airflow 규칙 함정(소스 확인): 3.1.5 의 `ti_failures` 는 스케줄러가 처리한 비정상 종료만 센다 → AF3 는 `dagrun.duration.failed`(라벨 `dag_id`+`run_type`) · 새 시계열의 첫 이벤트는 `increase()` 가 0 → `(increase>0) or (x unless x offset 창)` · 요약값 quantile 은 약 10분 뒤 NaN → `>= 0` · `dag_discovery_safe_mode` 라 `airflow`/`dag` 글자 없는 파일은 AF2 에도 안 잡힌다.
  Alloy 설정 목록은 닫는 `]` 가 다음 줄이면 마지막 항목에도 쉼표 — 빠지면 Alloy 가 설정을 못 읽는데 CI helm-lint 는 문자열이라 통과 → 커밋 전 `alloy validate /dev/stdin`(ds/alloy exec), prometheus.yml 은 promtool.
  ⚠ ConfigMap 템플릿은 주석만 고쳐도 checksum 이 바뀌어 롤아웃된다(Prometheus·Grafana 는 Recreate). 앱을 지워도 PVC 둘은 남는다 — `kubectl delete pvc` 는 대시보드·메트릭 소실.
- `303-postgres` — **Argo CD 로 배포**(Application `postgres` — 처음부터 Argo 로 설치해 helm 릴리스 기록이 없다, 2026-10-28). CNPG Cluster `data-layer-postgres`(instances 2, `nodeNames` s1/s2 + required antiAffinity, `local-path` 40Gi — 첫 설치 후 변경 불가). DB 3종의 부트스트랩 정본: `data_layer`(initdb + `postInitApplicationSQL` — timescaledb, 스키마 `data_pipeline`, 테이블 `collect_job`·`realtime_source`·`data_lineage`(하이퍼테이블)) + `Database` CR `airflow`·`iceberg_catalog`.
  **지킬 대상은 Cluster** — PVC 는 CNPG 가 만들고 주인이 Cluster 라 Cluster 삭제 = PVC 삭제(local-path Delete, 백업 없음) → Cluster 에 `argocd.argoproj.io/sync-options: Delete=false,Prune=false`. sync-wave 없음(파드·PVC·`-rw/-ro/-r` 순서는 오퍼레이터가 지키고, Database CR 은 primary 의 instance manager 가 처리해 먼저 만들어져도 기다린다).
  `managed.roles` 에 CRD 기본값 `connectionLimit: -1`·`inherit: true` 를 그대로 적는다 — 리스트 항목에 기본값이 채워져 Argo(CR 리스트는 통째 비교)가 계속 OutOfSync 가 되기 때문(CNPG 를 올린 뒤 다시 뜨면 `argocd app diff postgres` 로 새 기본값을 찾아 같은 방식으로).
  **`primaryUpdateMethod: switchover`** — 기본 `restart` 는 primary 를 제자리 재시작/재생성하는 동안 Argo(v3.5.4 내장 Lua)가 Degraded 로 봐서 `app wait` 가 정상 롤링 중에 실패한다. switchover 는 Progressing 만 거친다(2026-10-28 리허설 Degraded 0, 쓰기 중단 약 3초). 대가: 이미지와 `postgresql.parameters` 를 한 번에 바꾸면 웹훅이 거부한다.
  **readiness `streaming`(maximumLag 16Mi)** — replica 는 스트리밍으로 따라잡아야 Ready → 오퍼레이터는 전 파드가 Ready 여야 롤링을 이어 가 따라잡은 replica 로만 switchover. 재시작이 필요한 파라미터 변경은 "Applying configuration"(Degraded)으로 CD 가 실패할 수 있다(롤링은 계속 → healthy 뒤 deploy 잡 Retry).
  **`imageTag` = `<PG 버전>-<디렉토리 해시>`**(차트 로컬 값, 스키마 required `^[0-9]+\.[0-9]+-[0-9a-f]{12}$`) — CNPG 가 태그 앞 숫자를 PG 버전으로 읽어서다(해시만 쓰면 글자로 시작할 땐 거부, 숫자로 시작할 땐 메이저 오인). PG 버전은 `.gitlab/scripts/postgres-tag.sh` 가 Dockerfile FROM 에서 읽고, 공용 스크립트는 `APP_IMAGE_TAG_SCRIPT`(기본 `dir-hash.sh`)로 받는다. compose 전용 `initdb.d/` 도 해시에 들어가 고치면 롤링 1회.
  CD 잡은 배포 **뒤에만** `.gitlab/scripts/postgres-green.sh`(phase healthy · Ready = instances · 인스턴스 파드 전부 이번 태그로 Ready) — Cluster 헬스에 generation 비교가 없어 sync 직후 옛 healthy 로 `app wait` 가 통과할 수 있어서다. 앞 검사는 없다(replica 가 끊겨 있으면 CNPG 가 switchover 를 미뤄 primary 를 건드리지 않고, 앞 검사는 복구 배포만 막는다).
  앱 계정은 superuser 가 아니다(임시 관리는 `kubectl exec <현재 primary> -c postgres -- psql -U postgres`). 계정 Secret `<clusterName>-app-user` 는 300 소유(305·308 도 secretKeyRef).
  외부 접속은 `-external` LoadBalancer → VIP `192.168.0.241:5432`(selector `instanceRole: primary`), `-metrics` 9187 은 302 `postgres` 잡이, `-rw`·`-external` 엔드포인트는 302 `postgres-svc` 잡이 본다(대시보드 `data-layer-postgres` + 알림 P1~P6 — `docs/monitoring/postgres.md`). 백업 없음(`RUNBOOK.md` — `max_slot_wal_keep_size=-1` 이라 replica 방치 시 WAL 이 디스크를 채운다 → 알림 P2 가 HA 슬롯 비활성을 5분 뒤 알린다).
  ⚠ 권한 모델·`enableServiceLinks` 규약의 문서화된 예외(CNPG 가 SA/Role·파드 템플릿 소유). ⚠ `kubectl delete cluster` = PVC 까지 삭제(Argo 앱 삭제로는 안 지워진다).
- `304-airflow` — **Argo CD 로 배포**(Application `airflow` — 처음부터 Argo 로 설치해 helm 릴리스 기록이 없다, 2026-11-01). Airflow 3.1.5, `KubernetesExecutor,LocalExecutor`(첫 번째 = 기본, LocalExecutor 는 장애 알림 `logwriterdetail` 전용): apiserver(Ingress `global.hosts.airflow`)/scheduler/dag-processor/triggerer(`replicas: 0`) + 메타DB 초기화 Job. **코드(DAG·패키지)는 이미지에 없다** — 노드 `/data_layer_project/data_pipeline/data_layer_airflow`(`repo.hostPath` — ap 에선 모노레포 체크아웃 그 자체, 2026-11-01 `/project/...` 에서 옮김) 의 `repo.dirs`(dags·collector·processor·publisher·utils)를
  `/opt/airflow/<dir>` 에 읽기 전용 hostPath(`type: Directory` — 경로 없는 노드에선 파드가 아예 안 뜬다; scheduler·dag-processor·triggerer·태스크 파드 원형 `airflow-pod-template` 이 마운트, apiserver 는 안 한다). 반영은 rsync(Argo 앱 304-airflow-rsync 가 원본 저장을 inotify 로 받아 3노드로) → dag-processor 재스캔이라 배포가 끼지 않는다.
  `dags`·`collector`·`publisher`·`utils` 는 2026-12-02 부터 git 추적(`processor` 는 원래 추적 — 305 빌드 입력) → **이 체크아웃에서 브랜치를 바꾸면 그 브랜치의 코드가 그대로 운영에 나가고**(이 파일들이 없는 옛 브랜치로 가면 지워져 3노드 DAG 이 깨진다), 추적 수정을 커밋하지 않으면 merge 때 code-sync 가 멈춘다.
  **태스크 로그는 301-rustfs `s3://airflow-logs`**(`REMOTE_BASE_LOG_FOLDER` ← `global.objstore.buckets.airflowLogs`, Connection `objstore_logs` = `conn_type: aws` + `endpoint_url: global.objstore.endpoint`, `region_name` us-east-1 — RustFS 는 리전을 검사하지 않는다, 핸들러는 베이스 이미지의 amazon 프로바이더). Secret `airflow-env` = `AIRFLOW__*` + Variable 4종 + Connection 4종(`collector_db`·`collector_kafka`·`data_node_ssh`·`objstore_logs`); `cdc_*` Connection 은 400 자격증명이라 UI 등록.
  `_helpers.tpl` 3종(`postgresHost`·`sqlAlchemyConn`·`kafkaBootstrap`). envFrom 순서 `data-layer-env` → `data-layer-secrets` → `airflow-env`(겹치면 Airflow 쪽이 이긴다).
  **초기화 Job = Argo `Sync` 훅 + sync-wave** — Secret·ConfigMap·Service(0) → `airflow-init`(1 — `db migrate` + 관리자 계정 + 장애 보고 계정(`FAILURE_REPORT_*`, role User — 엔진이 DAG 실행에만 쓴다) + Pool `failure_report`(2), 성공해야 다음) → 코어 4종·Ingress(2). helm 의 post-* 훅을 두면 Argo PostSync = 앞 리소스 Healthy 뒤라 첫 설치가 교착하고(코어는 migrate 전 Healthy 불가 → 600초 Degraded), PreSync 는 Secret 보다 먼저라 첫 설치에 Secret 이 없다.
  Job 은 sync 마다 다시 돈다(`BeforeHookCreation` — migrate 실패 = sync 실패·옛 파드 유지, 예산 DB 대기 300 < 480 < 900). ⚠ 훅 이름 `Sync` 는 대소문자를 가린다(`sync` 면 Argo 가 Job 을 조용히 건너뛴다).
  readiness 가 곧 green(CD 앞뒤 확인 없음): api-server `/api/v2/monitor/health`(인증 없음·HTTP 는 늘 200 = 응답 여부만) · scheduler `:8974/health`(자기 heartbeat, DB 실패도 503) · dag-processor·triggerer **startupProbe** `airflow jobs check --job-type … --local`(첫 heartbeat, 10s × 18 — Service 가 없고 검사가 무거워 첫 성공까지만). 롤링 api-server RollingUpdate / 나머지 Recreate.
  **`imageTag` = 빌드 입력 3파일 해시**(차트 로컬 값, 스키마 required `^[0-9a-f]{12}$`) — `data_layer_airflow/` 에 DAG 코드·`airflow.env` 가 같이 있어 `dir-hash.sh` 대신 `.gitlab/scripts/airflow-tag.sh`(Dockerfile·Dockerfile.dockerignore·requirements.txt), `rules.yml` `changes-airflow` 도 같은 3파일 + 차트(DAG 만 바뀐 커밋엔 파이프라인 없음). Dockerfile 은 `apache-airflow==${AIRFLOW_VERSION}` 을 함께 pip install(몰래 바뀐 버전으로 sync 마다 도는 Job 이 메타DB 를 migrate 하지 않게).
  **LocalExecutor(2026-12-24)** — 장애 알림의 파드 기동 약 7초를 없앤다(전체 중앙값 8.33 → 1.41초). 태스크의 실행기가 `executor` 값에 없으면 DAG import 에러 → 넣을 땐 304 먼저, 뺄 땐 DAG 먼저. 3.1.5 는 워커를 재사용해 쓴 워커가 약 100MiB 를 쥔다 → Dockerfile 이 `local_executor.py` 의 `_run_worker` 에 `return` 1줄을 넣어 1회용으로(못 찾으면 빌드 실패 — Airflow 를 올릴 때 다시 확인).
  실행기가 둘이면 StatsD 이름에 실행기 이름이 붙는다(`airflow_executor_open_slots_LocalExecutor`) — 옛 이름은 statsd-exporter 에 멈춘 값으로 남으니 쓰지 않는다. scheduler 에만 env `AIRFLOW_TASK_METRICS_LOCAL`(task_metrics.py 표식 — Airflow 의 `AIRFLOW_IS_K8S_EXECUTOR_POD` 를 넣지 말 것, 로그 동작이 바뀐다).
  노드 디렉토리(root:root 0755, 컨테이너 UID 50000 읽기)는 Ansible `airflow_repo_prereq`. PVC 없음 — 앱을 지워도 메타DB·로그·코드는 남는다(훅 Job 은 남을 수 있다). 2026-11-01 첫 설치: Job 완료와 같은 초에 코어 생성·재시작 0(helm 시절 migrate 전 CrashLoop 소멸), merge CD 는 Job 만 다시 돌고 코어 그대로.
  감시 = Secret `airflow-env` 의 `AIRFLOW__METRICS__STATSD_ON/HOST/PORT/INFLUXDB_ENABLED`(주소 `global.statsd` — 코어·워커 공용) → 302 statsd-exporter → 대시보드 `data-layer-airflow` + 알림 AF1~AF6(`docs/monitoring/airflow.md`). **302 가 먼저** — 3.1.5 는 첫 메트릭 때 주소를 한 번만 찾고 못 찾으면(`gaierror`) 재시작 전까지 `NoStatsLogger`(조용함), Service 를 다시 만들면 코어 재시작. `INFLUXDB_ENABLED` 를 빼면 `dag_id` 가 라벨이 아니라 이름에 섞인다.
  태스크 리소스는 StatsD 가 아니라 OTLP push(`global.env` 의 `AIRFLOW_TASK_METRICS_INTERVAL`·`_ENDPOINT` → 300 ConfigMap → 워커 파드 envFrom → 302 Prometheus). DAG 파싱(dag-processor, 30초마다 자식 프로세스)이 무겁지 않게 OTel·postgres provider·minio import 는 쓰는 함수 안에 둔다(`collector_dag.py` 파싱 0.17 → 0.10초).
- `304-airflow-rsync` — **Argo CD 로 배포**(Application `airflow-rsync` — 처음부터 Argo 로 설치해 helm 릴리스 기록이 없다, 2026-11-01). 304 의 코드 디렉토리를 노드 간에 맞추는 Sync Pod(Deployment 1, `Recreate`, `source.nodeName`(ap) nodeAffinity, 이미지 `rsync`). 원본 `repoPath`(ap 의 모노레포 체크아웃 `/data_layer_project/data_pipeline/data_layer_airflow` — 저장 = 3노드 반영) 를 읽기 전용 hostPath 로 **`inotifywait -m` 상시 감시**(파이프 → `read` 루프 — rsync 중 변경도 큐에 남는다) → 신호 뒤 `sync.debounceSeconds`(5) 모으고 쌓인 신호를 비워 rsync 1번 · `sync.intervalSeconds`(1800) 주기로도 `targets.nodeNames`(IP 는 `global.nodes` 파생, 없는 이름은 렌더 실패)에 root SSH rsync
  (`ssh.keyHostPath` `/root/.ssh/id_ed25519` 를 hostPath `File` 로). 옵션 `--archive --delete --delay-updates --delete-delay --chmod=Da+rx,Fa+r --timeout=60` 고정, 제외 목록 `sync.excludes` 는 Ansible 과 같은 커밋. `dags/` 가 없으면 `--delete` 를 막고 not-ready 로 멈춘다.
  ConfigMap `airflow-rsync-script`(`checksum/script`). Ready = 마지막 동기화 전 대상 성공(10초 간격) = Argo Healthy → CD 앞뒤 확인 없음. 실패하면 `sync.retrySeconds`(30) 뒤 재시도 — 1800초를 기다리면 배포 중 잠깐의 실패가 600초 Degraded 로 번진다(롤아웃 뒤의 NotReady 는 Progressing).
  루프 정지는 heartbeat liveness 로 재시작, inotifywait 가 죽으면 `exit 1` → Pod 재시작. sync-wave ConfigMap(0) → Deployment(1), 앱 wave 1(300 다음 · airflow 앞).
  **`imageTag` = `data_pipeline/data_layer_rsync` 폴더 해시**(차트 로컬, 스키마 `^[0-9a-f]{12}$`, `dir-hash.sh` 그대로) — Harbor 이름 `rsync` ≠ 앱 이름이라 ci/cd 의 `APP_IMAGE_NAME` 은 둘 다 `rsync`. Recreate 교체에 30초(PID 1 `sh` 가 SIGTERM 무시 → grace 30초 뒤 SIGKILL).
  ⚠ 이미지가 alpine(busybox 셸) — `read -t` 는 시간 초과 = EOF = 1(경과 시간으로 구분) · `read -t 0` 은 줄을 안 꺼내 무한 루프 · `inotifywait -qq`(이벤트 줄까지 꺼짐)·`-m` 에 `-t`(조용하면 종료) 금지 · 대기(`read -t`)와 종료 판정은 같은 `$delay`(다르면 첫 실패 뒤 파이프라인이 안 끝나 멈춘다)(README '감시 루프'). 308 의 `spark_jobs` 도 이 파드가 맞춘다. Service·PVC·hook 없음 — 앱을 지워도 노드 코드는 남고 동기화만 멈춘다.
  감시 = 메트릭 없이 302 argocd 잡의 `argocd_app_info{name="airflow-rsync"}`(readiness = 전 노드 성공 → 실패면 Progressing) → 알림 R1(10분). 재시도 리허설 2026-11-17(R1 시험 — s2 `dags` `chattr +i` → NotReady 15초 → 해제 뒤 15초 만에 Ready).
- `305-api` — **Argo CD 로 배포**(Application `api` — 처음부터 Argo 로 설치해 helm 릴리스 기록이 없다, 2026-11-19). Deployment(**replicas 1, 스키마 `const`** — `/quality/apply` 가 매퍼 파드를 delete 하므로 둘이면 같은 매퍼를 두 번 죽인다) + ClusterIP 8090 + Ingress `global.hosts.api`(`proxyBodySize` 50m · `proxyReadTimeout` 300 = read/send).
  docker socket 조작은 K8s API 어댑터로 대체(DQ 적용 = 매퍼 파드 delete · 매퍼 ON/OFF = 매퍼 Deployment scale 0 / 1, 2026-12-12), 권한은 300 의 바인딩 하나, 대상 ns 는 `fieldRef`. DB 계정은 `<clusterName>-app-user` secretKeyRef. Grafana 를 서버사이드로 부르므로 `hostAliases` = `global.ingressVip`(파드가 `data-layer-*` 이름을 풀 수 있는 유일한 경로).
  **이미지 빌드 컨텍스트 = `data_pipeline` 전체**(Dockerfile 이 cdm 공용 모듈 7·`data_layer_mappers` 3·관리 화면 `data_layer_frontend/html`·`data_layer_airflow/processor` 까지 COPY) → `build-app-image.sh` 의 `APP_BUILD_CONTEXT`. **`imageTag` = Dockerfile 이 COPY 하는 입력 + `data_pipeline/.dockerignore` 의 해시**(차트 로컬, 스키마 `^[0-9a-f]{12}$`, `.gitlab/scripts/api-tag.sh` — 폴더 해시는 너무 좁거나(공용 모듈·화면이 안 잡힘) 너무 넓다(DAG 만 고쳐도 롤링)). 입력 목록 = Dockerfile COPY = `api-tag.sh` = `rules.yml` `changes-api`.
  readiness `/health` 는 DB 를 안 봐서(늘 200) **startupProbe 가 첫 Ready 전에만 DB `SELECT 1`**(앱 settings 그대로 `python` / `-c` / 코드 3항목 — 한 문자열로 묶으면 lint·서버 dry-run 은 통과하고 실제로는 영영 NotReady, 10s × 30 = 5분 < 600) → CD 앞뒤 확인 없음.
  **`RollingUpdate` + preStop `sleep` 10초**(쿠버네티스 내장) — 없으면 SIGTERM 직후 ingress-nginx 가 몇 초간 옛 파드로 보내 502(2026-11-19 리허설 160번 중 3번 → preStop 뒤 200번 중 0번). sync-wave·`Delete=false` 없음(PVC 없음 — 앱을 지워도 데이터는 DB·RustFS), 앱 wave 2.
- `306-cdc` — **Argo CD 로 배포**(Application `cdc` — 처음부터 Argo 로 설치해 helm 릴리스 기록이 없다, 2026-11-19). kafka-connect(Debezium) Deployment ×`replicas`(2) + **required podAntiAffinity** + ClusterIP `cdc-connect`(`global.kafka.connectPort` 8083 = 300 `KAFKA_CONNECT_URL`). `BOOTSTRAP_SERVERS` 는 공용 `KAFKA_BOOTSTRAP` 을 configMapKeyRef(checksum 없음 — 표 변경 시 300 upgrade 후 `rollout restart`).
  상태는 Kafka 내부 토픽 3종(`storageTopics` — 바꾸면 커넥터가 사라진 것처럼 보이거나 스냅샷을 다시 뜬다, 첫 기동 때 Connect 가 만든다). 커넥터 등록은 차트 밖(REST · 305 화면). `terminationGracePeriodSeconds` 90, `replicationFactor` ≤ 브로커 수.
  **readiness = `/health`**(Kafka 4.2 KIP-1017 — 워커 스레드가 내부 토픽을 다 읽고 그룹에 합류한 뒤에야 200, 그 전엔 10초 뒤 503). `/connectors` 는 메모리의 설정 사본을 바로 읽어 합류 전에도 200 이라 쓰지 않는다(2026-11-19 리허설에서 새 워커가 합류 1.3초 전에 Ready → 옛 워커가 먼저 내려갔다). startupProbe `/` 10s × 30 < 600 → CD 앞뒤 확인 없음.
  `RollingUpdate` 기본값 + 노드당 1개라 **replicas ≤ 노드 수 - 1** — 3노드에 3이면 롤링 때 새 파드가 Pending → 600초 Degraded(빈 파드로 재현, 올리려면 maxSurge 0 / maxUnavailable 1). preStop 없음(Ingress 뒤가 아니고 REST 소비자는 305 CDC 화면뿐 — 리허설 중 Service 요청 실패 0).
  **`imageTag` = Dockerfile 하나의 해시**(차트 로컬, 스키마 `^[0-9a-f]{12}$`, `.gitlab/scripts/cdc-tag.sh`) — 이미지 폴더 `data_layer_debezium` 에 커넥터 JSON(`connect_json/`, 이미지에 안 들어간다)이 같이 있어 폴더 해시면 JSON 만 고쳐도 워커 롤링, `rules.yml` `changes-cdc` 도 Dockerfile + 차트.
  Harbor 이름 `kafka-connect` ≠ 앱 이름이라 ci 의 `APP_IMAGE_NAME` 은 `kafka-connect`(cd 는 `.cdc:image` 를 물려받는다). sync-wave·`Delete=false` 없음(PVC 없음 — 앱을 지워도 커넥터 설정·오프셋은 Kafka 에), 앱 wave 2.
- `307-pipeline` — **Argo CD 로 배포**(Application `pipeline` — 처음부터 Argo 로 설치해 helm 릴리스 기록이 없다, 2026-11-20). cdm-mapper 8종(`mapper.modules` range — 라벨 `app=cdm-mapper` + `cdm.mapper/module` 은 305 DQ 적용 · 매퍼 ON/OFF 와의 계약; 매퍼 replicas 는 305 화면이 0 / 1 로 정하고 Application 의 `ignoreDifferences`(jq) + `RespectIgnoreDifferences` 가 비교·sync 에서 뺀다 — Application 변경은 CD 가 적용하지 않아 `kubectl apply` 1번, values `mapper.replicas` 는 처음 만들 때만) + 컨슈머 3종 × 테넌트(`consumer.tenants` × `consumer.kinds` rdb/graph/warehouse → `cdm-consumer-<종류>-<tenant>` + env `CDM_TENANT` — 토픽 `<tenant>-cdm-topic` · 그룹 · DLQ · 비트 매핑 이름은 300 의 `{tenant}` 템플릿을 코드가 채운다, 헤더 `store_mask` 비트가 자기 저장소가 아니면 역직렬화 없이 건너뛴다(2026-12-06); 종류마다 이미지 + '코드가 읽는 이름 → 공용 키' valueFrom 번역표; warehouse 는 `hdfs: true` 로 `hdfs-client-config` 를 `/etc/hadoop/conf` 에 + `HADOOP_USER_NAME`=`global.hadoop.warehouse.user` + `checksum/hdfs-client`;
  graph 는 `NEO4J_*` ← `PLATFORM_NEO4J_*`) + `cdm-lineage-consumer` + tcp-socket-collector(hostNetwork, replicas 1 `Recreate`, `tcpSocket.nodeNames` nodeAffinity — 후보가 둘 이상이면 장비 쪽 대상 IP 가 전부를 커버해야 한다). PVC 없음.
  **readiness = 준비 파일 `/tmp/ready`**(exec `test -f`, 5초) — 리슨 포트가 없어 워커가 직접 만든다: Kafka 워커 12개는 `kafka_hook.KafkaConsumerHook.subscribe` 의 `on_assign`(파티션 배정 = 그룹 합류 — 첫 `consume()` 안이라 SR·RustFS·DQ 규칙·DB 초기화가 다 끝난 뒤), tcp 는 첫 DB 재조회 성공.
  기동 중 죽는 이미지는 파일을 못 만들어 Ready 가 한 번도 안 된다 → 진행 기한이 리셋되지 않아 600초 Degraded → CD 실패(minReadySeconds 는 재시작마다 Ready 가 반짝여 가짜 초록·기한 리셋이라 쓰지 않는다). 처리 중 이상은 범위 밖(컨슈머 lag·DLQ 알림).
  **`imageTags.<Harbor 이미지 이름>` 6개**(차트 로컬, 스키마 6키 required · `^[0-9a-f]{12}$`, 템플릿 `index .Values.imageTags "<이름>"` — consumer 는 `consumer.kinds.<종류>.image` 를 키로) = 이미지마다 Dockerfile 이 COPY 하는 입력 + `.dockerignore` 해시(`.gitlab/scripts/pipeline-tag.sh <이미지 폴더>`, 합집합 = `rules.yml` `changes-pipeline`)
  → 공용 모듈을 고치면 그걸 쓰는 이미지만 재빌드·롤링, DAG·API 만 바뀐 커밋엔 안 돈다. 빌드 컨텍스트 `data_pipeline`(`APP_BUILD_CONTEXT`), 이미지 표 `.gitlab/ci/pipeline.yml` `.pipeline:images`(cd 도 extends). 매퍼·컨슈머는 `RollingUpdate`(새 파드가 합류해 Ready → 옛 파드 종료), tcp 는 `Recreate`(교체 공백 약 3초).
  **설치 전제: Schema Registry 의 DQ 규칙**(`<raw 토픽>-value` 8개 — 매퍼는 기동 때 없으면 일부러 죽는다) → api 파드에서 `python -m data_layer_api.register_data_quality_schemas`(RustFS `schemas/raw/*` → SR, 멱등). sync-wave·`Delete=false` 없음(PVC 없음, ConfigMap → Deployment 는 kind 순서), 앱 wave 2.
  타임아웃 사슬: `global.env.DATA_QUALITY_RESTART_DRAIN_TIMEOUT`(180, 305 가 `gracePeriodSeconds` 로 실어 보낸다) + 재기동 대기 60 = 240 < 305 `proxyReadTimeout`(300) — 하나를 올리면 같이. `terminationGracePeriodSeconds`(300)는 사슬 밖.
  **장애 보고**(2026-12-13): 매퍼·컨슈머 3종·계보가 예외로 끝나기 직전 `data_pipeline/core/failure.py` 가 300 `AIRFLOW_API_URL` 로 DAG `FAILURE_REPORT_DAG` 를 실행한다(conf = Failure DTO, 계정 `FAILURE_REPORT_*`, 요청 타임아웃 `FAILURE_REPORT_TIMEOUT`) → 이력(DAG 실행 목록) + Discord 는 Airflow 몫. run_id = 엔진-인스턴스-10분 구간이라 CrashLoop 재보고는 409 로 한 번만. conf 는 DAG `params` 가 검증한다(2026-12-19, 필수 engine·instance·error_type·message / 선택 pod·where·occurred_at 은 빠지면 `-`) → 위반은 400 + 필드·사유(DAG 실행이 안 생겨 사유는 엔진 로그 `Airflow 거절` 줄에만). 보고 실패는 로그만 남기고 원래 예외로 죽는다(OOMKill·SIGKILL 은 못 잡는다).
- `308-spark` — **Argo CD 로 배포**(Application `spark` — 처음부터 Argo 로 설치해 helm 릴리스 기록이 없다, 2026-12-30). Spark on K8s **작업 창구**: Deployment `spark-workbench` 1(`kubectl exec` 로 spark-submit — Service·Ingress·PVC·hook 없음), executor 는 잡마다 파드(권한 = 300 바인딩). `nodeNames` nodeAffinity(`global.nodes` 검사).
  **initContainer `prepare` = 설정 생성 + 연결 확인**: `spark-defaults` 에 `spark.driver.host`·`driver.pod.name`·DB 계정(`<clusterName>-app-user` secretKeyRef)을 덧붙여 emptyDir `spark-conf`(`/tmp/spark-conf`)에 쓰고, `spark-sql --master local[1]`(303 카탈로그) + `FsShell -test -d /warehouse`(301)가 통과할 때까지 10초마다 재시도 → 그래서 `workbench` 에 readiness 프로브가 없다('실행 중 = Ready'). liveness 도 일부러 없다(오탐에 도는 잡이 죽는다).
  sync-wave ConfigMap 2개(0) → Deployment(1), 앱 wave 2. `RollingUpdate` + preStop(`pgrep -x java` 대기, grace 1800) → 배포가 도는 잡을 끊지 않는다. `resources.requests` 250m/1536Mi 유지(BestEffort 면 드라이버가 먼저 쫓겨난다). CD 앞뒤 확인 없음.
  **`imageTag` = `data_pipeline/data_layer_spark` 폴더 해시**(차트 로컬, 스키마 `^[0-9a-f]{12}$`, `dir-hash.sh`) — workbench 와 executor(`spark.kubernetes.container.image`)가 같은 값. `changes-spark` 에 `spark_jobs` 는 없다(hostPath — 잡 코드만 바뀐 커밋엔 빌드·배포 없음).
  PySpark 코드는 읽기 전용 hostPath `/data_layer_project/data_pipeline/data_layer_airflow/spark_jobs`(304 `repo.hostPath` 아래라 304-airflow-rsync 가 맞춘다, `type: Directory` — 마지막 파일을 지우면 git 이 폴더를 없애 다음 파드가 안 뜬다). ⚠ 하위 폴더를 직접 마운트해서, 체크아웃이 그 폴더를 지웠다 다시 만들면 떠 있던 파드의 `/opt/spark/jobs` 가 빈 폴더가 된다(첫 merge 의 code-sync 때 발생) → 파드 삭제.
  ConfigMap `spark-defaults` + `spark-hadoop-config`(307 `hdfs-client-config` 와 같은 내용의 사본) + `checksum/*`. `spark.kubernetes.hadoop.configMapName` 은 cluster 모드에서만 executor 로 전달된다(3.5.9 소스) — client 모드인 여기선 Iceberg 가 드라이버의 Hadoop 설정을 태스크에 실어 보낸다.
  카탈로그 `cdm` = 303 `iceberg_catalog` JDBC, warehouse = `hdfs://<nameservice>/warehouse`(307 warehouse 컨슈머 pyiceberg 와 같은 곳 — `catalog` 이름이 다르면 서로 테이블이 안 보인다).
  `jdbc.schema-version=V1` 금지(pyiceberg 모델에 없는 컬럼). `spark.kubernetes.driver.pod.name` 이 창구 이름으로 박혀 있어 cluster 모드면 덮어쓴다. exec 세션이 끊기면 잡도 끝난다(긴 잡은 `nohup`).
- `400-test-rdb` — CDC 소스 RDB 4종(cdc-oracle · cdc-mssql · cdc-postgres · cdc-mysql): STS 1 + ClusterIP + 초기화 ConfigMap(`files/*-initdb.*` 를 `tpl`) + 자기 Secret `test-rdb-secrets`(`secrets.cdcSourceDbPassword` = `data_pipeline/.env` 의 `CDC_SOURCE_DB_PASSWORD`).
  300번대의 **입력을 흉내 내는 테스트 픽스처**라 400 — 300번대 오브젝트를 하나도 참조하지 않는다(공용 ConfigMap/Secret 도). Service 이름·포트·계정/DB 이름이 Debezium 커넥터 JSON·Airflow `cdc_*` 커넥션과의 대외 계약이고 **초기화 스크립트가 이 스택의 본체**다
  (셋은 이미지 첫 기동 훅 — 빈 볼륨에서만 → 고치면 PVC `data-cdc-<db>-0` 삭제; mssql 만 hook Job `cdc-mssql-init`, `backoffLimit 3`+`OnFailure` 인 유일한 hook — **`--timeout 20m`**). `storageClass: local-path`. NodePort 없음(port-forward). ⚠ `helm uninstall` 은 PVC 를 남긴다.

**스택 간 의존성은 코드에 없다.** 순서는 번호가 담당하고 사이에 Terraform/Helm 이 모델링 못 하는 수동 단계가 있다:
Ansible 선행작업(`longhorn_prereq`·`kafka_prereq`·`hadoop_prereq`·`elasticsearch_prereq`·`rustfs_prereq`·`airflow_repo_prereq`·`user_open_files`(inotify 한도 — 302 Alloy)·`etc_hosts`) → 이미지 빌드/push(200 뒤, 300 전) → RustFS `config` 시드(301-rustfs 뒤) → 커넥터 등록·`cdc_*` Airflow 커넥션(306/400 뒤).
Argo 앱은 104 apply → `gitlab-ci` 토큰을 GitLab 변수 `ARGOCD_AUTH_TOKEN` 에 등록 → `kubectl apply -f argocd/<앱>.yaml` → 첫 CD 잡이 `imageTag` 를 넣어야 렌더된다(그 전 `ComparisonError` 는 정상). 클러스터에 아직 없는 차트는 CD 의 시작 전 green 이 막으므로 첫 설치를 MR 단계에서 손으로 1회(아래 'Argo CD').
`/warehouse`·버킷은 hook Job 이 만든다. 차트 사이의 값 전달은 오브젝트 **이름**(ConfigMap/Secret/Service)과 `values.common.yaml` 의 같은 원본으로 — `terraform output` 은 Terraform 스택 사이에만.

## 명령어

```bash
# Terraform 스택 (100~200) — 스택마다 각자 init 부터, 루트에서는 -chdir
terraform -chdir=100-base init && terraform -chdir=100-base plan
terraform -chdir=100-base fmt -check && terraform -chdir=100-base validate

# Helm 차트 (300 이후) — 항상 -f values.common.yaml, 릴리스 네임스페이스는 data-layer (300 만 default)
helm lint 400-test-rdb -f values.common.yaml                                     # 문법 + values.schema.json
helm template test-rdb ./400-test-rdb -f values.common.yaml                      # 렌더 확인 (클러스터 접근 없음)
helm template test-rdb ./400-test-rdb -f values.common.yaml | kubectl diff -f -  # 라이브와 대조
helm template test-rdb ./400-test-rdb -f values.common.yaml | kubectl apply --dry-run=server -f - # API 서버 검증 (CR 을 가진 303 은 필수)
helm install data-layer-base ./300-data-layer-base -f values.common.yaml -f values.common.secret.yaml -n default          # 300 만 default

# Argo 앱 차트 (301-elasticsearch · 301-hadoop · 301-kafka · 301-rustfs · 301-neo4j · 302-monitoring · 303-postgres · 304-airflow · 304-airflow-rsync · 305-api · 306-cdc · 307-pipeline · 308-spark) — imageTag 가 필수라 해시를 직접 넣는다 (경로는 이 디렉토리 기준)
HASH=$(sh ../.gitlab/scripts/dir-hash.sh ../data_pipeline/data_layer_elasticsearch)
helm lint 301-elasticsearch -f values.common.yaml --set-string imageTag=$HASH
argocd app get elasticsearch --show-params                                  # Synced/Healthy + 주입된 imageTag (배포는 CD 잡)
HASH=$(sh ../.gitlab/scripts/dir-hash.sh ../data_pipeline/data_layer_hadoop)   # 301-hadoop 도 같은 방식 (스키마 없이 템플릿 required)
helm lint 301-hadoop -f values.common.yaml --set-string imageTag=$HASH
argocd app get hadoop --show-params
H=../.gitlab/scripts/dir-hash.sh; P=../data_pipeline                          # 301-kafka 는 이미지 4종 → imageTags.* 4개
TAGS="--set-string imageTags.kafka=$(sh $H $P/data_layer_kafka) --set-string imageTags.schemaRegistry=$(sh $H $P/data_layer_kafka_schema_registry) --set-string imageTags.kafkaUi=$(sh $H $P/data_layer_kafka_ui) --set-string imageTags.kafkaExporter=$(sh $H $P/data_layer_kafka_exporter)"
helm lint 301-kafka -f values.common.yaml $TAGS
argocd app get kafka --show-params
CI_PROJECT_DIR=.. KAFKA_GREEN_RETRIES=1 sh ../.gitlab/scripts/kafka-green.sh   # CD 와 같은 Kafka green (노드에서 — 노드IP:9404 직결)
HASH=$(sh ../.gitlab/scripts/dir-hash.sh ../data_pipeline/data_layer_rustfs)   # 301-rustfs — 이미지 1개(RustFS + mc)
helm lint 301-rustfs -f values.common.yaml --set-string imageTag=$HASH
argocd app get rustfs --show-params
kubectl -n data-layer exec rustfs-0 -- sh -c 'for i in 0 1 2; do curl -s -o /dev/null -w "rustfs-$i %{http_code}\n" http://rustfs-$i.rustfs-headless.data-layer.svc.cluster.local:9000/health/ready; done'   # CD 의 rustfs-green 과 같은 확인 (노드에선 클러스터 DNS 가 안 풀려 파드 안에서)
HASH=$(sh ../.gitlab/scripts/dir-hash.sh ../data_pipeline/data_layer_neo4j)    # 301-neo4j — 이미지 1개(neo4j FROM 한 줄)
helm lint 301-neo4j -f values.common.yaml --set-string imageTag=$HASH
argocd app get neo4j --show-params
kubectl -n data-layer exec deploy/neo4j -- sh -c 'cypher-shell -u "$PLATFORM_NEO4J_USER" -p "$PLATFORM_NEO4J_PASSWORD" "RETURN 1"'   # readiness 의 첫 쿼리와 같은 확인 (CD 는 앞뒤 확인 없음)
SETS="$(for d in alloy prometheus grafana; do echo "--set-string imageTags.$d=$(sh $H $P/data_layer_$d)"; done) --set-string imageTags.statsdExporter=$(sh $H $P/data_layer_statsd_exporter)"   # 302-monitoring 은 이미지 4종 → imageTags.* 4개
helm lint 302-monitoring -f values.common.yaml $SETS
argocd app get monitoring --show-params
curl -s http://data-layer-prometheus/api/v1/targets | python3 -c "import sys,json,collections; print(collections.Counter((t['labels']['job'],t['health']) for t in json.load(sys.stdin)['data']['activeTargets']))"   # readiness 로 못 잡는 '/targets 가 빈다' 확인
TAG=$(sh ../.gitlab/scripts/postgres-tag.sh ../data_pipeline/data_layer_postgres)   # 303-postgres — 태그 = <PG 버전>-<해시> (CNPG 가 앞 숫자를 PG 버전으로 읽는다)
helm lint 303-postgres -f values.common.yaml --set-string imageTag=$TAG
helm template postgres 303-postgres -f values.common.yaml --set-string imageTag=$TAG | kubectl apply --dry-run=server -f -   # CR 이라 CNPG 웹훅까지
argocd app get postgres --show-params
(cd .. && CI_PROJECT_DIR=$PWD GITLAB_SCRIPTS_DIR=$PWD/.gitlab/scripts APP_IMAGE_DIR=$PWD/data_pipeline/data_layer_postgres APP_IMAGE_TAG_SCRIPT=postgres-tag.sh ARGOCD_APP=postgres POSTGRES_GREEN_RETRIES=1 sh .gitlab/scripts/postgres-green.sh)   # CD 와 같은 green
TAG=$(sh ../.gitlab/scripts/airflow-tag.sh ../data_pipeline/data_layer_airflow)   # 304-airflow — 태그 = 빌드 입력 3파일 해시 (DAG 코드는 해시에 없다)
helm lint 304-airflow -f values.common.yaml --set-string imageTag=$TAG
argocd app get airflow --show-params
curl -s http://data-layer-airflow/api/v2/monitor/health                     # metadatabase · scheduler · dag_processor = healthy (CD 는 앞뒤 확인 없음)
TAG=$(sh ../.gitlab/scripts/api-tag.sh ../data_pipeline/data_layer_api)      # 305-api — 태그 = Dockerfile 이 COPY 하는 입력 해시 (빌드 컨텍스트 data_pipeline)
helm lint 305-api -f values.common.yaml --set-string imageTag=$TAG
argocd app get api --show-params
curl -s http://data-layer-api/health                                         # {"status":"ok"} (CD 는 앞뒤 확인 없음 — startupProbe 가 첫 Ready 전에 DB 를 본다)
TAG=$(sh ../.gitlab/scripts/cdc-tag.sh ../data_pipeline/data_layer_debezium)   # 306-cdc — 태그 = Dockerfile 하나의 해시 (connect_json 은 해시에 없다)
helm lint 306-cdc -f values.common.yaml --set-string imageTag=$TAG
argocd app get cdc --show-params
kubectl -n data-layer exec deploy/cdc-connect -- curl -s localhost:8083/health   # healthy = 그룹 합류 완료 (readiness 와 같은 경로, CD 는 앞뒤 확인 없음)
T=../.gitlab/scripts/pipeline-tag.sh                                        # 307-pipeline 은 이미지 6종 → imageTags.<Harbor 이름> 6개 (이미지마다 COPY 입력 해시)
SETS="$(for x in cdm-mapper:data_layer_mappers cdm-consumer-rdb:cdm_consumer_rdb cdm-consumer-graph:cdm_consumer_graph cdm-consumer-warehouse:cdm_consumer_warehouse cdm-lineage-consumer:data_layer_lineage_consumer tcp-socket-collector:data_layer_tcp_socket; do echo "--set-string imageTags.${x%%:*}=$(sh $T $P/${x#*:})"; done)"
helm lint 307-pipeline -f values.common.yaml $SETS
argocd app get pipeline --show-params
kubectl -n data-layer get deploy | grep -E 'cdm-|tcp-socket'                 # 13개 1/1 — readiness = /tmp/ready (그룹 합류 · tcp 는 첫 DB 재조회), CD 는 앞뒤 확인 없음
TAG=$(sh ../.gitlab/scripts/dir-hash.sh ../data_pipeline/data_layer_spark)     # 308-spark — 태그 = 폴더 해시 (spark_jobs 는 hostPath 라 해시에 없다)
helm lint 308-spark -f values.common.yaml --set-string imageTag=$TAG
argocd app get spark --show-params
kubectl -n data-layer logs deploy/spark-workbench -c prepare | tail -1       # [prepare] OK = 카탈로그 · HDFS 확인 통과 (CD 는 앞뒤 확인 없음)

# 이미지 빌드/push (200-harbor apply 뒤, 300번대 설치 전 — Terraform/Helm 밖 수동 단계)
/data_layer_project/data_pipeline/scripts/build_and_push.sh <TAG>   # 27종 전부 → data-layer-harbor:80/data-layer/<name>:<TAG>
/data_layer_project/data_pipeline/scripts/build_and_push.sh <TAG> <이름>...   # 선별 (Argo 앱 이미지 — 303 postgres · 304 airflow · rsync · 305 api · 306 kafka-connect · 307 cdm-*·tcp-socket-collector 6종 · 308 spark 포함 — 는 MR CI 가 해시 태그로 빌드한다)
sh /data_layer_project/data_pipeline/scripts/harbor_backup.sh backup | list | restore   # Harbor 이미지 ↔ RustFS harbor-backup (ap 에서, restore 는 HARBOR_PASSWORD)

# 노드 선행작업 (../Infrastructure-as-Code-Ansible/bin/ — 2인자: <Ansible 절대경로 = /data_layer_project/Infrastructure-as-Code-Ansible> <all|태그>)
bin/start_kafka_prereq.sh / start_hadoop_prereq.sh / start_elasticsearch_prereq.sh / start_rustfs_prereq.sh / start_longhorn.sh <경로> all
bin/start_airflow_repo_prereq.sh <경로> all      # 디렉토리 + rsync   / sync → 수동 DAG 반영만 (상시는 304-airflow-rsync)
bin/start_server_configuration.sh <경로> etc_hosts
```

| 차트 | 릴리스 이름 | 비고 |
|---|---|---|
| 300-data-layer-base | `data-layer-base` | `-n default`, `--create-namespace` 금지, `-f values.common.secret.yaml` 필수 |
| 301-elasticsearch / 301-hadoop / 301-kafka / 301-rustfs / 301-neo4j / 302-monitoring / 303-postgres / 304-airflow / 304-airflow-rsync / 305-api / 306-cdc / 307-pipeline / 308-spark | Argo 앱 `elasticsearch` / `hadoop` / `kafka` / `rustfs` / `neo4j` / `monitoring` / `postgres` / `airflow` / `airflow-rsync` / `api` / `cdc` / `pipeline` / `spark` | helm 으로 배포하지 않는다 — develop merge 후 CD 잡 (303 은 103 apply 이후, airflow-rsync 는 원본 디렉토리·개인키가 hostPath 라 없으면 파드가 안 뜬다, api 는 startupProbe 가 303 DB 접속을 확인한다, cdc 는 readiness `/health` 가 Connect 그룹 합류를 본다, pipeline 은 readiness `/tmp/ready` 가 컨슈머 그룹 합류를 본다 — 매퍼는 SR 에 DQ 규칙이 먼저 있어야 뜬다, spark 는 initContainer `prepare` 가 303 카탈로그·301 HDFS 접속을 확인한다) |
| 400-test-rdb | `test-rdb` | `--timeout 20m` |

**`terraform apply`/`destroy` 와 `helm install`/`upgrade`/`uninstall`, `argocd app set`/`sync`/`delete`·`kubectl apply -f argocd/*.yaml` 은 사용자(또는 CD 잡)가 실행한다.** Claude 는 파일 작성과 `plan`/`fmt`/`validate`/`helm lint`/`helm template`/`--dry-run=server`·`argocd app get` 수준 검증까지만 하고 실행 명령어는 안내로 제공할 것.
`global.imageTag` 를 올릴 때는 이름 인자 없이 전부 push 한다 — 선별 빌드하면 나머지 차트가 **없는 태그**를 가리켜 다음 upgrade 에서 ImagePullBackOff(Argo 앱의 해시 태그 — 303 은 `<PG 버전>-<해시>`, 304 는 빌드 입력 3파일 해시, 305 는 Dockerfile 이 COPY 하는 입력 해시, 306 은 Dockerfile 하나의 해시, 307 은 이미지마다 COPY 입력 해시, 308 은 폴더 해시 — 는 별도 규칙). 지금 `global.imageTag` 를 쓰는 차트는 400 뿐이다.

## 규칙 (이 저장소의 비자명한 결정들)

### 공통

- **버전은 전부 정확 고정.** `>=`, `~>` 금지 — CLI(`required_version`)·프로바이더·서드파티 차트 모두. 자체 차트 `Chart.yaml` `version` 은 전부 0.1.0(`appVersion` 없음), 올릴 때는 사람이 명시적으로. 새 버전을 박기 전에 레지스트리(registry.terraform.io, 차트 index.yaml)에서 실존 확인.
- **리소스가 없는 프로바이더는 선언하지 않는다.** 100/101/103 은 helm 하나, 102 는 helm + kubernetes(MetalLB CR), 104 는 helm + time(`time_static`), 200 은 helm + harbor.
- **환경마다 달라야 하는 값은 default 를 주지 않는다** — Terraform 은 `variables.tf` default 없이 `terraform.tfvars` 강제, Helm 은 `values.schema.json` `required`(차트가 실제로 참조하는 `global` 키만).
- 파일 분리: Terraform 은 `versions.tf` `providers.tf` `variables.tf` `terraform.tfvars`(`secrets.auto.tfvars`) + 컴포넌트별 tf — **`main.tf` 금지**. Helm 은 `Chart.yaml` `values.yaml` `values.schema.json` `.helmignore` `templates/*.yaml` `templates/NOTES.txt` `README.md`(+ 운영 절차가 있으면 `RUNBOOK.md` — 301-neo4j·301-rustfs·303).
- 주석은 한국어, "무엇"이 아니라 **"왜"**. 한 주제 2~4줄, 반복·회고·자명한 서술 금지. **섹션 배너는 아래 형식 하나**(기준: `200-harbor/variables.tf` · `301-kafka/templates/kafka-statefulset.yaml`). 개별 리소스/필드에는 배너 대신 `# ...` 한두 줄.

```hcl
# ===============================================
# [섹션명]
#
# 핵심 설명
# ===============================================
```

- `description` 은 한 줄 사실 서술(`<<-EOT` 금지). `helm_release` values 는 인라인 `yamlencode()`, 한 화면을 넘으면 별도 파일.
- 최소주의: remote backend · atomic · modules 는 필요가 생기기 전까지 도입하지 않는다. Argo CD 도 차트 단위로만 — CD 잡이 준비된 차트부터 `argocd/` 에 올린다(자동 sync·app-of-apps 는 아직 없다).

### Helm 차트 규약

- **`global.*` 은 차트에 정의하지 않는다.** 두 차트 이상이 같은 값을 보면 `global` 로 올린다(300 의 ConfigMap 이 참조하는 값 포함). 소비처가 300 하나뿐인 리프(`secrets.neo4jPassword`·`grafanaAdmin*`·`dataLayerApiKey`)는 이름을 바꿔도 300 렌더는 통과하고 소비 워크로드만 조용히 깨진다.
- **접속 주소는 값이 아니라 파생값** — 원본(노드 표·clusterName·namespace·포트)에서 `_helpers.tpl` 이 조립한다. **`_helpers.tpl` 은 값 '변환'이 끼는 조합만**(FQDN, `urlquery` DSN, 표 → 목록); 단순 연결(레지스트리+태그)·정적 블록(라벨·envFrom)은 템플릿에 직접. 정본은 304 README '차트 규약'.
- **공용 ConfigMap/Secret 의 키는 '읽는 이름'당 하나.** 다른 이름으로 읽는 워크로드는 300 에 사본 키를 두지 않고 자기 `env:` 에 `valueFrom` 으로 번역한다(301-rustfs `RUSTFS_ACCESS_KEY/SECRET_KEY`, 302 `GF_SERVER_ROOT_URL`, 305 `COLLECTOR_DB_USER/PASSWORD`, 306 `BOOTSTRAP_SERVERS`, 307 `*_PG_DSN`·`NEO4J_*`·`TCP_SOCKET_*`).
  종류별 튠 노브(`CDM_CONSUMER_<종류>_BATCH_*`·`*_LOG_LEVEL`)는 값이 같아도 독립 노브라 합치지 않는다. 사본 키를 지울 때는 **소비 차트 먼저 upgrade, 300 은 나중에**.
- **300 공용 ConfigMap 의 값 키는 `global.env` 한 곳**(키 이름 = env 이름) — 추가·변경은 values.common.yaml 만 고친다(`configmap.yaml` 은 `range` 라 그대로, 필수로 고정하려면 300 스키마 `env.required` 에도).
  값은 따옴표 문자열만(따옴표 없는 `60.0` → `"60"`, `1000000` → `"1e+06"` 으로 렌더된다 — 스키마가 string 강제). 조립 19키·Secret 11키는 `env` 에 두면 스키마 `false` 로 실패한다 → 주소는 `configmap.yaml` 에서 조립, 인증정보는 `global.secrets`.
- **설정 ConfigMap 과 파드가 같은 릴리스면 `checksum/<이름>: {{ include ... | sha256sum }}`** 을 파드 템플릿에 심어 `helm upgrade` 만으로 롤아웃(307 warehouse · 308 · 304 · 304-airflow-rsync · 301-kafka · 301-hadoop · 302 — 모두 Argo 앱이라 Argo sync 만으로 롤아웃. checksum 은 렌더 결과 전체라 ConfigMap 템플릿의 주석만 고쳐도 롤링된다). 다른 릴리스(300 을 읽는 306 등)면 README 에 '사람이 재기동'.
- **hook Job**: `spec.template` 불변은 `helm.sh/hook-delete-policy` 로 푼다 — `before-hook-creation,hook-succeeded`(301-kafka·hadoop·rustfs: 성공하면 스스로 사라짐) / `before-hook-creation`(400 `cdc-mssql-init`: 남는다).
  Argo 앱(301-hadoop · 301-kafka · 301-rustfs)에서는 helm hook 이 PostSync 훅으로 바뀌어 매 sync 마다 돈다 — 예산의 바깥은 helm `--timeout` 대신 CD 의 `ARGOCD_WAIT_TIMEOUT`.
  워크로드보다 **먼저** 돌아야 하는 Job(304 `airflow-init` — migrate)은 helm hook 대신 Argo `Sync` 훅 + `sync-wave` 로 직접 적는다(PostSync 는 앞 리소스 Healthy 뒤라 교착, PreSync 는 Secret 보다 먼저라 첫 설치에 Secret 이 없다).
  대기 예산은 **스크립트 루프 < `activeDeadlineSeconds` < helm `--timeout`** 으로 닫고 명령에 `--timeout` 을 적어 둔다(기본 5m). 실패 로그를 남기려면 `backoffLimit: 0` + `restartPolicy: Never` 한 쌍(400 mssql 만 3+OnFailure 예외). hook 리소스는 `helm uninstall` 이 지우지 않는다 — 남은 Job 은 `kubectl delete job`.
- **`helm uninstall` 의 결과는 차트마다 다르다 — README '주의' 를 먼저 읽는다.** 네임스페이스째(300) / PVC 잔존(400). 301-elasticsearch · 301-hadoop · 301-kafka · 301-rustfs · 301-neo4j · 302-monitoring · 303-postgres · 304-airflow · 304-airflow-rsync · 305-api · 306-cdc · 307-pipeline · 308-spark 는 Argo 앱이라 `helm uninstall` 대상이 아니다(ES·hadoop 은 이관 전 helm 릴리스 기록이 남아 있어 uninstall 하면 Argo 관리 오브젝트가 지워진다, kafka·rustfs·neo4j·monitoring·postgres·airflow·airflow-rsync·api·cdc·pipeline·spark 는 처음부터 Argo 로 설치해 기록이 없다 — airflow-rsync 는 앱을 지워도 노드 코드는 남고 동기화만 멈춘다, api 는 PVC 가 없어 데이터는 DB·RustFS 에 그대로, cdc 는 PVC 가 없어 커넥터 설정·오프셋이 Kafka 내부 토픽에 그대로 — 다시 설치하면 같은 커넥터가 이어서 돈다, pipeline 은 PVC 가 없어 진행 위치는 Kafka 컨슈머 그룹 오프셋에, 데이터는 DB·Neo4j·HDFS 에 그대로 — 다시 설치하면 오프셋부터 이어서 처리한다, spark 는 PVC 가 없어 테이블은 303·HDFS 에, 잡 코드는 노드에 그대로). Argo 앱 삭제(`argocd app delete`, 기본 연쇄)는 PV·StorageClass(`Delete=false`)와 PVC(STS 소유 — 301-neo4j·302 는 PVC 자체에 `Delete=false`, 303 은 PVC 의 주인인 Cluster 에 `Delete=false,Prune=false`)를 남긴다. 303 의 `kubectl delete cluster` 는 PVC 까지 지운다 = 데이터 소실.
  PVC 선택 삭제는 `app.kubernetes.io/name` 까지 걸어서 — `part-of=data-layer` 만으로 지우면 다른 차트의 PVC 까지 잡힌다.
- **StatefulSet 의 `serviceName`·`podManagementPolicy` 는 불변** → `kubectl delete sts <이름> --cascade=orphan` 후 `helm upgrade`(Argo 앱은 다시 sync — 같은 라벨의 파드를 재기동 없이 입양).
- **hostNetwork + 정적 local PV 패턴(301-kafka · 301-hadoop · 301-elasticsearch)**: 자기 StorageClass(no-provisioner, WaitForFirstConsumer, Retain) + 노드마다 PV 를 range 로 찍고 `claimRef` 로 STS PVC 이름(`<volume>-<sts>-<ordinal>`)에 미리 묶는다.
  `podManagementPolicy: Parallel`(쿼럼 교착 방지) + `updateStrategy: RollingUpdate`(3차트 모두 — readiness 가 롤링 게이트: ES green · HDFS 구성요소별 · Kafka URP 0 + 쿼럼 Lag) + `dnsPolicy: ClusterFirstWithHostNet` + `fsGroup: 0` + `fsGroupChangePolicy: OnRootMismatch`. 노드 디렉토리는 Ansible 이 root:root **2770**(setgid — `0770` 이면 재기동마다 전체 chown). `Released` PV 는 `claimRef.uid` 만 patch(301-kafka README 'PV 재사용').
  ⚠ `rollingUpdate` 를 적지 않아 partition 기본값이 비어 있다 — 템플릿이 없는 이미지를 가리킨 채 롤링이 막히면 파드만 지우지 말고 STS 를 지운 뒤 다시 sync(파드는 옛 revision 으로 재생성될 수 있고, 첫 파드 혼자로는 쿼럼을 못 만들어 교착 — 301-kafka 첫 설치 때).
  301-rustfs 도 같은 정적 local PV · `Parallel` · `RollingUpdate` · `fsGroup: 0` 이지만 **파드 네트워크**다 — 클라이언트가 광고 주소로 다시 붙지 않고 Service 하나로만 붙어서 노드 IP 가 필요 없다(노드끼리는 headless DNS, `publishNotReadyAddresses`).
- **YAML 은 1.1 이다**(helm/kubectl) — 8진수 `0755` 그대로, 셸 `${VAR}` 이스케이프 불필요. Terraform `yamldecode`(1.2)와 반대.
- **`resources.requests` 는 주석 처리한 차트가 있다**(301-hadoop · 304 코어+init · 304-airflow-rsync · 305 · 306 · 307 · 400 — 노드 2 vCPU/약 3GB 여유 부족, 대가는 BestEffort). 301-kafka · 301-rustfs · 301-neo4j · 301-elasticsearch · 302 · 303 · 308 은 유지. limits 는 301-rustfs 의 `memory` 1Gi 하나뿐이고(위 301-rustfs 항목) JVM 은 힙 고정.
- 릴리스 네임스페이스: 300 만 `default`, 나머지 `data-layer`. `helm template` 은 CRD 를 검증하지 않으므로 CR 을 가진 303 은 `--dry-run=server` 로 한 번 더.

### 시크릿

- Terraform: `sensitive = true` + **`secrets.auto.tfvars`**(200-harbor 만, `.example` 동봉). `terraform.tfvars` 에는 시크릿을 넣지 않는다(⚠ 현재 104 의 bcrypt 해시가 예외 상태 — 위 104 항목).
- CI/CD 자격증명(Harbor 계정·SSH 키·Webhook·`ARGOCD_AUTH_TOKEN`)은 GitLab CI/CD 변수 — 저장소에 두지 않는다. 비민감 설정값만 `.gitlab-ci.yml` `variables`.
- Helm: 공유 자격증명은 `global.secrets`(300 이 Secret 두 개로), 한 차트만 쓰는 것은 그 차트 values `secrets.*`(304 fernet/JWT/admin, 400 소스 DB 비밀번호). 개발 평문 규약(운영 전환 시 SealedSecrets/SOPS). Secret 은 typed 오브젝트(`stringData`)로만, `kubectl create secret` 금지.
- **비밀값 파일 `values.common.secret.yaml`**(2026-12-19 — 저장소 밖, 루트 `.gitignore`, 형식은 커밋된 `.example`) — **300 만 읽는 비밀값 6개**(`grafanaAdminUser/Password` · `dataLayerApiKey` · `discordWebhookUrl` · `failureReportUsername/Password`)를 둔다. 300 명령은 전부 `-f values.common.yaml -f values.common.secret.yaml`(빠지면 300 스키마가 6키 missing 으로 막는다). 계기: 공개 저장소에 평문으로 둔 Discord 웹훅이 두 번 연달아 삭제됐다(2026-12-13 · 12-19 — URL 자체가 자격증명이라 아는 사람은 누구나 지운다; 옛 '웹훅 평문' 예외는 폐기).
  Argo 앱(301-neo4j · 303 · 304)이 읽는 7개(`postgres*` · `objstore*` · `neo4j*` · `collectorCryptoKey`)는 **옮기지 못한다** — Argo 는 git 의 `values.common.yaml` 만 렌더하므로 빼면 303·304 렌더가 깨진다(옮기려면 SealedSecrets/SOPS 같은 Argo 가 읽는 방식이 필요). 옮긴 6개 중 웹훅 외 5개는 이미 git 이력에 있어 값을 바꿔야 의미가 있다.
  웹훅 교체: Discord 에서 새로 만들기 → secret 파일 값 교체 → `helm upgrade data-layer-base`(두 파일) → `kubectl -n data-layer delete pod -l app=grafana`(env 는 기동 때만 읽는다, spec 을 안 바꿔 Argo drift 없음). 장애 알림 DAG(`logwriterdetail`)은 2026-12-24 부터 scheduler 파드 안(LocalExecutor)에서 돌아 **scheduler 도 재시작해야 한다**(`kubectl -n data-layer delete pod -l app=airflow-scheduler` — 안 하면 옛 웹훅으로 보내 실패). CI 알림 웹훅은 GitLab 변수 `ALERT_WEBHOOK_DISCORD`(Masked) — 300 과 다른 웹훅을 쓴다.
- **저장소 루트 `.gitignore` 가 `*.tfstate` · `*.tfstate.*` · `secrets.auto.tfvars` · `values.common.secret.yaml` 을 무시한다** → state 와 Terraform·Helm 시크릿은 실행 머신(ap) 로컬 파일뿐이다(백업은 사람이). `terraform.tfvars` · `.terraform.lock.hcl` 은 커밋, `.terraform/` 은 무시.

### kubernetes_manifest + templatefile (Terraform — 102-ingress 의 MetalLB CR 뿐)

- 표준형 `manifest = yamldecode(templatefile("${path.module}/manifests/<파일>.yaml.tftpl", {...}))`. **템플릿 1파일 = YAML 문서 1개**(`---` 다중 문서는 plan 실패).
- `yamldecode` 는 YAML 1.2 — **8진수는 `0o755`**(`0755` 는 십진수 755 로 조용히 들어간다). 셸 변수는 `$${VAR}`. `--dry-run=server` 교차검증은 JSON 으로(YAML 재덤프는 `Y` 가 불리언이 된다).
- `for_each` 키는 안정적인 문자열(리스트 인덱스 금지). API 서버가 기본값을 채우는 필드(probe `timeoutSeconds` 등)는 명시(아니면 `unexpected new value ... was null`). 컨테이너 추가는 목록 맨 뒤(위치 병합). Job `spec.template` 불변은 `apply -replace`.

### 쿠버네티스 규약

- 모든 매니페스트에 `namespace: {{ .Values.global.namespace }}`, 공통 라벨 `app.kubernetes.io/part-of: data-layer`(+ `app`·`app.kubernetes.io/name`, 다중 구성요소는 `component`). 선택 삭제할 PVC 에는 `app.kubernetes.io/name` 까지.
- env 기본형은 `envFrom: [configMapRef: data-layer-env, secretRef: data-layer-secrets]` + 워크로드 전용 `env:`. **예외**: 301-rustfs·301-neo4j(서버가 `RUSTFS_*`/`NEO4J_*` 접두 env 를 설정으로 해석 → secretKeyRef), 400(픽스처에 플랫폼 자격증명 금지 → 자기 Secret), 미들웨어(301-kafka 브로커 · 301-hadoop · 301-elasticsearch · 302 alloy/prometheus · 308 — 앱 env 불필요).
- **모든 파드 spec 에 `enableServiceLinks: false`**(도커 링크식 Service env 가 설정을 조용히 덮는다 — `SCHEMA_REGISTRY_PORT` 사고). 예외는 303(CNPG 소유).
- **`data-layer` 안의 오브젝트를 `kubectl` 로 직접 수정하지 말 것**(Helm 3-way merge 가 되돌리거나 충돌, Argo 앱은 다음 sync 가 덮는다). 예외는 문서화된 수동 단계뿐(노드 라벨, RustFS `config` 시드, 커넥터/Airflow 커넥션 등록, `--cascade=orphan` 재입양, 305 매퍼 ON/OFF 의 매퍼 replicas — Argo 비교에서 뺐다).
- 이미지는 예외 없이 Harbor 경유(`{{ .Values.global.harborRegistry }}/data-layer/<name>:{{ .Values.global.imageTag }}`), `imagePullPolicy: IfNotPresent`. 서드파티(prometheus·alloy·neo4j·elasticsearch·test-rdb 4종)도 `FROM` 한 줄 Dockerfile 로(rustfs 는 공식 이미지 + `mc` 다단계) `build_and_push.sh` `IMAGES` 에서 함께(노드 containerd 가 Harbor 만 insecure 신뢰). 태그는 불변(재사용하면 IfNotPresent 라 롤아웃이 조용히 안 일어난다). 예외는 Argo 앱의 `imageTag`·`imageTags.*`(디렉토리 해시 — 차트 로컬 값, 303 은 앞에 PG 버전, 304 는 빌드 입력 3파일만, 305 는 Dockerfile 이 COPY 하는 입력만).
- nodeSelector 금지(예외: 200-harbor · 102 ingress-nginx — LAN 노드 라벨 `data-layer.io/lan`, VIP 를 받을 수 있는 노드에만 떠야 한다). **노드 후보는 values `nodeNames` + nodeAffinity**(302 · 303 · 304-airflow-rsync · 307 tcp-socket · 308 — `global.nodes` 에 없는 이름은 렌더 실패). hostNetwork + local PV 는 PV 의 nodeAffinity 가 고정. 한 노드에 하나만 = required podAntiAffinity(`kubernetes.io/hostname` — 303 · 306 · 301-elasticsearch · 301-kafka · 301-hadoop · 301-rustfs).
- hostNetwork 파드(301-kafka · 301-hadoop · 301-elasticsearch · 302 alloy · 307 tcp-socket)는 `dnsPolicy: ClusterFirstWithHostNet` 필수. 포트는 노드 전체에서 유일(`ss -lnt` 로 설치 전 확인).
- Deployment 가 RWO PVC 를 쓰면 `strategy: Recreate`(301-neo4j · 302 — RollingUpdate 는 Multi-Attach 로 죽는다).

### 외부 노출 (Ingress 기본 · 비-HTTP 는 VIP 또는 hostNetwork)

- **브라우저용 HTTP 는 Ingress** — 진입점은 VIP 하나(.240), 주소 `http://<호스트명>`(포트 없음), **호스트 기반**으로 가른다. 정본은 `global.hosts`(kafkaUi · airflow · api · grafana · prometheus)와 200 `harbor_host` · 104 `argocd_host`; 300 은 같은 값으로 `*_URL` 을 조립한다. 추가/변경은 Ansible `data_layer_vip_dns_names` 와 같은 커밋.
  Ingress 는 각 앱 차트 소유(301-kafka kafka-ui · 302 grafana/prometheus · 304 apiserver · 305 api), `ingressClassName: {{ .Values.global.ingressClassName }}` 필수(빠지면 조용히 404). 예외: 200-harbor · 104-argocd 는 서드파티 차트가 Ingress 를 만든다.
- **비-HTTP**: 303 = 전용 VIP .241:5432(NodePort 는 표준 포트를 못 지킨다) / 301-kafka·301-hadoop·301-elasticsearch = hostNetwork(클라이언트가 브로커·DataNode·노드가 광고한 주소로 다시 붙는다) / tcp-socket-collector·alloy = hostNetwork. 400 소스 RDB 와 301-rustfs·301-neo4j 는 ClusterIP 뿐(사람은 port-forward) — **NodePort 를 만들지 않는다.**
- **200-harbor 의 host 는 이미지 이름의 첫 마디** — `data-layer-harbor:80/data-layer/<name>:<tag>`, **`:80` 생략 불가**(`.`/`:` 없는 첫 마디는 docker.io 네임스페이스로 정규화). 노드 containerd 는 같은 문자열의 `certs.d/<이름>/hosts.toml` 을 찾는다. 인그레스 뒤라 IP 로 우회 pull 은 불가(404).
- 호스트명은 `data-layer-<서비스>`, 밑줄·`.local` 금지(RFC 1123 / mDNS). `<앱>_nodeport` 류 값을 다시 만들지 말 것(경로가 둘로 갈라진다). `externalTrafficPolicy: Local` 은 인그레스 컨트롤러 Service 에만.
- 노드 `/etc/hosts` 는 Ansible `etc_hosts` 롤이 만든다 — VIP 계열(harbor·kafka-ui·airflow·api·grafana·prometheus·argocd → .240, 전환 주체 MetalLB). 파드 안에서는 이 이름이 안 풀린다(CoreDNS 는 노드 hosts 를 안 본다) → 예외는 305 의 `hostAliases`(`global.ingressVip`) 하나.
- **내부 호출은 ClusterIP 이름/포트 그대로**(grafana→prometheus, scheduler→apiserver, api→매퍼) — 외부 이름으로 바꾸면 인그레스 장애가 곧 태스크 정지.
- 업로드 경로가 있는 Ingress 에는 `proxy-body-size`(기본 1m → 413), 오래 걸리는 동기 엔드포인트에는 `proxy-read-timeout`(기본 60초 → 504) — 현재 305 뿐, 값의 근거는 307 과의 타임아웃 사슬.

### Argo CD (104-argocd · `argocd/` · 저장소 루트 `.gitlab/`)

- **Application 1파일 = 앱 1개**(`argocd/<앱>.yaml`, ns `argocd`, project `default`). source = 이 모노레포 `develop` 의 차트 경로, `helm.valueFiles: [../values.common.yaml]`(차트 기준 상대경로), `releaseName` = 기존 helm 릴리스 이름(처음부터 Argo 로 설치한 kafka·rustfs·neo4j·monitoring·postgres·airflow·airflow-rsync·api·cdc·pipeline 은 앱 이름), destination `data-layer`.
- **자동 sync 없음**(`syncPolicy.automated` 없음 — 307 만 `syncPolicy.syncOptions: RespectIgnoreDifferences=true`, 매퍼 replicas 용) → 배포 시점은 CD 잡이 정한다. `.gitlab/scripts/argocd-deploy.sh` = Harbor 에 해시 태그 존재 확인 → `argocd app set --helm-set-string imageTag=<해시>` → `argocd app sync --revision <CI_COMMIT_SHA>`(develop 이 앞서가도 검증한 커밋만) → `argocd app wait --health`. ⚠ `--prune` 이 없어 Deployment 이름이 바뀌면 옛 리소스가 prune 대기로 남고, argocd CLI 는 이때 `N resources require pruning` 으로 exit 1 → 배포는 됐는데 잡이 실패한다(2026-12-06 307 테넌트 전환) → 확인 뒤 관리자가 `argocd app sync <앱> --prune` 하고 잡 Retry.
  이미지가 여럿인 차트(301-kafka · 302-monitoring · 307-pipeline)는 `APP_IMAGES`(`<helm 파라미터>:<이미지>:<디렉토리>` 공백 구분 — `.gitlab/ci/<앱>.yml` 의 `.kafka:images`·`.monitoring:images`·`.pipeline:images`)로 넘겨, 전부 Harbor 확인을 통과해야 파라미터를 한 번에 set 한다(비우면 ES·hadoop 의 단일 `imageTag:<APP_IMAGE_NAME>:<APP_IMAGE_DIR>`).
  태그 형식이 다른 이미지는 `APP_IMAGE_TAG_SCRIPT`(기본 `dir-hash.sh`)로 계산 스크립트를 바꾼다 — 303 은 `postgres-tag.sh`(= `<PG 버전>-<해시>`, 이미지 정보는 `.gitlab/ci/postgres.yml` 의 `.postgres:image` 를 cd 도 extends), 304 는 `airflow-tag.sh`(빌드 입력 3파일 해시 — 폴더에 DAG 코드가 같이 있어서, `.airflow:image`), 305 는 `api-tag.sh`(Dockerfile 이 COPY 하는 입력 + `.dockerignore` 해시, `.api:image`), 306 은 `cdc-tag.sh`(Dockerfile 하나의 해시 — 폴더에 커넥터 JSON 이 같이 있어서, `.cdc:image` — Harbor 이름 `kafka-connect` 가 앱 이름과 달라 cd 도 이 이미지 정보를 extends), 307 은 `pipeline-tag.sh <이미지 폴더>`(이미지마다 Dockerfile 이 COPY 하는 입력 + `.dockerignore` 해시 — 변수가 이미지 표 전체에 하나라 폴더 이름으로 목록을 고른다, `.pipeline:images`).
  빌드 컨텍스트가 Dockerfile 폴더 밖인 이미지는 `APP_BUILD_CONTEXT`(기본 = `APP_IMAGE_DIR`, `build-app-image.sh` 만 읽는다 — 305·307 은 `data_pipeline`)로 컨텍스트만 넘긴다.
  앱별 상태 확인(ES 는 사전 green, hadoop 은 `hdfs-green.sh`, kafka 는 `kafka-green.sh`, rustfs 는 `rustfs-green.sh`(노드별 `/health/ready` + `/minio/health/cluster`)를 배포 앞뒤로, postgres 는 `postgres-green.sh`(phase healthy · Ready = instances · 인스턴스 파드 전부 이번 태그 — CNPG Cluster 헬스엔 generation 비교가 없어 sync 직후 옛 healthy 를 읽는다)를 배포 뒤에만 — neo4j·monitoring·airflow·airflow-rsync·api·cdc·pipeline 은 없음: 지킬 쿼럼이 없고 readiness 가 실제 동작(neo4j 는 쿼리, monitoring 은 TSDB·DB·스크랩 경로, airflow 는 HTTP·heartbeat·startupProbe, airflow-rsync 는 전 노드 rsync 성공, api 는 startupProbe 의 첫 DB 확인 + `/health`, cdc 는 `/health` = Connect 그룹 합류, pipeline 은 `/tmp/ready` = 컨슈머 그룹 합류(tcp 는 첫 DB 재조회))을 봐서 `app wait --health` 가 곧 green)은 `.gitlab/cd/<앱>.yml` 에, `resource_group` 으로 앱당 배포 하나씩.
  sync 타임아웃도 `ARGOCD_WAIT_TIMEOUT` — PostSync 훅(helm hook 이 바뀐 것)이 있는 앱은 훅이 모든 리소스 Healthy 뒤에 돌아 `argocd app sync` 가 롤링 전체를 기다린다(304 의 Sync 훅은 wave 1 에서 기다리고, 마지막 wave 는 적용 즉시 끝난다). `--helm-set-string` 인 이유: 숫자뿐인 해시가 int 가 되면 스키마(string) 위반.
- **이미지 태그는 Git 에 없고 앱 파라미터에만 있다.** 태그 = 소스 디렉토리 해시 12자리(`.gitlab/scripts/dir-hash.sh` — 303 은 앞에 PG 버전 `postgres-tag.sh`, 304 는 빌드 입력 3파일만 `airflow-tag.sh`, 305 는 COPY 입력만 `api-tag.sh`, 306 은 Dockerfile 하나만 `cdc-tag.sh`, 307 은 이미지마다 COPY 입력만 `pipeline-tag.sh`) → 내용이 같으면 태그가 같아 CI 빌드도 롤링도 생략된다.
  `argocd/<앱>.yaml` 을 다시 `kubectl apply` 해도 파라미터는 남는다(3-way merge — 파일에 없는 필드는 안 건드린다, 2026-10-16 hadoop 앱 server dry-run 으로 확인). 지워지는 건 `kubectl replace` 나 앱 삭제 후 재생성 → 그때는 그 앱의 최근 deploy 잡 Retry 로 복구.
- Argo 앱이 된 차트에는 **`helm install/upgrade/uninstall` 을 섞지 않는다** — 수동 배포는 CD 잡 재실행 또는 `argocd app set/sync`. Argo 는 `helm template` 으로 렌더하므로 `helm ls/status` 는 상태를 반영하지 않는다(이관 전 릴리스 메타데이터가 남아 있으면 `helm uninstall` 이 Argo 관리 오브젝트를 지운다).
- Application 에 finalizer 가 없다 → Application 이나 104 를 지워도 워크로드는 남는다.
- **차트를 Argo 로 옮기는 순서**(기준 301-elasticsearch): ① values.yaml 에서 `imageTag` 를 빼고 스키마 `required` + `^[0-9a-f]{12}$`(이미지가 여럿이면 `imageTags.<키>` 맵 — 301-kafka) ② `argocd/<앱>.yaml` ③ `.gitlab/rules.yml` `changes` 앵커(소스 디렉토리 + 차트 경로)와 mr/mg 규칙
  ④ `.gitlab/ci/<앱>.yml`(`helm lint/template --set-string imageTag=$HASH` · 이미지 빌드) ⑤ `.gitlab/cd/<앱>.yml`(사전 상태 확인 + `argocd-deploy.sh`) ⑥ 루트 `.gitlab-ci.yml` `include`. 커밋은 단계마다 따로.
  Deployment + 템플릿 PVC 차트(301-neo4j · 302-monitoring)는 ①에 PVC `Delete=false` + sync-wave(PVC 0 → 워크로드 1 — 302 는 Prometheus 1 → Grafana·Alloy 2, DaemonSet 은 Degraded 가 없어 마지막)를 더한다 — STS 의 PVC 와 달리 Argo 가 직접 관리해서 앱 삭제가 PVC 까지 지운다.
  CR 차트(303-postgres — CNPG)는 ①에 Cluster `Delete=false,Prune=false`(PVC 주인이 Cluster) + 리스트 항목의 CRD 기본값 그대로 적기(`managed.roles` — 안 적으면 영구 OutOfSync, 서버 dry-run 결과와 렌더를 비교해 찾는다) + Argo 내장 헬스가 Degraded 로 보는 상태를 피하는 설정(`primaryUpdateMethod: switchover`)을 더한다 — CR 의 Argo 헬스 Lua 를 먼저 읽고 정한다.
  워크로드보다 먼저 끝나야 하는 Job 이 있는 차트(304-airflow — `db migrate`)는 ①에 helm post-* 훅 → Argo `Sync` 훅 + sync-wave(설정 0 → Job 1 → 워크로드 2)를 더한다 — PostSync 로 두면 첫 설치가 교착한다.
  readiness 가 '마지막 작업 성공' 파일인 차트(304-airflow-rsync — 전 노드 rsync)는 ①에 실패 재시도 간격 < 600초(Deployment 진행 기한)를 더한다 — 다음 주기(1800초)까지 기다리면 배포 중 잠깐의 실패가 Degraded 로 번진다.
  빌드 컨텍스트가 Dockerfile 폴더 밖인 이미지(305-api — `data_pipeline` 의 공용 모듈·화면·processor 를 COPY)는 ④에 `APP_BUILD_CONTEXT` + 입력만 해시하는 태그 스크립트(`api-tag.sh`)를 더하고 입력 목록을 Dockerfile COPY·태그 스크립트·`rules.yml` 세 곳에 같게 둔다. 입력이 git 미추적이면 맨 먼저 커밋한다(`data_pipeline/.env` 가 gitignore 에 없어 폴더째 add 금지).
  Ingress 뒤에서 `RollingUpdate` 하는 Deployment(305-api)는 ①에 preStop 대기(`lifecycle.preStop.sleep` < grace)를 더한다 — 없으면 SIGTERM 직후 ingress-nginx 가 몇 초간 옛 파드로 보내 502(curl 루프 + `rollout restart` 리허설로 확인). health 가 의존성을 안 보면 startupProbe 로 첫 Ready 전에만 확인한다(neo4j 의 첫 Ready 전 쿼리와 같은 생각 — 평소 순단엔 안 흔들린다).
  응답 경로가 여럿인 서버(306-cdc — Kafka Connect)는 ①에서 **'일할 준비가 끝났다'를 서버가 직접 답하는 경로**를 readiness 로 고른다 — Connect 4.2 의 `/connectors` 는 메모리의 설정 사본이라 그룹 합류 전에도 200 이고 `/health` 는 워커 스레드가 합류 뒤에 답한다(소스로 확인한 뒤 롤링 리허설에서 Ready 시각과 합류 로그를 대조).
  이미지 폴더에 이미지가 아닌 파일(306 의 커넥터 JSON)이 있으면 ④에 Dockerfile 만 해시하는 태그 스크립트(`cdc-tag.sh`)와 같은 목록의 `rules.yml` 을 둔다. required podAntiAffinity + 기본 `RollingUpdate` 면 replicas ≤ 노드 수 - 1(노드 수만큼이면 새 파드가 Pending → 600초 Degraded — maxSurge 0 / maxUnavailable 1 로 바꾼다).
  리슨 포트가 없는 워커(307-pipeline — Kafka 컨슈머·TCP 수집기)는 ①에 **워커가 준비되면 만드는 파일**(`/tmp/ready`)을 exec readiness 로 둔다 — 컨슈머는 `on_assign`(그룹 합류), tcp 는 첫 DB 재조회에서 만든다. minReadySeconds 로 대신하지 않는다: 프로브가 없으면 '켜짐 = Ready' 라 기동 직후 죽는 이미지도 재시작마다 Ready 가 반짝여 Argo 가 Healthy 를 잠깐 보고(가짜 초록) 진행 기한도 리셋된다(2026-11-20 시험 네임스페이스에서 재현).
  공용 모듈을 나눠 쓰는 이미지가 여럿이면(307 — 6종) ①에 `imageTags.<Harbor 이름>` 맵, ④에 이미지마다 COPY 입력만 해시하는 태그 스크립트 하나(`pipeline-tag.sh` — `APP_IMAGE_TAG_SCRIPT` 는 이미지 표 전체에 하나라 폴더 이름으로 목록을 고른다)와 그 합집합의 `rules.yml` 을 둔다. Dockerfile 이 `COPY .` 로 컨텍스트를 통째로 넣으면 먼저 필요한 파일만 COPY 로 바꾼다(import 를 따라가 목록을 정하고, 이미지를 실제로 빌드해 import·기동까지 확인).
  시작 전에 한 번만 할 일(설정 생성·의존성 확인)이 있는 파드(308-spark)는 ①에서 그 일을 **initContainer** 로 뺀다 — 통과해야 본 컨테이너가 시작되므로 readiness 파일·프로브가 필요 없고, 막힌 자리가 `Init:0/1` 과 `logs -c` 로 바로 보인다. 실패하면 죽지 않고 재시도하게 두되(kubelet 백오프는 최대 5분) 셸 루프면 `tini` 를 PID 1 로 둔다(없으면 grace 동안 안 죽는다).
  사람이 안에서 잡을 돌리는 파드(308)는 ①에 preStop 대기(도는 프로세스가 끝날 때까지) + 넉넉한 `terminationGracePeriodSeconds` 를 더한다 — 배포가 잡을 끊지 않게.
  기동할 때 외부 등록물을 읽는 워커(307 매퍼 — SR 의 DQ 규칙)는 첫 설치 전에 그 등록부터 확인한다 — 없으면 일부러 죽는 설계라 Ready 0 → 600초 Degraded.
  ⚠ 이관 전에 라이브를 helm upgrade 로 한 번 맞춘다 — 라이브에 helm 이 넣은 필드의 **종류**가 바뀌면(probe `tcpSocket` → `exec` 등) Argo(kubectl apply)는 옛 필드를 못 지워 `may not specify more than 1 handler type` 으로 첫 sync 가 실패한다(301-hadoop 이관 때 `kubectl diff` 로 재현). 확인은 `helm template ... | kubectl diff -f -` 가 이미지 줄만 바꾸는지.
- **클러스터에 아직 없는 차트의 첫 설치**(기준 301-kafka 2026-10-17 · 301-rustfs 2026-10-25 도 같은 절차 · 시작 전 green 이 없는 301-neo4j·302-monitoring(2026-10-27)·303-postgres(2026-10-28, switchover 리허설 포함)·304-airflow(2026-11-01, 훅 순서·태스크 실행 확인)·304-airflow-rsync(2026-11-01, 파일 전파·삭제 확인 — 같은 MR 에서 DAG 경로를 모노레포 체크아웃으로 옮김)·305-api(2026-11-19, 롤링 리허설로 502 를 찾아 preStop 을 더함)·306-cdc(2026-11-19, 롤링 리허설로 합류 전 Ready 를 찾아 readiness 를 `/health` 로 고침)·307-pipeline(2026-11-20, 설치 전 SR 에 DQ 규칙 등록 · 롤링 리허설로 '새 파드 그룹 합류 → Ready → 옛 파드 종료' 확인)·308-spark(2026-12-30, `smoke.py` 로 executor·HDFS 쓰기 확인) 은 Application 만 등록돼 있으면 merge CD 가 설치까지 하지만 첫 기동을 merge 전에 보려고 같은 절차로 했다 — 302 때 ap 의 Alloy 가 inotify 한도로 CrashLoop 해 노드 선행 `user_open_files` 를 추가했다) — CD 는 '떠 있는 앱'을 갱신하는 구조라(시작 전 green) 빈 클러스터에선 merge 해도 막힌다 → MR 단계에서 손으로 1회:
  MR CI 로 이미지가 Harbor 에 다 있는지 확인 → `kubectl apply -f argocd/<앱>.yaml` → `argocd app set <앱> --revision <feature 브랜치> --helm-set-string ...`(`app set` 은 targetRevision 으로 렌더해 검증하는데 develop 엔 아직 차트가 없다)
  → `argocd app sync` → 확인 → **merge 전에** `argocd app set <앱> --revision develop --validate=false`(안 되돌리면 merge 때 브랜치가 지워진 뒤 CD 의 `app set` 검증이 실패) → merge(같은 매니페스트라 CD 가 파드 재시작 없이 이어받는다). 절차·명령은 301-kafka README '첫 설치'.
  Harbor 확인 전에 sync 하면 ImagePullBackOff 로 wave 0 에서 멈춘다 → `argocd app terminate-op` → STS 삭제(위 'hostNetwork + 정적 local PV 패턴' 의 ⚠) → 이미지 준비 후 다시 sync(Deployment 인 301-neo4j 는 이미지가 생기면 kubelet 이 다시 pull 해 저절로 풀린다).
- Hadolint 는 CI 이미지(`.gitlab/image_dir/gitlab_cicd`)의 **v2.15.1** 이다 — DL3066(USER 는 숫자) 같은 규칙은 로컬 구버전에 없어 안 잡히므로 같은 버전으로 확인한다(301-kafka 이관 때 2.12 로만 보고 MR CI 에서 실패).

### 권한 모델 — 워크로드별 RBAC 을 두지 않는다

1인 운영이라 권한 오브젝트는 **300 의 ClusterRoleBinding `data-layer-default-admin` 하나**(`data-layer` 의 `default` SA → `cluster-admin`). 워크로드에 `serviceAccountName` 을 쓰지 않고 SA/Role/RoleBinding/ClusterRole 을 새로 만들지 않는다(예외: 303 — CNPG 가 스스로 만든다, 지우면 인스턴스가 멈춘다).
"RBAC 을 껐다"가 아니다 — apiserver 는 `Node,RBAC` 이라 바인딩이 없으면 305 DQ 적용·304 태스크 파드 생성·308 executor 생성이 403, prometheus `/targets` 는 조용히 빈다. 신뢰 경계가 생기면 이 파일을 지우고 워크로드별 Role 로.

### 같은 커밋에서 함께 바꿔야 하는 값 (저장소 밖과의 커플링)

| 이 저장소 | 함께 가는 곳 |
|---|---|
| `global.nodes[].ip` · `global.kafka.brokers[].ip` | Ansible `host.yml` 의 `ansible_host` |
| `global.harborRegistry`(`data-layer-harbor:80`) · 200 `harbor_host`/`externalURL`/harbor 프로바이더 URL | Ansible `containerd_insecure_registries`·`buildkit_registry`, `build_and_push.sh` 의 `REGISTRY` |
| 200 `harbor_admin_password`(secrets.auto.tfvars) | Ansible `buildkit_registry_password` |
| 102 `ingress_vip` · `global.ingressVip` | Ansible `ingress_vip` |
| 102 `postgres_vip` · 303 `externalIp` | — (둘이 같아야 한다) |
| `global.hosts.*` · 200 `harbor_host` · 104 `argocd_host` | Ansible `data_layer_vip_dns_names`, 접속 PC 의 hosts |
| 104 `argocd_chart_version`(→ appVersion) | `.gitlab/image_dir/gitlab_cicd/Dockerfile` 의 `ARGOCD_VERSION`(CI 의 CLI ↔ 서버 버전 일치) |
| `argocd/<앱>.yaml` `source.path` · 차트 디렉토리 이름 | `.gitlab/rules.yml` `changes` 경로 · `.gitlab/cd/<앱>.yml` 의 `ARGOCD_APP`/`APP_IMAGE_DIR`/`APP_IMAGE_NAME` · `.gitlab/ci/<앱>.yml` 경로 (301-kafka 는 `.gitlab/ci/kafka.yml` 의 이미지 표 `.kafka:images`) |
| 301-kafka `imageTags` 키 · Harbor 이미지 이름 · `data_pipeline/data_layer_kafka*` 디렉토리 | `.gitlab/ci/kafka.yml` `.kafka:images`(파라미터:이미지:디렉토리) · `.gitlab/rules.yml` `changes-kafka` |
| 302-monitoring `imageTags` 키 · Harbor 이미지 이름 · `data_pipeline/data_layer_{alloy,prometheus,grafana,statsd_exporter}` 디렉토리 | `.gitlab/ci/monitoring.yml` `.monitoring:images` · `.gitlab/rules.yml` `changes-monitoring` |
| `global.statsd.host`/`port` | 302 Service `statsd-exporter` 이름 / UDP 포트(어긋나면 302 렌더 fail) · 304 Secret `AIRFLOW__METRICS__STATSD_HOST/PORT`(Airflow 는 시작할 때 한 번만 해석 → 바꾸면 304 코어 재시작 — 저장소 안 커플링) |
| `data_layer_airflow/utils/task_metrics.py` 의 지표 이름(`airflow.task.*`)·라벨 | 대시보드 `airflow.json` 🧮 패널 26·27·34(Prometheus 가 OTLP 이름을 `airflow_task_memory_rss_bytes` 식으로 바꾼 이름 — 어긋나면 조용히 빈다, 저장소 안 커플링) |
| `global.env.AIRFLOW_TASK_METRICS_ENDPOINT` | 302 Service `prometheus` 이름·포트 + Prometheus `--web.enable-otlp-receiver`(어긋나거나 끄면 태스크 전송만 실패 — 태스크는 안 깨지고 태스크 로그에 export 에러, 저장소 안 커플링) |
| Argo 앱 이름 `airflow` / `airflow-rsync`(`argocd/*.yaml`) | 알림 `airflow.yaml` AF4·R1 · 대시보드 `airflow.json` '앱 상태'의 `argocd_app_info{name=…}`(이름을 바꾸면 조용히 0 → 감시 빠짐, AF5 가 5분 뒤 알린다 — 저장소 안 커플링) |
| Pool 이름 `failure_report`(304 `init-job.yaml` 의 `airflow pools set`) | `logwriterdetail.py` 의 `@task(pool=…)`(없는 Pool 이면 태스크가 scheduled 에서 멈춘다) · 알림 `airflow.yaml` AF6 · 대시보드 `airflow.json` '밀린 장애 알림'(어긋나면 조용히 0 — 저장소 안 커플링) |
| `global.alloy.*MetricsPath` | 302 `configmap-alloy.yaml` 의 컴포넌트 이름(어긋나면 Alloy startup/readiness 가 404 로 막힌다 — 저장소 안 커플링) |
| 102 LAN 노드 라벨 키 `data-layer.io/lan` | 302 `configmap-prometheus.yaml` metallb 잡의 `__meta_kubernetes_node_label_data_layer_io_lan`(키의 `.`·`/`·`-` 가 `_` 로 바뀐 이름 — 어긋나면 `lan` 라벨이 조용히 빠진다, 저장소 안 커플링) |
| 300 Secret 키 `DISCORD_WEBHOOK_URL`(원본 `global.secrets.discordWebhookUrl`) | `data_pipeline/data_layer_grafana/provisioning/alerting/contactpoints.yaml` 의 `$DISCORD_WEBHOOK_URL`(어긋나면 빈 URL → 알림 프로비저닝 실패 → Grafana 기동 실패 — 저장소 안 커플링) |
| `global.env.FAILURE_REPORT_DAG`(`logwriterdetail`) | `data_pipeline/data_layer_airflow/dags/logwriterdetail.py` 의 `dag_id`(어긋나면 엔진 장애 보고가 404 → 엔진 로그에만 남고 알림 없음 — 저장소 안 커플링) |
| `global.secrets.failureReportUsername/Password`(→ 300 Secret `FAILURE_REPORT_*`) | 304 init-job 이 같은 값으로 만든 Airflow 계정(이미 있으면 건너뛰어 비밀번호를 바꿔도 Airflow 쪽은 그대로 → 엔진 토큰 401 — `airflow users reset-password` 로 맞춘다 · 저장소 안 커플링) |
| 102 `lan_interface`(eth0) | 알림 `metallb.yaml` A1·A3 의 `device="eth0"` · 대시보드 `metallb.json` 변수 `lan_if`(어긋나면 A1 거짓 알림 / A3 가 LAN 노드를 고장으로 본다 — 저장소 안 커플링) |
| `global.postgres.clusterName`(→ 303 Service `-metrics`·`-rw`·`-external`) | 302 `configmap-prometheus.yaml` 의 postgres 잡(`data-layer-postgres-metrics;metrics`)·postgres-svc 잡(`data-layer-postgres-(rw\|external)`) 정규식 · 알림 `postgres.yaml` P6 · 대시보드 `postgres.json` 의 `service="data-layer-postgres-rw"`(어긋나면 수집 대상이 0 → P1·P6 가 울린다 — 저장소 안 커플링) |
| `global.kafka.brokers` 개수(3) | 알림 `kafka.yaml` K1(`3 - count(up)`) · K4(`count(up) == 3`) 의 `3`(브로커를 늘리면 같이 — 저장소 안 커플링) |
| 토픽 이름 규칙 `raw.*` · `dlq*`(301 `topics`, `global.env` 의 `*_DLQ_TOPIC`) · 일회성 그룹 `dlq-replay-*`(dlq_replay) | 알림 `kafka.yaml` L1(제외 정규식) · L2(`dlq.+`, `dlq.raw` 제외) · L3(`dlq.raw` ÷ `raw[.].+`) · 대시보드 `kafka.json` 📨 행(이름 규칙을 어기면 조용히 감시에서 빠진다 — 저장소 안 커플링) |
| 301-kafka `files/jmx-exporter.yaml` 의 MBean·메트릭 이름 | 알림 `kafka.yaml` K1~K4 · 대시보드 `kafka.json` · `.gitlab/scripts/kafka-green.sh`(MBean 을 빼거나 이름 규칙을 바꾸면 같이 — 저장소 안 커플링) |
| 100-base local-path 저장 경로(차트 기본 `/opt/local-path-provisioner` — 노드 루트 디스크) | 알림 `postgres.yaml` P3 · 대시보드 `postgres.json` 의 `mountpoint="/"`(경로를 다른 디스크로 옮기면 같이 — 저장소 안 커플링) |
| 302 Alloy(cAdvisor)가 노드에서 여는 inotify 인스턴스 | Ansible `group_vars/server_configuration.yml` 의 `inotify_max_user_instances`(512 — `user_open_files` 롤) |
| `global.kafka.data/metadata.path` | Ansible `group_vars/kafka.yml` |
| 301-hadoop 노드 디렉토리 경로 · `dfs.datanode.data.dir.perm=770` | Ansible `group_vars/hadoop.yml`(경로 · `hadoop_data_mode: '2770'`) |
| 301-elasticsearch `data.path` | Ansible `group_vars/elasticsearch.yml` 의 `elasticsearch_data_dir` |
| 301-rustfs `data.path` | Ansible `group_vars/rustfs.yml` 의 `rustfs_data_dir` |
| 304 `repo.hostPath` · 304-airflow-rsync `repoPath`/`sync.excludes` · 308 `jobs.hostPath`(그 아래) — 지금 `/data_layer_project/data_pipeline/data_layer_airflow`(모노레포 체크아웃) | Ansible `group_vars/airflow.yml` 의 `airflow_repo_dir`·`airflow_repo_src`/`airflow_repo_sync_excludes` |
| 304-airflow-rsync 이미지 이름(`data-layer/rsync` — 템플릿 고정) | `.gitlab/ci/airflow-rsync.yml`·`.gitlab/cd/airflow-rsync.yml` 의 `APP_IMAGE_NAME`(둘 다 `rsync` — 앱 이름과 다르다, 어긋나면 CI 는 초록인데 배포가 ImagePullBackOff · 저장소 안 커플링) |
| 306-cdc 이미지 이름(`data-layer/kafka-connect` — 템플릿 고정) | `.gitlab/ci/cdc.yml` 의 `.cdc:image` `APP_IMAGE_NAME`(`kafka-connect` — 앱 이름 `cdc` 와 다르다, cd 도 이 값을 extends 한다 — 어긋나면 CI 는 초록인데 배포가 ImagePullBackOff · 저장소 안 커플링) |
| `global.objstore.endpoint` · `global.neo4jBoltUri` | 301-rustfs Service 이름/`ports.api`(어긋나면 301-rustfs 렌더가 fail) · 301-neo4j Service 이름/`ports.bolt`(저장소 안 커플링) |
| `global.objstore.buckets` 의 키 | 301-rustfs `expireDays` 의 키(없는 키면 렌더 fail — 저장소 안 커플링) |
| `global.objstore.buckets.harborBackup` · `global.harborRegistry` | `data_pipeline/scripts/harbor_backup.sh` 의 `BUCKET` · `REGISTRY` |
| `global.env` 의 `CDM_OBJSTORE_*_PREFIX`·`*_KEY` 8키(`STORE_BITS_KEY` 는 `{tenant}` 템플릿 → `config/<tenant>_bitmapping.yaml`, 버킷 안 오브젝트 경로 — 코드에 경로 상수가 없다, `AVRO_SCHEMA_PREFIX`·`CONNECTOR_JSON_PREFIX` 는 305 오브젝트 화면 분류용) | RustFS `config` 버킷 안 실제 경로(시드 `mc pipe` 는 레포 `data_pipeline/config`·`schemas` 상대경로 그대로 올린다 → 바꾸면 새 경로로 다시 시드) · `data_pipeline/tests` 3개(`test_sourcemap`·`test_rdb_generic_coverage`·`test_golden_qm_chemical`)의 env 기본값 |
| `global.env` 토픽 이름 8키(cdm 토픽·컨슈머 그룹·컨슈머 DLQ 는 `{tenant}` 템플릿 — 300 스키마가 강제) · `DATA_QUALITY_MAPPER_PREFIX` · 307 `consumer.tenants` | 301-kafka `topics`(hook Job 이 만드는 목록 — 테넌트마다 `<tenant>-cdm-topic` + `dlq-cdm-consumer-<종류>-<tenant>` 3개) · RustFS `config/<tenant>_bitmapping.yaml` 시드 · 토픽 YAML 의 `tenant` · 307 매퍼 라벨 `app: cdm-mapper` · `argocd/pipeline.yaml` `ignoreDifferences` 의 jq `app == "cdm-mapper"`(어긋나면 꺼 둔 매퍼를 다음 sync 가 다시 켠다 — 저장소 안 커플링) |
| `global.imageTag` | `build_and_push.sh <TAG>` |
| 303-postgres Dockerfile 의 `FROM postgres:<X.Y>-…` 형식 | `.gitlab/scripts/postgres-tag.sh` 의 sed(형식이 바뀌면 태그 계산이 멈춘다) · 303 스키마의 `imageTag` 패턴(저장소 안 커플링) |
| 305-api Dockerfile 의 COPY 대상(빌드 입력) | `.gitlab/scripts/api-tag.sh` 의 `INPUTS` · `.gitlab/rules.yml` 의 `changes-api`(셋이 같아야 한다 — 어긋나면 태그가 바뀌어도 빌드·배포가 안 돌거나 그 반대 · 저장소 안 커플링) |
| 306-cdc Dockerfile(빌드 입력 — 지금은 COPY 없음) | `.gitlab/scripts/cdc-tag.sh`(Dockerfile 만 해시) · `.gitlab/rules.yml` 의 `changes-cdc`(COPY 를 더하면 셋을 같이 · 저장소 안 커플링) |
| 307-pipeline 이미지 6종의 Dockerfile COPY 대상(빌드 입력) | `.gitlab/scripts/pipeline-tag.sh` 의 이미지별 목록(`case`) · `.gitlab/rules.yml` 의 `changes-pipeline`(합집합) — 셋이 같아야 한다(어긋나면 태그가 바뀌어도 빌드·배포가 안 돌거나 그 반대 · 저장소 안 커플링) |
| 307-pipeline `imageTags` 키 = Harbor 이미지 이름(템플릿 고정 + consumer 는 `consumer.kinds.<종류>.image`) | `.gitlab/ci/pipeline.yml` `.pipeline:images`(파라미터:이미지:디렉토리 — 가운데 이름이 다르면 CI·CD 는 초록인데 배포가 ImagePullBackOff) · 스키마 `imageTags` 6키 |
| 307 readinessProbe 의 `/tmp/ready` | `data_pipeline/core/kafka_hook.py` 의 `READY_FILE`(컨슈머 `on_assign`) · `data_layer_tcp_socket/runner.py` 의 `mark_ready()`(어긋나면 영영 NotReady — 저장소 안 커플링) |
| 307 매퍼 모듈의 `RAW_TOPIC` | Schema Registry subject `<raw 토픽>-value`(원본 RustFS `schemas/raw/<토픽>.schema.json` → `register_data_quality_schemas` — 없으면 매퍼 기동 실패) |
| `global.secrets.collectorCryptoKey` · 400 `secrets.cdcSourceDbPassword` | `data_pipeline/.env` · `data_layer_airflow/airflow.env`(값 원천 문서) |
| 301-kafka `topics` · 307 `mapper.modules` · 308 `catalog`(`cdm`) · 400 Service 이름/포트/계정 | `data_pipeline/scripts/kafka/kafka.conf` TOPICS · 매퍼 모듈 파일 · `cdm_consumer_warehouse` 의 `SqlCatalog("cdm")` · Debezium 커넥터 JSON |

## 커밋 컨벤션 ([COMMIT_CONVENTION.md](COMMIT_CONVENTION.md))

- `type(scope): subject` — 제목은 한국어, 50자 이내, 마침표 없음, 명령형("추가" ⭕ / "추가함" ❌). 한 커밋에는 한 가지 변경만. type: feat / fix / docs / refactor / style / test / chore / ci, scope 는 스택 번호(`301-kafka`, `102-ingress`) 위주.
- 원격은 GitLab 모노레포(`gitlab.com/sw444149/data_layer_project`). `feature_<이름>_<날짜>_<번호>/<주제>` 브랜치 → MR → `develop`. MR 파이프라인 = CI(lint · 빌드), merge 파이프라인 = CD(Argo 배포 · 개발 서버 코드 동기화 · 알림).
  CI/CD 변경은 `ci(gitlab)` / `ci(<앱>)`, Application 은 `feat(argocd)`. tfstate 는 gitignore 라 커밋하지 않는다.

## 알려진 문서 잔재 (코드가 정본이다)

- 300 README '추후 ArgoCD' 의 `/my_project/test/README.md` 는 존재하지 않는다(Argo 정본은 위 'Argo CD').
- 루트 README: 'secrets.auto.tfvars' 절의 "일부러 gitignore 하지 않는다" 는 현재 루트 `.gitignore` 와 반대다.
- 304-airflow-rsync `configmap-sync-script.yaml` 머리 주석의 "Helm upgrade로 반영" 은 낡았지만 고치지 않았다 — checksum 대상이라 주석만 바꿔도 Sync Pod 가 Recreate 된다(30초 공백). 스크립트를 바꾸는 커밋에서 같이 고친다.
- `104-argocd/argocd.tf` 의 RBAC 주석 "조회/sync 만 (삭제/수정 불가)" 와 달리 정책에는 `update` 가 있다(`argocd app set` 에 필요).
- Ansible 저장소의 `data_layer_dns_names: [data-layer-neo4j]`(노드 IP 계열)·`data_layer_vip_dns_names` 의 `data-layer-headlamp` 는 이 저장소에 대응 스택이 없다. `build_and_push.sh` 배너의 "26종" 은 27종.
