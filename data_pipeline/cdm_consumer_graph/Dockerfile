# =============================================================================
# [CDM Graph Consumer]
# - cdm-topic → Graph DB
# - 공통 cdm 패키지를 공유하고 Graph Consumer만 별도 실행
# - 빌드 컨텍스트 = data_pipeline / 태그 = 빌드 입력 해시 (.gitlab/scripts/pipeline-tag.sh)
# - COPY 를 바꾸면 pipeline-tag.sh 와 .gitlab/rules.yml(changes-pipeline) 도 같이 바꾼다
# =============================================================================

FROM python:3.12.16-slim-trixie

WORKDIR /app

# Consumer 의존성 설치
# - pyproject.toml을 단일 출처로 사용
# - 먼저 설치해 코드 변경 시 레이어 캐시 활용
COPY cdm_consumer_graph/pyproject.toml /tmp/pyproject.toml

RUN python -c "import tomllib; deps=tomllib.load(open('/tmp/pyproject.toml','rb'))['project']['dependencies']; open('/tmp/req.txt','w').write(chr(10).join(deps))" \
  && pip install --no-cache-dir -r /tmp/req.txt

# LineageEvent 패키지 설치
# - data_lineage/ 소스에서 설치 (휠 파일은 저장소에 두지 않는다)
# - Avro 스키마는 RustFS config 버킷에서 런타임 조회
COPY data_lineage/pyproject.toml /tmp/data_lineage/
COPY data_lineage/data_lineage /tmp/data_lineage/data_lineage/
RUN pip install --no-cache-dir /tmp/data_lineage

# cdm 패키지 중 Graph Consumer 가 import 하는 파일만 복사
# - 공용 모듈 / 컨슈머 공통 루프(shared) / Graph Consumer
COPY __init__.py env.py kafka_hook.py models.py objstore.py /app/cdm/
COPY shared /app/cdm/shared/
COPY cdm_consumer_graph /app/cdm/cdm_consumer_graph/

ENV PYTHONPATH=/app

# Graph Consumer 실행
CMD ["python", "-m", "cdm.cdm_consumer_graph.runner"]
