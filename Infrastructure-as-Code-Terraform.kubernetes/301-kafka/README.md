# 301-kafka — Helm 차트 (Argo CD 배포)

**Kafka 클러스터(StatefulSet) + 운영 도구 3종.** 구 `301-kafka-tools` 를 개명·통합했고, 브로커는 구 Ansible
systemd 설치(ADR 0)를 K8s 로 그대로 옮긴 것이다 — **오퍼레이터를 쓰지 않는다.** 브로커는 노드에 박힌 인프라이고
쿠버네티스는 실행기다. 네임스페이스·공용 ConfigMap/Secret 은 300-data-layer-base 가, 노드 디렉토리는 Ansible
`kafka_prereq` 가 소유하고, 이 차트는 **StatefulSet·정적 PV·설정 ConfigMap 2종(`kafka-config`·`kafka-jmx-exporter`)·
토픽 Job·도구 3종**을 소유한다.
**배포는 Argo CD**(Application `kafka` = `argocd/kafka.yaml`)이고 sync 는 develop merge 후 GitLab CD 잡이 건다 —
`helm install/upgrade/uninstall` 을 섞지 않는다(아래 'CI/CD · Argo CD').

| 오브젝트 | 이름 | 역할 |
|---|---|---|
| StatefulSet | `kafka` (파드 `kafka-0..2`) | KRaft 브로커 3 — 앞 `controllers`(3)개는 controller+broker 겸용. **hostNetwork**, `updateStrategy: RollingUpdate`(readiness = 클러스터 URP 0 + 쿼럼 Lag ≤ 5) |
| ConfigMap | `kafka-config` | `server.properties.tpl` — 공통값은 `global.kafka` 에서 렌더, 파드별 값(node.id·roles·광고 IP)은 기동 스크립트가 치환. 파드 템플릿 `checksum/kafka-config` |
| ConfigMap | `kafka-jmx-exporter` | 브로커 javaagent 의 `config.yaml` (`files/jmx-exporter.yaml` — 수집 MBean·변환 규칙). 파드 템플릿 `checksum/kafka-jmx` |
| StorageClass | `kafka-local` | 프로비저너 없음, `WaitForFirstConsumer`, `Retain` — 정적 local PV 전용. `Delete=false`(Argo 앱을 지워도 남는다) |
| PersistentVolume ×2N | `kafka-{data,metadata}-<노드>` | `/data/kafka-broker`(10Gi, log.dirs) · `/data/kafka-controller`(2Gi, metadata.log.dir). **`claimRef` 로 PVC `data-kafka-N` 에 미리 묶여** kafka-N ↔ brokers[N] 고정. `Delete=false` |
| Job (helm hook → Argo PostSync) | `kafka-topics` | 파이프라인 계약 토픽 16개 `--if-not-exists` (파티션 3 / RF 3) — 구 `kafka_topics` 롤 승계. 모든 wave 가 Healthy 된 뒤 매 sync 마다 돈다 |
| Deployment + Service | `schema-registry` | Avro 스키마 저장·검증 (포트 9096) |
| Deployment + Service | `kafka-ui` | 토픽·컨슈머 그룹 웹 콘솔 (포트 9095) |
| Deployment + Service | `kafka-exporter` | 토픽·오프셋·Lag → Prometheus (포트 9097) — 302-monitoring 이 긁어간다 |
| Ingress | `kafka-ui` | `http://data-layer-kafka-ui` (Host 기반, 포트 없음) |

Argo sync-wave = **브로커(0) → schema-registry·kafka-exporter(1) → kafka-ui(2) → 토픽 Job(PostSync)**. 앞 wave 가
Healthy(STS 는 롤링 완료)여야 다음 wave 라 도구는 브로커 3대가 다 돌아온 뒤에 갱신된다. ConfigMap·StorageClass·PV 는
wave 를 달지 않는다 — 같은 wave 안에서 Argo 가 종류 순서로 STS 보다 먼저 적용한다.

## 설계 원칙 — 장애는 쿠버네티스가 아니라 Kafka 복제로 막는다

```
Node ap          Node s1          Node s2
kafka-0          kafka-1          kafka-2        ← 브로커 ID = 파드 ordinal = global.kafka.brokers 표 인덱스
192.168.56.38     192.168.56.39     192.168.56.40   ← hostNetwork: 파드 IP = 노드 IP = 광고 주소
/data/kafka-*    /data/kafka-*    /data/kafka-*  ← 정적 local PV, 노드에 못박힘
   └──────── Kafka Replication (RF 3) ────────┘
```

- **hostNetwork.** 파드 IP 가 노드 IP 이고 `advertised.listeners` 도 노드 IP:9092 다. 클러스터 안팎이 같은 주소로
  붙고 Service·NodePort·VIP 어느 것도 경로에 없다 — **브로커에는 Service 오브젝트 자체가 없다**(아래 'bootstrap 주소').
  대가: 9092/9093/9094/9404 는 노드 전체에서 유일해야 하고, 브로커 ID ↔ 노드 IP 가 고정된다(`controller.quorum.voters`).
- **브로커 ↔ 노드 고정은 PV 의 `claimRef` 가 한다.** StatefulSet 이 만들 PVC 이름(`data-kafka-N`)에 PV 를 미리 묶어
  두면 kafka-N 은 brokers[N] 에만 스케줄된다. local-path 를 쓰지 않는 이유 — 파드가 다른 노드에 뜨면 빈 디스크에서
  시작한다.
- **노드가 죽으면 그 파드는 다른 노드로 못 옮긴다.** 죽은 직후에는 kubelet 이 종료를 확인 못 해 파드가 그 노드에
  Terminating/Unknown 으로 남고, Node 를 지운 뒤 재생성된 파드는 PV 가 없어 Pending 에 멈춘다. 이것이 의도다 —
  쿠버네티스가 빈 디스크로 브로커를 "복구"하면 `advertised.listeners`(노드 IP)와 데이터가 어긋난 브로커가 생긴다.
  남은 브로커 2대가 RF 3 복제본으로 서비스를 잇고(`min.insync.replicas=1` — 구 로컬 설치 계약의 승계, 가용성 우선),
  KRaft 쿼럼은 3 중 2 로 유지된다.
