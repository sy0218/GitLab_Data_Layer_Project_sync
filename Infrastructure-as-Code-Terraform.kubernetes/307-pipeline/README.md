# 307-pipeline

**CDM 파이프라인 워커.** `raw.*` → 매퍼 → `<tenant>-cdm-topic` → 컨슈머 3종 × 테넌트(PostgreSQL / Neo4j / Iceberg) + 계보 컨슈머 + 장비 TCP 수집기.
전부 PVC 없는 Deployment 이고 리슨 포트가 없어 readiness 는 워커가 직접 만드는 준비 파일(`/tmp/ready`)이다.
**Argo CD 앱 `pipeline`** — develop merge 후 GitLab CD 가 배포한다(`helm install/upgrade` 를 쓰지 않는다). 처음부터 Argo 로 설치해(2026-11-20) helm 릴리스 기록이 없다.

| 오브젝트 | 이름 | 역할 |
|---|---|---|
| Deployment ×8 | `cdm-mapper-<모듈>` | `raw.*` → CDM → `<tenant>-cdm-topic`(테넌트 = 토픽 YAML 의 `tenant`, 헤더 `store_mask` 를 붙인다). 이미지 하나 + 모듈별 `command`. 라벨 `app=cdm-mapper`,`cdm.mapper/module=<모듈>` 은 **305-api DQ 적용 · 매퍼 ON/OFF 와의 계약**. replicas 는 305 화면이 0 / 1 로 정한다(아래 '매퍼 ON/OFF'). `RollingUpdate` |
| Deployment ×3 × 테넌트 | `cdm-consumer-{rdb,graph,warehouse}-<tenant>` | `<tenant>-cdm-topic` → PostgreSQL / Neo4j / Iceberg. 이름 = 라벨 app = 컨슈머 그룹(300 의 `{tenant}` 템플릿을 코드가 env `CDM_TENANT` 로 채운다). 헤더 비트가 자기 저장소가 아니면 역직렬화 없이 건너뛴다. `RollingUpdate` |
| Deployment | `cdm-lineage-consumer` | `lineage-topic` → PostgreSQL(계보). 본 경로와 분리돼 계보 DB 장애가 파이프라인을 멈추지 않는다. `RollingUpdate` |
| Deployment | `tcp-socket-collector` | 장비 push → `raw.*`. **hostNetwork + nodeAffinity**(`tcpSocket.nodeNames`) — 리슨 포트가 런타임 DB 값이라 Service 가 없다. `Recreate`(같은 포트를 두 파드가 못 연다) |
| ConfigMap | `hdfs-client-config` | warehouse 컨슈머가 `/etc/hadoop/conf` 로 마운트하는 `core-site.xml`/`hdfs-site.xml` — `global.hadoop`(nameservice · namenode.nodeNames × nodes 표 · ports.namenodeRpc) 파생. 파드 템플릿의 `checksum/hdfs-client` 로 sync 만으로 롤아웃 |

## 설계 — Argo 로 배포할 때 지킬 것

- **태그 = 이미지마다 Dockerfile 이 COPY 하는 입력 + `.dockerignore` 의 해시**(`.gitlab/scripts/pipeline-tag.sh <이미지 폴더>`).
  이미지 6종이 공용 모듈(`__init__` · `core/` 의 최상위 `.py` · `core/consumer/` · `core/lineage/`)을 나눠 써서 폴더 해시(`dir-hash.sh`)는 너무 좁고(공용 모듈 변경이 안 잡힘),
  `data_pipeline` 전체 해시는 너무 넓다(DAG·API 만 고쳐도 6종 재빌드 + 13개 롤링). 그래서 이미지마다 입력만 해시해 **바뀐 이미지의 Deployment 만** 롤링한다.
  CI 변수(`APP_IMAGE_TAG_SCRIPT`)는 이미지 표 전체에 하나라 스크립트가 폴더 이름으로 목록을 고른다(`case`). `.gitlab/rules.yml` 의 `changes-pipeline` = 그 합집합 + 이 차트.
  ⚠ Dockerfile 의 COPY 를 바꾸면 `pipeline-tag.sh` 와 `changes-pipeline` 을 같이 바꾼다(어긋나면 태그가 바뀌어도 빌드·배포가 안 돌거나 그 반대).
