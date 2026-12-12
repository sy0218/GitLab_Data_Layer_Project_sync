# ====================================================================
# [CDM RDB Consumer → 관계형 DB 적재 워커]
#   - <tenant>-cdm-topic 소비 → RDB 멱등 UPSERT
#   → 담당 Store: Postgres
#
# runner.py     → 워커 진입점 및 공통 소비 루프 실행
# ir.py         → 전처리 결과와 Writer 간 데이터 인터페이스
# postgres.py   → PostgreSQL Bulk UPSERT 구현
# preprocess/   → YAML 설정 기반 제네릭 전처리 함수
#
# DB 교체 시 → 동일한 Writer 인터페이스(write / close)를 구현하고
#   - runner에서 Writer만 교체하면 전처리 및 소비 루프는 재사용할 수 있다.
#   - 실행 → python -m cdm.cdm_consumer_rdb.runner
# ====================================================================