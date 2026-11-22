"""qm.claim 그래프 칸.

레거시 graphdb_loader(R38~R41)를 단건 stateless 로 이식한다 — 4개 엣지 전부
자기 row 필드에서 도출되므로 완전 이식.
"""
from __future__ import annotations

from ...core.models import CDMEnvelope, StoreTarget
from ...core.consumer._tz import kst_off
from ...core.consumer._val import _v
from ...core.consumer.preprocess import prep
from ..ir import Edge, GraphUpsert, Node


@prep("qm.claim", "GRAPH_DB")
def _graph(env: CDMEnvelope, t: StoreTarget) -> GraphUpsert:
    """칸: Claim(키=claim_id) + Batch/ClaimType/Customer/Product 차원.

    레거시 R38 (Batch)-[:HAS_CLAIM]->(Claim), R39 OF_TYPE, R40 FROM_CUSTOMER,
    R41 FOR_PRODUCT 이식. FK 결측 노드/엣지는 생략.
    """
    d = env.data
    cid = _v(d.get("id"))  # CDM 표준 이름 (raw claim_id → id)
    if cid is None:  # id 가 키 → 없으면 entity_key 멱등 노드로 폴백
        return GraphUpsert(nodes=[Node(t.table_or_label, "entity_key", env.entity_key, dict(d))])

    bid = _v(d.get("batch_id"))
    ctype = _v(d.get("claim_type"))
    cust = _v(d.get("customer_id"))
    prod = _v(d.get("product_code"))

    nodes = [
        Node(t.table_or_label, "claim_id", cid, {
            "batch_id":     d.get("batch_id"),
            "claim_date":   kst_off(d.get("claim_date")),
            "customer_id":  d.get("customer_id"),
            "product_code": d.get("product_code"),
            "claim_type":   d.get("claim_type"),
            "severity":     d.get("severity"),
            "description":  d.get("description"),
        }),
    ]
    claim_ref = (t.table_or_label, "claim_id", cid)  # 엣지 끝점(방향은 관계마다 다름)
    edges = []
    if bid is not None:
        nodes.append(Node("Batch", "batch_id", bid, {}))
        edges.append(Edge(("Batch", "batch_id", bid), "HAS_CLAIM", claim_ref))
    if ctype is not None:
        nodes.append(Node("ClaimType", "claim_type", ctype, {}))
        edges.append(Edge(claim_ref, "OF_TYPE", ("ClaimType", "claim_type", ctype)))
    if cust is not None:
        nodes.append(Node("Customer", "customer_id", cust, {}))
        edges.append(Edge(claim_ref, "FROM_CUSTOMER", ("Customer", "customer_id", cust)))
    if prod is not None:
        nodes.append(Node("Product", "product_code", prod, {}))
        edges.append(Edge(claim_ref, "FOR_PRODUCT", ("Product", "product_code", prod)))
    return GraphUpsert(nodes=nodes, edges=edges)