- **`RollingUpdate` + readiness ① 클러스터 URP 0.** 이미지·설정이 바뀌면 STS 가 kafka-2 → 1 → 0 순서로 한 대씩
  재기동하고, 새 파드가 Ready 여야 다음 파드를 내린다. readiness 가 포트만 보면 복제가 따라잡기 전에 다음 브로커를
  내려 파티션이 오프라인이 된다 → `kafka-topics.sh --describe --under-replicated-partitions` 가 **성공하고 빈 출력**이어야
  Ready 다(CLI 가 실패해도 출력은 비므로 `|| exit 1` 이 필수). 브로커 3대·RF 3 이라 모든 파티션이 재기동한 브로커에도 있어
  URP 0 = 그 브로커가 모든 ISR 에 복귀. 첫 Ready 뒤에는 `/tmp/seen-ready` 로 포트만 본다(CLI JVM 은 기동 직후에만).
  대가: 다른 브로커가 죽어 있으면 재기동한 브로커는 NotReady 로 남는다 — 브로커는 Service 가 없어 트래픽엔 영향이 없고,
  롤링이 거기서 멈추는 게 목적이다. 롤링 '시작 전' 상태는 STS 가 보지 않으므로 CD 잡의 `kafka-green.sh` 가 막는다.
- **readiness ② 겸용 노드는 KRaft 쿼럼도 따라잡아야 Ready.** URP 0 은 데이터(파티션 복제)만 보장한다. 컨트롤러 쪽은
  `kafka-metadata-quorum.sh describe --replication` 에서 **내 노드 행이 Leader/Follower 이고 Lag ≤ 5** 여야 통과한다
  (조회가 실패하면 = 쿼럼 리더가 없으면 NotReady). 0 이 아니라 5 인 이유 — 리더가 0.5초마다 NoOp 레코드를 써서, 0 으로 못 박으면
  조회 시점에 따라 괜히 늦어진다. 내 노드만 보는 이유 — 다음에 어느 노드가 내려가도 리더 + 방금 따라잡은 나로 과반(3 중 2)이 남는다.
  겸용이라 브로커가 응답한다는 것 자체가 사실상 따라잡았다는 뜻이지만(2026-10-17 롤링 뒤 투표자 3대 Lag 0), 추론 대신 검사로
  못 박았다 — 비용은 재기동마다 CLI 한 번(약 1초). 브로커 전용 노드(ordinal ≥ `controllers`)는 투표자가 아니라 건너뛴다.
  클러스터 단위(Active 1·Fenced 0)는 `kafka-green.sh` 가 배포 앞뒤로 본다 — JMX(9404)에 raft Lag 메트릭이 없어 Lag 는 readiness 에서만 본다.
- **Strimzi 를 쓰지 않는다.** `hostNetwork`/`hostPort` 를 지원하지 않아(PodTemplate 에 필드 없음, upstream #3753·#7397
  기각) 외부 접속이 NodePort(30xxx + DNAT)로 갈라진다. 운영 편의(토픽 CR·업그레이드 조율)를 잃는 대신 노드 직결과
  단순성을 택했다 — 안전 롤링은 readiness 게이트가, 나머지 운영 작업은 아래 절차로 사람이 한다.

## values 계약

- `global.*` 은 **이 차트에 없다** — 저장소 루트 `values.common.yaml` 이 유일한 정의처다(`-f values.common.yaml`).
  여기서 쓰는 것은 `namespace` · `harborRegistry` · `ingressClassName` · **`nodes` 표** · `kafka.ports.*` ·
  `kafka.schemaRegistryPort` · `hosts.kafkaUi` 와
  `server.properties` 가 렌더하는 `kafka.{name,controllers,replicationFactor,minInsyncReplicas,numPartitions,data,metadata}` 다
  (뒤쪽 묶음은 이제 이 차트만 읽지만 `values.common.yaml` 에 남아 있다). `global.imageTag` 는 쓰지 않는다.
- **`nodes` 표와 브로커 포트가 공통값인 이유**: 노드 표는 300 이 `KAFKA_BOOTSTRAP` 조립에 그대로 쓰고,
  브로커는 hostNetwork 라 포트가 곧 노드 포트(클러스터 전역 사실)다.
- `kafka.*`(차트 values) — 이 차트만 쓰는 값: `clusterId`(KRaft, 디스크에 각인) · `imageName` · `storageClass` · `heap` ·
  `resources` · `terminationGracePeriodSeconds`.
- `topics` — 토픽 Job 목록. 빼도 토픽은 지워지지 않는다(삭제는 수동).
- 나머지 최상위 키 — 도구 3종 중 이 차트만 쓰는 값(`schemaRegistryReplicas`·`kafkaUiPort`·`kafkaExporterPort`).
- **`imageTags.{kafka,schemaRegistry,kafkaUi,kafkaExporter}`** — 차트 로컬 값이고 values.yaml 에 없다(스키마 required,
  `^[0-9a-f]{12}$`). CD 가 Argo 파라미터로 `data_pipeline/data_layer_kafka*` 각 디렉토리 해시를 넣는다 — 이미지마다 따로라
  도구 이미지만 바뀌면 브로커는 롤링되지 않는다. `helm lint/template` 에도 `--set-string imageTags.<키>=<해시>` 4개가 필수
  (`--set` 이면 숫자뿐인 해시가 int 가 되어 스키마 위반).
- `values.schema.json` 이 필수 키·형식(노드 3 이상·중복 금지, IP 형식, `controllers` 3|5, 경로 절대경로, requests-only,
  토픽 이름, 해시 태그 등)을 렌더 시점에 강제한다.

### bootstrap 주소 — 노드 IP 직결

`_helpers.tpl` 의 `kafka.bootstrap` 이 `global.kafka.brokers` × `global.kafka.ports.client` 로 조립한다:

```
192.168.56.38:9092,192.168.56.39:9092,192.168.56.40:9092
```

