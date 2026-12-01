# 304-airflow-rsync

**304-airflow 가 hostPath 로 읽는 DAG/코드 디렉토리를 노드 간에 맞추는 Sync Pod.** 원본 노드(`source.nodeName`, ap)의
`repoPath` — **모노레포 체크아웃 `/data_layer_project/data_pipeline/data_layer_airflow`** — 를 읽기 전용 hostPath 로 마운트해
**inotify 로 상시 감시하고(`inotifywait -m`), 변경이 오면 대상 노드(`targets.nodeNames`) 전부에 rsync** 한다.
이벤트가 없어도 `sync.intervalSeconds` 마다 전체를 다시 맞추고, 실패하면 `sync.retrySeconds` 뒤 다시 시도한다. 동작은 아래 '감시 루프'.
**Argo CD 앱 `airflow-rsync`** — develop merge 후 GitLab CD 가 배포한다(`helm install/upgrade` 를 쓰지 않는다). 처음부터 Argo 로 설치해(2026-11-01) helm 릴리스 기록이 없다.

Ansible `airflow_repo_prereq` 의 `sync` 태그(사람이 실행)를 상시 파드로 옮긴 것이다 — rsync 옵션·제외 목록이 같고,
달라진 것은 "DAG 을 고친 뒤 사람이 rsync 를 치는" 단계가 없어졌다는 점뿐이다. 노드 디렉토리 **생성**(`all` 태그)은 여전히 Ansible 선행작업이다.

```text
DAG 수정 (ap:/data_layer_project/data_pipeline/data_layer_airflow — 모노레포 체크아웃)
   ↓ inotifywait -m (debounceSeconds 모아 rsync 1번) / intervalSeconds 주기 / 실패하면 retrySeconds 뒤 재시도
airflow-rsync Pod ── rsync over ssh ──▶ s1 · s2 (같은 경로)
   ↓
304-airflow dag-processor 재스캔(dagRefreshInterval) → 워커는 자기 노드의 로컬 디렉토리를 읽는다
```

| 오브젝트 | 이름 | 역할 |
|---|---|---|
| Deployment | `airflow-rsync` | replicas 1 · `Recreate` · `source.nodeName` 에 nodeAffinity 고정 · Argo sync-wave 1. root 로 돈다(0600 개인키 읽기 + 대상에 root 로 붙어 `--archive` 소유권 유지) |
| ConfigMap | `airflow-rsync-script` | `sync.sh` — 파드 템플릿의 `checksum/script` 가 해시를 들고 있어 스크립트 수정은 Argo sync 만으로 롤아웃(sync-wave 기본 0) |

## 설계 — Argo 로 배포할 때 지킬 것

- **태그 = `data_pipeline/data_layer_rsync` 폴더 해시**(`.gitlab/scripts/dir-hash.sh`, 차트 로컬 `imageTag`, 스키마 `^[0-9a-f]{12}$`). 폴더에 Dockerfile 하나뿐이라
  airflow 처럼 전용 태그 스크립트가 필요 없다. Harbor 이름은 **`rsync`** 로 앱 이름(`airflow-rsync`)과 다르다 — `.gitlab/ci·cd/airflow-rsync.yml` 의
  `APP_IMAGE_NAME` 이 둘 다 `rsync` 여야 한다(둘 다 `airflow-rsync` 면 CI 는 초록인데 배포가 ImagePullBackOff → 600초 뒤 Degraded).
- **차트 안 순서 = 스크립트 ConfigMap(0) → Deployment(1).** 새 `sync.sh` 가 들어간 뒤에만 파드를 바꾼다 — ConfigMap 적용이 실패하면 wave 1 로 넘어가지 않아
  옛 파드가 옛 스크립트로 계속 돈다. ConfigMap 엔 어노테이션을 달지 않는다(0 이 기본값이고, 달면 `checksum/script` 만 바뀐다). 앱 단위 wave 는 `"1"`
  (300 base 다음, 304 airflow(2) 보다 먼저 — app-of-apps 가 생기면 3노드 코드가 맞춰진 뒤 Airflow).
- **Healthy = readiness = 모든 대상 노드 rsync 성공**(`/tmp/in-sync`, 10초 간격 · `failureThreshold` 1 — 파일 유무만 보는 검사라 흔들리지 않는다).
  그래서 CD 앞뒤 확인(green 스크립트)이 없다 — 지킬 쿼럼이 없고, 앞 검사는 고장 난 동기화를 고치는 배포까지 막는다. `argocd app wait --health` 가 곧 green.
