# ===============================================================================
# [PostgreSQL Writer → 멱등 Bulk UPSERT]
#   - 동일 테이블 / 충돌 키 / 컬럼 구조의 Row를 그룹화해 일괄 적재한다.
#   - 여러 테이블과 충돌 키도 자동으로 그룹을 분리해 처리한다.
# ===============================================================================
from __future__ import annotations

import os
from collections import defaultdict

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

from .ir import Row


class PostgresWriter:

    def __init__(self) -> None:
        self._conn = psycopg.connect(os.environ["PLATFORM_PG_DSN"], autocommit=False)

    def _stmt(self, table: str, conflict: list[str], cols: tuple[str, ...]):
        # 테이블 및 컬럼명을 안전하게 인용해 UPSERT SQL을 생성한다.
        upd = [c for c in cols if c not in conflict]
        action = (
            sql.SQL("DO UPDATE SET {}").format(
                sql.SQL(", ").join(
                    sql.SQL("{0} = EXCLUDED.{0}").format(sql.Identifier(c)) for c in upd
                )
            )
            if upd
            else sql.SQL("DO NOTHING")  # 갱신할 컬럼이 없으면 중복 데이터 무시
        )
        return sql.SQL(
            "INSERT INTO {t} ({c}) VALUES ({v}) ON CONFLICT ({k}) {a}"
        ).format(
            t=sql.Identifier(*table.split(".")),
            c=sql.SQL(", ").join(map(sql.Identifier, cols)),
            v=sql.SQL(", ").join(map(sql.Placeholder, cols)),
            k=sql.SQL(", ").join(map(sql.Identifier, conflict)),
            a=action,
        )

    def write(self, payloads: list[Row]) -> None:
        # 테이블 / 충돌 키 / 컬럼 구조별로 Row 그룹화
        groups: dict[tuple, list[dict]] = defaultdict(list)

        for r in payloads:
            if not r.row:
                continue  # 빈 Row 제외

            if not r.conflict_cols:
                raise ValueError(f"{r.table}: conflict_cols 미설정 → 멱등 UPSERT 불가")

            # dict 값은 PostgreSQL JSONB 타입으로 변환
            row = {k: Jsonb(v) if isinstance(v, dict) else v for k, v in r.row.items()}
            groups[(r.table, tuple(r.conflict_cols), tuple(r.row))].append(row)

        if not groups:
            return

        try:
            with self._conn.cursor() as cur:
                for (table, conflict, cols), rows in groups.items():
                    cur.executemany(self._stmt(table, list(conflict), cols), rows)

            self._conn.commit()  # 전체 배치 1회 커밋

        except Exception:
            self._conn.rollback()  # 배치 실패 시 전체 롤백
            raise

    def close(self) -> None:
        self._conn.close()
