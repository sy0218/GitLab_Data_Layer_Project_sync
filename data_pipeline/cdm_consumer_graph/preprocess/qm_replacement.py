"""qm.replacement 그래프 칸.

레거시 graphdb_loader(R25~R29)를 단건 stateless 로 이식한다.
⛔ 제외: R30 (Batch)-[:DURING_REPLACEMENT]->(RH) — 교체 구간 [start_ts, end_ts) 안의
모든 배치를 찾는 시간범위 조인이라 단건으로는 불가.
"""
from __future__ import annotations

from ...core.models import CDMEnvelope, StoreTarget
from ...core.consumer._tz import kst_off
from ...core.consumer._val import _v
from ...core.consumer.preprocess import prep
from ..ir import Edge, GraphUpsert, Node


@prep("qm.replacement", "GRAPH_DB")
def _graph(env: CDMEnvelope, t: StoreTarget) -> GraphUpsert:
    """칸: ReplacementHistory(키=replacement_id) + Equipment/Component/ComponentType/Batch 차원.

    레거시 R25 ON_EQUIPMENT, R26 LIFECYCLE_OF(→Component), R27 (Component)-[:OF_TYPE]->
    (ComponentType), R28 FIRST_BATCH, R29 LAST_BATCH 이식. FK 결측 노드/엣지는 생략.
    """
    d = env.data
    rid = _v(d.get("id"))  # CDM 표준 이름 (raw replacement_id → id)
    if rid is None:  # id 가 RH 의 키 → 없으면 entity_key 멱등 노드로 폴백
        return GraphUpsert(nodes=[Node(t.table_or_label, "entity_key", env.entity_key, dict(d))])

    eqid = _v(d.get("equipment_id"))
    cid = _v(d.get("component_id"))
    ctype = _v(d.get("component_type"))
    b_first = _v(d.get("batch_id_first"))
    b_last = _v(d.get("batch_id_last"))

    nodes = [
        Node(t.table_or_label, "replacement_id", rid, {
            "equipment_id":   d.get("equipment_id"),
            "component_id":   d.get("component_id"),
            "component_type": d.get("component_type"),
            "start_ts":       kst_off(d.get("start_ts")),
            "end_ts":         kst_off(d.get("end_ts")),
            "reason_code":    d.get("reason_code"),
            "batch_id_first": d.get("batch_id_first"),
            "batch_id_last":  d.get("batch_id_last"),
            "comment":        d.get("comment"),
        }),
    ]
    src = (t.table_or_label, "replacement_id", rid)
    edges = []
    if eqid is not None:
        nodes.append(Node("Equipment", "equipment_id", eqid, {}))
        edges.append(Edge(src, "ON_EQUIPMENT", ("Equipment", "equipment_id", eqid)))
    if cid is not None:
        nodes.append(Node("Component", "component_id", cid, {"component_type": d.get("component_type")}))
        edges.append(Edge(src, "LIFECYCLE_OF", ("Component", "component_id", cid)))
        if ctype is not None:
            nodes.append(Node("ComponentType", "component_type", ctype, {}))
            edges.append(Edge(("Component", "component_id", cid), "OF_TYPE", ("ComponentType", "component_type", ctype)))
    if b_first is not None:
        nodes.append(Node("Batch", "batch_id", b_first, {}))
        edges.append(Edge(src, "FIRST_BATCH", ("Batch", "batch_id", b_first)))
    if b_last is not None:
        nodes.append(Node("Batch", "batch_id", b_last, {}))
        edges.append(Edge(src, "LAST_BATCH", ("Batch", "batch_id", b_last)))
    return GraphUpsert(nodes=nodes, edges=edges)