- **실패하면 `retrySeconds`(30) 뒤 재시도.** `intervalSeconds`(1800)까지 기다리면 배포 순간 대상 노드가 잠깐만 끊겨도 600초(진행 기한) 안에 Ready 가 못 돼
  Degraded → CD 실패이고, 그 노드는 최대 30분 옛 코드로 돈다. 롤아웃이 끝난 뒤의 NotReady 는 Degraded 가 아니라 Progressing 이다(진행 기한은 롤아웃 중에만 잰다).
- **startupProbe 는 없다** — liveness 가 보는 heartbeat 를 루프 시작 전에 찍어 두어 기동 중에 잘못 죽일 일이 없고, readiness 자체가 "첫 동기화 끝" 이다.
- **`Recreate`** — 새·옛 파드가 같은 대상에 동시에 rsync 하지 않게. 교체에 **30초**가 걸린다: 컨테이너 PID 1 이 `sh` 라 SIGTERM 을 무시하고
  `terminationGracePeriodSeconds`(30) 뒤 SIGKILL 된다(2026-11-01 실측: Killing 08:53:22 → 새 파드 08:53:52). 그 사이의 변경은 새 파드의 첫 동기화가 맞춘다.

## 배포 = MR → merge → CD

```bash
# 차트 검증 (IaC 디렉토리 기준) — imageTag 는 스키마 required (^[0-9a-f]{12}$)
TAG=$(sh ../.gitlab/scripts/dir-hash.sh ../data_pipeline/data_layer_rsync)
helm lint 304-airflow-rsync -f values.common.yaml --set-string imageTag=$TAG
helm template airflow-rsync ./304-airflow-rsync -f values.common.yaml --set-string imageTag=$TAG | kubectl apply --dry-run=server -f -
```

- MR CI(`.gitlab/ci/airflow-rsync.yml`) — Hadolint · helm-lint · build(`rsync:<폴더 해시>`, 이미 있으면 생략). `rules.yml` `changes-airflow-rsync` = `data_layer_rsync/**` + 이 차트.
  `304-airflow/**` 와 경로가 겹치지 않는다 — 이 차트만 바뀐 merge 엔 airflow 배포가 돌지 않는다(그 반대도).
- merge CD(`.gitlab/cd/airflow-rsync.yml`) — Harbor 에 태그 확인(없으면 아무것도 안 바꾸고 중단) → `app set imageTag` → `app sync --revision <merge SHA>` → `app wait --health`.
  예산: 600초 안에 Ready 가 안 되면 Degraded → wait 즉시 실패, `ARGOCD_WAIT_TIMEOUT` 900 은 sync·wait 각각 → 잡 timeout 40m.
- `values.common.yaml` 만 바뀐 merge(예: `global.nodes`)는 CD 가 안 돈다 → `argocd app sync airflow-rsync` 로 직접 반영한다.

### 첫 설치 (클러스터에 없을 때 — 손으로 1회)

CD 에 시작 전 검사가 없어 Application 만 등록돼 있으면 첫 merge 의 CD 가 설치까지 한다. 그래도 첫 동기화를 merge 전에 보려고
다른 앱과 같은 절차로 MR 단계에서 손으로 설치했다. 명령은 저장소 루트 기준이다.

```bash
# 1) MR CI 통과 → Harbor 에 이미지가 있어야 다음으로
TAG=$(sh .gitlab/scripts/dir-hash.sh data_pipeline/data_layer_rsync)
curl -s -o /dev/null -w '%{http_code}\n' "http://data-layer-harbor:80/api/v2.0/projects/data-layer/repositories/rsync/artifacts/$TAG"   # 200

# 2) Application 등록 — develop 에 아직 차트가 없어 ComparisonError 가 정상
kubectl apply -f Infrastructure-as-Code-Terraform.kubernetes/argocd/airflow-rsync.yaml

# 3) 잠시 feature 브랜치를 보게 하고 파라미터 → 첫 sync (ConfigMap → Deployment → 첫 동기화 성공 = Healthy)
argocd app set airflow-rsync --revision <feature 브랜치> --helm-set-string imageTag=$TAG
argocd app sync airflow-rsync
argocd app wait airflow-rsync --health --timeout 300

# 4) merge 전에 develop 으로 되돌린다 — 안 되돌리면 merge 때 브랜치가 지워진 뒤 CD 의 app set 검증이 실패한다
argocd app set airflow-rsync --revision develop --validate=false      # develop 엔 아직 차트가 없어 이번만 검증을 끈다

# 5) MR merge → CD 가 같은 매니페스트를 sync 해 파드 재시작 없이 이어받는다
```

