#!/bin/bash
# =====================================================================
# Iceberg Catalog DB 부트스트랩 → DB 생성
# - PyIceberg SqlCatalog가 사용하는 메타데이터 DB
# - 카탈로그 테이블은 SqlCatalog가 최초 연결 시 자동 생성
# - Role은 01_collector_db.sh의 COLLECTOR_DB_USER를 재사용
# - 최초 기동: /docker-entrypoint-initdb.d/ 자동 실행
# - 기존 볼륨: initdb.d 미실행 → 스크립트 수동 실행 필요
# =====================================================================
set -euo pipefail

DB_NAME="${ICEBERG_CATALOG_DB_NAME:?ICEBERG_CATALOG_DB_NAME 미설정 — .env 확인}"
DB_USER="${COLLECTOR_DB_USER:?COLLECTOR_DB_USER 미설정 — .env 확인}"

# psql 변수로 전달 → 식별자를 안전하게 인용
PSQL_VARS=(-v ON_ERROR_STOP=1
           -v db_name="$DB_NAME"
           -v db_user="$DB_USER")

# Iceberg Catalog DB 생성
# - 없으면 생성
# - 이미 존재하면 아무 작업도 하지 않음
# - CREATE DATABASE는 IF NOT EXISTS 미지원 → \gexec 사용
psql "${PSQL_VARS[@]}" -U "$POSTGRES_USER" -d postgres <<'EOSQL'
SELECT format('CREATE DATABASE %I OWNER %I', :'db_name', :'db_user')
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = :'db_name')
\gexec
EOSQL

echo "[initdb] iceberg 카탈로그 DB(${DB_NAME}) 부트스트랩 완료"
