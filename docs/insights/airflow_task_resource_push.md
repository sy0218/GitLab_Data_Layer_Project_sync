
# 🌀 Airflow 태스크 모니터링 개선 및 DAG 개발 표준화 (OTLP Push + Claude Skill)

> **작업: 2026-12-01 ~ 02 / `Airflow 3.1.5` (`KubernetesExecutor`) / `Prometheus 3.5.0` / `OpenTelemetry SDK 1.27`**

- `KubernetesExecutor`는 태스크마다 워커 파드를 생성하고, 실행이 끝나면 파드를 삭제합니다.
- 기존에는 `Alloy`(`cAdvisor`)가 컨테이너 리소스를 수집하고 → `Prometheus`가 60초마다 Scrape하는 방식이었습니다.

> **문제: 몇 초 만에 종료되는 태스크는 Prometheus가 수집하기 전에 파드가 삭제되어 리소스 기록이 누락됐습니다.**

---
</br>

# 1. 문제 정의 → `Scrape` 방식의 한계

```text
시간  ───────────────────────────────────────────────────────▶

Prometheus    ●                                      ●
              수집                                   수집
워커 파드          ├──── 약 8초 ────┤
                  └─ 수집 사이에 생성 / 삭제 → 기록 0
```

| 확인 항목 (2026-11-26) | 결과 |
|---|---:|
| `Prometheus` 수집 주기 | 60초 |
| 워커 파드 수명 | 약 8초 |
| 최근 6시간 태스크 파드 시계열 | **0개** |

- `Scrape` 는 수집 시점의 순간값만 확인하므로 태스크의 실제 최대 메모리 사용량도 파악하기 어려웠습니다.

---
</br>

# 2. 해결 → 태스크가 직접 `OTLP Push`

> **Prometheus가 파드를 찾아가는 방식에서 → 태스크 프로세스가 실행 중인 리소스를 직접 전송하는 방식으로 변경했습니다.**

```text
워커 파드 (태스크 프로세스)
  │
  ├─ 시작    on_execute_callback → 모니터링 초기화
  │
  ├─ 실행 중  N초마다 메모리 / CPU 수집
  │
  └─ 종료    atexit → 최대 메모리 / 총 CPU 시간 전송
                  │
                  ▼ OTLP (HTTP)
             Prometheus
             /api/v1/otlp/v1/metrics
                  │
                  ▼
               Grafana
             태스크별 리소스 분석
```

### 수집 항목

| 지표 | 수집 방식 | 의미 |
|---|---|---|
| 최대 메모리 | `ru_maxrss` | 프로세스의 최대 RSS |
| 총 CPU 시간 | `ru_utime + ru_stime` | 누적 사용자 / 시스템 CPU 시간 |
| 현재 메모리 | `/proc/self/status`의 `VmRSS` | 수집 시점의 메모리 |
| 사용 코어 | CPU 시간 증가량 ÷ 측정 시간 | 구간 평균 CPU 사용 코어 수 |

### 설계 기준

| 항목 | 적용 방식 |
|---|---|
| 초기화 | `on_execute_callback` 하나로 처리 |
| 종료 전송 | `atexit`에서 최종 지표 전송 |
| 수집 주기 | `ConfigMap` 의 `AIRFLOW_TASK_METRICS_INTERVAL`로 관리 |
| 식별 라벨 | `dag_id`, `task_id`, `run_id`, `map_index` |
| 기록 단위 | 파드가 아닌 태스크 실행 단위 |

- 성공 / 실패 / 재시도 등 태스크 실행 종료 경로에 동일한 모니터링 로직을 적용했습니다.
- 수집 주기는 코드 변경 없이 `ConfigMap` 에서 조정할 수 있습니다.

---
</br>

# 3. 스크랩 수집 방식과 비교

| 방식 | 한계 |
|---|---|
| Scrape 주기 단축 | 짧은 태스크 누락 가능성은 여전히 존재하고 수집 부하 증가 |
| **OTLP 직접 Push** | **별도 컴포넌트 없이 태스크 실행 중 지표 전송 가능** |