2026-11-01 이 절차로 설치했다(MR !39, 시각 UTC — 이벤트·Argo 이력·파드 로그). 같은 MR 에서 DAG 코드 경로를 `/project/...` 에서 모노레포 체크아웃으로 옮겼다
(304-airflow `repo.hostPath`·Ansible `airflow_repo_dir/src` 와 한 커밋 — 아래 'values 계약').

```text
[MR CI]     setup 9s · Hadolint 8s · helm-lint 8s · build 13s → Harbor rsync:6fb1695e4288 (5.9MiB, 08:31:47)
[첫 설치]   08:34:02 sync ─ wave 0 ConfigMap ─ 08:34:04 wave 1 Deployment ─ 이미지 pull 1초 ─ 08:34:05 시작 동기화 OK .39 · 08:34:06 OK .40 → Ready   재시작 0
[경로 변경] Ansible all(3노드에 새 경로) → 08:53:22 sync ─ 옛 파드 SIGTERM 무시 30초 ─ 08:53:52 새 파드 ─ 08:53:53 OK 2줄
            304-airflow 도 브랜치로 sync: 초기화 Job 08:54:21~34 → dag-processor 08:54:35 · scheduler 08:54:54 재생성(api-server 그대로) → DAG 3 · import 에러 0
[동작 확인] 08:56:27 원본에 파일 생성 → OK 2줄(s1·s2 에 생김) · 08:56:43 삭제 → OK 2줄(s1·s2 에서 사라짐)
[리허설]    09:01:13 같은 커밋 다시 sync ─ 3초, 파드 그대로
[merge CD]  09:03:36 sync(e01c390, gitlab-ci) ─ 2초, 파드 그대로 · 재시작 0 (deploy 잡 11초 · airflow deploy 잡 28초 — 초기화 Job 만 재실행)
```

- 파드마다 시작 직후 `Readiness probe failed` 이벤트가 1건씩 있다 — 첫 검사가 첫 동기화(약 1초)보다 먼저 돌아서다. 10초 뒤 검사에서 Ready.
- 재시도(`retrySeconds`)는 2026-11-17 알림 R1 시험으로 클러스터에서 리허설했다(KST — s2 의 `<repoPath>/dags` 를 잠금, 명령은 아래 '일상 운영'):
  00:11:36 `chattr +i` + 프로브 파일 → 00:11:51 NotReady(로그 `OK .39` / `FAIL .40`) → 00:12:21 Argo Progressing(Degraded 아님) → 00:22:57 R1 Firing →
  00:23:28 `chattr -i` → **00:23:43 Ready(15초 — retrySeconds 30 안에)** · s2 에 프로브 반영 → 재시작 0.

## 확인

```bash
argocd app get airflow-rsync --show-params                              # Synced / Healthy + imageTag
kubectl -n data-layer get pod -l app=airflow-rsync -o wide              # NODE = source.nodeName(ap), READY 1/1 = 전 노드 동기화 성공
kubectl -n data-layer logs deploy/airflow-rsync --tail=20               # 시작 줄(source · interval · retry · debounce) + 노드별 OK / FAIL
R=/data_layer_project/data_pipeline/data_layer_airflow
for n in s1 s2; do ssh root@$n "ls $R/dags | wc -l"; done                 # ap 의 dags 와 같은 수
```

## 감시 루프 (`sync.sh`)

```text
inotifywait -m ──(변경 신호 한 줄씩, 파이프)──▶ while 루프
  ① sync_all              첫 바퀴 = 시작 동기화 → 성공이면 다음 대기 = intervalSeconds, 실패면 retrySeconds
  ② heartbeat
  ③ read -t <대기>
       ├ 신호 옴     → sleep debounceSeconds → 쌓인 신호 비우기(read -t 0.1) → ①
       ├ 대기 만료   → ① (주기 동기화 / 실패 재시도)
       └ 대기 전 종료 = 파이프 닫힘(inotifywait 가 죽음) → exit 1 → Pod 재시작
```

