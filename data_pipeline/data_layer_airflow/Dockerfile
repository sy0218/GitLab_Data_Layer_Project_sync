# =============================================================================
# Airflow 3 이미지 → Python 의존성만 포함, DAG 코드는 포함하지 않음
# =============================================================================
FROM apache/airflow:3.1.5

# DAG 및 유틸 코드는 304-airflow에서 hostPath로 마운트
# → 코드 변경 시 이미지 재빌드 없이 rsync로 각 노드에 배포
# → 이미지 재빌드(새 태그)는 이 Dockerfile · Dockerfile.dockerignore · requirements.txt 가 바뀔 때만
#   (태그 = 세 파일 해시 — .gitlab/scripts/airflow-tag.sh, 파이프라인 경로는 .gitlab/rules.yml 의 changes-airflow)
COPY requirements.txt /tmp/requirements.txt

# 커스텀 Python 의존성 설치
# - apache-airflow 를 베이스 이미지와 같은 버전(ENV AIRFLOW_VERSION = 3.1.5)으로 함께 적는다 (공식 이미지 문서 권장)
#   → 의존성이 Airflow 를 올리거나 내리려 하면 조용히 바뀌는 대신 빌드가 실패한다
#   → 몰래 바뀐 채 배포되면 304 초기화 Job 이 메타DB 를 그 버전으로 migrate 한다 (되돌리기 어렵다)
RUN pip install --no-cache-dir "apache-airflow==${AIRFLOW_VERSION}" -r /tmp/requirements.txt

# Python 의존성 설치 및 LocalExecutor 워커 동작 수정
# - Airflow 버전 고정 → 의존성 설치로 인한 버전 변경 방지
# - 태스크 완료 후 워커 종료 → 다음 태스크는 새 워커에서 실행
# - 패치 대상 검증 및 Python 문법 검사 → Airflow 버전 변경 시 잘못된 패치 방지
# - RUN 통합 → hadolint DL3059 방지
RUN pip install --no-cache-dir "apache-airflow==${AIRFLOW_VERSION}" -r /tmp/requirements.txt \
 && python -c "import importlib.util, pathlib, py_compile; \
p = pathlib.Path(importlib.util.find_spec('airflow').submodule_search_locations[0], 'executors', 'local_executor.py'); \
s = p.read_text(); old = '            output.put((key, TaskInstanceState.FAILED, e))\n'; \
assert s.count(old) == 1, 'local_executor.py 변경 감지: 패치 확인 필요'; \
p.write_text(s.replace(old, old + '        return\n')); \
py_compile.compile(str(p), doraise=True)"