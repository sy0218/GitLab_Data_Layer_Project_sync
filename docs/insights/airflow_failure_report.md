# 🚨 `Airflow DAG` 기반 장애 보고 인터페이스 표준화 ( `Failure` `DTO` → `Airflow` `API` )

```text
Failure DTO → Airflow REST API → 장애 이력 및 알림 통합
```

- 현재 데이터 플랫폼에는 매퍼, 컨슈머, `DAG`, 배치 잡 등 다양한 애플리케이션이 존재합니다.
- 장애가 발생하는 지점도 다르고, **이를 개발하고 운영하는 사람도 여러 명** 일것 입니다.

###  🫨 문제는 여기서 각자 필요한 알림을 직접 구현하면 발생합니다...

- 웹훅 주소, 메시지 형식, 알림 정책, 장애 이력 관리 방식까지 모든 구현 방식 / 코드 / 운영이 제각각이 됩니다.

> **시스템이 커지고 `↑` / 애플리케이션이 많아질수록 `↑` 변경과 운영에 드는 비용도 함께 커집니다.**

### 🤔 장애를 발생시키는 주체는 달라도, 장애를 보고하는 방식은 하나로 통일할 수 없을까?

> **이 고민에서 출발해 `Failure DTO`를 장애 보고의 표준 계약으로 정의하고,   
> `Airflow REST API`를 통해 장애 이력과 알림을 통합하는 구조를 설계하고 구현했습니다.**

```text
Airflow DAG 기반 장애 보고 인터페이스 표준화를 개발하며
🧐 → 고민하고 해결한 과정을, 이 글을 보는 분들과 함께 공유하겠습니다.
```

---
</br>

# 1. 문제 정의 → 다양한 애플리케이션이 사용할 장애 보고가 표준화 되어있지 않음..

> **개발자마다 필요한 웹훅과 알림 코드를 직접 구현하면 아래와 같은 문제가 발생합니다. ↷**

- **유지보수 비용 증가**: 알림 채널이나 메시지 정책 변경 시 여러 코드를 수정해야 함
- **이력 관리의 어려움**: 장애 발생 위치와 원인, 처리 결과를 한곳에서 파악하기 어려움

> **시스템이 커지거나 / 애플리케이션이 늘어날수록 → 알림 코드도 늘어나고, 운영 복잡도와 기술적 부채가 쌓이게 됩니다...**

---
</br>

# 2. 고민 과정 → 알림을 보내는 공통인터페이스를 두자

- 처음에는 공통 `Alert Class` 를 구현해 각 애플리케이션에서 재사용하는 방식을 고려했습니다.

> **하지만 이 방식은 공통 라이브러리에 대한 의존성이 발생하며, 언어나 실행 환경이 달라지면 별도 구현이 필요합니다.**

### 🤔 그럼 알림 구현 자체를 각 애플리케이션에서 제거하면 어떨까?

```text
보내는 쪽은 약속한 형식으로 장애 정보만 전달하고 ↷
수신하는 쪽은 이력 관리와 알림을 전담하는 구조입니다.
```

> **이를 위해 필요한 요구사항을 정리했습니다.**

1. **API 기반 연동** : 프로그래밍언어 와 실행 환경에 관계없이 동일한 인터페이스로 연동
2. **이력 관리** : 누가 / 언제 / 어떤 장애를 보고했는지 히스토리 관리
3. **실행 로그** : 알림 처리 결과 및 실패 원인 추적
4. **내결함성** : 알림 `API` 컴포넌트 장애 시에도 복구 가능한 구조


---
</br>

# 3. 해결 → Failure DTO + Airflow REST API

> **보내는 쪽은 무슨 일이 발생했는지만 전달합니다. 어떻게 기록하고 알릴지는 Airflow가 담당합니다.**


```text
[ 장애 발생 애플리케이션 ]
 매퍼 / 컨슈머 / DAG / 배치 / Spark
                │
                ▼
       1. Airflow 인증 토큰 발급
                │
                ▼
       2. Failure DTO 전달
          POST /api/v2/dags/.../dagRuns
                │
                ▼
       3. DTO 계약 검증 (DAG params)
          └─ 위반 → 400 + 필드 / 사유 (DAG Run 생성 안 됨)
                │
                ▼
       [ Airflow 수신 DAG ]
          ├─ 장애 보고 이력 관리
          ├─ Failure DTO 원문 기록
          ├─ 장애 정보 가공
          └─ Discord 알림 전송
                │
                ▼
          [ 장애 이력 및 알림 ]
```

### 왜? 장애 보고 인터페이스에 `Airflow` 를 사용했지?

- 새로운 장애 관리 시스템을 별도로 구축하기보다, **이미 운영 중인 `Airflow` 기능을 활용하는 방향을 선택했습니다.**
- `Airflow` `REST API` / `DAG` 실행 이력 / `Task Log` 를 활용하면 요구사항을 충족할 수 있었습니다.


