# =============================================================================
# [CDM RDB Consumer]
#   - cdm-topic → RDB 적재 워커
#   - 공통 core 모듈과 RDB Consumer만 포함해 독립 실행
#   - 빌드 컨텍스트 → data_pipeline
#   - 이미지 태그 → 빌드 입력 해시 (pipeline-tag.sh)
#   - COPY 변경 시 → pipeline-tag.sh 및 changes-pipeline 규칙도 함께 수정
# =============================================================================

FROM python:3.12.16-slim-trixie

WORKDIR /app

# Consumer 의존성 설치 → pyproject.toml을 단일 출처로 관리
# 의존성을 먼저 설치해 코드 변경 시 Docker 레이어 캐시 활용
COPY cdm_consumer_rdb/pyproject.toml /tmp/pyproject.toml

RUN python -c "import tomllib; deps=tomllib.load(open('/tmp/pyproject.toml','rb'))['project']['dependencies']; open('/tmp/req.txt','w').write(chr(10).join(deps))" \
  && pip install --no-cache-dir -r /tmp/req.txt

# 공통 core 및 RDB Consumer 코드 복사
COPY __init__.py /app/cdm/
COPY core /app/cdm/core/
COPY cdm_consumer_rdb /app/cdm/cdm_consumer_rdb/

ENV PYTHONPATH=/app

# RDB Consumer 실행
CMD ["python", "-m", "cdm.cdm_consumer_rdb.runner"]
