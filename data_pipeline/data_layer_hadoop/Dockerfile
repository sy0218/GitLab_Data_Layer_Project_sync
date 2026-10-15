# ===============================================
# [Hadoop + ZooKeeper 실행 이미지]
#
# - Hadoop / ZooKeeper 공통 실행 이미지
# - 설정은 이미지에 넣지 않고 Helm에서 생성
# - Apache 배포본을 사용해 바이너리만 관리
# - Hadoop + ZooKeeper를 동일 이미지에서 실행
# ===============================================

FROM eclipse-temurin:11-jre-noble

ARG HADOOP_VERSION=3.4.3
ARG ZOOKEEPER_VERSION=3.9.5
# 배포본 다운로드 = CDN 우선 → 없으면 archive
#   - CDN(dlcdn) 은 빠르지만 최신 릴리스만 둔다 (ZooKeeper 3.9.5 는 이미 없다)
#   - archive 는 전 버전이 있지만 수십 KB/s 로 제한된다 → Hadoop(515MB) 은 CI 잡 30분을 넘긴다
ARG APACHE_CDN=https://dlcdn.apache.org
ARG APACHE_ARCHIVE=https://archive.apache.org/dist

ENV HADOOP_HOME=/opt/hadoop \
    HADOOP_CONF_DIR=/opt/hadoop/etc/hadoop \
    ZOOKEEPER_HOME=/opt/zookeeper \
    ZOOCFGDIR=/opt/zookeeper/conf \
    PATH=/opt/hadoop/bin:/opt/zookeeper/bin:${PATH}

# 파이프 중간 명령 실패도 RUN 실패로 처리
SHELL ["/bin/bash", "-o", "pipefail", "-c"]

WORKDIR /tmp

# apt 패키지 버전 고정 X (noble 저장소에서 구버전이 사라지면 빌드 실패)
# hadolint ignore=DL3008
RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends curl ca-certificates; \
    rm -rf /var/lib/apt/lists/*; \
    \
    # hadoop(uid 1000) 사용자 생성
    userdel -r ubuntu; \
    groupadd -g 1000 hadoop; \
    useradd -u 1000 -g hadoop -m -s /bin/bash hadoop; \
    \
    # 배포본 받기: <경로> <저장 파일> — CDN 에 없으면 archive
    fetch() { curl -fsSL -o "$2" "${APACHE_CDN}/$1" || curl -fsSL -o "$2" "${APACHE_ARCHIVE}/$1"; }; \
    \
    # Hadoop 다운로드 및 SHA512 검증
    fetch "hadoop/common/hadoop-${HADOOP_VERSION}/hadoop-${HADOOP_VERSION}.tar.gz" "hadoop-${HADOOP_VERSION}.tar.gz"; \
    fetch "hadoop/common/hadoop-${HADOOP_VERSION}/hadoop-${HADOOP_VERSION}.tar.gz.sha512" hadoop.sha512; \
    echo "$(grep -oE '[0-9a-f]{128}' hadoop.sha512)  hadoop-${HADOOP_VERSION}.tar.gz" | sha512sum -c -; \
    tar -xzf "hadoop-${HADOOP_VERSION}.tar.gz" -C /opt \
        --exclude="hadoop-${HADOOP_VERSION}/share/doc" \
        --exclude="hadoop-${HADOOP_VERSION}/share/hadoop/tools"; \
    mv "/opt/hadoop-${HADOOP_VERSION}" /opt/hadoop; \
    \
    # ZooKeeper 다운로드 및 SHA512 검증
    fetch "zookeeper/zookeeper-${ZOOKEEPER_VERSION}/apache-zookeeper-${ZOOKEEPER_VERSION}-bin.tar.gz" "apache-zookeeper-${ZOOKEEPER_VERSION}-bin.tar.gz"; \
    fetch "zookeeper/zookeeper-${ZOOKEEPER_VERSION}/apache-zookeeper-${ZOOKEEPER_VERSION}-bin.tar.gz.sha512" zookeeper.sha512; \
    echo "$(grep -oE '[0-9a-f]{128}' zookeeper.sha512)  apache-zookeeper-${ZOOKEEPER_VERSION}-bin.tar.gz" | sha512sum -c -; \
    tar -xzf "apache-zookeeper-${ZOOKEEPER_VERSION}-bin.tar.gz" -C /opt; \
    mv "/opt/apache-zookeeper-${ZOOKEEPER_VERSION}-bin" /opt/zookeeper; \
    \
    # 실행 디렉토리 생성 및 권한 설정
    mkdir -p /opt/hadoop/logs /opt/zookeeper/logs; \
    chown -R hadoop:hadoop /opt/hadoop /opt/zookeeper; \
    \
    # 다운로드 파일 정리
    rm -f /tmp/*.tar.gz /tmp/*.sha512

# 일반 사용자로 실행 (hadoop = uid/gid 1000)
USER 1000:1000

WORKDIR /opt/hadoop

# 롤링 배포 검증 (2026-10-14) — 이미지 태그(디렉토리 해시) 갱신용
