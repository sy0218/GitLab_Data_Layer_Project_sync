"""qm.batch 그래프 칸 — Batch 노드 + 차원노드 + 관계.

목적지(label)는 target(YAML)에서 받고, 구조 변환(노드/엣지 조립·주차 파생)만 여기서
책임진다. 이름/타입/날짜/코드값 표준화는 mapper 의 YAML(fields) 선언이 이미 끝냈다 —
env.data 는 CDM 표준형(id / shift=DAY... / 시각=ISO+09:00 문자열)으로 도착한다.
그래프 노드 timestamp 는 배치 로더와의 `=`/인덱스 매칭을 위해 fixed-offset datetime
으로 앉혀야 하므로(ISO 문자열 그대로는 temporal 타입이 아님) kst_off 재파싱은 남는다.
노드 키/프로퍼티 이름은 배치 로더(load_graph_from_pg)와의 동등성 때문에 레거시
이름(batch_id/shift_code)을 유지한다 — 바뀐 건 소스 필드명뿐이다.
"""
from __future__ import annotations

import pandas as pd

from ...core.models import CDMEnvelope, StoreTarget
from ...core.consumer._tz import kst_off
from ...core.consumer._val import _v
from ...core.consumer.preprocess import prep
from ..ir import Edge, GraphUpsert, Node


@prep("qm.batch", "GRAPH_DB")
def _graph(env: CDMEnvelope, t: StoreTarget) -> GraphUpsert:
    """칸: Batch 노드 + 차원노드(Unit/WorkShift/CalendarWeek) + 관계(RUN_ON/HAS_SHIFT/IN_WEEK).

    레거시 R01 RUN_ON, R02 HAS_SHIFT(WorkShift), R03 IN_WEEK 이식 — 셋 다 batch 자기
    row(unit_id/shift/batch_start)만으로 도출되는 단건 stateless 관계.
    """
    d = env.data
    bid = _v(d.get("id"))            # CDM 표준 이름 (raw batch_id → id)
    if bid is None:  # id 가 키 → 없으면 entity_key 멱등 노드로 폴백 (다른 7개 칸과 동일)
        return GraphUpsert(nodes=[Node(t.table_or_label, "entity_key", env.entity_key, dict(d))])
    shift_code = d.get("shift")      # 코드사전 정본(DAY/EVENING/NIGHT) — str() 캐스팅 불필요
    y, w, _ = pd.to_datetime(d["batch_start"]).isocalendar()
    ww = f"{int(y)}{int(w):02d}"
    return GraphUpsert(
        nodes=[
            Node(t.table_or_label, "batch_id", bid, {
                "unit_id": d.get("unit_id"),
                "shift_code": shift_code,
                "batch_start": kst_off(d.get("batch_start")),
                "batch_end": kst_off(d.get("batch_end")),
            }),
            Node("Unit", "unit_id", d.get("unit_id"), {}),
            Node("WorkShift", "shift_code", shift_code, {}),
            Node("CalendarWeek", "yyyyww", ww, {"year": int(y), "week": int(w)}),
        ],
        edges=[
            Edge((t.table_or_label, "batch_id", bid), "RUN_ON",
                 ("Unit", "unit_id", d.get("unit_id"))),
            Edge((t.table_or_label, "batch_id", bid), "HAS_SHIFT",
                 ("WorkShift", "shift_code", shift_code)),
            Edge((t.table_or_label, "batch_id", bid), "IN_WEEK",
                 ("CalendarWeek", "yyyyww", ww)),
        ],
    )
