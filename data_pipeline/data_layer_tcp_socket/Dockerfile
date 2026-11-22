# =============================================================================
# [CDM TCP Socket Collector]
# - TCP 스트림 → raw.* Kafka
# - 필요한 공통 모듈만 포함하는 독립 이미지
# - 수신 포트와 도메인 설정은 런타임에 조회
# - 빌드 컨텍스트 = data_pipeline / 태그 = 빌드 입력 해시 (.gitlab/scripts/pipeline-tag.sh)
# - COPY 를 바꾸면 pipeline-tag.sh 와 .gitlab/rules.yml(changes-pipeline) 도 같이 바꾼다
# =============================================================================

FROM python:3.12.16-slim-trixie

WORKDIR /app

# Collector 의존성 설치
# - pyproject.toml을 단일 출처로 사용
# - 먼저 설치해 코드 변경 시 레이어 캐시 활용
COPY data_layer_tcp_socket/pyproject.toml /tmp/pyproject.toml

RUN python -c "import tomllib; deps=tomllib.load(open('/tmp/pyproject.toml','rb'))['project']['dependencies']; open('/tmp/req.txt','w').write(chr(10).join(deps))" \
  && pip install --no-cache-dir -r /tmp/req.txt

# Collector가 사용하는 공통 모듈만 복사
# - env / Kafka Producer / RustFS 설정 접근 → core/*.py (하위 폴더 제외)
# - models는 패키지 import에 필요
COPY __init__.py /app/cdm/
COPY core/*.py /app/cdm/core/

# TCP Collector 코드
COPY data_layer_tcp_socket /app/cdm/data_layer_tcp_socket/

ENV PYTHONPATH=/app

# TCP Socket Collector 실행
CMD ["python", "-m", "cdm.data_layer_tcp_socket.runner"]
