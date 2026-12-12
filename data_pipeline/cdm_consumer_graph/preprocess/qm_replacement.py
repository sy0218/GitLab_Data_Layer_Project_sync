# =================================================================
# qm.replacement Graph 전처리 → ReplacementHistory 노드와 차원 노드, 관계를 구성한다.
#
#   - 필드 표준화는 Mapper에서 처리한다.
#   - 이 모듈은 노드와 관계 구성만 담당한다.
#   - 배치 로더와 동일한 노드 키와 속성명을 유지한다.
#   - timestamp는 Neo4j 날짜 타입에 맞게 변환한다.
#   - 교체 구간 안의 배치를 찾는 관계는 시간 범위 조인이 필요해 만들지 않는다.
# =================================================================
from __future__ import annotations

from ...core.models import CDMEnvelope, StoreTarget
from ...core.consumer._tz import kst_off
from ...core.consumer._val import _v
from ...core.consumer.preprocess import prep
from ..ir import Edge, GraphUpsert, Node


@prep("qm.replacement", "GRAPH_DB")
def _graph(env: CDMEnvelope, t: StoreTarget) -> GraphUpsert:
    """ReplacementHistory와 Equipment/Component/ComponentType/Batch 노드 및 관계를 구성한다."""
    d = env.data
    rid = _v(d.get("id"))

    # ReplacementHistory 식별자가 없으면 entity_key를 사용한다.
    if rid is None:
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

    # 값이 없는 차원 노드와 관계는 생략한다.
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