**선택 이유**

- `Prometheus`는 `--web.enable-otlp-receiver` 옵션으로 `OTLP` 수신을 지원합니다.
- `Airflow` 이미지에 `OpenTelemetry SDK` 가 포함되어 있어 별도 컴포넌트 추가나 이미지 재빌드 없이 구현했습니다.
- 단, `OOM` / `SIGKILL` 발생 시 `atexit`은 실행되지 않으므로 마지막 정상 `Push` 데이터까지만 보존됩니다.

---
</br>

# 4. 적용 결과 및 검증

| 항목 | 기존 Scrape | 개선 OTLP Push |
|---|---|---|
| 짧은 태스크 | 수집 누락 가능 | 실행 중 전송으로 기록 확보 |
| 최대 메모리 | 순간값 | 커널이 기록한 프로세스 최대 RSS |
| 강제 종료 | 수집 시점에 따라 누락 | 직전 정상 Push까지 확보 |
| 기록 단위 | 파드 | 태스크 실행 (`run_id`) |

### 5초 주기 테스트

- 임시 `DAG`를 실행하여 24초 동안 2초마다 메모리를 약 20MB씩 증가시키며 검증했습니다.

```text
00:44:07  현재 204MiB / 최대 204MiB
00:44:12  현재 244MiB / 최대 244MiB
00:44:17  현재 304MiB / 최대 304MiB
00:44:22  현재 344MiB / 최대 344MiB
00:44:26  현재 144MiB / 최대 384MiB
```

- 실행 중 5초마다 리소스가 전송되는 것을 확인했습니다.
- 종료 시 메모리가 해제되어도 프로세스의 최대 메모리 기록은 유지되는 것을 확인했습니다.
- 강제 종료 시에는 마지막 정상 Push 데이터까지 남는 것을 확인했습니다.

---
</br>

# 5. DAG 파싱 최적화 및 Claude Skill 구축

> **태스크 모니터링을 새 DAG에도 일관되게 적용하고, DAG 작성 시 반복되는 최적화 규칙을 Claude Skill로 표준화했습니다.**

### 5-1. DAG 파싱 최적화

- `Airflow`의 `dag-processor`는 설정된 주기에 따라 `DAG` 파일을 반복해서 `Import` 합니다.

> **따라서 `DAG` 최상단의 무거운 `Import`나 `I/O` 작업은 태스크 실행과 관계없이 `DAG` 파싱 과정에 부담을 줍니다.**

**개선 내용**

- `collector_dag.py`의 `PostgreSQL Provider` 및 `MinIO Import` 를 실제 사용하는 함수 내부로 이동했습니다.

| 항목 | 개선 전 | 개선 후 |
|---|---:|---:|
| DAG 파싱 시간 | 0.17초 | **0.10초** |
| 새로 읽는 모듈 수 | 210개 | **92개** |

### 5-2. Claude Skill 구성

```text
.claude/skills/airflow-dag-best-practice/
│
├── SKILL.md
│   └── DAG 작성 및 최적화 규칙 7개
│
└── scripts/
    └── parse_cost.py
        └── DAG별 파싱 시간 / 신규 모듈 수 /
            무거운 Import 분석
```

**주요 개발 규칙**

| 규칙 | 목적 |
|---|---|
| 무거운 `Import` 는 함수 내부에 배치 | `DAG` 파싱 부담 감소 |
| `DAG` 최상단에서 `I/O` 금지 | 반복적인 `DB / Variable` 접근 방지 |
| 타입 힌트에 필요한 `Import`는 `TYPE_CHECKING` 활용 | 런타임 `Import` 오류 방지 |
| 새 `DAG`에 `on_execute_callback` 적용 | 태스크 리소스 모니터링 누락 방지 |
| 수정 전후 파싱 비용 측정 | 최적화 효과 검증 |
| 기존 `DAG` 구조 및 의존성 확인 | 불필요한 변경 방지 |
| 배포 환경과 영향 범위 확인 | 저장소 변경에 따른 배포 영향 관리 |

