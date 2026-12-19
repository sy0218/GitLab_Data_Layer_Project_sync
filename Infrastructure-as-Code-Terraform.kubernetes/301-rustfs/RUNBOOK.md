# RustFS 운영 매뉴얼 — rustfs

대상: StatefulSet `rustfs` ×3 (rustfs-0@ap · rustfs-1@s1 · rustfs-2@s2) / ns `data-layer` / EC 2+1 / 버킷 `config` · `airflow-logs` · `harbor-backup`
설계와 배포는 [README.md](README.md). 여기는 판정과 장애 대응만 둔다.

> 이 차트의 가용성 주장은 하나다 — **노드 1대가 빠져도 읽기·쓰기가 이어진다.** 2대가 빠지면 멈추는 것은 설계다.
> 명령은 파드 안에서 부른다 — 노드는 `*.svc.cluster.local` 을 못 푼다. 이미지에 `curl`·`mc` 가 있다.

공통 도우미 (mc 설정은 쓰기 가능한 `/tmp` — 이미지 사용자 uid 10001):

```bash
X='export MC_CONFIG_DIR=/tmp/.mc; mc alias set local http://127.0.0.1:9000 "$RUSTFS_ACCESS_KEY" "$RUSTFS_SECRET_KEY" >/dev/null;'
G='for i in 0 1 2; do curl -s -m 5 -o /dev/null -w "rustfs-$i ready %{http_code}\n" http://rustfs-$i.rustfs-headless.data-layer.svc.cluster.local:9000/health/ready; done; curl -s -m 15 -o /dev/null -w "cluster write %{http_code}\n" http://127.0.0.1:9000/minio/health/cluster'
```

## 1. 판정

```bash
kubectl -n data-layer get pod -l app=rustfs -o wide
kubectl -n data-layer exec rustfs-0 -- sh -c "$G"          # rustfs-0 이 빠졌으면 rustfs-1 로
```

| 결과 | 뜻 | 갈 곳 |
|---|---|---|
| ready `200` ×3 · write `200` | 정상 (= CD 의 `rustfs-green.sh` GREEN) | — |
| ready 하나가 `000`(연결 안 됨) 또는 `503`(떠 있지만 준비 안 됨) · write `200` | 1대 빠짐 — 서비스는 유지된다. **CD 배포는 시작 전 green 에서 멈춘다**(의도) | §3 |
| ready 둘 이상 실패 · write `503` | 쓰기·잠금 쿼럼 없음 — 읽기·쓰기 정지 | §3 |
| 파드가 `Pending`·`CrashLoopBackOff`·계속 `0/1` | 기동 문제 | §5 |

로그: `kubectl -n data-layer logs rustfs-N --tail=200 | grep -iE 'error|warn|quorum|offline'` (stdout 이다 — 비어 있으면 env `RUSTFS_OBS_LOG_DIRECTORY` 가 빠진 것).

## 2. 1대 재시작 리허설 (약 2분)

설계의 핵심을 실제 배포에서 확인한다. 임시 버킷만 쓰고 끝나면 지운다. **언제나 rustfs-2 를 내리고 rustfs-0 에서 확인한다**(exec 대상이 내려가지 않게).

```bash
kubectl -n data-layer exec rustfs-0 -- sh -c "$G"                                 # 시작 전 GREEN 이어야 한다 — 1대가 이미 빠져 있으면 하지 않는다
kubectl -n data-layer exec rustfs-0 -- sh -c "$X mc mb local/rehearsal && echo before | mc pipe local/rehearsal/a.txt"
kubectl -n data-layer delete pod rustfs-2 --wait=false                            # 1대 내리기 (STS 가 같은 노드·같은 디스크로 다시 띄운다)
kubectl -n data-layer exec rustfs-0 -- sh -c "$X mc cat local/rehearsal/a.txt && echo during | mc pipe local/rehearsal/b.txt && echo 'PUT OK (1대 빠진 상태)'"
kubectl -n data-layer get pod rustfs-2 -w                                         # 0/1 → 1/1 이 되면 Ctrl+C
kubectl -n data-layer exec rustfs-0 -- sh -c "$X mc cat local/rehearsal/b.txt && mc rb --force local/rehearsal"   # 빠진 동안 쓴 것도 읽힌다 → 정리
kubectl -n data-layer exec rustfs-0 -- sh -c "$G"                                 # 다시 GREEN
```