브로커는 hostNetwork 라 노드 IP:9092 를 광고한다. bootstrap 도 같은 주소를 쓰면 **Service ClusterIP 홉
(kube-proxy DNAT)과 DNS 조회가 사라지고, 클러스터 안과 밖이 같은 주소가 된다.** 브로커 한 대가 죽어도
클라이언트는 목록의 다음 주소로 넘어간다(bootstrap 은 원래 다중 주소 전제).

300 의 `KAFKA_BOOTSTRAP` 도 **같은 `global.kafka.brokers` 에서 같은 방식으로** 조립된다 — 복사본이 아니라
같은 원본의 파생값이라 어긋날 수 없다.

### 브로커에는 Service 가 없다 (headless·ClusterIP 둘 다 두지 않는다)

hostNetwork 브로커에 Service 를 붙여도 **아무도 그 주소를 쓰지 않는다.** 확인한 소비자 전부가 노드 IP 로 간다:

| 소비자 | 브로커를 찾는 경로 |
|---|---|
| 파이프라인·도구 3종·306-cdc | 공용 ConfigMap `KAFKA_BOOTSTRAP` = 노드 IP 목록 |
| 토픽 Job | `_helpers.tpl` 의 `kafka.bootstrap` = 같은 노드 IP 목록 |
| 브로커 ↔ 브로커 / KRaft | `advertised.listeners`(`status.hostIP`) · `controller.quorum.voters`(표의 IP) |
| 302-monitoring `kafka-jmx` · CD 의 `kafka-green.sh` | 노드 IP:9404 (`role: pod` SD — 파드 라벨 `app=kafka` + 포트 이름 `metrics`) |
| 파드 안 CLI | `--bootstrap-server localhost:9092` (브로커 파드 안에서 exec) |

- **ClusterIP `kafka`** 는 bootstrap 접속점이었지만, bootstrap 이 노드 IP 목록으로 바뀐 시점에 소비자가 사라졌다.
  남겨 두면 "브로커 주소가 둘"이 되어 kube-proxy DNAT 를 타는 경로가 조용히 되살아난다.
- **headless `kafka-hl`** 은 STS 의 `serviceName` 이었다. 그런데 파드별 DNS(`kafka-0.kafka-hl…`)를 부르는 곳이 없고,
  hostNetwork 파드는 노드의 UTS 를 쓰므로 hostname 도 노드 이름(`ap`)이지 `kafka-0` 이 아니다 — DNS 이름만 뜨는 상태였다.
  k8s 1.34 의 `StatefulSetSpec` 은 `selector`/`template` 만 required 라 `serviceName` 을 생략했다.
- 되살리고 싶어지면 그건 브로커 주소를 Service 로 되돌리자는 뜻이다 — `advertised.listeners` 가 노드 IP 인 한
  첫 접속만 Service 를 타고 이후 트래픽은 노드 IP 로 가므로, 홉만 늘고 얻는 것이 없다.

### 클러스터 밖 값과의 커플링 (바꿀 때 같은 커밋에서 함께)

- `global.kafka.brokers[].ip` → Ansible `host.yml` 의 `ansible_host`. bootstrap · `controller.quorum.voters` ·
  광고 주소가 전부 여기서 나온다.
- `kafka.data.path` / `kafka.metadata.path` → Ansible `group_vars/kafka.yml` 의 `kafka_broker_data_dir` /
  `kafka_controller_data_dir` 와 글자 그대로 같아야 한다.
- `global.kafka.ports.*` → 노드에서 유일해야 한다(hostNetwork). 302-monitoring 은 포트 번호가 아니라
  이름 `metrics` 로 긁는다.
- `imageTags` 키 · Harbor 이미지 이름 · `data_pipeline/data_layer_kafka*` 디렉토리 → `.gitlab/ci/kafka.yml` 의 이미지 표
  `.kafka:images` 와 `.gitlab/rules.yml` 의 `changes-kafka`.
- 브로커 수(`global.kafka.brokers` 개수 3) → Grafana 알림 `kafka.yaml` K1(`3 - count(up)`) · K4(`count(up) == 3`) 의 `3`. 브로커를 늘리면 같이 바꾼다.
- `files/jmx-exporter.yaml` 의 MBean·메트릭 이름 → 알림 K1~K4 · 대시보드 `kafka.json` · CD 의 `kafka-green.sh` 가 그 이름을 쓴다.
  `type=…,name=*` 만 잡아 BrokerTopicMetrics 에 topic 라벨이 없다 → 토픽별 값은 kafka-exporter 로 본다(규칙을 바꾸면 브로커 3대가 롤링된다).
- 토픽 이름 규칙(원천 `raw.*` / DLQ `dlq*` — `topics` 와 values.common 의 `*_DLQ_TOPIC`)과 일회성 그룹 `dlq-replay-*`(dlq_replay) → 알림 L1~L3 가
  이름으로 고른다. 규칙을 지키면 새 토픽·그룹은 알림을 고치지 않아도 감시되고, 어기면 조용히 빠진다.

### 규칙 예외 (문서화된 의도)

1. **hostNetwork + `dnsPolicy: ClusterFirstWithHostNet`** — tcp-socket-collector·alloy 와 같은 예외. 파드 안 CLI 가
   svc 이름을 부를 수 있게 한다(브로커 자신은 IP 만 쓴다).
2. **`resources` 에 limits 가 없는 대신 힙을 고정한다**(`KAFKA_HEAP_OPTS -Xms=-Xmx`). limit 이 없으면 JVM 이 노드
   MemTotal 의 25% 를 향해 자란다.
3. **`securityContext.fsGroup: 0` + `OnRootMismatch`.** 컨테이너는 apache/kafka 의 appuser(**1000:1000** — Dockerfile 이
   `USER 1000:1000` 으로 숫자로 적는다)이고 디렉토리는 root:root **2770** 이라 gid 0 그룹 쓰기로 붙는다. `OnRootMismatch` 는
   최상위의 gid·rwx·setgid 가 전부 맞아야 건너뛴다 — kubelet 이 첫 기동 때 재귀 chown 을 하며 setgid 를 켜 2770 이 되므로
   Ansible `kafka_data_mode` 도 `'2770'` 이어야 한다(`'0770'` 이면 재실행마다 setgid 가 벗겨져 다음 재기동 때 데이터 전체를 다시 chown 한다).
