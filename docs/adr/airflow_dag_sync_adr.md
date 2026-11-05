# 🔄 `Airflow KubernetesExecutor` `DAG` 동기화 아키텍처 결정 **( 공유 스토리지 vs inotify + rsync )**

---
</br>

## 🔄 DAG 동기화의 핵심 역할

> **`KubernetesExecutor` 는 태스크마다 워커 파드를 새로 만들고, 끝나면 지운다 → 워커가 어느 노드에 뜨든 같은 DAG 코드를 읽어야 한다.**

- **dag-processor** = DAG 파일을 파싱해 메타DB 에 등록 (`dagRefreshInterval` 30초마다 재스캔)
- **scheduler** = 등록된 DAG 를 보고 태스크를 스케줄하고 워커 파드를 띄운다
- **worker pod** = 태스크 1개마다 생성 → 뜬 노드에서 DAG 파일을 읽어 실행 → 삭제

DAG 와 커스텀 패키지(`dags` / `collector` / `processor` / `publisher` / `utils`)는 이미지에 넣지 않고, **노드의 디렉토리를 hostPath(readOnly)로 마운트**한다.

### 🤔 왜? 이미지에 DAG 코드를 이미지에 넣지 않을까?
- `DAG` 추가 / 수정 / 삭제 시마다 이미지를 다시 빌드하고 배포하는 것은 비효율적 입니다. 
   - 실행 환경은 이미지로 관리하고 → 변경이 잦은 `DAG` 코드는 `hostPath(readOnly)` 로 분리해 관리한다.

```text
코드 원본      = ap:/data_layer_project/data_pipeline/data_layer_airflow
워커가 뜨는 곳 = 클러스터 중 아무 노드
→ 세 노드의 같은 경로에 같은 코드가 있어야 한다
```

---
</br>

## 🔄 DAG 동기화의 핵심 요구사항

### **요구사항 1) 일관성**

> **어느 노드에서 실행되더라도 ↷**

- `dag-processor` 가 파싱한 코드와 워커가 실행하는 코드가 같아야 한다.
   - 반쯤 바뀐 파일을 읽지 않아야 한다.

---

### **요구사항 2) 장애 격리**

> **DAG 를 전달하는 구성요소에 장애가 나더라도 ↷**

- 실행 중인 워커와 새로 뜨는 워커는 **이미 받은 코드로 계속 돌아야 한다.**

---

### **요구사항 3) 자동 반영 (휴먼에러 제거)**

> **DAG 를 작성하면 사람이 명령을 치지 않아도 ↷**

- 몇 초 안에 모든 노드에 반영되어야 한다.

---

### **요구사항 4) 관측 가능**

> **동기화가 실패하면 ↷**

- 조용히 넘어가지 않고 모니터링과 알림으로 드러나야 한다.

---
</br>

# 🔄 후보 선정

> **비교 대상은 다음과 같다.**

- **공유 스토리지** = `RWX` 볼륨 하나를 모든 `Airflow` 파드가 마운트 (예: `NFS` / `Longhorn RWX`)
- **`rsync` (수동)** = 원본 노드에서 사람이 `rsync` 실행 (Ansible `airflow_repo_prereq` 의 `sync` 태그)
- **`inotify` + `rsync` (`Sync Pod`)** = 상시 파드가 원본 변경을 감지해 자동으로 `rsync`

---
</br>

# 🔄 각 방식의 구조적 차이

```text
[공유 스토리지]
                ┌───────────────┐
                │ RWX 볼륨 (NFS) │
                └───────┬───────┘
        ┌───────────────┼───────────────┐
    worker (ap)     worker (s1)     worker (s2)
    → 워커가 뜰 때마다 네트워크 너머에서 DAG 를 읽는다
    → 볼륨이 멈추면 모든 워커가 같이 멈춘다 (RWX 볼륨 내결함성 필수!)

[inotify + rsync]
    DAG 저장 (ap) ── inotify ──▶ Sync Pod ── rsync over ssh ──▶ s1 / s2 로컬 디스크
    worker (ap / s1 / s2) → 자기 노드의 로컬 hostPath 를 읽는다
    → Sync Pod 가 멈춰도 워커는 마지막 코드로 계속 돈다
```

| 항목 | 공유 스토리지 | rsync (수동) | inotify + rsync |
|---|---|---|---|
| 워커가 `DAG` 를 읽는 곳 | 공유 볼륨 | 노드 로컬 디스크 | 노드 로컬 디스크 |
| 전달 구성요소 장애 시 | **모든 파드가 DAG 를 못 읽음** | 영향 없음 | **영향 없음** (동기화만 멈춤) |
| 워커 생성마다 | 네트워크 I/O | 없음 | 없음 |
| 반영 시점 | 저장 즉시 | 사람이 실행할 때 | **저장 후 약 5초** |
| 휴먼에러 | 없음 | **rsync 누락 → 노드 간 불일치** | 없음 |
| 실패 감지 | 마운트 오류 → 태스크 실패 | 안 보임 | readiness NotReady + 로그 `FAIL <ip>` |
| 추가 운영 | 스토리지 HA / 장애 대응 | 없음 | 동기화 파드 1개 |

