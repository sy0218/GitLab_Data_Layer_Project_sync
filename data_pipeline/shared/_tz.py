"""전처리 칸 공용 타임존 헬퍼(전 컨슈머 공유) — KST 단일 출처(env CDM_TZ, 기본 Asia/Seoul).

타임존은 원천 데이터의 벽시계 기준이라 사실상 상수지만, 배포 유연성을 위해 env(CDM_TZ)로
덮을 수 있게 한다(기본 Asia/Seoul). ⚠️ 튜닝 값 아님 — 틀린 값은 모든 시각을 통째로
어긋나게 하니 함부로 바꾸지 말 것.

graph 노드 timestamp 는 배치 로더(load_graph_from_pg 의 datetime('...+09:00'), offset-only)와
Neo4j `=` / 인덱스 매칭을 맞추려고 **fixed-offset**(kst_off)으로 저장한다. (named-zone 은
Neo4j 가 offset-only 와 = 에서 다르게 취급해 매칭이 깨진다.) pg 적재는 named-zone(kst_dt)이면
충분하다.
"""
from __future__ import annotations

import os
from datetime import timezone
from zoneinfo import ZoneInfo

import pandas as pd

# 단일 출처 — 각 칸이 하드코딩하던 ZoneInfo("Asia/Seoul") 를 여기로 모은다. env 로 override.
KST = ZoneInfo(os.getenv("CDM_TZ") or "Asia/Seoul")


def kst_dt(value):
    """raw 타임스탬프 → KST tz-aware datetime(named-zone, 없으면 None). pg / created_at 용."""
    ts = pd.to_datetime(value, errors="coerce")
    if pd.isna(ts):
        return None
    ts = ts.tz_localize(None) if ts.tzinfo is not None else ts
    return ts.tz_localize(KST).to_pydatetime()


def kst_off(value):
    """raw 타임스탬프 → KST fixed-offset datetime(예 +09:00, 없으면 None). graph 노드용.

    배치 로더 datetime('...+09:00')(offset-only)와 = / 인덱스 매칭을 위해 named-zone 대신
    fixed-offset 으로 저장한다. 오프셋은 KST 존에서 그 순간의 실제 offset 으로 파생하므로
    존↔오프셋 drift 가 없다(모던 KST 는 항상 +09:00).
    """
    dt = kst_dt(value)
    return None if dt is None else dt.astimezone(timezone(dt.utcoffset()))
