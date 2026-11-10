# CNPG 운영 매뉴얼 — data-layer-postgres

대시보드: Grafana → **PostgreSQL · CNPG 모니터링** (uid `data-layer-postgres`)
알림: Grafana 폴더 `PostgreSQL` 의 P1~P6 → Discord (설계·시험 기록은 `docs/monitoring/postgres.md`)
대상: `data-layer-postgres` / ns `data-layer` / 인스턴스 2 (primary+replica) / PG 16.15 + TimescaleDB 2.29.0

> `kubectl cnpg` 플러그인은 없다. 아래 명령은 전부 순수 kubectl 로 검증한 것이다.
> 배포는 Argo CD 앱 `postgres` 다(README) — 차트 값 변경은 MR → merge → CD, 이 문서는 떠 있는 클러스터의 판정·대응만 다룬다.

## 1. 판정

대시보드 맨 위 「🎯 한눈에」 칸이 전부 초록이면 쓰기·복제·접속 경로가 살아 있다. 칸마다 같은 식의 알림(P1~P6)이 있다.
아래 행은 "곧 문제가 될 것"을 본다.

| 패널 | 정상 | 경고 | 위험 | 알림 | 이상하면 |
|---|---|---|---|---|---|
| 쓸 수 있는 primary 없음 | `0` | — | `1` | P1 (2m) | §2.4 · §2.1 |
| 현재 primary | 파드명 1개 | — | 없음 / 이름 변경 | — | §2.4 |
| 안 붙은 replica / HA 슬롯 | `0` / 붙어 있음 | — | `1` / 끊김 | P2 (5m) | §2.2 |
| rw 가 primary 를 안 가리킴 | `0` | — | `1` 이상 | P6 (5m) | §2.8 |
| CNPG 오퍼레이터 | UP | — | DOWN | P4 (5m) | §2.1 |
| 데이터 디스크 / 노드 / 사용률 | ~35% | `70%` | `85%` | P3 (10m) | §2.6 |
| 접속 사용률 | ~5% | `60%` | `80%` | P5 (5m) | §2.5 (max_connections=200) |
| 복제 지연 (바이트) | `0` | 증가 추세 | `16MiB` (넘으면 replica NotReady) | — | §2.3 |
| 슬롯이 붙잡은 WAL | ~수 MB | 증가 추세 | `1GiB` | — | §2.6 |
| 가장 긴 트랜잭션 | `0s` | `300s` | `1800s` | — | §2.7 |

## 2. 장애 대응

파드 번호는 역할이 아니다 — 이미지 배포·롤링 재시작(switchover)마다 primary 가 `-1` ↔ `-2` 로 바뀐다. 먼저 지금 역할을 변수로 받는다.
```bash
P=$(kubectl -n data-layer get cluster data-layer-postgres -o jsonpath='{.status.currentPrimary}')    # 지금 primary
R=$(kubectl -n data-layer get pod -l cnpg.io/cluster=data-layer-postgres,cnpg.io/instanceRole=replica \
      -o jsonpath='{.items[0].metadata.name}')                                                      # 지금 replica
kubectl -n data-layer get pod -l cnpg.io/cluster=data-layer-postgres -o wide -L cnpg.io/instanceRole   # 눈으로도 확인
```

### 2.1 오퍼레이터가 죽었다
DB 는 계속 돈다. 하지만 **failover·replica 재생성·설정 반영이 멈춘다.**
```bash
kubectl -n cnpg-system logs deploy/cloudnative-pg --tail=100
kubectl -n cnpg-system rollout restart deploy/cloudnative-pg      # 대개 이걸로 끝
```

### 2.2 replica 가 죽었다
**화면:** 「안 붙은 replica」 `1`(5분 뒤 알림 P2), 「HA 슬롯」 끊김, 「슬롯이 붙잡은 WAL」 증가 시작.
> ⚠ **복제 지연은 계속 0 으로 보인다** — 잴 대상이 없어서다. 진짜 신호는 슬롯 WAL 증가다.
> readiness 가 `streaming`(maximumLag 16Mi)이라 파드가 떠 있어도 스트리밍이 끊겼거나 못 따라잡으면 NotReady(Ready `1`)로 보인다 → 이때 CD 의 green 도 실패한다.
```bash
kubectl -n data-layer logs $R -c postgres --tail=100

kubectl -n data-layer delete pod $R                              # 1) 대부분 여기서 끝
kubectl -n data-layer annotate pod $R \
  alpha.cnpg.io/unrecoverable="" --overwrite                      # 2) 못 따라잡을 때만
```
> ⚠ 2번은 `pg_basebackup` 으로 **40Gi 전체를 primary 에서 다시 끌어온다.** 한가할 때 할 것.
> `nodeNames=[s1,s2]` + required anti-affinity 라 새 replica 는 **primary 가 없는 노드에만** 갈 수 있다.