- **Dockerfile 은 필요한 파일만 COPY 한다.** 전에는 `COPY . /app/cdm/` 로 `data_pipeline` 통째(`.env` · DAG · API · 화면까지)를 넣었다 —
  import 를 따라가 이미지마다 쓰는 파일만 COPY 로 바꿨다. 공용 코드는 `core/` 한 곳(2026-11-22) — 최상위 `.py` 는 전 이미지(`COPY core/*.py`, 하위 폴더 제외), `core/consumer/` 는 컨슈머 3, `core/lineage/`(pip 설치 없이 COPY)는 매퍼 + 컨슈머 3(컨슈머는 `COPY core` 통째).
  빌드 컨텍스트는 `data_pipeline`(`APP_BUILD_CONTEXT`), 이미지 표는 `.gitlab/ci/pipeline.yml` 의 `.pipeline:images`(cd 도 extends).
- **`imageTags.<Harbor 이미지 이름>` 6개**(차트 로컬, 스키마 6키 required · `^[0-9a-f]{12}$`). 템플릿은 `index .Values.imageTags "<이름>"`, consumer 는 `consumer.kinds.<종류>.image` 를 키로 쓴다.
  이미지 표의 가운데 이름이 차트와 다르면 CI·CD 는 초록인데 차트가 없는 이미지를 받아 ImagePullBackOff 가 된다(304-airflow-rsync · 306-cdc 와 같은 함정).
- **Healthy = readiness `/tmp/ready`**(exec `test -f`, 5초). 워커가 직접 만든다 — Kafka 워커 12개는 `kafka_hook.KafkaConsumerHook.subscribe` 의 `on_assign`(파티션 배정 = 그룹 합류),
  tcp 는 첫 DB 재조회 성공 뒤. `on_assign` 은 첫 `consume()` 안에서 불려서 그 전에 하는 준비(Schema Registry · RustFS 설정 · DQ 규칙 · DB 접속)가 다 끝난 뒤다.
  기동 중 죽는 이미지는 파일을 못 만들어 Ready 가 한 번도 안 된다 → 진행 기한(600초)이 리셋되지 않아 Degraded → CD 실패, 옛 파드는 그대로.
  `minReadySeconds` 로 대신하지 않은 이유: 프로브가 없으면 '켜짐 = Ready' 라 재시작마다 Ready 가 반짝여 Argo 가 Healthy 를 잠깐 보고(가짜 초록) 진행 기한도 리셋된다(2026-11-20 시험 네임스페이스에서 재현).
  그래서 CD 앞뒤 확인(green 스크립트)이 없다 — `argocd app wait --health` 가 곧 green. 메시지 처리 중 이상은 범위 밖(컨슈머 lag · DLQ 알림).
- **롤링** — 매퍼·컨슈머·계보는 `RollingUpdate` 기본값(replicas 1 → '1개 더 띄우기 허용, 먼저 내리기 0'): 새 파드가 그룹에 합류해 Ready 가 된 뒤에야 옛 파드가 내려간다.
  옛 파드는 종료 신호를 받고 진행 중인 `consume()` 이 끝나야(빈 토픽이면 배치 대기 `*_BATCH_TIME` 60초) 그룹을 떠난다 — 유실은 없고 그동안 옛 파드가 쥔 파티션만 늦다.
  tcp 는 `Recreate` 라 옛 파드를 먼저 내린다(교체 공백 약 3초 — 그동안 장비 연결은 끊긴다).
- **설치 전제: Schema Registry 의 DQ 규칙**(`<raw 토픽>-value` 8개). 매퍼는 기동 때 규칙이 없으면 일부러 죽는다(규칙 없는 토픽을 조용히 통과시키지 않으려는 설계) →
  Ready 0 → 600초 Degraded. 원본은 RustFS `config` 버킷 `schemas/raw/*.schema.json`, 등록은 api 파드의 `register_data_quality_schemas`(멱등).
- **warehouse 의 HDFS 클라이언트** — 이미지는 Hadoop 배포본을 CDN(dlcdn) 우선으로 받고(archive 는 느려 CI 잡 30분을 넘길 수 있다), `share/hadoop/yarn`·`mapreduce` jar 는 빼되 빈 폴더는 남긴다.
  폴더가 없으면 `hadoop classpath` 가 실패하고 CLASSPATH 가 빈 채로 떠서 HDFS 첫 접근 때 JVM 이 죽는다 → CMD 는 classpath 계산이 실패하면 바로 종료한다.
