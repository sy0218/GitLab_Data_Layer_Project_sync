"""qm.event 그래프 칸.

레거시 graphdb_loader(R11/R12/R13/R45/R46/R47)를 단건 stateless 로 이식한다.
⛔ 제외: R14 DURING_STEP_RUN(ts↔StepRun 시간범위 조인), R24 RELATED_TO_LOOP(EventType↔
ControlLoop 조회), R15 RELEVANT_TO_STEP, R44 USED_RAW_LOT(효력 구간 SQL 집계) — 전부
다른 엔티티/여러 row 가 있어야 만들 수 있어 단건으로는 불가.
"""
from __future__ import annotations

import re

from ...core.models import CDMEnvelope, StoreTarget
from ...core.consumer._tz import kst_off
from ...core.consumer._val import _v
from ...core.consumer.preprocess import prep
from ..ir import Edge, GraphUpsert, Node

# 원료 lot/supplier 는 이벤트 message 안에만 있다 — 레거시 배치 로더가 쓰던 것과
# 동일 정규식으로 자기 row 에서 파싱(단건 stateless). R45/R46/R47 용.
_RAW_LOT = re.compile(r"\b(LOT-RM-[A-Za-z0-9-]+)\b")
_SUPPLIER = re.compile(r"\bsupplier=([A-Za-z0-9_-]+)\b", re.IGNORECASE)


@prep("qm.event", "GRAPH_DB")
def _graph(env: CDMEnvelope, t: StoreTarget) -> GraphUpsert:
    """칸: Event(키=event_id) + Batch/EventType/Equipment/RawMaterialLot/Supplier 차원.

    레거시 R11 (Batch)-[:HAS_EVENT]->(Event), R12 (Event)-[:OF_TYPE]->(EventType),
    R13 (Event)-[:OCCURRED_ON]->(Equipment), R45/R46/R47 원료 lot/supplier 관계 이식.
    차원 FK 가 결측이면 해당 노드/엣지는 생략.

    타입 표준화(set_delta float / severity 코드사전)는 mapper 의 YAML(fields)이 이미
    끝냈다 — env.data 의 event_id 는 CDM 이름 id 로 도착한다. message 정규식 파싱은
    구조 변환이라 칸에 남는다.
    """
    d = env.data
    eid = _v(d.get("id"))  # CDM 표준 이름 (raw event_id → id)
    if eid is None:  # id 가 Event 의 키 → 없으면 entity_key 멱등 노드로 폴백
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
    event_ref = (t.table_or_label, "event_id", eid)  # 엣지 끝점(방향은 관계마다 다름)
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

    # R45/R46/R47 — 이벤트 자기 message 에서 원료 lot/supplier 파싱(단건 stateless).
    msg = d.get("message") or ""
    m_lot = _RAW_LOT.search(msg)
    m_sup = _SUPPLIER.search(msg)
    raw_lot = m_lot.group(1) if m_lot else None
    supplier = m_sup.group(1).upper() if m_sup else None  # 배치 로더가 supplier 를 upper()
    if raw_lot is not None:  # R46 Event-ABOUT_RAW_LOT->RawMaterialLot
        nodes.append(Node("RawMaterialLot", "raw_lot_id", raw_lot, {"supplier_id": supplier} if supplier else {}))
        edges.append(Edge(event_ref, "ABOUT_RAW_LOT", ("RawMaterialLot", "raw_lot_id", raw_lot)))
    if supplier is not None:  # R47 Event-ABOUT_SUPPLIER->Supplier
        nodes.append(Node("Supplier", "supplier_id", supplier, {}))
        edges.append(Edge(event_ref, "ABOUT_SUPPLIER", ("Supplier", "supplier_id", supplier)))
    if raw_lot is not None and supplier is not None:  # R45 RawMaterialLot-SUPPLIED_BY->Supplier
        edges.append(Edge(("RawMaterialLot", "raw_lot_id", raw_lot), "SUPPLIED_BY", ("Supplier", "supplier_id", supplier)))

    return GraphUpsert(nodes=nodes, edges=edges)
