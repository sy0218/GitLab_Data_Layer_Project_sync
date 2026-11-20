# =============================================================================
# [CDM Mapper 워커]
# - raw.* → cdm-topic (Avro)
# - 토픽별 Mapper 모듈을 동일 이미지에서 실행
# - 빌드 컨텍스트 = data_pipeline / 태그 = 빌드 입력 해시 (.gitlab/scripts/pipeline-tag.sh)
# - COPY 를 바꾸면 pipeline-tag.sh 와 .gitlab/rules.yml(changes-pipeline) 도 같이 바꾼다
# =============================================================================

FROM python:3.12.16-slim-trixie

WORKDIR /app

# 의존성 설치
# - pyproject.toml의 dependencies를 기준으로 설치
# - 먼저 설치해 코드 변경 시 Docker 레이어 캐시 활용
COPY data_layer_mappers/pyproject.toml /tmp/pyproject.toml

RUN python -c "import tomllib; deps=tomllib.load(open('/tmp/pyproject.toml','rb'))['project']['dependencies']; open('/tmp/req.txt','w').write(chr(10).join(deps))" \
  && pip install --no-cache-dir -r /tmp/req.txt

# LineageEvent 패키지 설치
# - data_lineage/ 소스에서 설치 (휠 파일은 저장소에 두지 않는다)
# - Avro 스키마는 RustFS config 버킷에서 런타임 조회
COPY data_lineage/pyproject.toml /tmp/data_lineage/
COPY data_lineage/data_lineage /tmp/data_lineage/data_lineage/
RUN pip install --no-cache-dir /tmp/data_lineage

# cdm 패키지 중 Mapper 가 import 하는 파일만 복사
# PYTHONPATH=/app → cdm.* 형태로 import
COPY __init__.py data_quality.py env.py kafka_hook.py models.py objstore.py /app/cdm/
COPY data_layer_mappers /app/cdm/data_layer_mappers/

ENV PYTHONPATH=/app

# 기본 Mapper
# Deployment에서 모듈별 command로 override 가능
CMD ["python", "-m", "cdm.data_layer_mappers.qm_chemical_batches"]
