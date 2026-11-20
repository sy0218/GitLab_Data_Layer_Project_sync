"""전처리 칸 공용 값 정규화 헬퍼(전 컨슈머 공유) — 결측 가드 / 코드 리스트 분해.

칸(엔티티)마다 복붙돼 있던 동일 구현을 한 벌로 모은다 — _tz.py(kst_dt/kst_off)와 같은
성격의 예외다. 매핑 로직(어떤 컬럼을 어떤 노드/엣지로 만들지)은 여전히 칸 안에만 둔다.
"""
from __future__ import annotations

import pandas as pd


def _v(value):
    """결측(None/NaN/빈문자열) → None. 노드 키·엣지 끝점 가드용(타입은 보존)."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    if isinstance(value, str) and not value.strip():
        return None
    return value


# _to_float 은 CDM 표준화 이관(2026-08)으로 제거 — 수치 캐스팅은 mapper 의
# YAML(type: float) 선언이 담당한다(data_layer_mappers/transform.py).


def _split(value):
    """콤마 구분 코드 문자열 → 코드 리스트(공백/'nan' 제거). 레거시 split_codes 대응."""
    if value is None:
        return []
    codes = (c.strip() for c in str(value).split(","))
    return [c for c in codes if c and c.lower() != "nan"]