- **차트 안 순서 없음(sync-wave 없음)** — 먼저 끝나야 할 Job·PVC 가 없고 ConfigMap → Deployment 는 Argo 기본 순서(kind)다. 앱 단위 wave 는 `"2"`(301 · 303 다음 — app-of-apps 가 생길 때를 위한 값).
- **`Delete=false` 없음** — PVC 가 없다. 진행 위치는 Kafka 컨슈머 그룹 오프셋, 적재 데이터는 DB · Neo4j · HDFS 에 있다.
- **매퍼 ON/OFF = 305 가 매퍼 Deployment 의 replicas 를 0 / 1 로 바꾼다**(관리 화면 '데이터 처리 › 매퍼 엔진', `PUT /api/mappers/<모듈>`, 2026-12-12).
  매퍼는 설정을 기동 때 한 번만 읽어서, 수집 3경로처럼 DB 플래그를 다시 읽게 하지 않고 Deployment 크기 자체를 상태로 쓴다 —
  OFF = 지금 배치를 flush + commit 하고 종료(raw 는 Kafka 에 쌓인다) / ON = 같은 그룹으로 기동해 커밋된 오프셋부터 이어서 처리.
  차트가 `replicas: 1` 을 렌더하므로 그대로 두면 CD 의 `argocd app sync` 가 꺼 둔 매퍼를 다시 켠다 → `argocd/pipeline.yaml` 의
  `ignoreDifferences`(jq — `app=cdm-mapper` 인 Deployment 의 `/spec/replicas` 만) + `syncOptions: RespectIgnoreDifferences=true` 로 비교·sync 에서 뺐다(자동 sync 는 여전히 없다).
  ⚠ Application 은 CD 가 적용하지 않는다 → 이 블록을 바꾸면 `kubectl apply -f Infrastructure-as-Code-Terraform.kubernetes/argocd/pipeline.yaml` 을 손으로 1번(이미지 파라미터는 남는다).
  대가: values 의 `mapper.replicas` 는 매퍼를 처음 만들 때만 쓰인다 — 이미 있는 매퍼의 replicas 는 화면이 기준(ON = `data_layer_api/routers/mappers.py` 의 `_ON_REPLICAS` 1).

## 배포 = MR → merge → CD

```bash
# 차트 검증 (IaC 디렉토리 기준) — imageTags 6개는 스키마 required (^[0-9a-f]{12}$)
T=../.gitlab/scripts/pipeline-tag.sh; P=../data_pipeline
SETS="$(for x in cdm-mapper:data_layer_mappers cdm-consumer-rdb:cdm_consumer_rdb cdm-consumer-graph:cdm_consumer_graph cdm-consumer-warehouse:cdm_consumer_warehouse cdm-lineage-consumer:data_layer_lineage_consumer tcp-socket-collector:data_layer_tcp_socket; do echo "--set-string imageTags.${x%%:*}=$(sh $T $P/${x#*:})"; done)"
helm lint 307-pipeline -f values.common.yaml $SETS
helm template pipeline ./307-pipeline -f values.common.yaml $SETS | kubectl apply --dry-run=server -f -
```

- MR CI(`.gitlab/ci/pipeline.yml`) — Hadolint(6개) · helm-lint · build(이미지 6종을 각자의 입력 해시로, 컨텍스트 = `data_pipeline`, Harbor 에 같은 태그가 있으면 생략).
  첫 빌드는 6종을 차례로 빌드해 150초 걸렸다(warehouse 가 가장 크다 — JRE + Hadoop 클라이언트).
- merge CD(`.gitlab/cd/pipeline.yml`) — Harbor 에 6종 태그 확인(하나라도 없으면 아무것도 안 바꾸고 중단) → `app set imageTags.*` → `app sync --revision <merge SHA>` → `app wait --health`.
  예산: 600초 안에 Ready 가 안 되면 Degraded → wait 즉시 실패(옛 파드는 그대로), `ARGOCD_WAIT_TIMEOUT` 900 은 sync·wait 각각 → 잡 timeout 40m.
- `values.common.yaml` 만 바뀐 merge 는 CD 가 안 돈다 → `argocd app sync pipeline` 으로 직접 반영한다.

### 첫 설치 (클러스터에 없을 때 — 손으로 1회)

