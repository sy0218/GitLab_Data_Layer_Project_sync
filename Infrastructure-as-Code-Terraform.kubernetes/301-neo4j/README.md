# 301-neo4j

Neo4j 단일 인스턴스(Community) — 클러스터 내부 전용 그래프 DB. 307 의 cdm-consumer-graph 가 MERGE 로 적재하는 대상이다.
**Argo CD 앱 `neo4j`** — develop merge 후 GitLab CD 가 배포한다(`helm install/upgrade` 를 쓰지 않는다). 처음부터 Argo 로 설치해(2026-10-25) helm 릴리스 기록이 없다.

Community Edition 은 인스턴스 1개·DB 1개(`neo4j`)라 클러스터링이 없다. 그래서 **장애는 앱 복제가 아니라 Longhorn 스토리지 복제**로
막는다 — 노드가 죽으면 파드가 다른 노드에서 재기동되고 같은 볼륨을 붙는다(자동화 조건·검증·판정·복구는 [RUNBOOK.md](RUNBOOK.md)).
외부 노출은 없다 — 소비자가 전부 파드라 Service DNS 로 충분하고, Browser 는 사람이 port-forward 로 연다.

| 오브젝트 | 이름 | 역할 |
|---|---|---|
| PersistentVolumeClaim | `neo4j-data` | `longhorn` 20Gi(복제 2) — sync-wave **0**, `Delete=false`(Argo 앱을 지워도 남는다) |
| Service | `neo4j` | ClusterIP 7687 Bolt / 7474 HTTP = `global.neo4jBoltUri` — sync-wave 1 |
| Deployment | `neo4j` | 파드 1개, `Recreate`(RWO 라 RollingUpdate 는 Multi-Attach 로 죽는다) — sync-wave 1 |

## 설계

- **sync-wave PVC(0) → Service·Deployment(1)** — Argo 는 앞 wave 가 Healthy(PVC 는 Bound)가 돼야 다음 wave 를 만든다 → 볼륨이 생긴 뒤에 파드가 뜬다.
  `longhorn` SC 가 `Immediate` 라 파드 없이도 혼자 Bound 된다(`WaitForFirstConsumer` 였다면 wave 0 에서 영원히 멈춘다).
- **PVC 에 `Delete=false`** — kafka·rustfs 의 PVC 는 STS 소유라 Argo 가 지우지 않지만, 이 PVC 는 차트 템플릿이라 Argo 가 직접 관리한다.
  `argocd app delete`(기본 연쇄)가 같이 지우면 longhorn reclaimPolicy 가 Delete 라 그래프 데이터가 사라진다.
- **readiness = 컨슈머 계정으로 쿼리 성공** — 롤링이 없으니 readiness 는 'Argo 가 Healthy 라고 하는 순간 = CD 가 배포 끝으로 보는 기준' 이다.
  Bolt 포트는 기본 DB 기동이 **실패해도 열린다**(5.26.30 소스 — 기본 DB 시작 실패는 로그만 남기고 서버는 계속 뜬다) → 포트만 보면 못 쓰는 DB 가 Ready 가 된다.
  그래서 첫 Ready 전에는 `cypher-shell … 'RETURN 1'`(`PLATFORM_NEO4J_*` 로) 이 성공해야 하고, 통과하면 `/tmp/seen-ready` 를 남겨 그 뒤로는 Bolt 포트만 본다
  — cypher-shell(JVM)을 10초마다 띄우지 않고, `ALTER USER` 를 먼저 해도 떠 있는 파드가 NotReady 로 빠지지 않는다. 안쪽 `timeout 20` < `timeoutSeconds` 30.
- **startup·liveness 는 TCP 그대로** — startup 이 Bolt 포트(복구 끝)를 기다린 뒤에 readiness 가 돈다. liveness 에 인증을 넣으면 비밀번호가 어긋날 때 재시작만 반복한다.

설정은 전부 env 다(`NEO4J_` 접두 env = 서버 설정, 그래서 공용 envFrom 을 쓰지 않는다 — 이미지 entrypoint 가 `NEO4J_*` 를 전부 설정으로 바꿔 모르는 이름이면 기동이 실패한다).
계정은 공용 Secret 의 클라이언트 키 `PLATFORM_NEO4J_USER/PASSWORD` 를 `secretKeyRef` 로 받아 `NEO4J_AUTH` 로 조립한다 — 서버용 값을 따로 두지 않아 컨슈머와 갈릴 수 없다.
`NEO4J_AUTH` 는 사용자명 `neo4j` 만 받으므로 `global.secrets.neo4jUser` 가 다르면 렌더가 실패한다. 힙·페이지캐시는 values `memory`
로 고정한다 — 안 주면 노드 RAM(ap 64G) 기준으로 자동 산정해 과점한다.

