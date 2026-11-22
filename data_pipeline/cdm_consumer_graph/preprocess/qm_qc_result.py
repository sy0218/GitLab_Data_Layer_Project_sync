"""qm.qc_result 그래프 칸.

레거시 graphdb_loader(R31/R32)를 단건 stateless 로 이식한다 — 자기 row 필드만으로
도출 가능한 노드/관계만 만든다(엔티티 간 조인/집계가 필요한 엣지는 제외).

타입 표준화(qc_* float / qc_pass bool)는 mapper 의 YAML(fields)이 이미 끝냈다 —
env.data 값이 곧 최종 타입이라 칸의 _to_float/_to_bool 캐스팅은 제거됐다.
qc_result 의 PK 는 CDM 이름 id 다(값 = 배치 번호, 배치와 1:1). 그래프 키 프로퍼티는
배치 로더 동등성 때문에 레거시 이름 batch_id 를 유지한다.
"""
from __future__ import annotations

from ...core.models import CDMEnvelope, StoreTarget
from ...core.consumer._tz import kst_off
from ...core.consumer._val import _split, _v
from ...core.consumer.preprocess import prep
from ..ir import Edge, GraphUpsert, Node


@prep("qm.qc_result", "GRAPH_DB")
def _graph(env: CDMEnvelope, t: StoreTarget) -> GraphUpsert:
    """칸: QCResult(키=batch_id) + Batch/DefectType 차원 + HAS_QC_RESULT/HAS_DEFECT.

    레거시 R31 (Batch)-[:HAS_QC_RESULT]->(QCResult), R32 (QCResult)-[:HAS_DEFECT]->(DefectType)
    이식. defect_list 콤마 분해 → DefectType 펼침. ⛔ AGGREGATED_FROM(↔LabTestResult)은
    엔티티 간 조인이라 lab_result 칸에서 만든다(여기선 제외).
    """
    d = env.data
    bid = _v(d.get("id"))  # CDM 표준 이름 (raw batch_id → id, 배치와 1:1 자기 번호)
    if bid is None:  # id 가 QCResult 의 키 → 없으면 entity_key 멱등 노드로 폴백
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
        Node("Batch", "batch_id", bid, {}),  # 참조 차원
    ]
    edges = [Edge(("Batch", "batch_id", bid), "HAS_QC_RESULT", (t.table_or_label, "batch_id", bid))]
    for code in _split(d.get("defect_list")):
        nodes.append(Node("DefectType", "defect_code", code, {}))
        edges.append(Edge((t.table_or_label, "batch_id", bid), "HAS_DEFECT", ("DefectType", "defect_code", code)))
    return GraphUpsert(nodes=nodes, edges=edges)