CD 에 시작 전 검사가 없어 Application 만 등록돼 있으면 첫 merge 의 CD 가 설치까지 한다. 그래도 첫 기동과 롤링을 merge 전에 보려고
다른 앱과 같은 절차로 MR 단계에서 손으로 설치했다. 명령은 저장소 루트 기준이다.

```bash
# 0) Schema Registry 에 DQ 규칙 (없으면 매퍼 8개가 기동 때 죽는다)
kubectl -n data-layer exec deploy/data-layer-api -- sh -c 'cd /app && python -m data_layer_api.register_data_quality_schemas'
kubectl get --raw "/api/v1/namespaces/data-layer/services/schema-registry:9096/proxy/subjects"   # raw.qm.qm-chemical.*-value 8개

# 1) MR CI 통과 → Harbor 에 6종이 있어야 다음으로
for x in cdm-mapper:data_layer_mappers cdm-consumer-rdb:cdm_consumer_rdb cdm-consumer-graph:cdm_consumer_graph cdm-consumer-warehouse:cdm_consumer_warehouse cdm-lineage-consumer:data_layer_lineage_consumer tcp-socket-collector:data_layer_tcp_socket; do
  printf '%-24s %s\n' ${x%%:*} $(curl -s -o /dev/null -w '%{http_code}' "http://data-layer-harbor:80/api/v2.0/projects/data-layer/repositories/${x%%:*}/artifacts/$(sh .gitlab/scripts/pipeline-tag.sh data_pipeline/${x#*:})")
done   # 6개 모두 200

# 2) Application 등록 — develop 에 아직 차트가 없어 ComparisonError 가 정상 (Argo CLI 가 만료면 argocd relogin --grpc-web)
kubectl apply -f Infrastructure-as-Code-Terraform.kubernetes/argocd/pipeline.yaml

# 3) 잠시 feature 브랜치를 보게 하고 파라미터 6개 → 첫 sync (그룹 합류 → /tmp/ready → Healthy)
argocd app set pipeline --revision <feature 브랜치> --helm-set-string imageTags.cdm-mapper=<태그> …   # 6개 (위 '배포' 의 SETS 와 같은 값)
argocd app sync pipeline --timeout 900
argocd app wait pipeline --health --timeout 900

# 4) merge 전에 develop 으로 되돌린다 — 안 되돌리면 merge 때 브랜치가 지워진 뒤 CD 의 app set 검증이 실패한다
argocd app set pipeline --revision develop --validate=false     # develop 엔 아직 차트가 없어 이번만 검증을 끈다

# 5) MR merge → CD 가 같은 매니페스트를 sync 해 파드 재시작 없이 이어받는다
```

2026-11-20 이 절차로 설치했다(MR !69, 시각 UTC — 파드 상태·로그·Kafka 그룹·Argo 이력·GitLab 파이프라인). 같은 MR 에서 이미지 입력·차트를 처음 git 에 넣었고(전에는 미추적),
Dockerfile 을 필요한 파일만 COPY 로 바꾸고 warehouse 의 classpath 버그를 고쳤다.

```text
[MR CI]     setup 16s · Hadolint 9s · helm-lint 10s · build 150s → Harbor 6종 (cdm-mapper:eafed02297d2 등)
[전제]      Schema Registry subject 0개 → register_data_quality_schemas 로 8개 등록
[첫 설치]   13:13:06 sync(23fc0cd) ─ pull 2~10초 ─ 시작 뒤 7~8초에 Ready(그룹 합류 + 프로브 5초, tcp 1초) · 재시작 0
[확인]      컨슈머 그룹 12개 Stable(멤버 1 · 파티션 3) · 매퍼 DQ 규칙 v1 로드 8 · Neo4j 제약 27 · Iceberg 카탈로그 테이블 2 · warehouse → HDFS(HA) /warehouse 접속 OK · 로그 ERROR 0
[리허설]    13:15:18 매퍼 restart ─ 새 파드 합류(파티션 2개) 5.6s → Ready 8.7s = 옛 파드 종료 시작 → 옛 파드 그룹 이탈 53s (빈 토픽 배치 대기)
            13:16:42 rdb restart  ─ 합류 3.5s → Ready 8.9s = 옛 파드 종료 시작 → 이탈 27s
            13:17:23 tcp restart  ─ 옛 파드 종료 0.1s → 새 파드 Ready 3.2s (Recreate 공백 약 3초, 같은 s1)
[merge CD]  13:21:35 sync(21fbf23, gitlab-ci) ─ 리소스 14개 unchanged · 파드 그대로 · 재시작 0 (deploy 잡 13초)
```