판정: `before` 가 읽히고 `PUT OK` 가 나오고, 돌아온 뒤 `during` 까지 읽히면 성공이다.
2026-10-25 첫 설치 직후 결과 — 전부 성공, 다시 만들어진 rustfs-2 는 11초 만에 Ready. 그 시각 로그의 `distributed unlock` WARN 몇 줄은
내려간 노드에 잠금 해제를 못 보낸 것이고 복귀 뒤 다시 나오지 않았다.

- 파드 삭제는 연결이 바로 거절되는 경우다. 노드 전원이 나간 경우는 응답이 없어 타임아웃을 기다리는 구간이 생길 수 있다 — 아직 재현하지 않았다.
- ⚠ **두 대를 동시에 내리지 않는다** — 그것은 리허설이 아니라 정지다(§3).

## 3. 노드 장애

### 1대
- 그 파드는 옮겨 가지 않는다(PV 가 노드에 묶여 있다). 노드가 NotReady 가 되면 파드는 Running/Unknown → 약 5분 뒤 Terminating 으로 남는다(노드를 지우기 전엔 안 사라진다 —
  Longhorn 의 강제 삭제 정책은 Longhorn 볼륨 파드만 대상이다).
- 남은 2대가 읽기·쓰기를 잇는다. 할 일은 **노드 복구**뿐이다 → kubelet 이 돌아오면 같은 디스크로 다시 뜨고, 빠진 동안의 쓰기는 MRF 큐와 백그라운드 heal(1.0.3 기본 켜짐)이 채운다 → §1 GREEN.
- 그동안 merge 된 rustfs 변경은 CD 가 시작 전 green 에서 막는다 → 복구 뒤 그 파이프라인의 `RustFS:deploy` 를 Retry.
- 노드가 영구 소실이면 §4.

### 2대 이상
- 증상: write `503`, 304 태스크 로그 업로드 실패, 305·307 의 config 읽기 실패.
- **노드를 하나라도 먼저 살린다** — 2대가 모이면 쿼럼이 돌아와 풀린다. 데이터는 각 노드 디스크에 그대로 있다.
- 하지 말 것: 남은 파드를 반복 재시작(재시작해도 쿼럼은 안 생긴다), PVC·PV 삭제, 디렉토리 비우기.
- 풀린 뒤: §1 GREEN → 읽는 워크로드 중 그 사이 CrashLoop 에 빠진 것(매퍼 등)을 확인해 재기동.

## 4. 노드 교체 · 디스크 교체 (빈 드라이브로 다시 띄우기)

> (아직 해 보지 않은 절차다 — 처음 할 때는 단계마다 §1 로 확인한다.)

- `RUSTFS_VOLUMES` 는 노드가 아니라 **파드 이름(DNS)** 으로 드라이브를 가리킨다 → ordinal 1 을 s1 에서 s3 로 옮겨도 다른 노드의 설정은 그대로다.
  바뀌는 것은 PV 하나(`rustfs-<노드>`)뿐이라 롤링이 필요 없다.
- 새 디렉토리는 빈 드라이브다. 1.0.3 의 '교체 드라이브 자동 인식'은 드라이브가 루트(`/`)와 다른 물리 장치의 마운트 지점일 때만 동작한다
  (`crates/heal/src/heal/replacement_readiness.rs`) → `/data/rustfs`(루트 파일시스템의 디렉토리)는 해당하지 않는다고 보고 **heal 을 손으로 건다.**
  업스트림 테스트(`crates/e2e_test/src/heal_erasure_disk_rebuild_test.rs` 의 원격 디스크 교체)도 노드 복귀 뒤 재귀 heal 로 재구축한다.

