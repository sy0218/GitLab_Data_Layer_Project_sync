# ======================================================
# Neo4j 노드 UNIQUE 제약조건을 생성
#
# - 노드 식별 키의 중복 생성을 방지한다.
# - UNIQUE 제약조건 생성 시 검색용 인덱스가 자동 생성된다.
# - IF NOT EXISTS로 여러 번 실행해도 안전하다.
# - Consumer 실행 전에 1회 호출한다.
#
# 실행:
#     python -m cdm.cdm_consumer_graph.constraints
# ======================================================

from __future__ import annotations

import logging
import os

from neo4j import GraphDatabase

from ..core.env import _env

log = logging.getLogger("cdm.consumer.graph.constraints")


# =====================================
# 제약조건 목록: (제약 이름, 노드 라벨, 식별 키)
# 배치 로더와 동일한 27개 제약조건을 사용한다.
# =====================================
CONSTRAINTS: list[tuple[str, str, str]] = [
    ("batch_id",        "Batch",              "batch_id"),
    ("unit_id",         "Unit",               "unit_id"),
    ("shift_code",      "WorkShift",          "shift_code"),
    ("yyyyww",          "CalendarWeek",       "yyyyww"),
    ("step_code",       "ProcessStep",        "step_code"),
    ("step_run_id",     "StepRun",            "step_run_id"),
    ("equipment_id",    "Equipment",          "equipment_id"),
    ("sensor_tag",      "SensorTag",          "sensor_tag"),
    ("sensor_id",       "Sensor",             "sensor_id"),
    ("sensor_ref_id",   "SensorSeriesRef",    "sensor_ref_id"),
    ("event_id",        "Event",              "event_id"),
    ("event_type",      "EventType",          "event_type"),
    ("control_loop_id", "ControlLoop",        "control_loop_id"),
    ("component_id",    "Component",          "component_id"),
    ("component_type",  "ComponentType",      "component_type"),
    ("replacement_id",  "ReplacementHistory", "replacement_id"),
    ("qc_batch_id",     "QCResult",            "batch_id"),
    ("defect_code",     "DefectType",          "defect_code"),
    ("lab_sample_id",   "LabSample",           "lab_sample_id"),
    ("lab_result_id",   "LabTestResult",       "lab_result_id"),
    ("test_item_code",  "TestItem",            "test_item_code"),
    ("claim_id",        "Claim",               "claim_id"),
    ("claim_type",      "ClaimType",            "claim_type"),
    ("customer_id",     "Customer",             "customer_id"),
    ("product_code",    "Product",              "product_code"),
    ("raw_lot_id",      "RawMaterialLot",       "raw_lot_id"),
    ("supplier_id",     "Supplier",             "supplier_id"),
]


def _cypher(name: str, label: str, key: str) -> str:
    """UNIQUE 제약조건 생성 쿼리를 만든다."""
    return (
        f"CREATE CONSTRAINT {name} IF NOT EXISTS "
        f"FOR (n:`{label}`) REQUIRE n.`{key}` IS UNIQUE"
    )


def ensure_graph_constraints() -> int:
    """Neo4j UNIQUE 제약조건을 생성한다.

    - Neo4jWriter와 동일한 접속 환경변수를 사용한다.
    - GRAPH_LABEL_PREFIX가 있으면 라벨과 제약 이름에 적용한다.
    - 이미 존재하는 제약조건은 건너뛴다.
    - 생성 요청 수를 반환한다.
    """
    driver = GraphDatabase.driver(
        os.environ["NEO4J_URI"],
        auth=(os.environ["NEO4J_USER"], os.environ["NEO4J_PASSWORD"]),
    )
    db = os.environ.get("NEO4J_DATABASE", "neo4j")
    prefix = os.environ.get("GRAPH_LABEL_PREFIX", "")
    name_prefix = f"{prefix.lower()}_" if prefix else ""

    try:
        with driver.session(database=db) as session:
            for name, label, key in CONSTRAINTS:
                session.run(_cypher(name_prefix + name, prefix + label, key))

        log.info(
            "graph constraints ensured (count=%s db=%s prefix=%r)",
            len(CONSTRAINTS), db, prefix,
        )
        return len(CONSTRAINTS)
    finally:
        driver.close()


if __name__ == "__main__":
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format=_env("LOG_FORMAT"))
    count = ensure_graph_constraints()
    print(f"OK → ensured {count} graph constraints")