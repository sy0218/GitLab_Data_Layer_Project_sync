# =============================================================================
# [Data Layer API]
#   - collect_job 관리 / 저장소 조회 / Raw DQ 규칙 관리
# =============================================================================
# 빌드 컨텍스트: data_pipeline
# cdm 패키지의 DQ/도메인 설정 로직을 재사용하여 중복 구현을 방지한다.
# 실행: python -m data_layer_api.main
# 태그 = 아래 COPY 입력 + data_pipeline/.dockerignore 의 해시 (.gitlab/scripts/api-tag.sh)
#   → COPY 대상을 바꾸면 api-tag.sh / .gitlab/rules.yml(changes-api) 목록도 같이 바꾼다
#     (어긋나면 태그가 바뀌어도 빌드·배포가 안 돌거나 그 반대)
# =============================================================================
FROM python:3.12.16-slim-trixie

WORKDIR /app

# 의존성 설치
# pyproject.toml을 단일 출처로 사용
COPY data_layer_api/pyproject.toml /tmp/pyproject.toml
RUN python -c "import tomllib; deps=tomllib.load(open('/tmp/pyproject.toml','rb'))['project']['dependencies']; open('/tmp/req.txt','w').write(chr(10).join(deps))" \
 && pip install --no-cache-dir -r /tmp/req.txt

# cdm 공용 모듈만 복사 (core/*.py, 하위 폴더 제외)
# DQ / 설정 관리 모듈(quality_admin / config_admin / register_data_quality_schemas)은 data_layer_api 안에 있다
COPY __init__.py /app/cdm/
COPY core/*.py /app/cdm/core/

# 도메인 설정 검증에 필요한 mapper 모듈
COPY data_layer_mappers/__init__.py data_layer_mappers/mapper.py \
     data_layer_mappers/transform.py /app/cdm/data_layer_mappers/

# API 코드
COPY data_layer_api /app/data_layer_api/

# K8s에서는 소스 bind mount를 사용하지 않으므로 이미지에 포함
# 정적 화면 / 배치 프로세서 목록
COPY data_layer_frontend/html /app/static
COPY data_layer_airflow/processor /app/airflow_processor

ENV PYTHONPATH=/app

CMD ["python", "-m", "data_layer_api.main"]
