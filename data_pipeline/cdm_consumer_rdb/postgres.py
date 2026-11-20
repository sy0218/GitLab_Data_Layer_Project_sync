# ===============================================
# [PostgresWriter → Row 를 멱등 bulk UPSERT]
#   - (table, conflict_cols, 컬럼셋) 동일한 Row 끼리 묶어 그룹별 executemany 한다.
#   -  타겟이 여러 개여도(다른 테이블/충돌키) 그룹핑이 자연히 분리하므로 writer 는 손댈 게 없다.
# ===============================================
from __future__ import annotations

import os
from collections import defaultdict

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

from .ir import Row

# ===============================================
# [postgres bulk UPSERT DAO]
# ===============================================
class PostgresWriter:

    def __init__(self) -> None:
        self._conn = psycopg.connect(os.environ["PLATFORM_PG_DSN"], autocommit=False)

    def _stmt(self, table: str, conflict: list[str], cols: tuple[str, ...]):
        # "schema.table" → "schema"."table" 안전 인용. 컬럼명도 Identifier.
        upd = [c for c in cols if c not in conflict]
        action = (
            sql.SQL("DO UPDATE SET {}").format(
                sql.SQL(", ").join(
                    sql.SQL("{0} = EXCLUDED.{0}").format(sql.Identifier(c)) for c in upd
                )
            )
            if upd
            else sql.SQL("DO NOTHING")  # 모든 컬럼이 키면 갱신할 게 없음
        )
        return sql.SQL(
            "INSERT INTO {t} ({c}) VALUES ({v}) ON CONFLICT ({k}) {a}"
        ).format(
            t=sql.Identifier(*table.split(".")),
            c=sql.SQL(", ").join(map(sql.Identifier, cols)),
            v=sql.SQL(", ").join(map(sql.Placeholder, cols)),  # %(col)s
            k=sql.SQL(", ").join(map(sql.Identifier, conflict)),
            a=action,
        )

    def write(self, payloads: list[Row]) -> None:
        groups: dict[tuple, list[dict]] = defaultdict(list)
        for r in payloads:
            if not r.row:
                continue  # 빈 payload 는 적재할 게 없음
            if not r.conflict_cols:
                raise ValueError(f"{r.table}: conflict_cols 미설정 → 멱등 UPSERT 불가")
            # dict 값은 jsonb 어댑팅(방어) — psycopg 가 dict 를 자동 변환하지 않으므로
            # Jsonb 로 감싼다. 그 외 값은 그대로(스칼라/datetime 등).
            row = {k: Jsonb(v) if isinstance(v, dict) else v for k, v in r.row.items()}
            groups[(r.table, tuple(r.conflict_cols), tuple(r.row))].append(row)
        if not groups:
            return
        try:
            with self._conn.cursor() as cur:
                for (table, conflict, cols), rows in groups.items():
                    cur.executemany(self._stmt(table, list(conflict), cols), rows)
            self._conn.commit()  # 배치 전체 1커밋
        except Exception:
            self._conn.rollback()
            raise

    def close(self) -> None:
        self._conn.close()
