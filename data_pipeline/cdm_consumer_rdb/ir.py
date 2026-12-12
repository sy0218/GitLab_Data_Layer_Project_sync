# =============================================================
# RDB 적재 IR (Intermediate Representation)
#   - 전처리 결과와 DB Writer 사이의 공통 데이터 형식
#   - DB 종류와 무관하게 동일한 Row 구조를 사용한다
#
# 전처리기 → Row 생성 → Writer → DB별 UPSERT 실행
# =============================================================
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Row:
    """RDB에 적재할 데이터와 UPSERT 충돌 키를 정의한다."""
    table: str
    conflict_cols: list[str]
    row: dict