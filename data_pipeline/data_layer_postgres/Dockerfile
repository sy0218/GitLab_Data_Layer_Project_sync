# ===============================================
# [data_layer PostgreSQL 이미지]
#
# PostgreSQL 16.15 + TimescaleDB 2.29.0 제공
# → 개발: Docker Compose
# → 운영: Kubernetes + CNPG
#
# 초기화 SQL은 환경별로 관리
# → Compose: /docker-entrypoint-initdb.d/
# → CNPG: 303-postgres의 postInitApplicationSQL + Database CR
#
# 공통 이미지는 DB 실행환경만 제공
# → 환경별 DB 초기화는 각 배포 방식에서 관리
#
# [주의] 초기화 SQL이 서로 다르면 Dev/Prod 스키마가 달라질 수 있음
# ===============================================

# [주의] 움직이는 16-bookworm 대신 버전을 고정
FROM postgres:16.15-bookworm

# Airflow 스택과 동일한 타임존
ENV TZ=Asia/Seoul

# TimescaleDB 패키지 버전 고정
ARG TIMESCALEDB_VERSION=2.29.0~debian12-1614
ARG TIMESCALEDB_TOOLS_VERSION=0.19.0~debian12

# 파이프 중간 명령 실패도 RUN 실패로 처리
SHELL ["/bin/bash", "-o", "pipefail", "-c"]

# 빌드용 패키지(ca-certificates·curl·gnupg)는 버전 고정 X
# hadolint ignore=DL3008
RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        gnupg; \
    \
    # TimescaleDB 패키지 저장소 등록
    install -d /usr/share/keyrings; \
    curl -fsSL https://packagecloud.io/timescale/timescaledb/gpgkey \
        | gpg --dearmor -o /usr/share/keyrings/timescaledb.gpg; \
    echo "deb [signed-by=/usr/share/keyrings/timescaledb.gpg] https://packagecloud.io/timescale/timescaledb/debian/ bookworm main" \
        > /etc/apt/sources.list.d/timescaledb.list; \
    apt-get update; \
    \
    # TimescaleDB + loader + CLI 설치
    apt-get install -y --no-install-recommends \
        timescaledb-2-postgresql-16="${TIMESCALEDB_VERSION}" \
        timescaledb-2-loader-postgresql-16="${TIMESCALEDB_VERSION}" \
        timescaledb-tools="${TIMESCALEDB_TOOLS_VERSION}"; \
    \
    # TimescaleDB control 버전과 SQL 스크립트 일치 여부 검증
    ctrl="$(sed -n "s/^default_version[[:space:]]*=[[:space:]]*'\(.*\)'.*/\1/p" \
        /usr/share/postgresql/16/extension/timescaledb.control)"; \
    test -f "/usr/share/postgresql/16/extension/timescaledb--${ctrl}.sql" \
        || { echo "TimescaleDB 설치 스크립트 없음: control=${ctrl}"; exit 1; }; \
    \
    # 빌드에만 필요한 패키지 제거
    apt-get purge -y --auto-remove curl gnupg; \
    rm -rf /var/lib/apt/lists/*

# ===============================================
# [CNPG postgres UID]
#
# CNPG 기본 postgres UID = 26
# → 이미지의 postgres UID도 26으로 통일
#
# GID는 변경하지 않음
# → CNPG가 볼륨 권한을 관리
#
# USER 26은 지정하지 않음
# → Compose는 root entrypoint → chown → postgres로 실행
# → CNPG는 자체 securityContext로 실행 사용자 지정
# ===============================================

RUN set -eux; \
    usermod -u 26 postgres; \
    find / -xdev -uid 999 -exec chown -h 26 {} +

# ===============================================
# [TimescaleDB preload]
#
# Compose에서 최초 initdb 시 적용
# → 빈 볼륨 생성 시 postgresql.conf에 반영
#
# CNPG는 303-postgres에서 별도 관리
# ===============================================

RUN echo "shared_preload_libraries = 'timescaledb'" \
        >> /usr/share/postgresql/postgresql.conf.sample

# ===============================================
# [Compose DB 초기화]
#
# 빈 데이터 볼륨 최초 기동 시 1회 실행
#
# [주의] CNPG에서는 실행하지 않음
# → CNPG 초기화는 303-postgres에서 관리
# ===============================================

COPY initdb.d/ /docker-entrypoint-initdb.d/
