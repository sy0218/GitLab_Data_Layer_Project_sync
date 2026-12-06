"""CDM RDB Consumer — <tenant>-cdm-topic 을 소비해 관계형 DB 에 멱등 UPSERT 하는 독립 워커.

담당 store: "Postgres" (봉투 target.store 값). 실행: python -m cdm.cdm_consumer_rdb.runner

runner.py     : 진입점 — writer 조립 + 공통 루프(core.consumer) 실행
ir.py         : Row — 전처리 칸의 출력이자 writer 의 입력 (RDB 종류 무관)
postgres.py   : PostgresWriter — Row bulk UPSERT (psycopg)
preprocess/   : RDB 제네릭 투영 칸 (runner 가 register_from_config() 로 명시 등록)

DB 교체(PostgreSQL→MySQL/MSSQL): 같은 write(list[Row])/close() 계약의 writer 를
하나 새로 구현하고 runner 에서 바꿔 끼우면 된다 — 칸/루프는 그대로.
"""
from __future__ import annotations
