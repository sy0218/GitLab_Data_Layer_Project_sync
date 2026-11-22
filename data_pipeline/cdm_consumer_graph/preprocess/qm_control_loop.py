"""qm.control_loop 그래프 칸.

레거시 graphdb_loader(R17~R23)를 단건 stateless 로 이식한다 — 레거시 8개 엣지 중
7개가 자기 row 필드에서 도출되는 가장 풍부한 엔티티.
⛔ 제외: R16 (StepRun)-[:CONTROLLED_BY]->(ControlLoop) — step_code 로 StepRun 들을
역매칭하는 조인이라 단건으로는 불가.
"""
from __future__ import annotations

from ...core.models import CDMEnvelope, StoreTarget
from ...core.consumer._val import _split, _v
from ...core.consumer.preprocess import prep
from ..ir import Edge, GraphUpsert, Node


@prep("qm.control_loop", "GRAPH_DB")
def _graph(env: CDMEnvelope, t: StoreTarget) -> GraphUpsert:
    """칸: ControlLoop(키=control_loop_id) + ProcessStep/SensorTag/Sensor/Equipment/EventType 차원.

    레거시 R17 APPLIES_TO_STEP, R18 CONTROLS_CV(cv_tag), R19 HAS_CV_TARGET_TAG(cv_target_tag),
    R20 MEASURES_CV_WITH(Sensor=cv_measurement_equipment_id|cv_tag), R21 TARGET_SOURCE_EQUIPMENT
    (cv_target_source_equipment_id), R22 USES_MV_ACTUATOR(mv_actuator_equipment_ids split),
    R23 RELATED_EVENT_TYPE(related_event_type_codes split) 이식.
    """
    # CDM 표준 이름으로 도착: control_loop_id→id, cv_tag→sensor_tag,
    # cv_measurement_equipment_id→equipment_id (이 칸이 하던 rename 이 YAML 로 승격됨).
    d = env.data
    clid = _v(d.get("id"))
    if clid is None:  # id 가 키 → 없으면 entity_key 멱등 노드로 폴백
        return GraphUpsert(nodes=[Node(t.table_or_label, "entity_key", env.entity_key, dict(d))])

    src = (t.table_or_label, "control_loop_id", clid)
    nodes = [
        Node(t.table_or_label, "control_loop_id", clid, {
            "control_loop_name": d.get("control_loop_name"),
            "step_code":         d.get("step_code"),
            "description":       d.get("description"),
        }),
    ]
    edges = []

    step_code = _v(d.get("step_code"))
    if step_code is not None:  # R17
        nodes.append(Node("ProcessStep", "step_code", step_code, {}))
        edges.append(Edge(src, "APPLIES_TO_STEP", ("ProcessStep", "step_code", step_code)))

    cv_tag = _v(d.get("sensor_tag"))
    if cv_tag is not None:  # R18
        nodes.append(Node("SensorTag", "sensor_tag", cv_tag, {}))
        edges.append(Edge(src, "CONTROLS_CV", ("SensorTag", "sensor_tag", cv_tag)))

    cv_target_tag = _v(d.get("cv_target_tag"))
    if cv_target_tag is not None:  # R19
        nodes.append(Node("SensorTag", "sensor_tag", cv_target_tag, {}))
        edges.append(Edge(src, "HAS_CV_TARGET_TAG", ("SensorTag", "sensor_tag", cv_target_tag)))

    cv_eq = _v(d.get("equipment_id"))
    if cv_eq is not None and cv_tag is not None:  # R20 — Sensor 복합키 = equipment_id|sensor_tag
        sensor_id = f"{cv_eq}|{cv_tag}"
        nodes.append(Node("Sensor", "sensor_id", sensor_id, {"equipment_id": cv_eq, "sensor_tag": cv_tag}))
        edges.append(Edge(src, "MEASURES_CV_WITH", ("Sensor", "sensor_id", sensor_id)))

    tgt_eq = _v(d.get("cv_target_source_equipment_id"))
    if tgt_eq is not None:  # R21
        nodes.append(Node("Equipment", "equipment_id", tgt_eq, {}))
        edges.append(Edge(src, "TARGET_SOURCE_EQUIPMENT", ("Equipment", "equipment_id", tgt_eq)))

    for mv in _split(d.get("mv_actuator_equipment_ids")):  # R22
        nodes.append(Node("Equipment", "equipment_id", mv, {}))
        edges.append(Edge(src, "USES_MV_ACTUATOR", ("Equipment", "equipment_id", mv)))

    for et in _split(d.get("related_event_type_codes")):  # R23
        nodes.append(Node("EventType", "event_type", et, {}))
        edges.append(Edge(src, "RELATED_EVENT_TYPE", ("EventType", "event_type", et)))

    return GraphUpsert(nodes=nodes, edges=edges)
