# =================================================================
# qm.qc_result Graph 전처리 → QCResult 노드와 차원 노드, 관계를 구성한다.
#
#   - 필드 표준화는 Mapper에서 처리한다.
#   - 이 모듈은 노드와 관계 구성만 담당한다.
#   - 배치 로더와 동일한 노드 키와 속성명을 유지한다.
#   - timestamp는 Neo4j 날짜 타입에 맞게 변환한다.
#   - QCResult는 배치와 1:1이라 batch_id(= id)를 키로 쓴다.
#   - LabTestResult 관계는 qm_lab_result에서 만든다.
# =================================================================
from __future__ import annotations

from ...core.models import CDMEnvelope, StoreTarget
from ...core.consumer._tz import kst_off
from ...core.consumer._val import _split, _v
from ...core.consumer.preprocess import prep
from ..ir import Edge, GraphUpsert, Node


@prep("qm.qc_result", "GRAPH_DB")
def _graph(env: CDMEnvelope, t: StoreTarget) -> GraphUpsert:
    """QCResult와 Batch/DefectType 노드 및 관계를 구성한다."""
    d = env.data
    bid = _v(d.get("id"))

    # QCResult 식별자가 없으면 entity_key를 사용한다.
    if bid is None:
        return GraphUpsert(nodes=[Node(t.table_or_label, "entity_key", env.entity_key, dict(d))])

    nodes = [
        Node(t.table_or_label, "batch_id", bid, {
            "qc_ts":        kst_off(d.get("qc_ts")),
            "unit_id":      d.get("unit_id"),
            "qc_target":    d.get("qc_target"),
            "qc_score":     d.get("qc_score"),
            "qc_deviation": d.get("qc_deviation"),
            "qc_pass":      d.get("qc_pass"),
            "defect_list":  d.get("defect_list"),
        }),
        Node("Batch", "batch_id", bid, {}),
    ]
    edges = [Edge(("Batch", "batch_id", bid), "HAS_QC_RESULT", (t.table_or_label, "batch_id", bid))]

    # defect_list의 코드마다 DefectType 노드를 만든다.
    for code in _split(d.get("defect_list")):
        nodes.append(Node("DefectType", "defect_code", code, {}))
        edges.append(Edge((t.table_or_label, "batch_id", bid), "HAS_DEFECT", ("DefectType", "defect_code", code)))
    return GraphUpsert(nodes=nodes, edges=edges)