| 구분 | 활용 방식 |
|:---|:---|
| 인프라 재사용 | 기존 `Airflow REST API`와 `DAG` 활용 |
| 장애 이력 관리 | `Airflow` `DAG Run` 이력을 활용해 장애 보고 내역 관리 |
| 계약 검증 | `DAG` `params` 에 `DTO` 필드를 선언 → 위반 시 `API` 가 400 + 필드 / 사유 응답 |
| 상세 정보 보관 | `DAG Run` `conf`에 전달받은 `DTO` 원문 저장 |
| 처리 로그 | `Task` 로그를 통해 알림 처리 결과 및 실패 원인 추적 |
| 재시도 | `Task` `retries`를 활용해 일시적인 전송 실패 대응 |
| 내결함성 | `Kubernetes Deployment` 의 `Replica` 기반 선언적 상태 유지 및 `Pod` 장애 시 자동 복구 |

---

## 3-1. 장애 보고 표준 계약 = `Failure DTO`

> **장애를 보고하는 모든 애플리케이션은 동일한 `DTO` 형식을 사용합니다.**

| 필드 | 필수 | 예시 | 설명 |
|:---|:---:|:---|:---|
| `engine` | ✅ | `consumer-rdb` | 장애가 발생한 애플리케이션 |
| `instance` | ✅ | `samsung` | 토픽 / 테넌트 / 실행 단위 |
| `pod` | `-` | `cdm-consumer-rdb-samsung-...` | 장애 발생 위치 |
| `error_type` | ✅ | `S3Error` | 예외 유형 |
| `message` | ✅ | `NoSuchKey ...` | 장애 내용 및 상세 메시지 |
| `where` | `-` | `objstore.py:70` | 애플리케이션 코드의 발생 위치 |
| `occurred_at` | `-` | `2026-12-13T22:10:00+09:00` | 장애 발생 시각 |

> **✅ = 없으면 거절(400) / `-` = 없으면 `"-"` 로 채움**  
> 필수는 "어떤 앱에서 / 왜" → 하나라도 없으면 알림을 받아도 쓸 수 없는 값입니다.

---

### 3-2. `DTO` 계약 검증 → `from airflow.sdk import Param`

> **계약을 문서로만 두지 않고 → 수신 `DAG` 에 `params` 로 선언했습니다. 검증은 `Airflow` 가 합니다.**

```python
from airflow.sdk import Param, dag

@dag(
    dag_id="logwriterdetail",
    schedule=None,  # 기본값 없는 필수 param 은 schedule=None 일 때만 허용
    params={
        # 필수 → 없으면 API 가 400
        "engine":      Param(type="string", minLength=1),
        "instance":    Param(type="string", minLength=1),
        "error_type":  Param(type="string", minLength=1),
        "message":     Param(type="string", minLength=1),
        # 선택 → 없으면 "-"
        "pod":         Param("-", type="string", minLength=1),
        "where":       Param("-", type="string", minLength=1),
        "occurred_at": Param("-", type="string", minLength=1),
    },
)
```

```text
conf 도착 → DAG Run 만들기 전에 params 검증
   ├─ 통과 → 200 → DAG 실행 → Discord 알림 (빠진 선택 필드는 "-")
   └─ 위반 → 400 + 필드 / 사유 → DAG Run 안 생김 → 사유는 호출 측 로그에만 남음
```

```json
HTTP 400
{"detail": "Invalid input for param engine: No value passed and Param has no default value"}
```

- 알림 문구는 `conf` 가 아니라 `params` 를 읽습니다 → 기본값 `"-"` 가 `DAG` 선언 한 곳에만 있습니다.
- 선택 필드는 **키를 빼고** 보냅니다 → `null` 은 문자열이 아니라서 400 입니다.
- `core/failure.py` 는 400 응답 본문(필드 / 사유)을 엔진 로그에 남깁니다.

---

### 3-3. 사용 방법

> **각 애플리케이션은 공통 형식에 맞춰 → Airflow REST API 를 호출합니다.**

```python
# ---------------------------------------------
# 1. Airflow 인증 토큰 발급
# ---------------------------------------------
TOKEN=$(curl -s -X POST "$AIRFLOW_API_URL/auth/token" \
  -H 'Content-Type: application/json' \
  -d "{\"username\":\"$USER\",\"password\":\"$PASSWORD\"}" \
  | jq -r .access_token)


# ---------------------------------------------
# 2. 장애 보고
# ---------------------------------------------
curl -s -X POST \
  "$AIRFLOW_API_URL/api/v2/dags/logwriterdetail/dagRuns" \
  -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{
    "dag_run_id": "spark-daily-202612132210",
    "logical_date": null,
    "conf": {
      "engine": "spark",
      "instance": "daily",
      "pod": "-",
      "error_type": "OOM",
      "message": "executor lost",
      "where": "job.py:42",
      "occurred_at": "2026-12-13T22:10:00+09:00"
    }
  }'
```

