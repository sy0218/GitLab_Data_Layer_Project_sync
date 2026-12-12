# =================================================================
# qm.batch Graph 전처리 → Batch 노드와 차원 노드, 관계를 구성한다.
#
#   - 필드 표준화는 Mapper에서 처리한다.
#   - 이 모듈은 노드와 관계 구성만 담당한다.
#   - 배치 로더와 동일한 노드 키와 속성명을 유지한다.
#   - timestamp는 Neo4j 날짜 타입에 맞게 변환한다.
# =================================================================
from __future__ import annotations

import pandas as pd

from ...core.models import CDMEnvelope, StoreTarget
from ...core.consumer._tz import kst_off
from ...core.consumer._val import _v
from ...core.consumer.preprocess import prep
from ..ir import Edge, GraphUpsert, Node


@prep("qm.batch", "GRAPH_DB")
def _graph(env: CDMEnvelope, t: StoreTarget) -> GraphUpsert:
    """Batch와 Unit/WorkShift/CalendarWeek 노드 및 관계를 구성한다."""
    d = env.data
    bid = _v(d.get("id"))

    # Batch 식별자가 없으면 entity_key를 사용한다.
    if bid is None:
        return GraphUpsert(nodes=[Node(t.table_or_label, "entity_key", env.entity_key, dict(d))])

    shift_code = d.get("shift")

    # batch_start에서 ISO 연도와 주차를 추출한다.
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