4. **이미지의 엔트리포인트(`/etc/kafka/docker/run`)를 쓰지 않는다.** 그 경로의 env→properties 변환은 설정을 env 수십
   개로 흩고, `kafka-storage format` 을 `--ignore-formatted` 없이 돌린다. 차트는 `server.properties` 한 장을 ConfigMap 으로
   소유하고 기동 스크립트가 `format --ignore-formatted` → `kafka-server-start.sh` 를 직접 돈다(302 의 prometheus.yml 과 같은
   '설정은 이미지가 아니라 ConfigMap 이 소유' 원칙).

## 설치

전제(순서대로):
1. **Ansible `kafka_prereq`** — `global.kafka.brokers` 의 노드마다 `/data/kafka-broker`·`/data/kafka-controller`
   (root:root **2770** — `group_vars/kafka.yml` 의 `kafka_data_mode`). 없으면 그 노드의 파드가 마운트 실패로 멈춘다.
2. **노드 포트** 9092/9093/9094/9404 가 비어 있을 것 — `ss -lnt | grep -E ':(909[2-4]|9404)$'` 가 빈 출력.
3. **Harbor 이미지 4종** — MR CI(`Kafka:build`)가 `data_pipeline/data_layer_kafka*` 디렉토리 해시를 태그로 올린다
   (`build_and_push.sh` 가 아니다). 아래 첫 설치 1번 명령으로 확인한다.
4. **300-data-layer-base install** — 네임스페이스·공용 ConfigMap/Secret. 공용 ConfigMap 의 `KAFKA_BOOTSTRAP` 도
   같은 `global.kafka.brokers` 에서 조립되므로 이 차트와 자동으로 같은 주소다.
5. **노드 실사용 메모리** — 브로커(힙 1g + 네이티브 ≈ 1.5GB RSS)는 PV 때문에 반드시 그 노드에 뜬다. control-plane ap 는
   requests 없는 프로세스(apiserver·etcd·cilium·longhorn)가 실사용을 채우고 있으니 `free -m` 으로 노드마다
   MemAvailable ≥ 2GB 를 확인한다. 부족하면 `kafka.heap` 을 768m 로 낮춘다.
6. **104-argocd** — Argo CD 와 CD 계정 `gitlab-ci` 토큰(GitLab 변수 `ARGOCD_AUTH_TOKEN`).

### 첫 설치 (클러스터에 Kafka 가 없을 때 — 손으로 1회)

CD 잡은 '이미 떠 있는 Kafka' 를 갱신하는 구조다 — 시작 전 `kafka-green.sh` 가 브로커 응답을 요구하므로 빈 클러스터에서는
merge 해도 CD 가 막힌다. 그래서 첫 설치만 MR 단계에서 손으로 한다(2026-10-17 이 절차로 설치). 명령은 저장소 루트 기준이다.

```bash
# 1) MR CI 통과 → Harbor 에 이미지 4종 (서버의 디렉토리 해시 = CI 태그 — 디렉토리에 git 에 올라간 Dockerfile 만 있어서)
for d in data_layer_kafka:kafka data_layer_kafka_schema_registry:schema-registry data_layer_kafka_ui:kafka-ui data_layer_kafka_exporter:kafka-exporter; do
  dir=${d%%:*}; name=${d#*:}; tag=$(sh .gitlab/scripts/dir-hash.sh data_pipeline/$dir)
  code=$(curl -s -o /dev/null -w '%{http_code}' "http://data-layer-harbor:80/api/v2.0/projects/data-layer/repositories/$name/artifacts/$tag")
  [ "$code" = 200 ] && echo "✅ $name:$tag" || echo "❌ $name:$tag 없음 (HTTP $code)"
done

# 2) Application 등록 — develop 에 아직 차트가 없어 ComparisonError(app path does not exist)가 정상
kubectl apply -f Infrastructure-as-Code-Terraform.kubernetes/argocd/kafka.yaml

# 3) 잠시 feature 브랜치를 보게 하고 파라미터 4개 — app set 은 targetRevision 으로 렌더해 검증하는데 develop 엔 차트가 없다
H=.gitlab/scripts/dir-hash.sh; P=data_pipeline
argocd app set kafka --revision <feature 브랜치> \
  --helm-set-string imageTags.kafka=$(sh $H $P/data_layer_kafka) \
  --helm-set-string imageTags.schemaRegistry=$(sh $H $P/data_layer_kafka_schema_registry) \
  --helm-set-string imageTags.kafkaUi=$(sh $H $P/data_layer_kafka_ui) \
  --helm-set-string imageTags.kafkaExporter=$(sh $H $P/data_layer_kafka_exporter)

# 4) 첫 sync — wave 0(브로커 3대 동시 기동) → 1 → 2 → PostSync(토픽 16개)
argocd app sync kafka --timeout 3600

# 5) 아래 '확인' 뒤, merge 전에 develop 으로 되돌린다 — 안 되돌리면 merge 때 브랜치가 지워진 뒤 CD 의 app set 검증이 실패한다
argocd app set kafka --revision develop --validate=false      # develop 엔 아직 차트가 없어 이번만 검증을 끈다

# 6) MR merge → CD 가 같은 매니페스트를 sync 해 파드 재시작 없이 이어받는다
```

⚠ 1번의 ✅ 4개를 보기 전에 sync 하면 ImagePullBackOff 로 wave 0 에서 멈춘다(2026-10-17 에 겪음) →
`argocd app terminate-op kafka` → `kubectl -n data-layer delete statefulset kafka`(PVC·PV 는 남는다 — 파드만 지우면 안 되는 이유는
'롤링이 멈췄을 때') → 이미지 준비 → 다시 sync.

