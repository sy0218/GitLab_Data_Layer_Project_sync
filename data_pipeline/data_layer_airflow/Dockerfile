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