- `rollout restart` 는 git 에 없는 재시작 어노테이션만 붙여 Argo 가 OutOfSync 로 보지 않는다(리허설 뒤에도 Synced/Healthy).
- raw 토픽·`cdm-topic`·TCP 소스(`realtime_source`)가 비어 있을 때 설치했다 — 실제 적재 경로(RDB 테이블 · Neo4j · Iceberg 쓰기)는 데이터가 흐르기 시작하면 확인한다.

## 확인

```bash
argocd app get pipeline --show-params                                        # Synced / Healthy + imageTags 6개 (꺼 둔 매퍼가 있어도 Synced)
kubectl get application pipeline -n argocd -o jsonpath='{.spec.ignoreDifferences}{"\n"}'   # 매퍼 replicas 비교 제외가 클러스터에 들어갔나 (비어 있으면 kubectl apply 전)
kubectl -n data-layer get deploy | grep -E 'cdm-|tcp-socket'                 # 13개 1/1 (꺼 둔 매퍼는 0/0)
kubectl -n data-layer get pod -l app=cdm-mapper -L cdm.mapper/module          # 매퍼 8개 · MODULE 컬럼
kubectl -n data-layer get pod -l app=tcp-socket-collector -o wide            # NODE = tcpSocket.nodeNames 중 하나 (hostNetwork)
kubectl -n data-layer exec kafka-0 -- /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server localhost:9092 --describe --all-groups --state | grep cdm-   # 12개 Stable = readiness 와 같은 기준
kubectl -n data-layer exec deploy/cdm-consumer-warehouse -- sh -c 'CLASSPATH=$(hadoop classpath --glob) python -c "import pyarrow.fs as f; print(f.HadoopFileSystem(\"default\").get_file_info(\"/warehouse\"))"'   # HDFS 접속
```

## 일상 운영

```bash
# 손으로 다시 배포 — 최근 deploy 잡 Retry 또는 (helm 을 섞지 않는다)
argocd app sync pipeline

# 롤링 리허설 — 새 파드가 그룹에 합류(Ready)한 뒤에 옛 파드가 내려가야 한다
kubectl -n data-layer get pod -l app=cdm-mapper,cdm.mapper/module=qm_chemical_batches -w     # 다른 터미널에서 지켜보기
kubectl -n data-layer rollout restart deploy/cdm-mapper-qm-chemical-batches
kubectl -n data-layer rollout status deploy/cdm-mapper-qm-chemical-batches --timeout=600s
```

- **DQ 규칙을 바꾸면** 305 의 DQ 적용(`/quality/apply`) — SR 을 갱신하고 해당 매퍼 파드를 지워 다시 띄운다(Deployment 는 안 바뀌어 Argo 는 Synced 그대로).
  꺼 둔 매퍼는 '건너뜀'으로 나오고, 다시 켤 때 새 규칙으로 뜬다.
- **매퍼 끄기 / 켜기는 305 화면**('데이터 처리 › 매퍼 엔진') — 토글은 scale 만 하고 바로 돌아오고, 기동 / 종료(배치 마무리)는 화면이 3초마다 다시 읽어 보여준다.
  끈 동안 raw 가 들어오면 Kafka `L1` 알림이 울린다 → 일부러 그대로 둔다(꺼 둔 걸 잊지 않게 하는 신호).
- **공용 설정(300)이 바뀌면** 300 upgrade 후 해당 Deployment `rollout restart` — env 는 `envFrom`·`configMapKeyRef` 라 파드를 다시 만들기 전엔 갱신되지 않는다(다른 릴리스라 checksum 이 없다).
- **HDFS 설정(`global.hadoop`)이 바뀌면** `argocd app sync pipeline` — `checksum/hdfs-client` 가 바뀌어 warehouse 컨슈머만 롤아웃된다.
- 처리 상태는 Kafka 컨슈머 그룹 lag 으로 본다(Grafana > Kafka > Consumer Group Lag) — readiness 는 '소비 시작 준비'까지만 본다.

## values 계약