### 2.3 복제 지연이 늘어난다
「복제 지연」(replay 바이트)이 늘면 단계별 지연에서 갈린다 — `write` 만 크면 네트워크, `replay` 만 크면 replica 디스크.
```bash
kubectl -n data-layer exec $P -c postgres -- psql -U postgres -xc \
  "SELECT application_name, state, write_lag, flush_lag, replay_lag FROM pg_stat_replication;"
```
WAL 생성량(Prometheus `max by (pod) (rate(cnpg_collector_wal_bytes[5m]))`)이 함께 치솟았으면 원인은 쓰기 부하다.

### 2.4 primary 가 failover 됐다
`-rw` Service 와 VIP(192.168.0.241)가 **자동으로 새 primary 를 따라간다.** 주소를 바꿀 필요 없다.
대시보드 「Service → 파드」에서 줄이 새 primary 로 바뀌는 것이 보인다(P6 는 5분 대기라 정상 failover 에는 울리지 않는다).
클라이언트는 한 번 끊기니 재접속만 하면 된다. 옛 primary 가 replica 로 복귀하는지 확인한다(「역할 이력」·「HA 슬롯」).
Argo 는 failover 동안 Cluster 를 Degraded("Failing over")로 본다 — 그 사이 CD 가 돌면 deploy 잡이 실패하므로 healthy 로 돌아온 뒤 Retry 한다.
```bash
kubectl -n data-layer get cluster data-layer-postgres      # PRIMARY 열
```

### 2.5 접속 수가 한계에 근접
P5(80%, 5분)가 먼저 알린다. 「DB 별 접속 수」에서 갑자기 는 DB 가 접속을 다 쓰는 쪽이다.
```bash
kubectl -n data-layer exec $P -c postgres -- psql -U postgres -xc \
  "SELECT usename, state, count(*), max(now()-xact_start) AS oldest
     FROM pg_stat_activity GROUP BY 1,2 ORDER BY 3 DESC;"

# 10분 넘게 idle in transaction 인 세션 정리 — 가장 흔한 원인이자 안전한 조치
kubectl -n data-layer exec $P -c postgres -- psql -U postgres -c \
  "SELECT pg_terminate_backend(pid) FROM pg_stat_activity
    WHERE state='idle in transaction' AND now()-state_change > interval '10 min';"
```

### 2.6 디스크가 찬다 ← 가장 위험
> **40Gi 는 한계가 아니다.** `local-path` 는 노드 루트 파일시스템을 그대로 쓴다(2026-10-28 실측: 145G 중 s1 114G · s2 102G 여유).
> 게다가 `max_slot_wal_keep_size = -1`(무제한)이라 **replica 가 죽은 채 방치되면 WAL 을 영원히 보관한다.**
> 멈추는 지점은 노드 디스크가 꽉 찰 때뿐이고, 그러면 그 노드의 kubelet 과 다른 파드가 같이 죽는다.
> 그래서 P3 는 PVC 가 아니라 노드 루트 디스크(`/`)가 85% 를 10분 넘기면 알린다(「노드 / 사용률」).
```bash
# (1) 슬롯이 붙잡고 있는가 ← 제일 먼저
kubectl -n data-layer exec $P -c postgres -- psql -U postgres -xc \
  "SELECT slot_name, active, wal_status,
          pg_size_pretty(pg_wal_lsn_diff(pg_current_wal_lsn(), restart_lsn)) AS retained
     FROM pg_replication_slots;"

# (2) 무엇이 먹는가
kubectl -n data-layer exec $P -c postgres -- df -h /var/lib/postgresql/data
kubectl -n data-layer exec $P -c postgres -- \
  du -sh /var/lib/postgresql/data/pgdata/pg_wal /var/lib/postgresql/data/pgdata/base
```
`active=false` 슬롯이 붙잡고 있으면 **replica 를 살리는 것이 정답**이다(§2.2). 슬롯을 지우면 재생성해야 한다.

