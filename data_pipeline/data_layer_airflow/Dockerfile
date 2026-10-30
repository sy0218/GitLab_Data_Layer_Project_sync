# =============================================================================
# Airflow 3 이미지 → Python 의존성만 포함, DAG 코드는 포함하지 않음
# =============================================================================
FROM apache/airflow:3.1.5

# DAG 및 유틸 코드는 304-airflow에서 hostPath로 마운트
# → 코드 변경 시 이미지 재빌드 없이 rsync로 각 노드에 배포
# → 이미지 재빌드는 requirements.txt 변경 시에만 수행
COPY requirements.txt /tmp/requirements.txt

# 커스텀 Python 의존성 설치
RUN pip install --no-cache-dir -r /tmp/requirements.txt \
    # HDFS Provider는 의존성 충돌 방지를 위해 별도 설치
    && pip install --no-cache-dir --no-deps apache-airflow-providers-apache-hdfs==4.11.0