---
</br>


# 4. 검증 결과

| 검증 항목 (2026-12-13) | 검증 결과 |
|:---|:---|
| 토큰 발급 | 약 0.16초 |
| 장애 보고 1건 | 약 0.17 ~ 0.20초 |
| 실제 장애 테스트 | 장애 보고 → `DAG` 정상 실행 → `Discord` 알림 수신 확인 |
| 원래 예외 처리 | 예외 정상 전파 및 프로세스 종료 확인 |
| 운영 프로세스 영향 | 추가 재시작 0건 |

> **실제 매퍼와 컨슈머의 설정을 잘못 지정해 장애를 발생시키고 검증했습니다.**

| `DTO` 계약 검증 (2026-12-19) | 응답 | 결과 |
|:---|:---:|:---|
| `engine` 빠짐 | 400 | `Invalid input for param engine: No value passed and Param has no default value` |
| `engine` = `""` | 400 | `Invalid input for param engine: '' should be non-empty` |
| `where` = `null` | 400 | `Invalid input for param where: None is not of type 'string'` |
| `where` 빠짐 | 200 | `DAG` 실행 성공 |
| 7개 다 채움 | 200 | `DAG` 실행 성공 |

> **400 은 0.01초 안에 응답하고 `DAG Run` 을 만들지 않습니다 → 잘못된 보고가 장애 이력에 섞이지 않습니다.**


---
</br>

# 5. `Airflow` `DAG` 기반 장애 보고 인터페이스 → 한계 및 개선

| 한계 | 개선 방향 |
|:---|:---|
| `Airflow` 장애 시 장애 보고 불가 | ✅ 적용 (2026-12-29) → `Airflow` `Grafana` 모니터링 대시보드에 `Kubernetes` 컨트롤러 및 `Airflow` 컴포넌트 상태 감시 추가 (5-1) |
| `KubernetesExecutor` 의 `Pod` 생성 오버헤드 | ✅ 적용 (2026-12-24) → 알림 태스크를 `LocalExecutor` 로 분리하고 `Pool` 로 동시 실행량 제한 (5-2) |
| `DTO` 계약 위반 시 가시성 부족 | ✅ 적용 (2026-12-19) → `DAG` `params` 검증으로 `API` 응답에 검증 실패 필드와 오류 사유를 명시 (3-2) |

---

### 5-1. `Airflow` 장애 시 장애 보고 불가 → `Grafana` 가 `Airflow` 를 감시

> **`Airflow` 가 멈추면 `Airflow` 를 거치는 알림도 함께 멈춥니다.  
> 그래서 `Airflow` 를 거치지 않는 `Grafana` 가 상태를 감시하고, `Discord` 로 바로 알립니다.**

```text
[ 평소 ]          엔진 장애 → Airflow API → 알림 태스크 → Discord
[ Airflow 장애 ]  Airflow 멈춤 → Prometheus 지표로 감지 → Grafana 알림 → Discord
```

| 알림 | 감지하는 장애 | 누가 → 무엇을 보고 아는지 |
|:---|:---|:---|
| `AF1` | `Scheduler` 멈춤 | `Prometheus` → `Scheduler` 가 보내던 `heartbeat` 가 끊김 |
| `AF4` | `API Server` / `Scheduler` / `DAG Processor` 파드 비정상 | `Argo CD` → `Kubernetes` `Deployment` 상태 → `Prometheus` 가 수집 |
| `AF5` (추가) | `AF4` 가 보는 상태 값 자체가 끊김 | `Prometheus` → `Argo CD` 지표가 들어오는지 확인 |
| `AF6` (추가) | 장애 보고는 들어왔지만 알림이 밀림 | `Prometheus` → 알림 전용 `Pool` 에서 대기 중인 태스크 수 |

- `AF1` / `AF4` 는 이미 운영 중이었고, 감시가 비어 있던 두 곳에 `AF5` / `AF6` 을 추가했습니다.
- 배포 전 임시 `Grafana` 에 장애 상황과 같은 값을 넣어 → `AF5` / `AF6` 이 `Firing` 되는 것을 확인했습니다.

#### 🤔 그럼 `Airflow` 가 멈춘 동안의 장애 보고는?

| 멈춘 곳 | 그동안의 장애 보고 |
|:---|:---|
| `Scheduler` | `DAG Run` 이 실행 대기로 쌓이고 → 복구되면 전송 |
| `API Server` | `Airflow` 에 남지 않음 → 엔진 로그에만 기록 (확인 방법을 `AF4` 알림 문구에 추가) |