- **감시를 끄지 않는다(`-m`)** — 이벤트마다 inotifywait 를 새로 띄우면 rsync 하는 동안 감시가 꺼져, 그 사이 저장이
  `intervalSeconds` 까지 안 넘어가는데 Ready 는 1/1 로 남는다(이전 방식). `-m` 이면 그 변경이 커널 큐(`fs.inotify.max_queued_events` 16384)·파이프에 남아 다음 바퀴가 처리한다.
- **신호는 '뭔가 바뀌었다'로만 쓴다** — rsync 는 이벤트의 파일 이름이 아니라 트리 전체를 비교하므로, 쌓인 신호를 비우고 한 번만 돈다. 큐가 넘쳐도 다음 rsync 가 다 맞춘다.
- **첫 바퀴가 시작 동기화** — 감시가 켜진 뒤에 돌아 파드 기동 직후의 변경도 남는다.
- **inotifywait 가 죽으면 `exit 1`** — `-m` 은 한 번 띄운 감시를 계속 쓰므로 다시 띄울 곳이 Pod 재시작뿐이다(재시작마다 전체 동기화 + 감시 재설정, RESTARTS 로 드러난다).
- ⚠ **기다리는 시간(`read -t`)과 종료 판정은 같은 값(`$delay`)을 본다** — 종료 판정만 `intervalSeconds` 로 남기면 첫 실패 뒤 `retrySeconds` 가 지나는 순간
  '감시가 죽었다' 고 잘못 보고 루프를 나가는데, 살아 있는 inotifywait 때문에 파이프라인이 끝나지 않아 **동기화도 재시작도 없이 멈춘다**
  (다음 파일 저장의 SIGPIPE 로야 exit 1, 저장이 없으면 liveness 가 65분 뒤 — 2026-11-01 busybox 재현).
- ⚠ **busybox 함정** — 이미지가 alpine 이라 셸이 busybox 다(alpine 3.24.1 · busybox 1.37.0 · inotify-tools 4.23.9 에서 확인).
  - `read -t` 는 시간 초과와 EOF 가 둘 다 종료 코드 1 → 걸린 시간으로 구분한다(bash 식 `$? -gt 128` 은 안 먹는다).
  - `read -t 0` 은 줄을 꺼내지 않고 0 을 돌려줘 비우기가 무한 루프가 된다 → `0.1`. 데이터가 없으면 기다리지 않고 1 이라 `intervalSeconds`·`retrySeconds` 0 은 스키마가 막는다(최소 5).
  - `inotifywait -qq` 는 이벤트 줄까지 꺼서 루프가 영영 못 깬다 → `-q` 하나. `-m` 에 `-t` 를 주면 그 시간 동안 조용할 때 끝나 Pod 재시작을 반복한다.
- 시험(같은 베이스 이미지 + 가짜 rsync)
  - 2026-10-30: 시작 동기화 중 저장 → 다음 바퀴에 반영 · 연속 저장 3개 → rsync 1번 · inotifywait 강제 종료 → `exit 1`.
  - 2026-11-01(재시도, INTERVAL 60 · RETRY 5 로 줄여서): 시작 때 실패한 노드가 돌아오면 3초 뒤 Ready(옛 스크립트는 다음 주기까지 NOT Ready) · 성공 뒤 12초 동안 추가 rsync 0 ·
    실패 중 5.0초 간격 재시도 + heartbeat 갱신 · 재시도 대기 중 저장 → 1.1초 뒤 바로 · inotifywait kill → 재시도·주기 대기 둘 다 `exit 1` · `dags/` 없음 → 5초마다 SKIP, 생기면 1.2초 뒤 Ready.

## 일상 운영

```bash
# DAG 반영 — 원본(ap 의 모노레포 체크아웃)에 저장하면 끝. 아래는 확인일 뿐이다
kubectl -n data-layer logs deploy/airflow-rsync --tail=5                # OK <s1 ip> / OK <s2 ip>
R=/data_layer_project/data_pipeline/data_layer_airflow
for n in s1 s2; do ssh root@$n "ls $R/dags | wc -l"; done

# 손으로 다시 배포 — 최근 deploy 잡 Retry 또는 (helm 을 섞지 않는다)
argocd app sync airflow-rsync
```

