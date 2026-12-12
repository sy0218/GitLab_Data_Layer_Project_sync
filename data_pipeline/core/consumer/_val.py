"""Consumer 공통 값 정규화 헬퍼.

전처리 함수에서 공통으로 사용하는 결측값 처리 및 코드 리스트 분해를 제공한다.
엔티티별 데이터 매핑 로직은 각 전처리 모듈에서 관리한다.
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