> 장애가 계속되어 엔진이 재시작을 반복하면 매번 다시 보고하므로 → `Airflow` 가 복구된 뒤에는 보고가 들어옵니다.

---

### 5-2. `KubernetesExecutor` 의 `Pod` 생성 오버헤드 → `LocalExecutor` + `Pool`

> **알림 1건마다 `Pod` 를 새로 띄우지 않고 → 이미 떠 있는 `Scheduler` 안에서 바로 실행합니다.**

```python
@task(executor="LocalExecutor", pool="failure_report")  # Pool = 동시 실행 제어
def notify(**context):
```

```text
[ 이전 ] 장애 보고 → Pod 생성 / 기동 (약 7초) → 알림 전송
[ 이후 ] 장애 보고 → 알림 전송
```

| 구간 (중앙값) | 이전 `KubernetesExecutor` (8건) | 이후 `LocalExecutor` (3건) |
|:---|:---:|:---:|
| 실행 대기 (`queued` → 시작) | 7.13초 | **0.05초** |
| 알림 태스크 실행 | 0.60초 | 0.54초 |
| 전체 (보고 접수 → 알림 완료) | 8.33초 | **1.41초** |

> **실행 대기가 약 7초에서 0.05초로 사라졌고 → 전체 시간은 약 83% 줄었습니다.**  

- 알림 태스크만 `LocalExecutor` 로 실행하고, 다른 `DAG` 는 그대로 `KubernetesExecutor` 를 사용합니다.

#### 🧐 그런데.. 알림이 끝나도 워커가 메모리를 계속 점유하는 문제

- `LocalExecutor` 는 워커를 종료하지 않고 재사용합니다 → 한 번 사용한 워커는 약 100 MiB 를 계속 점유했습니다. (사용 전 5 MiB)
- 워커는 10개라서, 모두 한 번씩 사용되면 최대 약 1 GB 까지 늘어날 수 있습니다.

> **그래서 재사용하지 않고, 태스크가 끝나면 워커를 그냥 없애기로 했습니다. → 없애도 괜찮았습니다!**

| 항목 | 워커 재사용 (기본 동작) | 태스크가 끝나면 종료 |
|:---|:---:|:---:|
| 끝난 뒤 워커가 점유하는 메모리 | 약 100 MiB | **0** (워커 종료) |
| 실행 대기 (`queued` → 시작) | 0.05초 | 0.04 ~ 0.05초 |

- 새 워커 1개를 만드는 시간은 약 0.003초 → 매번 새로 만들어도 부담이 없습니다.
- `Airflow` 에 이 동작을 바꾸는 설정이 없어, 이미지 빌드 시 `local_executor.py` 에 `return` 1줄을 추가했습니다.

---

### 5-3. `DTO` 계약 위반 시 가시성 부족 → `DAG` `params` 검증

> **잘못된 보고는 `DAG Run` 을 만들기 전에 거절하고 → 어떤 필드가 왜 틀렸는지 바로 알려줍니다.**

| 구분 | 이전 | 이후 |
|:---|:---|:---|
| 잘못된 `DTO` | 그대로 실행 → 빠진 값은 `"-"` 로 알림 | `400` 으로 거절, `DAG Run` 생성 안 됨 |
| `API` 응답 | 오류 없음 | 검증 실패 필드 + 오류 사유 |
| 호출 측 로그 | `HTTP Error` 코드만 기록 | 응답 본문 (필드 / 사유) 까지 기록 |

- 계약 선언과 응답 예시는 3-2, 검증 결과는 4번에 정리했습니다.

---
</br>

# 6. `Airflow` `DAG` 기반 장애 보고 인터페이스 표준화를 마치며..

> 이번 개선의 목표는 **장애가 발생하는 곳과 이를 관리하는 곳을 분리하고,  
> 그 사이에 명확한 인터페이스를 정의하는 것**이었습니다.

- 각 애플리케이션이 알림까지 책임지는 구조는 → **시스템이 커질수록 코드와 운영 복잡도를 증가시키고, 결국 기술적 부채로 이어집니다.**

- 반면 장애 보고 인터페이스를 표준화하면, **새로운 애플리케이션이 추가되더라도 → 정해진 계약에 따라 `API` 를 호출하는 것만으로 동일한 장애 관리 체계를 사용할 수 있습니다.**

### 🤓 이번 작업에서 중요하게 고민한 것은 → 당장의 기능 구현보다, **시스템이 확장되더라도 기술적 부채가 함께 증가하지 않는 구조**를 만드는 것이었습니다.

```text
앞으로도 단순히 동작하는 코드를 넘어,
새로운 시스템과 요구사항이 추가되더라도 일관되고 지속적으로 운영할 수 있는 ↷
데이터 플랫폼을 고민하고 만들어 가는 데이터 엔지니어가 되고싶습니다.
```

### 🙂 감사합니다.

---