이미지는 `data_pipeline/data_layer_neo4j/Dockerfile`(`neo4j:5.26.30-community`, 플러그인 없음 — 컨슈머는 MERGE/MATCH 만 쓴다).
태그 = 그 디렉토리 해시 12자리 — MR CI 가 빌드하고 CD 가 Argo 파라미터 `imageTag` 로 넣는다(`global.imageTag` 를 쓰지 않는다).

## 배포 = MR → merge → CD

```text
MR    : Neo4j:Hadolint · helm-lint · build   (같은 해시 태그가 Harbor 에 있으면 빌드 생략)
merge : Neo4j:deploy = Harbor 태그 확인 → argocd app set imageTag → sync (PVC → Service·Deployment) → wait --health
```

```bash
# 차트 검증 (IaC 디렉토리 기준) — imageTag 는 스키마 required
HASH=$(sh ../.gitlab/scripts/dir-hash.sh ../data_pipeline/data_layer_neo4j)
helm lint 301-neo4j -f values.common.yaml --set-string imageTag=$HASH
helm template neo4j 301-neo4j -f values.common.yaml --set-string imageTag=$HASH | kubectl diff -f -   # 라이브와 대조
```

- **CD 잡에 앞뒤 상태 확인이 없다** — 단일 인스턴스라 지킬 쿼럼이 없고, 시작 전 검사는 고장 난 neo4j 를 고치는 배포까지 막는다.
  끝난 뒤는 readiness 가 이미 쿼리 성공을 요구하므로 `argocd app wait --health` 가 곧 확인이다.
- 이미지나 파드 템플릿이 바뀐 merge 는 **파드를 내렸다 올린다**(Recreate — 짧은 중단). 이 차트 경로(`301-neo4j/**`)의 문서만 바뀐 MR 도 CD 가 돌지만 매니페스트가 같아 재시작은 없다.
- 대기 예산: 600초 안에 Ready 가 안 되면 Deployment 가 Degraded(`progressDeadlineSeconds` 기본값) → `argocd app wait` 가 즉시 실패.
  `ARGOCD_WAIT_TIMEOUT` 900 은 sync·wait 에 각각 쓰여 잡 timeout 은 40m.

선행
- 100-base — StorageClass `longhorn` + `nodeDownPodDeletionPolicy`(노드 장애 페일오버의 전제, RUNBOOK).
- 300-data-layer-base — 공용 Secret `data-layer-secrets` 의 `PLATFORM_NEO4J_USER/PASSWORD`(비밀번호 8자 이상 — 이미지 규칙).
- 104-argocd + `argocd/neo4j.yaml` 등록.

### 첫 설치 (클러스터에 Neo4j 가 없을 때 — 손으로 1회)

CD 에 시작 전 검사가 없어 Application 만 등록돼 있으면 첫 merge 의 CD 가 설치까지 한다. 그래도 첫 기동 문제(이미지·볼륨·readiness)를 merge 전에 보려고
kafka·rustfs 와 같은 절차로 MR 단계에서 손으로 설치했다(흐름은 301-kafka README '첫 설치'). 명령은 저장소 루트 기준이다.

```bash
# 1) MR CI 통과 → Harbor 에 이미지가 있어야 다음으로
HASH=$(sh .gitlab/scripts/dir-hash.sh data_pipeline/data_layer_neo4j)
curl -s -o /dev/null -w '%{http_code}\n' "http://data-layer-harbor:80/api/v2.0/projects/data-layer/repositories/neo4j/artifacts/$HASH"   # 200

# 2) Application 등록 — develop 에 아직 차트가 없어 ComparisonError 가 정상
kubectl apply -f Infrastructure-as-Code-Terraform.kubernetes/argocd/neo4j.yaml

# 3) 잠시 feature 브랜치를 보게 하고 파라미터 → 첫 sync (PVC Bound → Deployment → 첫 쿼리 성공 = Healthy)
argocd app set neo4j --revision <feature 브랜치> --helm-set-string imageTag=$HASH
argocd app sync neo4j
argocd app wait neo4j --health --timeout 900

# 4) merge 전에 develop 으로 되돌린다 — 안 되돌리면 merge 때 브랜치가 지워진 뒤 CD 의 app set 검증이 실패한다
argocd app set neo4j --revision develop --validate=false      # develop 엔 아직 차트가 없어 이번만 검증을 끈다

# 5) MR merge → CD 가 같은 매니페스트를 sync 해 파드 재시작 없이 이어받는다
```

