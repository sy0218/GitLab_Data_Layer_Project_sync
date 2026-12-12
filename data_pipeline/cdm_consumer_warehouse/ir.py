# ===============================================
# 레이크하우스 적재 데이터 구조
#   - 전처리 결과를 Row로 통일한다.
#   - Writer는 Row를 입력받아 테이블에 적재한다.
# ===============================================

from __future__ import annotations
from dataclasses import dataclass


@dataclass
class Row:
    """적재할 데이터 1행.

    - table: 대상 테이블
    - conflict_cols: 중복 방지 기준 컬럼 (없으면 append)
    - row: 실제 적재 데이터
    """
    table: str
    conflict_cols: list[str]
    row: dict