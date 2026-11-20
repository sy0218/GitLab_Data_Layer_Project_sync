"""웨어하우스 적재 IR — 전처리 칸의 출력이자 writer 의 입력.

칸의 출력을 이 한 모양으로 고정한다 → writer 가 엔티티를 몰라도 generic 하게 적재한다.
특정 포맷 문법이 없어 Iceberg 외 다른 웨어하우스 writer 도 같은 Row 를 받는다.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Row:
    """적재 1행. table("namespace.table")에 conflict_cols 멱등 키로 upsert
    (conflict_cols 비면 append — at-least-once 재처리 시 중복 가능하니 지정 권장)."""
    table: str
    conflict_cols: list[str]
    row: dict
