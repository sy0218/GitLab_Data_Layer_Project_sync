# =================================================================
# qm.control_loop Graph 전처리 → ControlLoop 노드와 차원 노드, 관계를 구성한다.
#
#   - 필드 표준화는 Mapper에서 처리한다.
#   - 이 모듈은 노드와 관계 구성만 담당한다.
#   - 배치 로더와 동일한 노드 키와 속성명을 유지한다.
#   - StepRun 관계는 여러 Row 조인이 필요해 만들지 않는다.
# =================================================================
from __future__ import annotations

from ...core.models import CDMEnvelope, StoreTarget
from ...core.consumer._val import _split, _v
from ...core.consumer.preprocess import prep
from ..ir import Edge, GraphUpsert, Node


@prep("qm.control_loop", "GRAPH_DB")
def _graph(env: CDMEnvelope, t: StoreTarget) -> GraphUpsert:
    """ControlLoop와 ProcessStep/SensorTag/Sensor/Equipment/EventType 노드 및 관계를 구성한다."""
    d = env.data
    clid = _v(d.get("id"))

    # ControlLoop 식별자가 없으면 entity_key를 사용한다.
    if clid is None:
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

    # 값이 없는 차원 노드와 관계는 생략한다.
    step_code = _v(d.get("step_code"))
    if step_code is not None:
        nodes.append(Node("ProcessStep", "step_code", step_code, {}))
        edges.append(Edge(src, "APPLIES_TO_STEP", ("ProcessStep", "step_code", step_code)))

    # sensor_tag = 원본 cv_tag (Mapper에서 이름 변경)
    cv_tag = _v(d.get("sensor_tag"))
    if cv_tag is not None:
        nodes.append(Node("SensorTag", "sensor_tag", cv_tag, {}))
        edges.append(Edge(src, "CONTROLS_CV", ("SensorTag", "sensor_tag", cv_tag)))

    cv_target_tag = _v(d.get("cv_target_tag"))
    if cv_target_tag is not None:
        nodes.append(Node("SensorTag", "sensor_tag", cv_target_tag, {}))
        edges.append(Edge(src, "HAS_CV_TARGET_TAG", ("SensorTag", "sensor_tag", cv_target_tag)))

    # Sensor 키 = equipment_id|sensor_tag (원본 cv_measurement_equipment_id|cv_tag)
    cv_eq = _v(d.get("equipment_id"))
    if cv_eq is not None and cv_tag is not None:
        sensor_id = f"{cv_eq}|{cv_tag}"
        nodes.append(Node("Sensor", "sensor_id", sensor_id, {"equipment_id": cv_eq, "sensor_tag": cv_tag}))
        edges.append(Edge(src, "MEASURES_CV_WITH", ("Sensor", "sensor_id", sensor_id)))

    tgt_eq = _v(d.get("cv_target_source_equipment_id"))
    if tgt_eq is not None:
        nodes.append(Node("Equipment", "equipment_id", tgt_eq, {}))
        edges.append(Edge(src, "TARGET_SOURCE_EQUIPMENT", ("Equipment", "equipment_id", tgt_eq)))

    # 콤마로 나열된 코드는 하나씩 노드로 펼친다.
    for mv in _split(d.get("mv_actuator_equipment_ids")):
        nodes.append(Node("Equipment", "equipment_id", mv, {}))
        edges.append(Edge(src, "USES_MV_ACTUATOR", ("Equipment", "equipment_id", mv)))

    for et in _split(d.get("related_event_type_codes")):
        nodes.append(Node("EventType", "event_type", et, {}))
        edges.append(Edge(src, "RELATED_EVENT_TYPE", ("EventType", "event_type", et)))

    return GraphUpsert(nodes=nodes, edges=edges)