```
[노드 교체 — 예: s1 영구 소실, ordinal 1 을 s3 로]
0. 노드 제거      kubectl delete node s1          ← 영구 소실 확정 후. 다른 차트(Kafka·HDFS·ES)의 교체 절차와 함께 — 각 README '노드 장애'
 ↓
1. 새 노드 준비   Ansible: k8s join → rustfs_prereq (/data/rustfs, 2770)                ← 디렉토리가 먼저다
 ↓
2. 표 교체 MR     values.common global.nodes 에 s3 추가(Ansible host.yml 과 같은 커밋) + 301-rustfs nodeNames: [ap, s1, s2] → [ap, s3, s2] → MR → merge
                  → merge 파이프라인의 RustFS:deploy 는 시작 전 green(rustfs-1 없음)에서 실패한다 = 의도된 차단
 ↓
3. 부분 sync      argocd app sync rustfs --resource :PersistentVolume:rustfs-s3       ← 새 PV(claimRef data-rustfs-1). STS 는 건드리지 않는다
 ↓
4. 옛 PVC 정리    kubectl -n data-layer delete pvc data-rustfs-1 --wait=false
                  kubectl -n data-layer delete pod rustfs-1   → STS 가 PVC 를 다시 만들고 s3 PV 에 바인딩 → 빈 드라이브로 기동
 ↓
5. 재구축         아래 'heal' → 확인
 ↓
6. CD 정리        2번 파이프라인의 RustFS:deploy Retry → GREEN 이라 통과 (매니페스트가 3번과 같아 재시작 없음)
 ↓
7. 옛 PV 정리     kubectl delete pv rustfs-s1     ← Delete=false · prune 없음이라 남는다

[디스크 교체 — 같은 노드, 디스크만 새것]
노드에서 rustfs_prereq 재실행(빈 /data/rustfs, 2770) → kubectl -n data-layer delete pod rustfs-N → 같은 PV 로 빈 드라이브 기동 → 아래 'heal'
```

heal 과 확인:

```bash
kubectl -n data-layer exec rustfs-0 -- sh -c "$G"                          # 3대 Ready 부터
kubectl -n data-layer exec rustfs-0 -- sh -c "$X mc admin heal -r local"   # 버킷 전부 재귀 heal (RustFS 는 MinIO 호환 admin 경로 /minio/admin/v3 를 받는다)
for n in ap s1 s2; do ssh root@$n "du -sh /data/rustfs"; done              # 노드마다 객체당 조각 1개 → 세 노드의 사용량이 비슷해지면 재구축된 것
kubectl -n data-layer exec rustfs-0 -- sh -c "$X mc ls -r local/config | wc -l"   # 시드 개수 그대로 (2026-10-25 기준 12)
```

`mc admin heal` 이 RustFS 에서 그대로 동작하는지는 아직 확인하지 않았다. 재구축이 안 되면 §8(처음부터 다시)로 간다 — 내용물이 Git 시드와 만료 로그라 감수할 수 있다.

## 5. 기동·롤링이 막혔을 때

| 증상 | 볼 곳 | 원인과 조치 |
|---|---|---|
| `Pending` | `kubectl -n data-layer describe pod rustfs-N` | PV 와 안 묶임 → `kubectl get pv -l app.kubernetes.io/name=rustfs` 의 STATUS·CLAIM (`Released` 면 §6, 노드가 죽었으면 §3) |
| `ImagePullBackOff` | describe 의 Events | Harbor 에 해시 태그가 없다 → 아래 '롤링이 멈췄을 때' |
| `CrashLoopBackOff` | `kubectl -n data-layer logs rustfs-N --previous` | 디렉토리 권한(2770 · `fsGroup: 0`), env 오타, `OOMKilled`(describe 의 Last State → README '주의' 의 resources) |
| 계속 `0/1` (Running) | 로그에서 `endpoint`·`quorum`·`offline` | 동료를 못 찾음 → headless 의 `publishNotReadyAddresses`, `RUSTFS_LOCAL_ENDPOINT_HOST`, 다른 노드 상태(§1) |
| 버킷 Job 실패 | `kubectl -n data-layer logs job/rustfs-buckets` | 실패한 Job 만 남는다(성공하면 사라진다). 420초 안에 RustFS 가 응답하지 않았거나 mc 오류 → 원인을 고치고 다시 sync (다음 sync 전에 남은 Job 은 훅 정책이 지운다) |
| `argocd app sync/wait` 가 안 끝남 | `argocd app get rustfs` | 대개 롤링이 멈춘 것 → 아래 |

### 롤링이 멈췄을 때

새 파드가 Ready 가 되지 않으면 STS 는 그 파드에서 멈춘다(의도 — 다음 노드를 지키려고). 남은 2대는 서비스 중이다.

```bash
kubectl -n data-layer get sts rustfs -o jsonpath='{.status.currentRevision}{"\n"}{.status.updateRevision}{"\n"}'   # 둘이 다르면 롤링 중
kubectl -n data-layer get pod -l app=rustfs -L controller-revision-hash                                            # updateRevision 과 다른 파드가 옛 템플릿
```