### 5-3. Claude Skill 사용 방법

프로젝트의 `.claude/skills/` 경로에 Skill을 저장하면 저장소를 사용하는 개발자들이 동일한 개발 규칙을 활용할 수 있습니다.

**1️⃣ Skill 확인 및 활성화 / 비활성화**

Claude Code에서 다음 명령어를 실행합니다.

```text
/skills
```

- `airflow-dag-best-practice` 선택
- `Space` 키로 활성화 상태 변경
- `Esc` 키로 설정 종료

| 상태 | 동작 |
|---|---|
| `on` | 자동 호출 및 직접 호출 가능 |
| `user-only` | 자동 호출 차단, 직접 호출만 가능 |
| `off` | 자동 및 직접 호출 모두 비활성화 |

**2️⃣ 개발자가 `Skill` 사용하는 방법**

**자동 호출 ↷**

```text
collector_dag.py 최적화해줘.
새로운 Airflow DAG 작성해줘.
```

`Claude`가 요청 내용과 `Skill`의 `description`을 비교하여 관련성이 높으면 자동으로 `Skill`을 불러옵니다.

**직접 호출 ↷**

```text
/airflow-dag-best-practice
```

또는 작업과 함께 요청할 수 있습니다.

```text
/airflow-dag-best-practice
새로운 DAG 작성해줘.
파싱 비용과 리소스 모니터링 콜백도 확인해줘.
```

**3️⃣ Skill 적용 여부 확인**

```text
/skills
```

현재 사용 가능한 `Skill`을 확인할 수 있습니다.

새 `Skill`이 목록에 나타나지 않으면 다음 명령어를 실행합니다.

```text
/reload-skills
```

**4️⃣ 자동 호출을 막고 수동 호출만 허용하고 싶은 경우**

`SKILL.md`의 `Frontmatter` 에 다음 옵션을 추가합니다.

```yaml
---
name: airflow-dag-best-practice
description: Airflow DAG 작성 및 최적화 규칙
disable-model-invocation: true
---
```

이 경우 Claude가 자동으로 호출하지 않으며, 개발자가 `/airflow-dag-best-practice`로 직접 실행해야 합니다.

> 참고: Skill 활성화 설정은 해당 개발 환경의 로컬 설정에 적용됩니다. 팀 전체에 동일한 규칙을 배포하려면 Skill 파일을 Git 저장소에서 관리해야 합니다.

### 5-4. 팀 개발 표준화

- **자동 적용:** `DAG` 작성 및 수정 요청 시 관련 `Skill` 을 자동으로 활용
- **수동 적용:** `/airflow-dag-best-practice`로 직접 실행
- **공유:** `Git` 저장소에 `Skill` 을 포함하여 팀원 간 동일한 개발 규칙 유지

---
</br>

## 6. 최종 정리

| 구분 | 개선 내용 | 기대 효과 |
|---|---|---|
| 리소스 모니터링 | Scrape → OTLP Push | 짧은 태스크의 리소스 수집 누락 방지 |
| 리소스 분석 | 프로세스 최대 메모리 및 CPU 시간 수집 | 태스크 실행별 리소스 사용량 분석 |
| DAG 최적화 | 무거운 Import 및 파싱 비용 개선 | DAG Processor 부하 감소 |
| 개발 표준화 | Claude Skill 구축 | DAG 작성 규칙 및 모니터링 적용 일관성 확보 |

---
</br>

# **7. 한계 및 개선 방향**

| 한계 | 개선 방향 |
|---|---|
| OOM / SIGKILL 발생 시 `atexit` 미실행 | 5초 주기 Push를 통해 마지막 전송 이후 데이터 손실 구간 최소화 |
| 네트워크 장애 또는 Prometheus 수신 장애 | 전송 실패 로그로 장애 원인 확인 |


> **핵심: 태스크가 직접 리소스를 전송하도록 수집 구조를 개선하고, DAG 최적화 및 모니터링 적용 규칙을 Claude Skill로 표준화하여 지속적으로 관리할 수 있는 개발 환경을 구축했습니다.**

---