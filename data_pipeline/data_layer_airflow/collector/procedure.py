import json
import logging
import os
from datetime import date, datetime, time
from decimal import Decimal
from zoneinfo import ZoneInfo

import psycopg2
from psycopg2 import sql

from .base import Collector

logger = logging.getLogger(__name__)

# 타임스탬프 표기 기준 — core/consumer/_tz.py 와 같은 단일 출처(env CDM_TZ)를 쓴다.
KST = ZoneInfo(os.getenv("CDM_TZ") or "Asia/Seoul")

# FETCH 한 번에 가져올 행 수. 서버사이드 커서라 결과 전체가 메모리에 올라오지 않는다.
FETCH_SIZE = 1000


def _json_default(value):
    """json.dumps 가 모르는 DB 값 → 문자열. (없으면 datetime/Decimal 에서 바로 터진다)"""
    if isinstance(value, datetime):
        # tz-aware 는 KST 벽시계로 맞추고 오프셋을 뗀다. '+09:00' 를 남기면
        # publisher._row_key 가 만드는 Kafka 키가 CSV 경로와 달라져 같은 행이 다른 파티션으로 간다.
        if value.tzinfo is not None:
            value = value.astimezone(KST).replace(tzinfo=None)
        return value.isoformat(sep=" ")
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)      # float 로 바꾸면 정밀도가 깨진다
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).hex()
    return str(value)          # UUID / interval 등


class ProcedureCollector(Collector):
    def collect(self, config: dict) -> str:
        host = config.get("host")
        port = config.get("port")
        database = config.get("database")
        username = config.get("username")
        password = config.get("password")
        proc_name = config.get("procedure_name")
        params = config.get("parameters", [])

        # SFTP 와 같은 규칙으로 /tmp 에 떨군다 (SFTP 는 원격 파일명, 여기는 프로시저명).
        local_path = f"/tmp/procedure_{proc_name}.ndjson"

        logger.info("%s/%s DB 연결 시도 중...", host, database)
        conn = psycopg2.connect(
            host=host, port=port, database=database, user=username, password=password,
        )

        rows = 0
        try:
            with conn.cursor() as cur, open(local_path, "w", encoding="utf-8") as out:
                logger.info("%s 프로시저 실행 중... → %s", proc_name, local_path)

                # PostgreSQL 프로시저는 결과셋을 직접 반환하지 못한다 → INOUT refcursor 로
                # 커서를 받아 FETCH 한다. psycopg2 의 callproc() 은 `SELECT * FROM f(...)` 를
                # 쏘는 함수 전용이라 여기 쓸 수 없다("... is a procedure" 에러).
                # 마지막 인자(None)가 refcursor 자리 — NULL 을 주면 PG 가 이름을 만들어 돌려준다.
                # ⚠ Identifier 는 큰따옴표로 감싸므로 procedure_name 은 소문자로 등록할 것.
                placeholders = sql.SQL(", ").join([sql.Placeholder()] * (len(params) + 1))
                cur.execute(
                    sql.SQL("CALL {}({})").format(
                        sql.Identifier(*proc_name.split(".")), placeholders,
                    ),
                    [*params, None],
                )
                cursor_name = cur.fetchone()[0]

                # ⚠ refcursor 는 트랜잭션 범위다 — 다 읽기 전에 commit 하면 커서가 사라진다.
                #   커서명이 '<unnamed portal 1>' 처럼 공백을 포함하므로 인용은 필수.
                fetch = sql.SQL("FETCH FORWARD {} FROM {}").format(
                    sql.Literal(FETCH_SIZE), sql.Identifier(cursor_name),
                )
                names = None
                while True:
                    cur.execute(fetch)
                    if names is None:
                        # 컬럼명은 프로시저 결과에서 그대로 가져온다. 이 이름이 곧 Kafka 메시지의
                        # 키(config/topics/<토픽>.yaml 의 id_columns)와 맞물리므로 여기서 리네이밍하지 않는다.
                        names = [col.name for col in cur.description]
                    batch = cur.fetchall()
                    if not batch:
                        break
                    # 한 줄 = JSON 객체 1개 = 발행 시 Kafka 메시지 1건.
                    for row in batch:
                        out.write(json.dumps(
                            dict(zip(names, row)), ensure_ascii=False, default=_json_default,
                        ))
                        out.write("\n")
                        rows += 1
            conn.commit()
        finally:
            # `with psycopg2.connect(...)` 는 트랜잭션만 정리하고 커넥션은 닫지 않는다 → 직접 닫는다
            conn.close()

        logger.info("[수집] %s 결과 %d행 → %s", proc_name, rows, local_path)
        return local_path