2026-10-25 이 절차로 설치했다 — PVC 가 Bound 된 뒤에야 Deployment 가 생겼고(wave 0 대기 3초), 이미지(361MB)는 Harbor 에서 2초에 받았다.
파드 재시작 리허설에서 새 파드가 12초 만에 Ready(카나리 노드 그대로 = 같은 볼륨), 틀린 비밀번호의 readiness 쿼리는 exit 1,
merge 뒤 CD 는 리소스 변경 없이(unchanged) 파드 재시작 없이 인수했다.

## 확인

```bash
argocd app get neo4j --show-params                                   # Synced / Healthy + 주입된 imageTag
kubectl -n data-layer get pod,pvc,svc -l app=neo4j -o wide
kubectl -n data-layer exec deploy/neo4j -- ls -l /tmp/seen-ready      # readiness 가 쿼리 분기를 통과한 흔적
kubectl -n data-layer exec deploy/neo4j -- sh -c 'cypher-shell -u "$PLATFORM_NEO4J_USER" -p "$PLATFORM_NEO4J_PASSWORD" "RETURN 1"'   # 따옴표 안이라 컨테이너가 env 를 푼다
kubectl -n longhorn-system get volumes.longhorn.io \
  -o custom-columns=NAME:.metadata.name,STATE:.status.state,ROBUST:.status.robustness,NODE:.status.currentNodeID   # attached / healthy
kubectl -n data-layer port-forward svc/neo4j 7474:7474 7687:7687   # → http://localhost:7474 (Browser, 접속 주소 bolt://localhost:7687)
```

## 전환 — `global.neo4jBoltUri`

`values.common.yaml` 의 `global.neo4jBoltUri` 는 이 차트의 Service FQDN(`bolt://neo4j.data-layer.svc.cluster.local:7687`)이다.
300 이 그 값을 `PLATFORM_NEO4J_URI` 로 만들고 307 graph 컨슈머가 `NEO4J_URI` 로 번역해 읽는다. 구 노드 로컬 주소(`bolt://192.168.56.38:7687`)는
실제 설치가 없었으므로 데이터 이관은 없다. 값을 바꾼 뒤에는 다른 릴리스(300 은 helm)라 해시가 없어 **사람이** 반영한다:

```bash
helm upgrade data-layer-base ./300-data-layer-base -f values.common.yaml -f values.common.secret.yaml -n default   # ConfigMap 재렌더
kubectl -n data-layer rollout restart deploy/cdm-consumer-graph                        # 새 URI 로 재기동
```

## 주의

- 변경은 MR → merge → CD 가 반영한다 — `helm install/upgrade/uninstall` 을 섞지 않는다(수동은 CD 잡 재실행 또는 `argocd app set/sync`).
- Argo 앱을 지워도 PVC 는 남는다(`Delete=false`) — 지워지는 건 `kubectl delete pvc neo4j-data` 뿐이고, 그러면 longhorn reclaimPolicy 가 Delete 라 **그래프 데이터가 함께 삭제된다**.
- 계정은 첫 기동(빈 `/data`)에만 `NEO4J_AUTH` 로 만들어진다 — 이후 `global.secrets.neo4jPassword` 를 바꿔도 DB 는 바뀌지 않는다
  (`ALTER USER neo4j SET PASSWORD` 를 먼저, 그 다음 값·300 upgrade·컨슈머 재기동). neo4j 파드는 **다음 재기동 때 그때의 Secret 값으로 readiness 쿼리**를 하므로
  DB 와 Secret 이 어긋난 채 재기동하면 NotReady 로 남고 CD 가 실패한다 — 컨슈머도 같은 값으로 붙으므로 맞는 신호다.
- `ports.bolt` 를 바꾸면 `global.neo4jBoltUri` 의 포트도 같은 커밋에서 바꾼다.
- `memory.heap/pagecache` 를 올리면 deployment 의 memory request(2Gi)도 같이 올린다 — limits 는 두지 않는다.