### 2.7 긴 트랜잭션이 vacuum 을 막는다
```bash
kubectl -n data-layer exec $P -c postgres -- psql -U postgres -xc \
  "SELECT pid, usename, state, now()-xact_start AS age, left(query,80)
     FROM pg_stat_activity WHERE xact_start IS NOT NULL ORDER BY age DESC LIMIT 5;"

# 방치된 prepared transaction — 조용히 vacuum 을 막는 대표 원인
kubectl -n data-layer exec $P -c postgres -- psql -U postgres -c \
  "SELECT gid, prepared, owner FROM pg_prepared_xacts;"
```

### 2.8 앱 Service 가 primary 를 안 가리킨다 (P6)
클러스터 안 앱은 전부 `-rw` 로 붙는다 — primary 가 살아 있어도(P1 정상) 여기가 틀리면 앱 쓰기가 실패한다.
```bash
kubectl -n data-layer get endpointslices -l kubernetes.io/service-name=data-layer-postgres-rw -o wide   # 지금 보내는 파드
kubectl -n data-layer get pod -l cnpg.io/cluster=data-layer-postgres -o wide -L cnpg.io/instanceRole
```
- **엔드포인트가 없다** = primary 가 NotReady → `kubectl -n data-layer describe pod $P` 로 readiness 실패 이유. 같은 셀렉터인 `-external` 도 비어 MetalLB A1 이 같이 울린다.
- **replica 를 가리킨다** = 파드의 `cnpg.io/instanceRole` 라벨이 실제 역할과 다르다 → 라벨은 오퍼레이터가 고친다(§2.1 로그).
- **둘 다 정상인데 울린다** = 수집 잡 `postgres-svc` 가 멈춘 것 → `http://data-layer-prometheus/targets` 에서 `postgres-svc` 2개가 up 인지.

## 3. 자주 쓰는 명령어

```bash
kubectl -n data-layer get cluster data-layer-postgres
kubectl -n data-layer get pod -l cnpg.io/cluster=data-layer-postgres -o wide -L cnpg.io/instanceRole
kubectl -n data-layer logs $P -c postgres --tail=100

# psql — postgres 슈퍼유저는 원격 로그인이 막혀 있다(enableSuperuserAccess=false)
kubectl -n data-layer exec -it $P -c postgres -- psql -U postgres -d data_layer

# 외부 접속은 앱 계정만 가능
psql -h 192.168.0.241 -p 5432 -U data_layer -d data_layer
kubectl -n data-layer get secret data-layer-postgres-app-user -o jsonpath='{.data.password}' | base64 -d; echo

# 계획된 switchover = 롤링 재시작 (replica 교체 → switchover → 옛 primary 교체 — Argo 는 Progressing 만, 쓰기 중단 약 3초)
kubectl -n data-layer annotate cluster data-layer-postgres kubectl.kubernetes.io/restartedAt="$(date -u +%FT%TZ)" --overwrite
# primary 파드 삭제는 switchover 가 아니라 failover 다 (§2.4 — Argo 는 그동안 Degraded)
kubectl -n data-layer delete pod $P

# replica 만 잠깐 멈추기(펜싱 — P2 알림 시험) → 끝나면 반드시 해제. ⚠ primary 를 펜싱하면 failover 없이 쓰기가 멈춘다
kubectl -n data-layer annotate cluster data-layer-postgres cnpg.io/fencedInstances="[\"$R\"]"
kubectl -n data-layer annotate cluster data-layer-postgres cnpg.io/fencedInstances-

# 차트 값 반영 = MR → merge → CD (수동은 argocd — helm 을 섞지 않는다)
argocd app sync postgres
```

## 4. 이 대시보드가 못 보는 것

- **PVC 별 사용량 / 파드 재시작 횟수** — kube-state-metrics 가 없다. 디스크는 노드 단위(「노드 / 사용률」)만이라 PVC 는 §2.6 의 `df`·`du` 로 직접 본다.
  PostgreSQL 재시작은 「PostgreSQL 가동 시간」이 0 으로 떨어지는 것으로 본다.
- **트랜잭션 ID 나이 / 캐시 적중률 / 메트릭 수집 오류** — 새 대시보드(2026-11-09)에서 뺐다. 필요하면 Prometheus 에서
  `cnpg_pg_database_xid_age`(한계 21억) · `cnpg_pg_stat_database_blks_hit` · `cnpg_collector_last_collection_error` 를 직접 조회한다.
- **백업** — `.spec.backup` 이 없어 아카이버 지표는 무의미하다. **지금 백업은 없다** — replica 는 이중화이지 백업이 아니다.
- **쿼리 단위 성능** — `pg_stat_statements` 미설치. 현재 실행 중인 쿼리만 §2.5 로 본다.
