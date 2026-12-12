# =================================================================
# qm.event Graph 전처리 → Event 노드와 차원 노드, 관계를 구성한다.
#
#   - 필드 표준화는 Mapper에서 처리한다.
#   - 이 모듈은 노드와 관계 구성만 담당한다.
#   - 배치 로더와 동일한 노드 키와 속성명을 유지한다.
#   - timestamp는 Neo4j 날짜 타입에 맞게 변환한다.
#   - StepRun / ControlLoop 등 여러 Row 조인이 필요한 관계는 만들지 않는다.
# =================================================================
from __future__ import annotations

import re

from ...core.models import CDMEnvelope, StoreTarget
from ...core.consumer._tz import kst_off
from ...core.consumer._val import _v
from ...core.consumer.preprocess import prep
from ..ir import Edge, GraphUpsert, Node

# 원료 lot / supplier는 message 안에만 있어 정규식으로 추출한다 (배치 로더와 같은 패턴).
_RAW_LOT = re.compile(r"\b(LOT-RM-[A-Za-z0-9-]+)\b")
_SUPPLIER = re.compile(r"\bsupplier=([A-Za-z0-9_-]+)\b", re.IGNORECASE)


@prep("qm.event", "GRAPH_DB")
def _graph(env: CDMEnvelope, t: StoreTarget) -> GraphUpsert:
    """Event와 Batch/EventType/Equipment/RawMaterialLot/Supplier 노드 및 관계를 구성한다."""
    d = env.data
    eid = _v(d.get("id"))

    # Event 식별자가 없으면 entity_key를 사용한다.
    if eid is None:
        return GraphUpsert(nodes=[Node(t.table_or_label, "entity_key", env.entity_key, dict(d))])

    bid = _v(d.get("batch_id"))
    etype = _v(d.get("event_type"))
    eqid = _v(d.get("equipment_id"))

    nodes = [
        Node(t.table_or_label, "event_id", eid, {
            "batch_id":     d.get("batch_id"),
            "ts":           kst_off(d.get("ts")),
            "unit_id":      d.get("unit_id"),
            "equipment_id": d.get("equipment_id"),
            "event_type":   d.get("event_type"),
            "severity":     d.get("severity"),
            "message":      d.get("message"),
            "set_delta":    d.get("set_delta"),
        }),
    ]

    # 값이 없는 차원 노드와 관계는 생략한다.
    event_ref = (t.table_or_label, "event_id", eid)
    edges = []
    if bid is not None:
        nodes.append(Node("Batch", "batch_id", bid, {}))
        edges.append(Edge(("Batch", "batch_id", bid), "HAS_EVENT", event_ref))
    if etype is not None:
        nodes.append(Node("EventType", "event_type", etype, {}))
        edges.append(Edge(event_ref, "OF_TYPE", ("EventType", "event_type", etype)))
    if eqid is not None:
        nodes.append(Node("Equipment", "equipment_id", eqid, {}))
        edges.append(Edge(event_ref, "OCCURRED_ON", ("Equipment", "equipment_id", eqid)))

    # message에서 원료 lot / supplier를 추출한다 (supplier는 배치 로더와 맞춰 대문자).
    msg = d.get("message") or ""
    m_lot = _RAW_LOT.search(msg)
    m_sup = _SUPPLIER.search(msg)
    raw_lot = m_lot.group(1) if m_lot else None
    supplier = m_sup.group(1).upper() if m_sup else None
    if raw_lot is not None:
        nodes.append(Node("RawMaterialLot", "raw_lot_id", raw_lot, {"supplier_id": supplier} if supplier else {}))
        edges.append(Edge(event_ref, "ABOUT_RAW_LOT", ("RawMaterialLot", "raw_lot_id", raw_lot)))
    if supplier is not None:
        nodes.append(Node("Supplier", "supplier_id", supplier, {}))
        edges.append(Edge(event_ref, "ABOUT_SUPPLIER", ("Supplier", "supplier_id", supplier)))
    if raw_lot is not None and supplier is not None:
        edges.append(Edge(("RawMaterialLot", "raw_lot_id", raw_lot), "SUPPLIED_BY", ("Supplier", "supplier_id", supplier)))

    return GraphUpsert(nodes=nodes, edges=edges)