---
</br>

# 🔄 아키텍처 의사결정 과정

> **1차 결정(rsync)의 숙제였던 휴먼에러를 → Sync Pod 로 없앴다.** ([1차 정리 → 블로그](https://sy02229.tistory.com/805))

```text
2026-09-02  1차 결정 = 공유 스토리지 대신 rsync
            └ 남은 숙제 = 휴먼에러 (rsync 를 안 치면 노드 간 DAG 불일치)
     │
     ▼
            Sync Pod 설계 = 변경 감지 + 자동 rsync
     │
     ▼
2026-10-30  감시 방식 수정 = 이벤트마다 띄우던 inotifywait → inotifywait -m 상시 감시
            └ 옛 방식은 rsync 하는 동안 감시가 꺼져, 그 사이 저장이 최대 1800초 늦게 반영되는 문제
     │
     ▼
2026-11-01  실패 재시도(retrySeconds 30) 추가
```

---
</br>

# 🔄 최종 아키텍처 (inotify + rsync)

```text
DAG 저장 (ap:/data_layer_project/data_pipeline/data_layer_airflow)
   ↓ inotifywait -m (저장 / 생성 / 삭제 / 이동 / 권한 변경 이벤트)
airflow-rsync Pod (ap 고정 / replicas 1 / Recreate)
   ↓ 5초 모아서 rsync 1번 (변경분만 → 텔타 전송 알고리즘, ssh)
s1 / s2 의 같은 경로
   ↓
dag-processor 30초마다 재스캔 / 워커 파드는 자기 노드의 로컬 hostPath(readOnly) 를 읽는다
```

---

## 감시 루프 (`sync.sh`)

```text
inotifywait -m ──(변경 신호, 파이프)──▶ while 루프
  1) 전체 rsync (첫 바퀴 = 시작 동기화)
       ├ 전 노드 성공      → Ready    / 다음 대기 = 1800초
       └ 한 노드라도 실패  → NotReady / 다음 대기 = 30초
  2) 대기 (read -t)
       ├ 변경 신호         → 5초 모으기 → 쌓인 신호 비우기 → 1
       ├ 대기 만료         → 1 (주기 동기화 / 실패 재시도)
       └ 대기 전 파이프 닫힘 = inotifywait 종료 → exit 1 → Pod 재시작
```

| 설정 | 값 | 이유 |
|---|---|---|
| `debounceSeconds` | 5 | 연속 저장을 rsync 1번으로 묶는다 |
| `intervalSeconds` | 1800 | 이벤트가 없어도 전체를 다시 맞춘다 (이벤트 누락 / 노드 복귀 보완) |
| `retrySeconds` | 30 | 실패 시 1800초를 기다리지 않는다 |
| readiness | 10초 간격 | Ready = 모든 대상 노드 rsync 성공 |
| liveness | heartbeat < 2 × interval + 300초 | 루프가 멈추면 재시작 |
| rsync 옵션 | `--archive --delete --delay-updates --delete-delay --chmod=Da+rx,Fa+r` | 전송이 끝난 뒤 한 번에 교체 → 반쯤 바뀐 트리를 파싱하지 않는다 / 원본이 0600 이어도 Airflow(uid 50000)가 읽는다 |

---
</br>

# 🔄 검증 결과

> **busybox 시험(alpine 3.24.1 + 가짜 rsync)과 클러스터 실측으로 확인했다.**

| 시나리오 | 결과 |
|---|---|
| 연속 저장 3개 | rsync 1번 |
| 시작 동기화 중 저장 | 다음 바퀴에 반영 |
| 대상 노드 실패 → 복구 | 실패 중 NotReady, 5초 간격 재시도 → 복구 3초 뒤 Ready (옛 스크립트는 다음 주기까지 NotReady) |
| 재시도 대기 중 저장 | 1.1초 뒤 바로 동기화 |
| `inotifywait` 강제 종료 | `exit 1` → Pod 재시작 |
| 원본 `dags/` 없음 | SKIP (`--delete` 로 대상 코드를 지우지 않음) → 생기면 1.2초 뒤 Ready |
| 클러스터 첫 설치 (2026-11-01) | sync 08:34:02 → 시작 동기화 OK s1 08:34:05 / s2 08:34:06 → Ready, 재시작 0 |
| 클러스터 파일 생성 / 삭제 | 08:56:27 생성 → s1 / s2 에 생김, 08:56:43 삭제 → s1 / s2 에서 사라짐 |
| 운영 (2026-11-01 ~ 11-05) | rsync OK 408건 / FAIL 0건 / 재시작 0 |

---
</br>

# 🔄 왜? 공유 스토리지를 선택하지 않았는가

## 장점

- 파일 동기화 작업이 없다 → 저장 즉시 모든 파드가 같은 파일을 본다.

## 1) 스토리지 장애가 워커 전체로 번진다 (장애 격리 이슈)

> **볼륨 하나에 모든 워커와 dag-processor 가 매달린다 ↷**

- 스토리지가 멈추면 실행 중인 태스크까지 DAG 를 못 읽는다.
- **그래서 스토리지 자체의 HA 구성이 필요하다.** → **분산 스토리지 운영 부담 추가됨**

## 2) 워커 생성마다 네트워크 I/O (오버헤드 이슈)

> **워커가 생성 될 때마다 ↷**

- 네트워크 너머의 스토리지에서 DAG 를 읽어 파싱한다.

## 3) 운영 구성요소가 늘어난다 (운영 이슈)

> **운영할 컴포넌트(스토리지) 하나 더 생긴다 ↷**

- (+) 스토리지 이중화와 장애 대응이 추가된다.

---
</br>

# 🔄 inotify + rsync 를 선정하는 이유

### 1) 장애 격리

- 워커는 자기 노드의 로컬 디렉토리를 읽는다 → Sync Pod 가 죽어도 실행은 계속되고, 동기화만 멈춘다.


### 2) 휴먼에러 제거

- 저장 = 배포
   - 사람이 rsync 를 치는 단계가 없다.


### 3) 실패가 보인다

- Ready = 모든 대상 노드 rsync 성공 → 실패하면 NotReady, Argo 는 Progressing, 로그에는 `FAIL <ip>`.
- 30초마다 재시도 → 대상 노드가 돌아오면 30초 안에 Ready.

### 4) 변경분만 전송 (rsync 텔타 전송 알고리즘)

- rsync 는 크기 / 수정 시각을 비교해 바뀐 부분만 보낸다 → 불필요한 데이터 전송이 없다.

### 5) 이벤트 기반 변경 감지 (inotify)
- Linux 커널의 파일 시스템 이벤트를 감지해 파일 생성 / 수정 / 삭제 시 → `rsync` 를 실행한다.
- 주기적으로 파일을 검사하는 폴링 방식이 아니므로 파일 변경 감지에 → 오버헤드를 최소화 한다.

### 6) 운영 컴포넌트다 단순하다.

- 동기화 기능을 단일 컴포넌트(`Sync Pod`)로 관리해 운영 복잡도를 줄인다.

---
</br>


# 🔄 inotify + rsync의 단점 및 보완 방안

| 단점 | 보완 방안 |
|---|---|
| `Sync Pod` 감시가 → `ap` 한 곳에 집중됨 | ap 장애 시 `source.nodeName` 변경 |
| 노드 간 코드 불일치 | Ready 상태로 동기화 성공 여부 확인, 실패 시 30초 재시도 및 1800초 주기 전체 동기화 |
| 감시 프로세스 종료 | Pod 재시작 후 전체 동기화 및 감시 재설정. Liveness로 감시 프로세스 정지 감지 |
| 동기화 중 불완전한 코드 노출 | `--delay-updates --delete-delay`로 파일 교체 및 삭제를 전송 완료 시점까지 지연 |


---
</br>

# 🔄 결론

> **최종 선택 = `inotify` + `rsync` (`Sync Pod`)**

- 공유 스토리지는 동기화가 필요 없지만, 볼륨 하나에 모든 워커가 묶여 스토리지 장애가 실행 전체로 번진다.
- `rsync` 는 노드마다 자기 `DAG` 디렉토리를 가져 이 문제가 없고, 1차 결정 때 남은 휴먼에러는 **`inotify` 로 감지해 자동으로 `rsync` 하는 `Sync Pod`** 로 없앴다.

---

## 현재 적용

```text
원본   ap:/data_layer_project/data_pipeline/data_layer_airflow
대상   s1 / s2 의 같은 경로
배포   Argo CD 앱 airflow-rsync (304-airflow-rsync 차트, 앱 sync-wave 1 → airflow(2) 보다 먼저)
반영   저장 → 5초 → rsync → dag-processor 30초 재스캔
```

자세한 동작과 운영 명령 → [304-airflow-rsync README](../../Infrastructure-as-Code-Terraform.kubernetes/304-airflow-rsync/README.md)

---