없는 이미지를 가리킨 채 막혔다면 301-kafka README '롤링이 멈췄을 때' 와 같다 — 파드만 지우지 말고 `argocd app terminate-op rustfs` → 파라미터·차트를 고친다
→ `kubectl -n data-layer delete statefulset rustfs`(PVC·PV 는 남는다) → 다시 sync.
⚠ STS 를 지우면 3대가 함께 내려가 다시 뜰 때까지 정지한다(첫 설치 기준 약 12초) — 한가한 시간에 한다.

## 6. PV 재사용 (Released → Available)

`Retain` PV 는 PVC 가 지워지면 `spec.claimRef` 에 옛 PVC 의 uid 가 남아 **Released** 가 되고, 같은 이름의 새 PVC 에도 바인딩되지 않는다.
생기는 경우: PVC 를 손으로 지운 뒤 다시 만들 때, 노드 교체 뒤 옛 PV 가 남았을 때.

```bash
kubectl get pv -l app.kubernetes.io/name=rustfs                              # STATUS Released 확인
# 데이터를 이어받을 때: uid 만 비운다 → 이름이 같은 PVC 에 다시 바인딩
kubectl patch pv rustfs-s1 --type=json -p '[{"op":"remove","path":"/spec/claimRef/uid"},{"op":"remove","path":"/spec/claimRef/resourceVersion"}]'
# 데이터를 버릴 때: 그 노드의 디렉토리를 비운 뒤 같은 patch → 빈 드라이브로 돌아오므로 §4 의 heal 이 따른다
```

## 7. 자격증명 교체 (3대 동시 재시작 — 짧은 정지)

1.0.3 은 노드 간 RPC 서명 키를 **루트 자격증명에서 만든다**(`RUSTFS_RPC_SECRET` 이 없을 때 — `crates/credentials/src/credentials.rs` 의 `resolve_rpc_secret`).
롤링으로 바꾸면 새 키로 뜬 파드가 옛 키의 동료와 말을 못 해 NotReady 로 멈춘다 → 3대를 함께 다시 띄운다.

> (아직 해 보지 않은 절차다 — 디스크에 저장된 설정이 옛 루트 키에 묶여 있는지는 확인하지 않았다. 처음 할 때는 §2 의 임시 버킷으로 읽기·쓰기를 확인한다.)

```
1. MR      values.common.yaml global.secrets.objstoreAccessKey / objstoreSecretKey (3자 · 8자 이상 — 300 스키마) → merge
           (rustfs 경로가 아니라 CD 는 돌지 않는다)
2. 300     helm upgrade data-layer-base ./300-data-layer-base -f values.common.yaml -f values.common.secret.yaml -n default    ← Secret 만 바뀐다 (env 는 파드 시작 때만 읽는다)
3. RustFS  kubectl -n data-layer delete pod -l app=rustfs     ← Parallel 이라 3대가 함께 새 키로 뜬다 = 짧은 정지
4. 확인    §1 GREEN → §2 의 임시 버킷 쓰기·읽기 (X 도우미가 새 키로 alias 를 만든다)
5. 소비자  읽는 워크로드 재기동 (304 · 305 · 307 — secretKeyRef·envFrom 은 시작 때만 읽는다)
```

되돌리기: 1번을 revert → 2·3 을 다시. 롤링으로 바꿀 수 있게 하려면 `RUSTFS_RPC_SECRET` 을 따로 고정해야 한다(지금은 두지 않는다).

## 8. 처음부터 다시 (전체 재구축 + 재시드)

§4 의 재구축이 안 될 때, 또는 드라이브 형식이 깨져 기동하지 못할 때의 마지막 수단이다. **잃는 것은 `airflow-logs` 의 지난 로그(최대 30일)뿐이다** —
`config` 는 Git 에서 다시 시드하고, `harbor-backup` 은 Harbor 가 살아 있으면 백업을 다시 돌린다.

```bash
kubectl -n data-layer delete statefulset rustfs                     # 3대 정지 — PVC·PV 는 그대로 (자동 sync 가 없어 다시 sync 할 때까지 내려가 있다)
for n in ap s1 s2; do ssh root@$n "find /data/rustfs -mindepth 1 -delete && ls -ld /data/rustfs"; done   # 디렉토리는 남기고 내용만 (root:root 2770 유지)
argocd app sync rustfs                                               # 3대가 빈 드라이브로 새 클러스터 구성 → PostSync 버킷 Job
```

→ README '버킷' 의 config 시드 → §1 GREEN → 305·307 재기동(설정을 다시 읽게) → `harbor_backup.sh backup`(README 'Harbor 이미지 백업').