```bash
# 확인
argocd app get kafka --show-params                         # Synced / Healthy + imageTags 4개
kubectl -n data-layer get pod -l app=kafka -o wide         # kafka-0@ap / kafka-1@s1 / kafka-2@s2, IP = 노드 IP
kubectl -n data-layer get pvc | grep kafka                 # data-kafka-N / metadata-kafka-N Bound ×6
kubectl get pv -l app.kubernetes.io/name=kafka             # Bound ×6
kubectl -n data-layer exec kafka-0 -- /opt/kafka/bin/kafka-metadata-quorum.sh --bootstrap-server localhost:9092 describe --status   # 쿼럼 3, 리더 1
kubectl -n data-layer exec kafka-0 -- /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --list                       # 16개 + __consumer_offsets·_schemas
kubectl -n data-layer rollout status deploy/schema-registry deploy/kafka-ui deploy/kafka-exporter
CI_PROJECT_DIR=$PWD KAFKA_GREEN_RETRIES=1 sh .gitlab/scripts/kafka-green.sh                                                         # CD 와 같은 green
ss -lnt | grep -E ':(909[2-4]|9404)$'                      # 노드에서 — 브로커가 점유 중
```

떠 있는 동안의 감시는 302 가 한다 — 대시보드 `Kafka · KRaft 모니터링`(uid `data-layer-kafka`) + 알림 K1~K6 · L1~L3(폴더 `Kafka` → Discord).
무엇을 왜 보는지와 알림 시험 기록은 `docs/monitoring/kafka.md`(저장소 루트), 규칙 표는 302 README '알림'.

## 외부 접속

hostNetwork 라 클러스터 밖에서는 **노드 IP:9092** 로 직접 붙는다 — Service 도 NodePort 도 없다. bootstrap 은 노드 IP 3개를
전부 적는다(한 대 죽어도 붙는다). 클라이언트는 bootstrap 뒤 브로커가 광고한 노드 IP 로 직접 간다.

```bash
kafka-console-consumer.sh --bootstrap-server 192.168.56.38:9092,192.168.56.39:9092,192.168.56.40:9092 --topic samsung-cdm-topic --from-beginning
```

클러스터 안 워크로드도 공용 ConfigMap 의 `KAFKA_BOOTSTRAP` — 노드 IP 목록이라 안팎이 같은 주소다.
브로커 한 대가 죽으면 클라이언트가 목록의 다음 주소로 넘어간다(bootstrap 은 다중 주소 전제).

## 일상 운영

변경은 **MR → merge → CD** 한 길이다(`Kafka:deploy` = `kafka-green.sh` → `argocd-deploy.sh` → `kafka-green.sh`).
라이브는 Argo 가 소유하고 `helm ls` 에는 kafka 릴리스가 없다 — `helm upgrade` 를 섞지 않는다.

```bash
# 차트 검증 — imageTags 4개 필수 (경로는 IaC 디렉토리 기준)
H=../.gitlab/scripts/dir-hash.sh; P=../data_pipeline
TAGS="--set-string imageTags.kafka=$(sh $H $P/data_layer_kafka) --set-string imageTags.schemaRegistry=$(sh $H $P/data_layer_kafka_schema_registry) --set-string imageTags.kafkaUi=$(sh $H $P/data_layer_kafka_ui) --set-string imageTags.kafkaExporter=$(sh $H $P/data_layer_kafka_exporter)"
helm lint 301-kafka -f values.common.yaml $TAGS
helm template kafka 301-kafka -f values.common.yaml $TAGS | kubectl diff -f -        # 라이브와 대조
argocd app get kafka --show-params                                                     # Synced/Healthy + 주입된 imageTags
CI_PROJECT_DIR=.. KAFKA_GREEN_RETRIES=1 sh ../.gitlab/scripts/kafka-green.sh           # CD 와 같은 green 확인
kubectl -n data-layer logs kafka-0 --tail=100                                          # 기동 로그 (== kafka-0 roles=… advertised=… == 로 시작)
```

- **Argo 앱 삭제·재설치** — `argocd app delete kafka`(기본 연쇄 삭제)는 STS·Deployment·Service·ConfigMap·Ingress 를 지우지만
  PV·StorageClass 는 `Delete=false` 라 남고, PVC 는 StatefulSet 이 만든 것이라 Argo 가 모른다 → 남는다. 다시 '첫 설치' 를 하면
  같은 PVC·PV 에 붙어 데이터가 이어진다(같은 `clusterId` 전제, `--ignore-formatted` 가 기존 포맷 유지).
  `kubectl delete application kafka` 는 finalizer 가 없어 워크로드를 그대로 남긴다. 데이터를 버리려면 PVC 삭제 + PV 의
  `claimRef` 정리('PV 재사용') + 노드 디렉토리 비우기.
- **`podManagementPolicy`·`serviceName` 은 불변이다.** StatefulSet 은 `replicas`/`ordinals`/`template`/`updateStrategy`/
  `revisionHistoryLimit`/`persistentVolumeClaimRetentionPolicy`/`minReadySeconds` 외의 spec 변경을 `spec: Forbidden` 으로 거부한다.
  `kubectl -n data-layer delete statefulset kafka --cascade=orphan` 으로 STS 오브젝트만 지우고(파드·PVC·PV 는 남는다)
  다시 sync(CD 재실행 또는 `argocd app sync kafka`)하면 같은 라벨의 파드를 그대로 입양한다 — 브로커는 재기동되지 않는다.
- **파티션 수 변경 금지**(`numPartitions`) — 프로듀서가 `hash(key) % 파티션` 으로 파티션을 고르므로 순서 보장이 깨진다.
- **`clusterId` 변경 금지** — 디스크의 `meta.properties` 와 충돌해 브로커가 뜨지 않는다(= 데이터 초기화가 전제).
- **Kafka 버전 업** — `data_layer_kafka/Dockerfile` 의 FROM 을 바꾼 MR → CI 가 새 해시로 빌드 → merge → CD 가 RollingUpdate
  (URP 게이트). FROM 을 바꾸면 새 이미지의 appuser UID 를 `/etc/passwd` 로 다시 확인한다(Dockerfile 이 `USER 1000:1000` 숫자라서).
  KRaft `metadata.version` 은 `kafka-features.sh upgrade --metadata <ver>` 로 별도(브로커 전부 새 버전이 된 뒤).
