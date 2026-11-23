# =============================================================================
# [CDM Mapper 워커]
# - raw 토픽 데이터를 읽어 CDM 토픽(Avro)으로 변환
# - 하나의 Docker 이미지로 여러 Mapper 워커 실행
# =============================================================================

FROM python:3.12.16-slim-trixie

WORKDIR /app

# -----------------------------------------------------------------------------
# 1. 의존성 설치
# - pyproject.toml 기준으로 패키지 설치
# - 코드보다 먼저 복사하여 Docker 레이어 캐시 활용
# -----------------------------------------------------------------------------
COPY data_layer_mappers/pyproject.toml /tmp/pyproject.toml

RUN python -c "import tomllib; deps=tomllib.load(open('/tmp/pyproject.toml','rb'))['project']['dependencies']; open('/tmp/req.txt','w').write(chr(10).join(deps))" \
    && pip install --no-cache-dir -r /tmp/req.txt

# -----------------------------------------------------------------------------
# 2. Mapper 실행에 필요한 소스 복사
# - core 공통 모듈 및 lineage 모듈
# - data_layer_mappers 전체 복사
# - COPY 변경 시 pipeline-tag.sh, changes-pipeline 규칙도 함께 수정
# -----------------------------------------------------------------------------
COPY __init__.py /app/cdm/
COPY core/*.py /app/cdm/core/
COPY core/lineage /app/cdm/core/lineage/
COPY data_layer_mappers /app/cdm/data_layer_mappers/

# -----------------------------------------------------------------------------
# 3. Python 패키지 경로 설정
# - cdm.* 형태의 모듈 import 지원
# -----------------------------------------------------------------------------
ENV PYTHONPATH=/app

# -----------------------------------------------------------------------------
# 4. 기본 실행 워커
# - 기본값: qm_chemical_batches
# - Kubernetes Deployment에서 command로 워커 변경 가능
# -----------------------------------------------------------------------------
CMD ["python", "-m", "cdm.data_layer_mappers.qm_chemical_batches"]