- `global.*` 은 이 차트에 없다 — 루트 `values.common.yaml` 이 정의처다(`-f values.common.yaml`).
  쓰는 것: `namespace` · `harborRegistry` · `hadoop.nameservice` · `hadoop.namenode.nodeNames` · `hadoop.ports.namenodeRpc` ·
  `hadoop.warehouse.user` · `nodes`(hadoop.* 은 301-hadoop 서버 설정과 같은 원본 — 클라이언트 설정은 복사본이 아니라 파생값이다).
  토픽·배치·로그레벨 등 실행 설정은 300 의 공용 ConfigMap 이다.
- **`imageTags` 는 `global` 이 아니라 차트 로컬**이고 values.yaml 에도 없다 — CD 가 Argo 파라미터로 넣는다(로컬 lint/template 은 위 '배포' 처럼 `--set-string`).
  기본값을 두지 않는 이유: 있으면 CD 가 태그를 못 넣었을 때 옛 태그로 조용히 렌더된다. `global.imageTag` 는 쓰지 않는다(308 · 400 은 계속 쓴다).
- `mapper.modules` 한 줄 = Deployment 하나. 모듈명(스네이크)은 `data_layer_mappers/<모듈>.py` 와 1:1 이고
  오브젝트 이름은 케밥(`cdm-mapper-qm-chemical-batches`). 목록에서 빼면 sync 가 지운다. 모듈을 더하면 그 raw 토픽의 DQ 규칙(SR)도 먼저 있어야 뜬다.
- `mapper.terminationGracePeriodSeconds`(300) 는 배포·노드 drain 때 배치 드레인 상한이다. DQ 적용 재기동은 이 값을 쓰지 않는다 —
  305-api 가 파드 삭제 요청에 300 의 `DATA_QUALITY_RESTART_DRAIN_TIMEOUT`(180)을 직접 실어 보내고, 그 180 + 재기동 대기 60 = 240 이
  305-api `ingress.proxyReadTimeout`(300) 안에 들어야 한다 — 그 둘이 사슬이다.
- **`consumer.tenants` 는 테넌트 목록**이다 — 한 줄 = 컨슈머 3종(`cdm-consumer-<종류>-<tenant>`, env `CDM_TENANT`). 이름은 Deployment / 토픽 / 버킷 키에 그대로 들어가 소문자·숫자·`-` 40자 이하(스키마).
  테넌트를 더하면 같은 커밋에 301-kafka `topics`(`<tenant>-cdm-topic` + 컨슈머 DLQ 3개)를 늘리고, 배포 전에 RustFS `config/<tenant>_bitmapping.yaml` 을 시드한다(없으면 매퍼·컨슈머 기동 실패).
  ⚠ Deployment 이름이 바뀌는 변경(테넌트 이름 변경·제거)은 옛 Deployment 가 prune 대기로 남는다 → CD 의 `argocd app sync` 가 `N resources require pruning` 으로 실패한다(배포 자체는 성공). 확인 뒤 관리자가 `argocd app sync pipeline --prune` → deploy 잡 Retry.
- `consumer.kinds.<종류>.fromConfigMap / fromSecret` 은 '코드가 읽는 이름 → 공용 오브젝트 키' 번역표다.
  이름이 같은 값은 envFrom 으로 들어오므로 적지 않는다(rdb 는 번역할 것이 없다).
  lineage·tcp-socket 은 종류가 하나라 번역표가 values 가 아니라 템플릿 `env:` 에 있다 — `LINEAGE_PG_DSN`·`TCP_SOCKET_PG_DSN` ← `PLATFORM_PG_DSN`,
  `TCP_SOCKET_DLQ_TOPIC` ← `DATA_QUALITY_DLQ_TOPIC`(300 에 사본 키를 두지 않는다 — 300 README '공용 키는 읽는 이름당 하나').
- `consumer.kinds.<종류>.image` 는 Harbor 이미지 이름이자 `imageTags` 키다 — 종류를 더하면 이미지 표(`.pipeline:images`) · 스키마 `imageTags` · `pipeline-tag.sh` 를 같이 늘린다.
- `consumer.kinds.<종류>.hdfs: true` 는 `hdfs-client-config` 를 `/etc/hadoop/conf`(이미지 `HADOOP_CONF_DIR`)에 마운트하고
  `HADOOP_USER_NAME`(= `global.hadoop.warehouse.user`) · `HADOOP_CONF_DIR` env 를 켠다 — 데이터 파일을 HDFS 에 쓰는 warehouse 만.