- **`values.common.yaml` 의 `global.kafka` 만 바꾼 MR** 은 `.gitlab/rules.yml` 의 kafka 경로에 안 걸려 CD 가 돌지 않는다 →
  merge 뒤 green 을 보고 `argocd app sync kafka` 를 손으로 하거나, 다음 Kafka MR 때 함께 반영된다.
- CLI: `kubectl -n data-layer exec kafka-0 -- /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --list`
  (`data_pipeline/scripts/kafka/kafka.conf` 의 `POD`/`BOOTSTRAP` 도 같은 값 — 파드 안에서 도니 svc 이름이 필요 없다). 브로커의 힙·javaagent 는
  파드 env 가 아니라 기동 스크립트 안에서만 `export` 되므로 exec 로 띄운 CLI JVM(readiness 의 CLI 포함)은 그것을 물려받지 않는다
  (물려받으면 javaagent 가 9404 를 또 열다 JVM 이 죽는다 — 파드 env 로 되돌리지 말 것).

## 롤링 재기동 — CD 가 한다

이미지 태그(디렉토리 해시)나 설정 ConfigMap(`checksum/kafka-config`·`checksum/kafka-jmx` — 주석까지 해시에 들어간다)이 바뀐
merge 는 CD 의 sync 한 번으로 kafka-2 → 1 → 0 롤링까지 끝난다. 2026-10-17 검증(Dockerfile 주석 한 줄로 태그만 바꿈):

```
15:22:36  kafka-2 Killing → 15:22:39 새 태그로 시작     URP=102 (파티션 전부가 kafka-2 를 기다림)
15:22:48  kafka-2 RUNNING(메타데이터 따라잡음) → 15:22:51 Ready ━━ 같은 초에 kafka-1 Killing
15:23:04  kafka-1 RUNNING → 15:23:06 Ready ━━━━━━━━━━━━━━━━━━━━━ 같은 초에 kafka-0 Killing
15:23:19  kafka-0 RUNNING → 15:23:22 Ready                  전체 46초, 도구 3종은 재시작 없음
```

데이터가 적어 따라잡기가 2~3초라 readiness 가 실패하며 기다리는 장면(`Readiness probe failed`)은 없었다 — 첫 검사 때 이미 URP 0.

관찰(노드에서 5초마다 시각·브로커 상태·클러스터 URP — 내려간 브로커의 메트릭은 빠지고 리더들의 URP 가 합쳐진다):

```bash
urp() { for ip in 192.168.56.38 192.168.56.39 192.168.56.40; do curl -sf -m 2 http://$ip:9404/metrics; done | awk '$1=="kafka_server_replicamanager_underreplicatedpartitions"{s+=$2} END{printf "%d", s}'; }
while :; do
  printf '%s  ' "$(date +%T)"
  kubectl -n data-layer get pod -l app=kafka --no-headers -o custom-columns=N:.metadata.name,READY:.status.containerStatuses[0].ready,TAG:.spec.containers[0].image | sed 's#data-layer-harbor:80/data-layer/kafka:##' | awk '{printf "%s(%s,%s)  ", $1, ($2=="true"?"Ready":"NotReady"), $3}'
  echo "URP=$(urp)"; sleep 5
done
```

설정 변경 없이 재기동만 필요하면 green 을 먼저 보고(롤링 '시작 전' 상태는 STS 가 안 본다) `rollout restart` 를 쓴다 —
Argo UI 의 Restart 와 같은 동작이라 파드 템플릿에 `restartedAt` 만 붙어 같은 RollingUpdate·readiness 게이트를 탄다:

```bash
CI_PROJECT_DIR=/data_layer_project KAFKA_GREEN_RETRIES=1 sh /data_layer_project/.gitlab/scripts/kafka-green.sh \
  && kubectl -n data-layer rollout restart statefulset kafka
kubectl -n data-layer rollout status statefulset kafka
```

### 롤링이 멈췄을 때

새 파드가 Ready 가 되지 않으면 STS 는 그 파드에서 멈춘다(의도 — 다음 브로커를 지키려고). CD 잡은 `ARGOCD_WAIT_TIMEOUT`(3600s)까지 기다린다.

- 원인: `kubectl -n data-layer describe pod kafka-N`(Events — ImagePull·readiness 실패), `logs kafka-N`,
  `kafka-topics.sh --describe --under-replicated-partitions`(어느 파티션이 덜 따라잡았나), `kafka-metadata-quorum.sh describe --replication`.
  readiness 는 ① URP → ② 쿼럼 순서다 — URP 가 비었는데 NotReady 면 ②(내 행의 Status·Lag)에서 막힌 것이다.
- 템플릿이 **없는 이미지**를 가리킨 채 막혔다면 파드만 지우지 말고 `argocd app terminate-op kafka` → 파라미터·차트를 고친다 →
  `kubectl -n data-layer delete statefulset kafka`(PVC·PV 는 남는다) → 다시 sync. `updateStrategy` 에 `rollingUpdate` 를 적지 않아
  partition 기본값이 비어 있어, 파드만 지우면 옛 revision 으로 다시 만들어질 수 있다. 게다가 롤링은 kafka-2 가 Ready 여야 넘어가는데
  나머지 두 대가 막혀 있으면 kafka-2 혼자서는 쿼럼(3 중 2)을 못 만들어 교착된다(2026-10-17 첫 설치 때 이미지 없이 sync 해서 겪음).
- 어느 파드가 새 템플릿인지는 revision 으로 가려낸다. 마운트된 `.tpl` 은 kubelet 이 재기동 없이도 갱신하므로, 실제 적용값은
  기동 시 생성된 `server.properties` 를 본다:

```bash
kubectl -n data-layer get sts kafka -o jsonpath='{.status.currentRevision}{"\n"}{.status.updateRevision}{"\n"}'   # 둘이 다르면 롤링 중
kubectl -n data-layer get pod -l app=kafka -L controller-revision-hash                                           # updateRevision 과 다른 파드가 아직 옛 템플릿
kubectl -n data-layer exec kafka-0 -- grep quorum.voters /opt/kafka/config/server.properties                     # 브로커가 실제로 기동한 값
```

