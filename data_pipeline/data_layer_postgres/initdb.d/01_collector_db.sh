#!/bin/bash
# =====================================================================
# Collector DB 부트스트랩 → Role / DB / Schema / Table 생성
# - 접속정보는 data_pipeline/.env 의 COLLECTOR_DB_* 를 단일 원본으로 사용
# - COLLECTOR_DB_USER/PASSWORD 는 POSTGRES_USER/PASSWORD 와 동일해야 함
#   → 비밀번호만 다르면 아래 ALTER ROLE 이 슈퍼유저 비밀번호를 덮어써 airflow 접속이 깨진다
# - 최초 기동: /docker-entrypoint-initdb.d/ 자동 실행
# - 기존 볼륨: initdb.d 미실행 → 스크립트 수동 실행 필요
# =====================================================================
set -euo pipefail

DB_NAME="${COLLECTOR_DB_NAME:?COLLECTOR_DB_NAME 미설정 — .env 확인}"
DB_USER="${COLLECTOR_DB_USER:?COLLECTOR_DB_USER 미설정 — .env 확인}"
DB_PASSWORD="${COLLECTOR_DB_PASSWORD:?COLLECTOR_DB_PASSWORD 미설정 — .env 확인}"
DB_SCHEMA="${COLLECTOR_DB_SCHEMA:?COLLECTOR_DB_SCHEMA 미설정 — .env 확인}"

# psql 변수로 전달 → 식별자/문자열을 안전하게 인용
PSQL_VARS=(-v ON_ERROR_STOP=1
           -v db_name="$DB_NAME"
           -v db_user="$DB_USER"
           -v db_password="$DB_PASSWORD"
           -v db_schema="$DB_SCHEMA")

# 0) PostgreSQL 서버 시간대 설정
# - ALTER SYSTEM → postgresql.auto.conf 에 저장되어 서버 전역 적용
# - K8s cluster.yaml 의 PostgreSQL timezone 설정과 동일
psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres <<'EOSQL'
ALTER SYSTEM SET timezone     = 'Asia/Seoul';
ALTER SYSTEM SET log_timezone = 'Asia/Seoul';
EOSQL


# 1) Role + Database 생성
# - 없으면 생성
# - 기존 Role은 .env 비밀번호로 동기화
# - CREATE DATABASE 는 존재 여부 확인 후 실행
psql "${PSQL_VARS[@]}" -U "$POSTGRES_USER" -d postgres <<'EOSQL'
SELECT format('CREATE ROLE %I WITH LOGIN PASSWORD %L', :'db_user', :'db_password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = :'db_user')
\gexec

SELECT format('ALTER ROLE %I WITH LOGIN PASSWORD %L', :'db_user', :'db_password')
\gexec

SELECT format('CREATE DATABASE %I OWNER %I', :'db_name', :'db_user')
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = :'db_name')
\gexec
EOSQL


# 2) Extension + Schema + Collector 테이블 생성
# - TimescaleDB 활성화
# - Collector 전용 Schema 생성
# - 배치 수집 설정(collect_job) 저장
# - 실시간 수집 설정(realtime_source) 저장
psql "${PSQL_VARS[@]}" -U "$POSTGRES_USER" -d "$DB_NAME" <<'EOSQL'
CREATE EXTENSION IF NOT EXISTS timescaledb;

CREATE SCHEMA IF NOT EXISTS :"db_schema" AUTHORIZATION :"db_user";

CREATE TABLE IF NOT EXISTS :"db_schema".collect_job (
  job_id          bigserial PRIMARY KEY,
  job_name        text        NOT NULL,
  collector_type  text        NOT NULL,
  processor_name  text        NOT NULL,
  topic           text        NOT NULL,
  config          jsonb       NOT NULL,
  enabled         boolean     NOT NULL DEFAULT true,
  run_hours       integer[]   NOT NULL
);

ALTER TABLE :"db_schema".collect_job OWNER TO :"db_user";


-- 실시간 수집 소스
-- - TCP_SOCKET / CDC 설정 저장
-- - enabled=true 이면 상시 수집 대상
-- - TCP_SOCKET: 주기적으로 DB를 조회해 Listener 갱신
-- - CDC: Kafka Connect Connector 설정 저장
CREATE TABLE IF NOT EXISTS :"db_schema".realtime_source (
  source_id    bigserial PRIMARY KEY,
  source_name  text        NOT NULL UNIQUE,
  source_type  text        NOT NULL,
  topic        text        NOT NULL,
  config       jsonb       NOT NULL,
  enabled      boolean     NOT NULL DEFAULT true
);

ALTER TABLE :"db_schema".realtime_source OWNER TO :"db_user";
EOSQL

echo "[initdb] collector DB(${DB_NAME}.${DB_SCHEMA}) 부트스트랩 완료"
