# ==============================================
# [RDB 적재 IR]
#   - 전처리 칸의 출력이자 writer 의 입력
#   - DB에 저장하기 직전의 공통 데이터 형식
#
# [Why 이렇게 구현?]
#   - 핵심은 PostgreSQL → MySQL로 바꿔도 전처리기는 수정할 필요가 없다.
# ---------------------------------------------
# 전처리기
#     ↓
# Row(
#     table="users",
#     conflict_cols=["user_id"],
#     row={...}
# )
#     ↓
# Writer
#     ↓
# PostgreSQL SQL 생성
# MySQL SQL 생성
# SQLite SQL 생성
# ---------------------------------------------
# ==============================================
from __future__ import annotations

from dataclasses import dataclass

# UPSERT 1행. table 에 conflict_cols 충돌키로 멱등 적재
@dataclass
class Row:
    table: str
    conflict_cols: list[str]
    row: dict
