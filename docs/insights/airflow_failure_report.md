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
| `Airflow` 장애 시 장애 보고 불가 | ✅ `Grafana` 외부 모니터링 추가 (`5-1`) |
| `KubernetesExecutor` 의 `Pod` 생성 오버헤드 | ✅ `LocalExecutor` + `Pool` 적용 (`5-2`) |
| `DTO` 계약 위반 시 오류 가시성 부족 | ✅ `DAG` `params` 검증 및 상세 오류 응답 (`5-3`) |

---

### 5-1. `Airflow` 장애 감지 → `Grafana` 외부 모니터링

> **`Airflow` 가 중단되면 `Airflow` 기반 알림도 동작하지 않습니다.
> `Grafana` 가 `Airflow` 외부에서 상태를 감시하고 → 직접 알립니다.**

```text
[정상 장애 보고]
엔진 → Airflow API → 알림 태스크 → Discord

[Airflow 장애]
Prometheus → Grafana 감지 → Discord 직접 알림
```

| 알림 | 감지 대상                  | 감지 방식                  |
|:----:|----------------------------|----------------------------|
| `AF1`  | `Scheduler` 중단             | `Heartbeat` 지표 확인        |
| `AF4`  | `Airflow` 핵심 `Pod` 비정상     | `Argo CD` `Deployment` 상태 확인 |
| `AF5`  | `Argo CD` 모니터링 지표 유실  | `Prometheus` 지표 수신 여부 확인 |
| `AF6`  | 장애 알림 처리 지연         | 알림 `Pool` 대기 태스크 수 확인 |

- 기존 `AF1`, `AF4` 에서 `AF5`, `AF6` 을 추가해 모니터링 사각지대를 보안했습니다.
- `AF5` : 모니터링 지표 유실 상황을 재현해 → `Alert` 검증
- `AF6` : `Pool` 을 차단해 알림 적체 및 `Discord` 통보 검증

```text
[ AF6 검증 결과 ] 2026-12-29 (KST)

- Pool 차단 → 장애 보고 태스크 대기
- 대기 태스크 증가 → AF6 Firing 및 Discord 알림
- Pool 복구 → 대기 중이던 알림 정상 전송
- 장애 보고 유실 없이 복구 확인
```

---

### 5-2. `KubernetesExecutor` 의 `Pod` 생성 오버헤드 → `LocalExecutor` + `Pool`

> **알림 태스크에 별도 `Pod` 를 생성하지 않고 `Scheduler` 내부에서 실행하도록 변경했습니다.**

```python
@task(executor="LocalExecutor", pool="failure_report")
def notify(**context):
```

- `LocalExecutor` : 별도 `Pod` 생성 없이 로컬 프로세스로 실행
- `Pool` : 알림 태스크의 동시 실행 수 제한
- 다른 `DAG` 는 기존 `KubernetesExecutor` 유지

#### 🧐 실행 성능 비교

| 구간 | `KubernetesExecutor` | `LocalExecutor` |
|:---|---:|---:|
| 실행 대기 | `7.13초` | **`0.05초`** |
| 태스크 실행 | `0.60초` | `0.54초` |
| 전체 처리 시간 | `8.33초` | **`1.41초`** |

→ 전체 처리 시간 약 `83%` 단축

- 알림 태스크만 `LocalExecutor` 로 실행하고, 다른 `DAG` 는 그대로 `KubernetesExecutor` 를 사용합니다.

#### 🧐 추가 개선: `LocalExecutor` 워커 메모리 회수

> **알림이 끝나도 워커가 메모리를 계속 점유하는 문제**

- `LocalExecutor` 기본 동작은 워커를 재새용하므로 태스크 종료 후에도 메모리가 유지됩니다.
- 워커 1개당 약 `100 MB` 가 유지되어 누적 메모리 사용량이 증가할 수 있습니다.
- 이미지 빌드 시 `local_executor.py` 를 수정해 → 태스크 종료 후 워커가 종료되도록 변경했습니다.

| 항목 | 워커 재사용 | 태스크 종료 후 워커 종료 |
|:---|---:|---:|
| 유휴 워커 메모리 | 약 `100 MiB` | `0 MiB` |
| 실행 대기 | `0.05초` | `0.04 ~ 0.05초` |

---

### 5-3. `DTO` 계약 위반 시 가시성 부족 → `API` 응답 개선

> **잘못된 장애 보고를 실행 전에 차단하고, 오류 원인을 호출 측에 전달하도록 개선했습니다.**

| 구분 | 기존 | 개선 |
|:---|:---|:---|
| `DTO` 검증 | 누락된 값을 기본값으로 처리 | 필수 필드 및 형식 검증 |
| `API` 응답 | 별도 검증 오류 없음 | `HTTP 400` + 오류 필드 및 사유 반환 |
| `DAG` 실행 | 잘못된 데이터도 실행 | 검증 실패 시 `DAG Run` 미생성 |
| 호출 측 로그 | `HTTP` 오류 코드만 기록 | 응답 본문까지 기록 |

→ 잘못된 장애 보고를 조기에 차단하고 원인 추적 가능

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