# =============================================================================
# CDM Warehouse Consumer → Iceberg 레이크하우스 적재 이미지
# - HDFS 저장을 위해 JRE와 Hadoop 클라이언트를 포함한다.
# - 빌드 컨텍스트: data_pipeline
# - 이미지 태그: 빌드 입력 파일 해시
# - COPY 변경 시 pipeline-tag.sh와 changes-pipeline 규칙도 수정한다.
# =============================================================================

# -----------------------------------------------------------------------------
# 1단계: Hadoop 클라이언트 구성
# -----------------------------------------------------------------------------
FROM eclipse-temurin:11.0.33_10-jre-noble AS hadoop

ARG HADOOP_VERSION=3.4.3
# Apache CDN 우선 사용 → 실패 시 Archive에서 다운로드
ARG APACHE_CDN=https://dlcdn.apache.org
ARG APACHE_ARCHIVE=https://archive.apache.org/dist

# 파이프 중간 명령의 실패도 감지한다.
SHELL ["/bin/bash", "-o", "pipefail", "-c"]

WORKDIR /tmp

# apt 패키지 버전은 고정하지 않는다.
# hadolint ignore=DL3008
RUN set -eux; \
    apt-get update; apt-get install -y --no-install-recommends curl ca-certificates; \
    fetch() { curl -fsSL -o "$2" "${APACHE_CDN}/$1" || curl -fsSL -o "$2" "${APACHE_ARCHIVE}/$1"; }; \
    fetch "hadoop/common/hadoop-${HADOOP_VERSION}/hadoop-${HADOOP_VERSION}.tar.gz" "hadoop-${HADOOP_VERSION}.tar.gz"; \
    fetch "hadoop/common/hadoop-${HADOOP_VERSION}/hadoop-${HADOOP_VERSION}.tar.gz.sha512" hadoop.sha512; \
    echo "$(grep -oE '[0-9a-f]{128}' hadoop.sha512)  hadoop-${HADOOP_VERSION}.tar.gz" | sha512sum -c -; \
    tar -xzf "hadoop-${HADOOP_VERSION}.tar.gz" -C /opt \
        --exclude="hadoop-${HADOOP_VERSION}/share/doc" \
        --exclude="hadoop-${HADOOP_VERSION}/share/hadoop/tools" \
        --exclude="hadoop-${HADOOP_VERSION}/share/hadoop/yarn" \
        --exclude="hadoop-${HADOOP_VERSION}/share/hadoop/mapreduce"; \
    mv "/opt/hadoop-${HADOOP_VERSION}" /opt/hadoop; \
    # Hadoop classpath 구성을 위해 제외한 디렉터리만 생성한다.
    mkdir -p /opt/hadoop/share/hadoop/yarn /opt/hadoop/share/hadoop/mapreduce


# -----------------------------------------------------------------------------
# 2단계: Python + JRE + Hadoop 실행 환경
# -----------------------------------------------------------------------------
FROM python:3.12.16-slim-trixie

WORKDIR /app

# JRE와 Hadoop 클라이언트 복사
COPY --from=hadoop /opt/java/openjdk /opt/java/openjdk
COPY --from=hadoop /opt/hadoop /opt/hadoop

# HDFS 접속 설정은 ConfigMap으로 주입한다.
ENV JAVA_HOME=/opt/java/openjdk \
    HADOOP_HOME=/opt/hadoop \
    HADOOP_CONF_DIR=/etc/hadoop/conf \
    ARROW_LIBHDFS_DIR=/opt/hadoop/lib/native \
    LD_LIBRARY_PATH=/opt/java/openjdk/lib/server \
    PATH=/opt/java/openjdk/bin:/opt/hadoop/bin:${PATH}

# Consumer 의존성 설치 → pyproject.toml을 기준으로 관리
# 코드 복사 전에 설치해 빌드 캐시를 활용한다.
COPY cdm_consumer_warehouse/pyproject.toml /tmp/pyproject.toml

RUN python -c "import tomllib; deps=tomllib.load(open('/tmp/pyproject.toml','rb'))['project']['dependencies']; open('/tmp/req.txt','w').write(chr(10).join(deps))" \
  && pip install --no-cache-dir -r /tmp/req.txt

# 공통 모듈과 Warehouse Consumer 코드 복사
COPY __init__.py /app/cdm/
COPY core /app/cdm/core/
COPY cdm_consumer_warehouse /app/cdm/cdm_consumer_warehouse/

# Python 모듈 경로 설정
ENV PYTHONPATH=/app

# Hadoop classpath 구성 후 Warehouse Consumer 실행
# classpath 구성 실패 시 컨테이너를 종료한다.
CMD ["sh", "-c", "CLASSPATH=$(hadoop classpath --glob) || exit 1; export CLASSPATH; exec python -m cdm.cdm_consumer_warehouse.runner"]