- `replicas` 상한은 토픽 파티션 수(3) — 그 이상은 파티션을 못 받아 유휴다(그래도 그룹에는 합류해 Ready 는 된다).
- **`tcpSocket.nodeNames` 는 수집기를 띄울 노드 후보다**(302 prometheus/grafana 와 같은 nodeAffinity 패턴 — 노드 라벨 수동 단계 없음).
  이름은 `global.nodes` 표로 검증한다(없으면 렌더 실패). replicas 1 이라 후보 중 한 노드에만 뜬다.
  ⚠ hostNetwork 라 장비는 파드가 뜬 노드의 IP 로 보내야 한다 — 후보가 둘 이상이면 장비 쪽 대상이 둘 다 커버해야 한다.
    한쪽만 알면 다른 노드에 떴을 때 Running 인데 아무것도 받지 않는다.
- **`resources.requests` 는 당분간 주석 처리** — 304-airflow 와 같은 임시 조치. 그래서 스케줄러가 여유가 큰 노드로 몰아 보낸다(2026-11-20 첫 설치 때 워커 12개가 모두 ap). 여유가 생기면 푼다.
- readinessProbe(`test -f /tmp/ready`, 5초)는 values 가 아니라 템플릿 고정이다.

### 이 차트가 만들지 않는 것

- 공용 ConfigMap/Secret(토픽 · 배치 · DSN · Neo4j 계정 · RustFS 접속) — 300-data-layer-base.
- 토픽 — 301-kafka 의 토픽 Job. 설정·스키마 원본 — 301-rustfs `config` 버킷(버킷은 Job, 내용은 손으로 1회 시드 — `301-rustfs/README.md` '버킷').
- Schema Registry 의 DQ 규칙 — `register_data_quality_schemas`(위 '설치 전제'), 이후 변경은 305 DQ 적용.
- DB 테이블(`data_pipeline.data_lineage` 하이퍼테이블 · `realtime_source`) — 303-postgres `postInitApplicationSQL`. 카탈로그 DB `iceberg_catalog` — 303 의 Database 리소스.
  Neo4j 제약 · Iceberg 카탈로그 테이블은 컨슈머가 첫 기동 때 만든다.
- HDFS `/warehouse`(소유자 `global.hadoop.warehouse.user`) — 301-hadoop 의 hook Job `hadoop-dirs`. 없으면 warehouse 컨슈머가 첫 쓰기에서 권한 오류.
- PVC · Service — 없다(tcp 는 hostNetwork).

## 주의

- **Argo 앱이라 `helm install/upgrade/uninstall` 대상이 아니다** — 앱을 지워도(`argocd app delete`) 진행 위치(컨슈머 그룹 오프셋)는 Kafka 에, 적재 데이터는 DB · Neo4j · HDFS 에 그대로 남아,
  다시 설치하면 오프셋부터 이어서 처리한다.
- **매퍼가 기동 직후 죽으면 먼저 SR 의 DQ 규칙**을 본다 — 로그에 `DQ 규칙 조회 실패 — subject=…`. 규칙 원본(RustFS)과 등록 상태가 어긋난 것이다.
- **TCP 수집기 교체(이미지·템플릿 변경) 때 수신이 약 3초 끊긴다**(`Recreate`) — 장비가 재연결·재전송해야 한다. 소켓 수집은 at-most-once 라 읽었지만 produce 전인 줄은 유실이다.
- 롤링 때 옛 파드가 그룹을 떠나기까지 최대 배치 대기(60초)가 걸린다 — 그동안 옛 파드가 쥔 파티션 처리가 늦을 뿐 유실은 없다.
- **매퍼를 7일 넘게 꺼 두지 않는다** — 301-kafka 에 보존 설정이 없어 브로커 기본값(로그 7일 · 빈 그룹의 오프셋 7일)이다.
  넘기면 안 읽은 raw 가 지워지고, 오프셋도 사라져 켤 때 남은 raw 를 처음부터(`earliest`) 다시 처리한다.
- `data_pipeline/.dockerignore` 는 이미지 6종과 305-api 의 태그 입력이다 — 한 줄만 고쳐도 7개 이미지 재빌드 + 워커 13개·api 롤링이다.
