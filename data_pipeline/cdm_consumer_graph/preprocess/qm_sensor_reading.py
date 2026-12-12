# =================================================================
# qm.sensor_reading Graph 전처리 → Sensor 노드와 차원 노드, 관계를 구성한다.
#
#   - 필드 표준화는 Mapper에서 처리한다.
#   - 이 모듈은 노드와 관계 구성만 담당한다.
#   - 배치 로더와 동일한 노드 키와 속성명을 유지한다.
#   - 측정값마다 노드를 만들지 않고, 차원 노드와 관계만 만든다.
#   - StepRun / SensorSeriesRef 집계는 배치 로더가 처리한다.
#   - 메시지마다 MERGE한다 (중복 제거 없음 → 최적화 후보).
# =================================================================
from __future__ import annotations

from ...core.models import CDMEnvelope, StoreTarget
from ...core.consumer._val import _v
from ...core.consumer.preprocess import prep
from ..ir import Edge, GraphUpsert, Node


@prep("qm.sensor_reading", "GRAPH_DB")
def _graph(env: CDMEnvelope, t: StoreTarget) -> GraphUpsert:
    """Sensor와 Equipment/SensorTag/ProcessStep/Batch 노드 및 관계를 구성한다."""
    d = env.data
    eqid = _v(d.get("equipment_id"))
    tag = _v(d.get("sensor_tag"))
    step = _v(d.get("step_code"))
    bid = _v(d.get("batch_id"))

    # Sensor 키 = equipment_id|sensor_tag (둘 중 하나라도 없으면 None)
    sensor_id = f"{eqid}|{tag}" if (eqid is not None and tag is not None) else None

    # 값이 없는 노드와 관계는 생략한다.
    nodes = []
    edges = []
    if sensor_id is not None:
        nodes.append(Node(t.table_or_label, "sensor_id", sensor_id, {"equipment_id": eqid, "sensor_tag": tag}))
    if eqid is not None:
        nodes.append(Node("Equipment", "equipment_id", eqid, {}))
        if sensor_id is not None:
            edges.append(Edge((t.table_or_label, "sensor_id", sensor_id), "ON_EQUIPMENT", ("Equipment", "equipment_id", eqid)))
    if tag is not None:
        nodes.append(Node("SensorTag", "sensor_tag", tag, {}))
        if sensor_id is not None:
            edges.append(Edge((t.table_or_label, "sensor_id", sensor_id), "MEASURES", ("SensorTag", "sensor_tag", tag)))
    if step is not None:
        nodes.append(Node("ProcessStep", "step_code", step, {}))
        if tag is not None:
            edges.append(Edge(("SensorTag", "sensor_tag", tag), "ALLOWED_AT_STEP", ("ProcessStep", "step_code", step)))
    if bid is not None and eqid is not None:
        nodes.append(Node("Batch", "batch_id", bid, {}))
        edges.append(Edge(("Batch", "batch_id", bid), "USES_EQUIPMENT", ("Equipment", "equipment_id", eqid)))

    # 키 값이 모두 없으면 entity_key를 사용한다.
    if not nodes:
        return GraphUpsert(nodes=[Node(t.table_or_label, "entity_key", env.entity_key, dict(d))])
    return GraphUpsert(nodes=nodes, edges=edges)
