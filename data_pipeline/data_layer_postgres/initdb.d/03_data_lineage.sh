#!/bin/bash
# =====================================================================
# data_lineage 하이퍼테이블 부트스트랩
# - Compose(개발) 환경용 DDL
# - K8s CNPG의 postInitApplicationSQL과 동일한 스키마를 유지
# - DB/Schema/Role은 .env의 COLLECTOR_DB_*를 사용
# - 01_collector_db.sh가 TimescaleDB 확장과 Schema를 먼저 생성
# - DROP 없이 기존 데이터 보존 → 재실행 가능
# - 기존 볼륨: initdb.d 미실행 → 스크립트 수동 실행 필요
# =====================================================================
set -euo pipefail

DB_NAME="${COLLECTOR_DB_NAME:?COLLECTOR_DB_NAME 미설정 — .env 확인}"
DB_USER="${COLLECTOR_DB_USER:?COLLECTOR_DB_USER 미설정 — .env 확인}"
DB_SCHEMA="${COLLECTOR_DB_SCHEMA:?COLLECTOR_DB_SCHEMA 미설정 — .env 확인}"

# psql 변수로 전달 → 식별자/문자열을 안전하게 인용
psql -v ON_ERROR_STOP=1 \
     -v db_user="$DB_USER" \
     -v db_schema="$DB_SCHEMA" \
     -U "$POSTGRES_USER" -d "$DB_NAME" <<'EOSQL'

-- 데이터 계보 저장 테이블
-- - ingest_ts 기준 1일 단위 TimescaleDB Chunk
-- - PK로 동일 계보 중복 적재 방지
CREATE TABLE IF NOT EXISTS :"db_schema".data_lineage (
  entity_key     text        NOT NULL,
  ingest_ts      timestamptz NOT NULL,
  event_ts       timestamptz NOT NULL,
  source_type    text        NOT NULL,
  source_detail  text        NOT NULL,
  target_type    text        NOT NULL,
  target_detail  text        NOT NULL,
  last_event_ts  timestamptz,
  process_count  int         NOT NULL DEFAULT 1,
  PRIMARY KEY (entity_key, ingest_ts, source_detail, target_detail)
);

-- 테이블 소유자를 Collector 계정으로 통일
ALTER TABLE :"db_schema".data_lineage OWNER TO :"db_user";

-- ingest_ts 기준 TimescaleDB 하이퍼테이블 생성
-- - 1일 단위 Chunk
-- - 이미 생성되어 있으면 건너뜀
SELECT create_hypertable(
  (:'db_schema' || '.data_lineage')::regclass,
  'ingest_ts',
  chunk_time_interval => INTERVAL '1 day',
  if_not_exists       => TRUE
);
EOSQL

echo "[initdb] data_lineage 하이퍼테이블 부트스트랩 완료 (${DB_NAME}.${DB_SCHEMA})"
