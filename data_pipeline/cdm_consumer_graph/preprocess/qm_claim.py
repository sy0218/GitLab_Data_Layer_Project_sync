# =================================================================
# qm.claim Graph 전처리 → Claim 노드와 차원 노드, 관계를 구성한다.
#
#   - 필드 표준화는 Mapper에서 처리한다.
#   - 이 모듈은 노드와 관계 구성만 담당한다.
#   - 배치 로더와 동일한 노드 키와 속성명을 유지한다.
#   - timestamp는 Neo4j 날짜 타입에 맞게 변환한다.
# =================================================================
from __future__ import annotations

from ...core.models import CDMEnvelope, StoreTarget
from ...core.consumer._tz import kst_off
from ...core.consumer._val import _v
from ...core.consumer.preprocess import prep
from ..ir import Edge, GraphUpsert, Node


@prep("qm.claim", "GRAPH_DB")
def _graph(env: CDMEnvelope, t: StoreTarget) -> GraphUpsert:
    """Claim과 Batch/ClaimType/Customer/Product 노드 및 관계를 구성한다."""
    d = env.data
    cid = _v(d.get("id"))

    # Claim 식별자가 없으면 entity_key를 사용한다.
    if cid is None:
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

    # 값이 없는 차원 노드와 관계는 생략한다.
    claim_ref = (t.table_or_label, "claim_id", cid)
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
