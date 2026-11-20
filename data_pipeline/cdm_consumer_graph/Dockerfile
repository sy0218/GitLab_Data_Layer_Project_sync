# =============================================================================
# [CDM Graph Consumer]
# - cdm-topic → Graph DB
# - 공통 cdm 패키지를 공유하고 Graph Consumer만 별도 실행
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

# cdm 전체 패키지 복사
# - contract / shared / consumer 공통 코드 사용
COPY . /app/cdm/

ENV PYTHONPATH=/app

# Graph Consumer 실행
CMD ["python", "-m", "cdm.cdm_consumer_graph.runner"]
