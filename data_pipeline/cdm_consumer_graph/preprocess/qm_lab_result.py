"""qm.lab_result 그래프 칸.

레거시 graphdb_loader(R33~R37)를 단건 stateless 로 이식한다 — 5개 엣지 전부
자기 row 필드에서 도출되므로 완전 이식. lab_sample_id 는 batch_id|sample_id 복합키,
graph 의 equipment 는 instrument_id 를 키로 쓴다(레거시 r.equipment_id = row.instrument_id).
"""
from __future__ import annotations

from ...core.models import CDMEnvelope, StoreTarget
from ...core.consumer._tz import kst_off
from ...core.consumer._val import _v
from ...core.consumer.preprocess import prep
from ..ir import Edge, GraphUpsert, Node


@prep("qm.lab_result", "GRAPH_DB")
def _graph(env: CDMEnvelope, t: StoreTarget) -> GraphUpsert:
    """칸: LabTestResult(키=lab_result_id) + LabSample/Batch/TestItem/Equipment/QCResult 차원.

    레거시 R33 (Batch)-[:HAS_LAB_SAMPLE]->(LabSample), R34 HAS_TEST_RESULT, R35 FOR_TEST_ITEM,
    R36 MEASURED_ON(instrument→equipment), R37 (QCResult{batch_id})-[:AGGREGATED_FROM]->
    (LabTestResult) 이식. AGGREGATED_FROM 은 자기 batch_id 로 QCResult 를 가리켜 단건 도출 가능.

    이 칸이 하던 instrument_id→equipment_id rename 은 YAML(fields)로 승격됐다 —
    env.data 는 CDM 이름(id/equipment_id/uom)으로 도착하고, result_value 도 이미 float.
    """
    d = env.data
    lrid = _v(d.get("id"))  # CDM 표준 이름 (raw lab_result_id → id)
    if lrid is None:  # id 가 키 → 없으면 entity_key 멱등 노드로 폴백
        return GraphUpsert(nodes=[Node(t.table_or_label, "entity_key", env.entity_key, dict(d))])

    bid = _v(d.get("batch_id"))
    sample_id = _v(d.get("sample_id"))
    test_item = _v(d.get("test_item_code"))
    instrument = _v(d.get("equipment_id"))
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
            "result_unit":    d.get("uom"),  # 그래프 프로퍼티는 배치 로더 동등성 때문에 레거시 이름 유지
        }),
    ]
    result_ref = (t.table_or_label, "lab_result_id", lrid)  # 엣지 끝점(방향은 관계마다 다름)
    edges = []
    if lab_sample_id is not None:  # LabSample 차원 + R33/R34 (lab_sample_id 가 있으면 bid 도 있다)
        nodes.append(Node("LabSample", "lab_sample_id", lab_sample_id, {"batch_id": bid, "sample_id": sample_id}))
        edges.append(Edge(("LabSample", "lab_sample_id", lab_sample_id), "HAS_TEST_RESULT", result_ref))
        nodes.append(Node("Batch", "batch_id", bid, {}))
        edges.append(Edge(("Batch", "batch_id", bid), "HAS_LAB_SAMPLE", ("LabSample", "lab_sample_id", lab_sample_id)))
    if test_item is not None:  # R35
        nodes.append(Node("TestItem", "test_item_code", test_item, {}))
        edges.append(Edge(result_ref, "FOR_TEST_ITEM", ("TestItem", "test_item_code", test_item)))
    if instrument is not None:  # R36
        nodes.append(Node("Equipment", "equipment_id", instrument, {}))
        edges.append(Edge(result_ref, "MEASURED_ON", ("Equipment", "equipment_id", instrument)))
    if bid is not None:  # R37 — QCResult 는 batch_id 키 (qc_result 칸과 동일)
        nodes.append(Node("QCResult", "batch_id", bid, {}))
        edges.append(Edge(("QCResult", "batch_id", bid), "AGGREGATED_FROM", result_ref))
    return GraphUpsert(nodes=nodes, edges=edges)