## PV 재사용 (Released → Available)

`Retain` PV 는 PVC 가 지워지면 `spec.claimRef` 에 옛 PVC 의 uid 가 남아 **Released** 가 되고, 같은 이름의 새 PVC 에도
바인딩되지 않는다. 생기는 경우: PVC 수동 삭제 뒤 재생성, 노드 교체 뒤 옛 PV 가 남았을 때.

```bash
kubectl get pv -l app.kubernetes.io/name=kafka                               # STATUS Released 확인
# 데이터를 이어받을 때: uid 만 비운다 → 이름이 같은 PVC 에 다시 바인딩
kubectl patch pv kafka-data-s1 --type=json -p '[{"op":"remove","path":"/spec/claimRef/uid"},{"op":"remove","path":"/spec/claimRef/resourceVersion"}]'
# 데이터를 버릴 때: 그 노드의 디렉토리를 비운 뒤 같은 patch
```

PV 오브젝트는 Argo 앱이 표(`global.kafka.brokers`)에 따라 만들지만, `Delete=false` 이고 CD 는 prune 하지 않는다 →
표에서 노드를 빼도 옛 PV 는 남는다(Argo 에는 '정리 필요'로 보인다). 확인 뒤 `kubectl delete pv` 로 사람이 지운다.

## 노드 장애

전제: 오퍼레이터가 없으니 "선언 ↔ 실체" 도 사람이 맞춘다. 사람이 하는 일은 **표(`global.kafka.brokers`) 수정 + 죽은 노드의
파드/PVC 정리 + 롤링 + 복제 확인**이다. 노드 IP 가 광고 주소이자 쿼럼 voter 라, 노드가 바뀌면 전 브로커의
`controller.quorum.voters` 가 바뀐다 — 그래서 롤링이 들어간다(2번 이유 — 네트워크 identity).

⚠ **RollingUpdate 라 표를 바꿔 StatefulSet 까지 sync 하면 살아 있는 브로커부터 롤링된다** — 한 대가 죽은 상태에서 kafka-2 가
내려가면 쿼럼이 3 중 1 이 된다. CD 잡은 시작 전 green(브로커 응답 없음)에서 멈추므로 자동으로는 이 일이 안 생기지만, 교체 중에
손으로 `argocd app sync kafka`(전체)를 하면 그대로 일어난다. 그래서 교체는 PV·ConfigMap 만 먼저 반영하는 **부분 sync** 로 한다.
(Argo 전환 후 아직 실제로 해 보지 않은 절차다 — 처음 할 때는 단계마다 확인한다.)

```
노드 s1 사망 — kafka-1 은 s1 에 바인딩된 채 남는다 (Running/Unknown → 약 5분 뒤 Terminating; Node 를 지우기 전엔 안 사라진다)
 ↓ 서비스는 유지된다: RF 3 / ISR 2(min.insync 1), 쿼럼 3 중 2. 클라이언트는 브로커 목록으로 살아 있는 쪽에 붙는다
 ↓
[A] 노드를 살릴 수 있으면 — 노드 복구 → kubelet 이 돌아와 kafka-1 이 같은 디스크·같은 IP 로 재기동 → 복제 따라잡음 → 끝.
      확인: URP 0 · kafka-green.sh GREEN
[B] 노드가 영구 소실이면 — 같은 ID(kafka-1)를 새 노드 s3 에서 빈 디스크로 다시 띄운다. Kafka 가 다시 복제한다.
 ↓
0. 노드 제거      kubectl delete node s1        ← 영구 소실 확정 후. PodGC 가 kafka-1 파드를 지우고 STS 가 같은 이름으로 다시 만든다(PV 없음 → Pending)
 ↓
1. 새 노드 준비   Ansible: k8s join → kafka_prereq (디렉토리 2종, 2770)              ← 디렉토리가 먼저다
 ↓
2. 표 교체 MR     values.common global.kafka.brokers[1]: {name: s1, ip: 192.168.56.39} → {name: s3, ip: 192.168.56.41} → MR → merge
                  → merge 파이프라인의 Kafka:deploy 는 시작 전 green(kafka-1 응답 없음)에서 실패한다 = 의도된 차단
                  → 300 의 KAFKA_BOOTSTRAP 도 같은 표 → helm upgrade data-layer-base (+ 읽는 워크로드 재기동)
 ↓
3. 부분 sync      argocd app sync kafka --resource :PersistentVolume:kafka-data-s3 --resource :PersistentVolume:kafka-metadata-s3 \
                                        --resource :ConfigMap:kafka-config
                  → 새 PV 2개(claimRef data-kafka-1) + 새 voters(1@192.168.56.41). StatefulSet 은 건드리지 않아 살아 있는 브로커는 그대로
 ↓
4. 옛 PVC 정리    kubectl -n data-layer delete pvc data-kafka-1 metadata-kafka-1 --wait=false   (Pending 파드가 물고 있어 파드를 지울 때 함께 사라진다)
                  kubectl -n data-layer delete pod kafka-1     → STS 가 PVC 를 다시 만들고 s3 PV 에 바인딩 → kafka-1 이 s3 에서 빈 디스크로 기동
                  (STS 템플릿은 아직 옛 checksum 이지만 기동 스크립트가 마운트된 새 .tpl 을 읽어 새 voters 로 뜬다.
                   같은 node.id·같은 clusterId 라 리더들이 kafka-1 의 파티션을 다시 복제해 ISR 에 넣고, 컨트롤러는 쿼럼 리더에게서 메타데이터를 받는다)
 ↓
5. 복제 확인      kafka-topics.sh --describe --under-replicated-partitions → 빈 출력
                  kafka-metadata-quorum.sh describe --replication → 1 의 Lag 0
                  kafka-green.sh → GREEN
 ↓
6. 롤링           2번 merge 파이프라인의 Kafka:deploy 를 Retry → 이제 green 이라 전체 sync → kafka-2 → 1 → 0 롤링(URP 게이트)으로 전 브로커가 새 voters 를 읽는다
                  (미루지 말 것: 그 전에 하나 더 죽으면 kafka-0·2 는 옛 IP 로 1 을 찾아 쿼럼을 잃는다)
 ↓
7. 정리 · 확인    옛 PV kafka-{data,metadata}-s1 은 Delete=false·prune 없음이라 남는다 → kubectl delete pv kafka-data-s1 kafka-metadata-s1
                  파드 3 Running (s3 에 kafka-1) / PVC 6 Bound / PV 6 Bound / URP 0 / kafka-ui 에서 브로커 0,1,2
```