- **values·스크립트 변경 = MR → merge → CD** — `checksum/script` 가 바뀌면 Sync Pod 가 Recreate 된다. ConfigMap 템플릿은 **주석만 고쳐도** 해시가 바뀐다.
- **READY 0/1**(Argo 는 Progressing) = 마지막 동기화가 한 노드 이상에서 실패 — 로그의 `FAIL <ip>` 를 본다(노드 다운·SSH 키·`authorized_keys`·대상 경로).
  `retrySeconds`(30)마다 다시 시도하므로 복구되면 30초 안에 Ready 로 돌아온다. 그동안은 파서와 워커가 다른 코드를 볼 수 있다(304 README '전 노드에 마쳐야 끝난 것이다').
- **감시 = 302 의 Argo 앱 상태 수집** — 이 파드는 메트릭도 Argo 호출도 없이 결과를 Ready 로만 남긴다(전 노드 성공 = Ready). NotReady 가 되면 이 Deployment 를 지켜보는 Argo 컨트롤러가 앱 `airflow-rsync` 를 Progressing 으로 계산하고,
  302 argocd 잡이 그 결과(`argocd_app_info{name="airflow-rsync"}`)를 긁어 Healthy 아님 10분 → 알림 **R1 코드 동기화 실패**(Discord) · Airflow 대시보드 '앱 상태 (Argo CD)'.
  Argo 앱 이름을 바꾸면 R1 이 조용히 빠진다(302 README '알림').
- 루프가 멈추면 heartbeat 가 오래돼 livenessProbe 가 재시작한다(임계 = `2 × intervalSeconds + 300` 초).
- 로그 `inotifywait 종료 → Pod 재시작` + RESTARTS 증가 = 감시가 죽었다(위 '감시 루프'). 반복되면 ap 의 inotify 한도부터 본다
  (root 인스턴스 512 — Ansible `user_open_files`, 302 README '첫 설치'. 2026-11-01 ap 사용량 136).
- 노드 증설: `global.nodes` 에 추가 → `targets.nodeNames` 에 추가 → MR → merge(`values.common.yaml` 만 바뀌면 직접 sync). 그 노드의 디렉토리는 Ansible `all` 로 먼저 만든다.
- 원본을 옮길 때(`source.nodeName`): 그 노드에 `repoPath` 원본과 `ssh.keyHostPath` 가 있어야 하고, 옛 원본 노드는 `targets` 로 내려간다.

```bash
# 재시도 리허설 — s2 대상 폴더를 잠깐 잠가 실패 → NOT Ready(Progressing) → 풀면 retrySeconds 안에 Ready
R=/data_layer_project/data_pipeline/data_layer_airflow
ssh root@s2 "chattr +i $R"
echo probe > $R/rsync-probe.txt; sleep 15
kubectl -n data-layer logs deploy/airflow-rsync --tail=2                # OK .39 / FAIL .40
argocd app get airflow-rsync | grep "Health Status"                     # Progressing (Degraded 아님)
ssh root@s2 "chattr -i $R"                                              # ⚠ 반드시 되돌린다
sleep 35; kubectl -n data-layer get pod -l app=airflow-rsync            # READY 1/1
rm $R/rsync-probe.txt; ssh root@s2 "lsattr -d $R"                       # 속성에 i 가 없어야 한다
```

## values 계약

- `global.*` 은 이 차트에 없다 — `-f values.common.yaml`. 쓰는 것은 `namespace` · `harborRegistry` · **`nodes`** 다.
  `imageTag` 는 `global` 이 아니라 **차트 로컬**이고 values.yaml 에도 없다 — CD 가 Argo 파라미터로 넣는다(로컬 lint/template 은 위 '배포' 처럼 `--set-string`).
- **대상 IP 는 값이 아니라 파생값**이다: `targets.nodeNames` 의 이름을 `global.nodes` 표에서 찾는다(`_helpers.tpl`).
  표에 없는 이름은 렌더가 실패한다 — `source.nodeName` 도 같은 검사를 받는다(틀린 이름이면 nodeAffinity 가 Pending 으로 조용히 멈추기 때문).
- `repoPath` 는 원본(ap)과 사본(s1/s2)이 **같은 경로**다 — 304-airflow 의 `repo.hostPath` 가 모든 노드에서 이 경로를 읽는다.
  ⚠ 304 `repo.hostPath` · 308 `jobs.hostPath`(그 아래) · Ansible `group_vars/airflow.yml` 의 `airflow_repo_dir`·`airflow_repo_src` 와 **같은 커밋 규칙**
  (지금 값 = 모노레포 체크아웃 `/data_layer_project/data_pipeline/data_layer_airflow`, 2026-11-01 `/project/...` 에서 옮김).
