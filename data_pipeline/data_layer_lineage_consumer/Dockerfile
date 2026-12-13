# =============================================================================
# [CDM Lineage Consumer]
#   - lineage-topic → TimescaleDB 적재 전용 이미지
#   - 공통 CDM 모듈 중 필요한 파일만 포함해 독립 실행
#   - COPY 대상 변경 시 이미지 태그 해시 및 GitLab 변경 감지 규칙도 수정
# =============================================================================
FROM python:3.12.16-slim-trixie

WORKDIR /app

# Consumer 의존성 설치 (pyproject.toml 기준)
# - 의존성을 먼저 설치해 코드 변경 시 빌드 캐시 재사용
COPY data_layer_lineage_consumer/pyproject.toml /tmp/pyproject.toml

RUN python -c "import tomllib; deps=tomllib.load(open('/tmp/pyproject.toml','rb'))['project']['dependencies']; open('/tmp/req.txt','w').write(chr(10).join(deps))" \
  && pip install --no-cache-dir -r /tmp/req.txt

# 실행에 필요한 공통 모듈과 Consumer 코드만 복사
COPY __init__.py /app/cdm/
COPY core/*.py /app/cdm/core/
COPY data_layer_lineage_consumer /app/cdm/data_layer_lineage_consumer/

# Python 패키지 경로 설정
ENV PYTHONPATH=/app

# Consumer 실행
CMD ["python", "-m", "cdm.data_layer_lineage_consumer.runner"]