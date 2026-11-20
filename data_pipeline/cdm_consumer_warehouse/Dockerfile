# =============================================================================
# [CDM Warehouse Consumer]
# - cdm-topic → Iceberg
# - 데이터 파일은 HDFS에 저장
# - JRE + Hadoop 클라이언트를 포함해 HDFS(libHDFS) 접근
# - 빌드 컨텍스트 = data_pipeline / 태그 = 빌드 입력 해시 (.gitlab/scripts/pipeline-tag.sh)
# - COPY 를 바꾸면 pipeline-tag.sh 와 .gitlab/rules.yml(changes-pipeline) 도 같이 바꾼다
# =============================================================================

# -----------------------------------------------------------------------------
# 1단계: Hadoop 클라이언트 구성
# -----------------------------------------------------------------------------
FROM eclipse-temurin:11.0.33_10-jre-noble AS hadoop

ARG HADOOP_VERSION=3.4.3
# CDN에서 먼저 다운로드 → 없으면 Archive에서 다운로드
#   - CDN: 빠르지만 최신 릴리스만 제공
#   - Archive: 구버전도 제공하지만 다운로드가 느림 (Hadoop 515MB)
ARG APACHE_CDN=https://dlcdn.apache.org
ARG APACHE_ARCHIVE=https://archive.apache.org/dist

# 파이프 중간 명령 실패도 RUN 실패로 처리
SHELL ["/bin/bash", "-o", "pipefail", "-c"]

WORKDIR /tmp

# apt 패키지 버전 고정 X (noble 저장소에서 구버전이 사라지면 빌드 실패)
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
    # yarn / mapreduce 는 빼고 풀어도 폴더는 있어야 hadoop classpath 가 동작한다
    mkdir -p /opt/hadoop/share/hadoop/yarn /opt/hadoop/share/hadoop/mapreduce


# -----------------------------------------------------------------------------
# 2단계: Python + JRE + Hadoop
# -----------------------------------------------------------------------------
FROM python:3.12.16-slim-trixie

WORKDIR /app

# JRE + Hadoop 클라이언트 복사
COPY --from=hadoop /opt/java/openjdk /opt/java/openjdk
COPY --from=hadoop /opt/hadoop /opt/hadoop

# HDFS 설정은 307-pipeline에서 ConfigMap으로 주입
ENV JAVA_HOME=/opt/java/openjdk \
    HADOOP_HOME=/opt/hadoop \
    HADOOP_CONF_DIR=/etc/hadoop/conf \
    ARROW_LIBHDFS_DIR=/opt/hadoop/lib/native \
    LD_LIBRARY_PATH=/opt/java/openjdk/lib/server \
    PATH=/opt/java/openjdk/bin:/opt/hadoop/bin:${PATH}

# Consumer 의존성 설치
# - pyproject.toml을 단일 출처로 사용
# - 먼저 설치해 코드 변경 시 레이어 캐시 활용
COPY cdm_consumer_warehouse/pyproject.toml /tmp/pyproject.toml

RUN python -c "import tomllib; deps=tomllib.load(open('/tmp/pyproject.toml','rb'))['project']['dependencies']; open('/tmp/req.txt','w').write(chr(10).join(deps))" \
  && pip install --no-cache-dir -r /tmp/req.txt

# LineageEvent 패키지 설치
# - data_lineage/ 소스에서 설치 (휠 파일은 저장소에 두지 않는다)
# - Avro 스키마는 RustFS config 버킷에서 런타임 조회
COPY data_lineage/pyproject.toml /tmp/data_lineage/
COPY data_lineage/data_lineage /tmp/data_lineage/data_lineage/
RUN pip install --no-cache-dir /tmp/data_lineage

# cdm 패키지 중 Warehouse Consumer 가 import 하는 파일만 복사
# - 공용 모듈 / 컨슈머 공통 루프(shared) / Warehouse Consumer
COPY __init__.py env.py kafka_hook.py models.py objstore.py /app/cdm/
COPY shared /app/cdm/shared/
COPY cdm_consumer_warehouse /app/cdm/cdm_consumer_warehouse/

ENV PYTHONPATH=/app

# Hadoop classpath를 구성한 뒤 Warehouse Consumer 실행
# - classpath 실패 시 바로 종료 → 빈 CLASSPATH 로 뜨면 HDFS 접근 때 JVM 이 죽는다
CMD ["sh", "-c", "CLASSPATH=$(hadoop classpath --glob) || exit 1; export CLASSPATH; exec python -m cdm.cdm_consumer_warehouse.runner"]