- `sync.excludes` 는 Ansible `airflow_repo_sync_excludes` 와 같은 커밋 규칙 — `*.env`(Secret 의 값 원본)·`logs/` 를 빼지 말 것.
- `sync.retrySeconds`(30) — 600초(진행 기한)보다 충분히 짧게. 길게 잡으면 배포 중 잠깐의 실패가 Degraded 로 번진다.
- rsync 옵션(`--archive --delete --delay-updates --delete-delay --chmod=Da+rx,Fa+r`)은 values 가 아니라 **스크립트 고정**이다.
  `--delay-updates` 가 빠지면 반쯤 바뀐 트리를 dag-processor 가 파싱해 DAG 이 잠깐 통째로 사라지고, `--chmod` 가 빠지면
  원본의 0700/0600 이 그대로 넘어가 uid 50000 이 못 읽는다(304 README '코드 반영').
- `ssh.keyHostPath` 는 **원본 노드의 root 개인키**를 hostPath(`type: File`)로 넘긴다 — Ansible 이 노드 간 root SSH 에 쓰는 바로 그 키라
  새 자격증명을 만들지 않는다. known_hosts 는 파드가 `/tmp` 에 자기 것을 쓴다(`accept-new` — 고정 IP 의 host-only 망).

### 이 차트가 만들지 않는 것

- 노드 디렉토리(`repoPath`) — Ansible `airflow_repo_prereq` `all`(root:root 0755, s1·s2 엔 부모 경로까지). hostPath `type: Directory` 라 원본 노드에 없으면 파드가 뜨지 않고,
  대상 노드에 부모 경로가 없으면 rsync 가 실패한다(`--mkpath` 를 쓰지 않는다).
- 대상 노드의 `authorized_keys` — Ansible 선행작업이 이미 전제하는 상태(`ssh root@s1` 이 비대화형으로 되면 충분하다).
- Service · Ingress · PVC — 없다. 지켜야 할 상태가 0 이다.

## 주의

- **원본은 지금 작업하는 모노레포 체크아웃이다** — 저장하면 5초 뒤 3노드에 퍼지고 Airflow 가 30초 안에 다시 읽는다(저장 = 배포).
  merge 때 code-sync 가 이 체크아웃을 develop 으로 맞추면(`git checkout develop` + pull) 그 결과도 그대로 퍼진다.
  `dags`·`collector`·`publisher`·`utils` 는 2026-12-02 부터 git 추적이라 **이 체크아웃에서 다른 브랜치를 checkout 하는 것만으로 그 브랜치의 코드가 운영에 나간다** —
  이 파일들이 없는 옛 브랜치(2026-12-02 이전 커밋)로 가면 작업 트리에서 지워져 3노드의 DAG 이 깨진다. 추적을 시작한 merge 때도 code-sync 의 `git checkout develop`(옛 develop) → pull 사이
  2초 동안 파일이 없었다(rsync 가 pull 뒤에 한 번만 돌아 s1·s2 까지는 안 퍼졌고 import 에러 0 — 막으려면 merge 직후 `git fetch origin develop && git switch -C develop origin/develop`).
- `--delete` 라 **원본 노드의 디렉토리가 비면 대상 노드의 코드도 지워진다.** 스크립트는 `<repoPath>/dags` 가 없으면 SKIP 하지만
  `dags/` 만 남기고 나머지를 지운 상태까지는 막지 못한다. 커밋된 코드는 `git checkout -- <경로>` 로 되살릴 수 있지만 커밋 안 한 수정은 안 된다 — 지우기 전에 사본을 둔다.
- 옛 경로(`/project/data_pipeline/data_layer_airflow`)의 사본이 s1·s2 에 남아 있다(2026-11-01 이전 위치, 아무도 읽지 않음) — 되돌릴 일이 없으면 지워도 된다.
- Ansible `sync` 태그를 같이 돌려도 충돌하지 않는다(같은 옵션·같은 결과) — 다만 이제 필요 없다.
- **Argo 앱이라 `helm install/upgrade/uninstall` 대상이 아니다** — 앱을 지워도(`argocd app delete`) 노드의 코드는 hostPath 라 그대로 남고 동기화만 멈춘다(304 워커는 계속 돈다). 훅이 없어 남는 것도 없다.
- 이 파드는 `data-layer` 네임스페이스라 300 의 ClusterRoleBinding 으로 cluster-admin 이지만 API 서버를 부르지 않는다(권한 모델은 CLAUDE.md).
