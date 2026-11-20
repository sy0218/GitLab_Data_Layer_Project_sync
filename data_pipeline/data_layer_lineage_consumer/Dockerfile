# =============================================================================
# [CDM Lineage Consumer]
# - lineage-topic → TimescaleDB
# - 공통 cdm 패키지를 공유하고 Lineage Consumer만 별도 실행
# =============================================================================

FROM python:3.12.16-slim-trixie

WORKDIR /app

# Consumer 의존성 설치
# - pyproject.toml을 단일 출처로 사용
# - 먼저 설치해 코드 변경 시 레이어 캐시 활용
COPY data_layer_lineage_consumer/pyproject.toml /tmp/pyproject.toml

RUN python -c "import tomllib; deps=tomllib.load(open('/tmp/pyproject.toml','rb'))['project']['dependencies']; open('/tmp/req.txt','w').write(chr(10).join(deps))" \
  && pip install --no-cache-dir -r /tmp/req.txt

# cdm 패키지 중 Lineage Consumer 가 import 하는 파일만 복사
# - 공용 모듈 / Lineage Consumer
COPY __init__.py env.py kafka_hook.py models.py /app/cdm/
COPY data_layer_lineage_consumer /app/cdm/data_layer_lineage_consumer/

ENV PYTHONPATH=/app

# Lineage Consumer 실행
CMD ["python", "-m", "cdm.data_layer_lineage_consumer.runner"]