- **한 번에 하나만 교체한다.** 빈 디스크로 뜬 컨트롤러는 리더에게서 메타데이터 로그를 받아 오지만, 3 중 2 가 동시에 빈
  디스크면 빈 로그끼리 리더를 뽑아 메타데이터를 잃을 수 있다(정적 쿼럼의 알려진 함정). 5번의 Lag 0 을 본 뒤에 다음 노드를 손댄다.
- 새 노드가 IP 까지 그대로 물려받으면(예: 같은 IP 로 재설치) voters 가 그대로라 ConfigMap·STS 템플릿이 안 바뀌어 6번 롤링이 필요 없다 —
  랩에서는 이쪽이 더 간단하다.

### 브로커 증설 / 축소 (노드 수가 바뀔 때)

컨트롤러 겸용은 앞 3개(`controllers`)로 고정이고, 4번째부터는 broker 전용으로 붙는다. 파티션 재배치는 사람이 한다.

```
증설: kafka_prereq(s3) → values.common global.kafka.brokers 뒤에 {name: s3, ip: …} 추가 → MR → merge → CD
      → kafka-3 기동(빈 브로커, roles=broker). voters 는 그대로라 기존 브로커는 재기동되지 않는다(kafka-ui·exporter 는 bootstrap 이 바뀌어 재시작)
      → 300 의 KAFKA_BOOTSTRAP 도 같은 표 → helm upgrade data-layer-base + 읽는 워크로드 재기동
      → 기존 파티션을 옮기려면 kafka-reassign-partitions.sh (--generate → --execute → --verify) — 안 옮기면 새 토픽/파티션만 s3 로 간다
축소: 뺄 브로커(가장 큰 ordinal)의 파티션을 먼저 다른 브로커로 재배치(--verify 로 완료 확인)
      → values.common global.kafka.brokers 에서 마지막 항목 삭제 → MR → merge → CD 가 kafka-3 을 내린다
      → KRaft 는 내려간 브로커를 Fenced 로 계속 기억해 CD 의 끝난 뒤 green 이 '③ Fenced 브로커 1' 로 실패한다
      → kafka-cluster.sh unregister --bootstrap-server localhost:9092 --id 3 → Kafka:deploy Retry → GREEN
      → PV kafka-*-s3(Delete=false·prune 없음)와 PVC data-/metadata-kafka-3 은 사람이 지운다
```

StatefulSet 은 ordinal 뒤에서부터만 줄어든다 — 중간 브로커를 빼는 것은 '노드 장애 [B]' 의 교체 절차다. `controllers`
자체(3)는 정적 쿼럼이라 바꾸지 않는다.

## CI/CD · Argo CD

```
[MR 파이프라인]  Kafka 경로(data_pipeline/data_layer_kafka* 4개 + 이 차트)가 바뀐 MR
 setup  : mr:basic:buildkit_checking ─▶ Kafka:setup-cicd-image
 lint   : Kafka:Hadolint (Dockerfile 4개) · Kafka:helm-lint (해시 4개를 imageTags.* 로)
 build  : Kafka:build (이미지 4개 → Harbor, 같은 태그가 있으면 건너뜀)
[merge 파이프라인]
 setup  : Kafka:setup-cd-image
 deploy : Kafka:deploy = kafka-green.sh → argocd-deploy.sh(Harbor 확인 → app set → app sync --revision <커밋> → app wait) → kafka-green.sh
 code_sync · alert
```

| 파일 | 역할 |
|---|---|
| `argocd/kafka.yaml` | Application — 자동 sync 없음, imageTags 는 Git 이 아니라 앱 파라미터에만 있다 |
| `.gitlab/rules.yml` `changes-kafka` | `data_pipeline/data_layer_kafka*` 4개 + `301-kafka/**` — 여기 걸린 MR·merge 에서만 Kafka 잡이 생긴다 |
| `.gitlab/ci/kafka.yml` | 이미지 표 `.kafka:images` = `<helm 파라미터>:<Harbor 이미지>:<디렉토리>` — lint·build·deploy 가 같은 표를 본다 |
| `.gitlab/cd/kafka.yml` | `Kafka:deploy` (`resource_group: argocd-kafka`, `KAFKA_GREEN_RETRIES` 6 × 10초) |
| `.gitlab/scripts/kafka-green.sh` | 브로커 주소·JMX 포트를 이 차트 렌더에서 꺼내 노드IP:9404 메트릭 합산 — Active 컨트롤러 1 · Fenced 0 · Offline 0 · URP 0 |
| `.gitlab/scripts/argocd-deploy.sh` | `APP_IMAGES` 표를 돌며 해시·Harbor 를 확인하고 전부 통과해야 파라미터 4개를 한 번에 set |

- 이미지 디렉토리 `data_pipeline/data_layer_kafka*` 에는 **Dockerfile 만** 둔다 — 태그가 디렉토리 해시라 운영 스크립트가 섞이면
  스크립트만 고쳐도 브로커가 롤링된다(운영 CLI 는 `data_pipeline/scripts/kafka/`). CI 해시에는 git 에 올라간 파일만 들어간다.
- Hadolint 는 CI 이미지의 **2.15.1** 이다 — DL3066(USER 는 숫자) 같은 규칙은 로컬 구버전에 없어 안 잡힌다. Dockerfile 은
  `USER 0` / `USER 1000:1000`(apache/kafka:4.0.1 의 appuser — 레이어의 `/etc/passwd` 로 확인).
- 이력: 2026-10-16~17 Argo 이관 — 첫 설치(손으로, 브랜치) → merge 로 CD 인수(파드 재시작 0) → Dockerfile 주석 한 줄로 롤링 검증(위 타임라인).
