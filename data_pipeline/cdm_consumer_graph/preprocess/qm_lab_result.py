# =================================================================
# qm.lab_result Graph 전처리 → LabTestResult 노드와 차원 노드, 관계를 구성한다.
#
#   - 필드 표준화는 Mapper에서 처리한다.
#   - 이 모듈은 노드와 관계 구성만 담당한다.
#   - 배치 로더와 동일한 노드 키와 속성명을 유지한다 (uom → result_unit).
#   - timestamp는 Neo4j 날짜 타입에 맞게 변환한다.
# =================================================================
from __future__ import annotations

from ...core.models import CDMEnvelope, StoreTarget
from ...core.consumer._tz import kst_off
from ...core.consumer._val import _v
from ...core.consumer.preprocess import prep
from ..ir import Edge, GraphUpsert, Node


@prep("qm.lab_result", "GRAPH_DB")
def _graph(env: CDMEnvelope, t: StoreTarget) -> GraphUpsert:
    """LabTestResult와 LabSample/Batch/TestItem/Equipment/QCResult 노드 및 관계를 구성한다."""
    d = env.data
    lrid = _v(d.get("id"))

    # LabTestResult 식별자가 없으면 entity_key를 사용한다.
    if lrid is None:
        return GraphUpsert(nodes=[Node(t.table_or_label, "entity_key", env.entity_key, dict(d))])

    bid = _v(d.get("batch_id"))
    sample_id = _v(d.get("sample_id"))
    test_item = _v(d.get("test_item_code"))
    instrument = _v(d.get("equipment_id"))

    # LabSample 키 = batch_id|sample_id
    lab_sample_id = f"{bid}|{sample_id}" if (bid is not None and sample_id is not None) else None

    nodes = [
        Node(t.table_or_label, "lab_result_id", lrid, {
            "batch_id":       d.get("batch_id"),
            "sample_id":      d.get("sample_id"),
            "qc_ts":          kst_off(d.get("qc_ts")),
            "test_item_code": d.get("test_item_code"),
            "method_code":    d.get("method_code"),
            "equipment_id":   d.get("equipment_id"),
            "result_value":   d.get("result_value"),
            "result_unit":    d.get("uom"),
        }),
    ]

    # 값이 없는 차원 노드와 관계는 생략한다.
    result_ref = (t.table_or_label, "lab_result_id", lrid)
    edges = []

    # lab_sample_id가 있으면 batch_id도 있다.
    if lab_sample_id is not None:
        nodes.append(Node("LabSample", "lab_sample_id", lab_sample_id, {"batch_id": bid, "sample_id": sample_id}))
        edges.append(Edge(("LabSample", "lab_sample_id", lab_sample_id), "HAS_TEST_RESULT", result_ref))
        nodes.append(Node("Batch", "batch_id", bid, {}))
        edges.append(Edge(("Batch", "batch_id", bid), "HAS_LAB_SAMPLE", ("LabSample", "lab_sample_id", lab_sample_id)))
    if test_item is not None:
        nodes.append(Node("TestItem", "test_item_code", test_item, {}))
        edges.append(Edge(result_ref, "FOR_TEST_ITEM", ("TestItem", "test_item_code", test_item)))
    if instrument is not None:
        nodes.append(Node("Equipment", "equipment_id", instrument, {}))
        edges.append(Edge(result_ref, "MEASURED_ON", ("Equipment", "equipment_id", instrument)))

    # QCResult는 batch_id가 키다 (qm_qc_result와 동일).
    if bid is not None:
        nodes.append(Node("QCResult", "batch_id", bid, {}))
        edges.append(Edge(("QCResult", "batch_id", bid), "AGGREGATED_FROM", result_ref))
    return GraphUpsert(nodes=nodes, edges=edges)
