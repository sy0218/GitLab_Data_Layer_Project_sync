---
name: airflow-dag-best-practice
description: data_pipeline/data_layer_airflow 의 Airflow DAG 이나 DAG 이 import 하는 모듈(collector / processor / publisher / utils)을 새로 만들거나 고칠 때 쓴다. dag-processor 파싱 부담(무거운 import 는 함수 안), 맨 위 I/O 금지, 태스크 리소스 콜백, 고치기 전 측정과 고친 뒤 확인 순서, git 추적 체크아웃 주의를 담는다.
---

# Airflow DAG 작성 베스트 프랙티스 (data_layer_airflow)

## 먼저 알 것 → 파싱은 30초마다 다시 한다

- dag-processor 는 DAG 파일마다 **자식 프로세스를 띄워 30초마다 다시 import** 한다(`min_file_process_interval` 30, `parsing_processes` 2).
- 매니저는 **DAG 파일에 직접 적힌 `airflow.*` import 만** 미리 불러 두고 fork 한다(`_pre_import_airflow_modules`).
  DAG 이 부르는 우리 모듈(collector / utils …)의 **맨 위 import 는 파싱마다 새로** 읽힌다 → 그 모듈이 부르는 provider / 외부 패키지까지 줄줄이.
- **함수 몸통의 import 는 그 함수가 호출될 때만** 읽힌다 → 태스크(워커 파드)에서만.
- 워커 파드도 태스크 시작 때 DAG 파일을 한 번 파싱한다 → 무거우면 태스크 시작도 느려진다.

## 규칙

1. **무거운 import 는 쓰는 함수 안에** → provider hook, minio, OpenTelemetry, pandas 같은 것. 맨 위에는 표준 라이브러리 / `airflow.sdk` / 가벼운 것만.
   - 예(2026-12-02): `collector/repository.py` 의 PostgresHook(104ms) → `__init__` 안, `utils/cdm_config.py` 의 minio(52ms) → `_client()` 안
     → `collector_dag.py` 파싱 0.17 → 0.10초, 새로 읽는 모듈 210 → 92.
2. 옮긴 이름을 **타입 표기**에 쓰면 `from __future__ import annotations` + `if TYPE_CHECKING:` import 를 같이 둔다.
   없으면 `def _client() -> tuple[Minio, str]` 가 정의 순간 `NameError` → **그 모듈을 부르는 DAG 전체가 import 에러**.
3. **DAG 을 만드는 데 쓰는 것은 맨 위에** → Operator 클래스(예: `SSHOperator`)는 파싱 때 필요하다. 태스크 안에서만 쓰는 Hook 은 함수 안.
4. **맨 위에서 I/O 금지** → `Variable.get` / DB / RustFS / 파일 읽기는 태스크 안(호출 시점)에서. 맨 위에 두면 파싱마다(30초마다) 실행된다.
5. **태스크 리소스 기록** → 새 DAG 의 `default_args` 에 `'on_execute_callback': start_task_metrics`(`from utils.task_metrics import start_task_metrics`).
   실행 중 5초마다 + 끝날 때 Prometheus 로 OTLP push(대시보드 `data-layer-airflow` 🧮). 끝 전송은 atexit 이라 성공 / 실패 콜백은 걸지 않는다.
6. 워커에서만 맞는 일을 콜백에서 하면 `AIRFLOW_IS_K8S_EXECUTOR_POD == "True"` 로 거른다 → 비정상 종료 태스크의 실패 콜백은 dag-processor 가 대신 돌린다.
7. 주석은 한국어, `—` 대신 `→`, 나열 `·` 대신 `/`.

## 고치기 전 → 재고 시작한다

```bash
cd /data_layer_project
kubectl exec -i -n data-layer deploy/airflow-scheduler -- python - < .claude/skills/airflow-dag-best-practice/scripts/parse_cost.py
```

- DAG 파일마다 파싱 시간 / 새로 읽는 모듈 수 / import 비용 큰 순서가 나온다. 수십 ms 넘는 외부 패키지가 보이면 규칙 1 대상.
- 사본으로 시험할 때는 `AIRFLOW_CODE_ROOT=<사본 경로>` 로 돌리고, **하위 프로세스는 `cwd="/"`** → `python -c` 는 현재 폴더(파드 기본 /opt/airflow)를
  import 경로 맨 앞에 넣어서, 안 그러면 사본이 아니라 원본을 잰다(스크립트는 이미 그렇게 한다).

## 고친 뒤 → 이 순서로 확인 (저장 = 배포)

```bash
cd /data_layer_project
F=data_pipeline/data_layer_airflow/<고친 파일>
python3 -c "import ast,sys; ast.parse(open(sys.argv[1]).read()); print('문법 OK')" $F
md5sum $F; for h in s1 s2; do ssh $h md5sum /data_layer_project/$F; done                     # 3노드가 같아야 rsync 끝
kubectl exec -n data-layer deploy/airflow-scheduler -- airflow dags list-import-errors                # No data found
kubectl exec -n data-layer deploy/airflow-scheduler -- airflow dags details <dag_id> -o plain | grep last_parsed_time   # 저장한 뒤 시각
```

- 함수 안으로 옮긴 import 는 **태스크 경로도** 한 번 불러 본다(예: `JobRepository()` / `_client()`) → 파싱은 통과해도 실행 때 깨질 수 있다.
- 다시 `parse_cost.py` 를 돌려 줄어든 걸 확인한다.

## 주의

- **ap 의 `/data_layer_project` 체크아웃이 곧 Airflow 원본**(304-airflow-rsync 가 3노드로 퍼뜨린다). 저장하는 순간 반영된다 → 큰 수정은 사본으로 먼저 잰다.
- `dags` / `collector` / `publisher` / `utils` 는 git 추적(2026-12-02~) → **브랜치를 바꾸면 그 브랜치 코드가 운영에 나간다**. 고쳤으면 커밋까지(안 하면 merge 때 code-sync 가 멈춘다).
- 수동 실행은 화면 Trigger(Logical date 기본값). CLI `airflow dags trigger` 는 `--logical-date` 없이 쓰면 logical_date 가 비어 `Batch_Data_Collector` 의 `fetch_active_jobs` 가 KeyError.
- 새 DAG 파일은 `airflow` 와 `dag` 글자가 있어야 읽힌다(`dag_discovery_safe_mode`) → 없으면 import 에러 알림(AF2)에도 안 잡힌다.
