# =============================================================================
# [CDM Lineage Consumer]
# - lineage-topic → TimescaleDB
# - 공통 cdm 패키지를 공유하고 Lineage Consumer만 별도 실행
# - 빌드 컨텍스트 = data_pipeline / 태그 = 빌드 입력 해시 (.gitlab/scripts/pipeline-tag.sh)
# - COPY 를 바꾸면 pipeline-tag.sh 와 .gitlab/rules.yml(changes-pipeline) 도 같이 바꾼다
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
# - 공용 모듈(core/*.py, 하위 폴더 제외) / Lineage Consumer
COPY __init__.py /app/cdm/
COPY core/*.py /app/cdm/core/
COPY data_layer_lineage_consumer /app/cdm/data_layer_lineage_consumer/

ENV PYTHONPATH=/app

# Lineage Consumer 실행
CMD ["python", "-m", "cdm.data_layer_lineage_consumer.runner"]
