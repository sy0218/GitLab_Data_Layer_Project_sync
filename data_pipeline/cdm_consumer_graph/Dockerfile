# =============================================================================
# CDM Graph Consumer → 독립 실행 이미지
# =============================================================================
# - 공통 cdm 패키지를 공유하고 Graph Consumer만 실행한다.
# - 빌드 컨텍스트: data_pipeline
# - 이미지 태그: 빌드 입력 파일 해시
# - COPY 변경 시 pipeline-tag.sh / changes-pipeline 규칙도 함께 수정한다.
# =============================================================================
FROM python:3.12.16-slim-trixie

WORKDIR /app

# 의존성 설치 → 코드 변경 시 Docker 레이어 캐시 활용
COPY cdm_consumer_graph/pyproject.toml /tmp/pyproject.toml

RUN python -c "import tomllib; deps=tomllib.load(open('/tmp/pyproject.toml','rb'))['project']['dependencies']; open('/tmp/req.txt','w').write(chr(10).join(deps))" \
  && pip install --no-cache-dir -r /tmp/req.txt

# 공통 모듈과 Graph Consumer 코드 복사
COPY __init__.py /app/cdm/
COPY core /app/cdm/core/
COPY cdm_consumer_graph /app/cdm/cdm_consumer_graph/

# Python 패키지 경로 설정
ENV PYTHONPATH=/app

# Graph Consumer 실행
CMD ["python", "-m", "cdm.cdm_consumer_graph.runner"]