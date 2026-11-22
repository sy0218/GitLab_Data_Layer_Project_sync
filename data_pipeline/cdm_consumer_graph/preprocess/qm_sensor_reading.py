"""qm.sensor_reading 그래프 칸 — Sensor 차원.

개별 reading 노드는 만들지 않는다 — 자기 row 필드만으로 도출되는 stateless 차원 노드
(Sensor/Equipment/SensorTag/ProcessStep/Batch)와 관계 R06/R07/R08/R43 만 만든다.
StepRun/SensorSeriesRef 집계(min/max ts·point_count)는 배치 DAG(load_graph_from_pg) 담당.
"""
from __future__ import annotations

from ...core.models import CDMEnvelope, StoreTarget
from ...core.consumer._val import _v
from ...core.consumer.preprocess import prep
from ..ir import Edge, GraphUpsert, Node


@prep("qm.sensor_reading", "GRAPH_DB")
def _graph(env: CDMEnvelope, t: StoreTarget) -> GraphUpsert:
    """칸: Sensor(키=equipment_id|sensor_tag) + Equipment/SensorTag/ProcessStep/Batch 차원.

    레거시 R07 (Sensor)-[:ON_EQUIPMENT]->(Equipment), R08 (Sensor)-[:MEASURES]->(SensorTag),
    R06 (SensorTag)-[:ALLOWED_AT_STEP]->(ProcessStep), R43 (Batch)-[:USES_EQUIPMENT]->(Equipment)
    이식 — 전부 자기 row 필드만으로 도출되는 단건 stateless. FK 결측 노드/엣지는 생략.
    firehose — dedup 지점이 없어 매 reading MERGE. 추후 최적화(공유 캐시 등) 예정.
    """
    d = env.data
    eqid = _v(d.get("equipment_id"))
    tag = _v(d.get("sensor_tag"))
    step = _v(d.get("step_code"))
    bid = _v(d.get("batch_id"))
    sensor_id = f"{eqid}|{tag}" if (eqid is not None and tag is not None) else None

    nodes = []
    edges = []
    if sensor_id is not None:
        nodes.append(Node(t.table_or_label, "sensor_id", sensor_id, {"equipment_id": eqid, "sensor_tag": tag}))
    if eqid is not None:
        nodes.append(Node("Equipment", "equipment_id", eqid, {}))
        if sensor_id is not None:  # R07
            edges.append(Edge((t.table_or_label, "sensor_id", sensor_id), "ON_EQUIPMENT", ("Equipment", "equipment_id", eqid)))
    if tag is not None:
        nodes.append(Node("SensorTag", "sensor_tag", tag, {}))
        if sensor_id is not None:  # R08
            edges.append(Edge((t.table_or_label, "sensor_id", sensor_id), "MEASURES", ("SensorTag", "sensor_tag", tag)))
    if step is not None:
        nodes.append(Node("ProcessStep", "step_code", step, {}))
        if tag is not None:  # R06
            edges.append(Edge(("SensorTag", "sensor_tag", tag), "ALLOWED_AT_STEP", ("ProcessStep", "step_code", step)))
    if bid is not None and eqid is not None:  # R43
        nodes.append(Node("Batch", "batch_id", bid, {}))
        edges.append(Edge(("Batch", "batch_id", bid), "USES_EQUIPMENT", ("Equipment", "equipment_id", eqid)))

    if not nodes:  # 전부 결측 → entity_key 멱등 폴백 (다른 칸 규약과 동일)
        return GraphUpsert(nodes=[Node(t.table_or_label, "entity_key", env.entity_key, dict(d))])
    return GraphUpsert(nodes=nodes, edges=edges)
