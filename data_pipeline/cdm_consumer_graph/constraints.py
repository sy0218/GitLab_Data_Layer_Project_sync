"""graph(Neo4j) UNIQUE 제약조건 1회성 생성 — 스트리밍 MERGE 를 인덱스-백드로 만든다.

Neo4jWriter 는 노드를 (label, key) 로 MERGE 한다. 대응하는 UNIQUE 제약
(Neo4j 는 이 제약에 backing 인덱스를 자동 생성)이 없으면 매 MERGE 가 전체 label scan
(O(N))이 되어, sensor_reading 같은 고빈도 스트림에서 성능이 붕괴한다. 이 모듈이 그 제약을
선(先)생성해 MERGE 를 인덱스 조회(O(log N))로 만든다.

제약 집합/이름은 배치 graph 로더(data_layer/.../graphdb_loader/load_graph_from_pg.py 의
constraints 블록)와 동일하게 맞춘다 — 같은 Neo4j DB 를 두 로더가 공유하므로 이름까지
일치시켜 CREATE ... IF NOT EXISTS 가 중복 없이 멱등하게 동작하게 한다.

멱등 — 여러 번 실행해도 안전(IF NOT EXISTS). 접속 정보는 Neo4jWriter 와 동일한 env
(NEO4J_URI/USER/PASSWORD/DATABASE)만 사용한다(하드코딩 없음).

단독 실행(컨테이너 내부, PYTHONPATH=/app):
    python -m cdm.cdm_consumer_graph.constraints
호스트에서 1회성:
    docker compose run --rm cdm-consumer-graph python -m cdm.cdm_consumer_graph.constraints
런타임 훅(권장):
    runner.py 기동 시 consume 루프 전에 ensure_graph_constraints() 1회 호출.
"""
from __future__ import annotations

import logging
import os

from neo4j import GraphDatabase

from ..core.env import LOG_FORMAT

log = logging.getLogger("cdm.consumer.graph.constraints")


# =====================================
# (제약 이름, 라벨, 키) — 배치 로더 constraints 블록과 동일 집합(27).
#   이름을 배치와 일치시켜 CREATE ... IF NOT EXISTS 가 두 로더 간 중복 없이 멱등.
#   StepRun / SensorSeriesRef 는 스트리밍이 만들지 않지만(집계=배치 전용), 배치와 스키마를
#   맞추려 함께 둔다 — 미사용 인덱스일 뿐 무해.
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
    ("qc_batch_id",     "QCResult",           "batch_id"),
    ("defect_code",     "DefectType",         "defect_code"),
    ("lab_sample_id",   "LabSample",          "lab_sample_id"),
    ("lab_result_id",   "LabTestResult",      "lab_result_id"),
    ("test_item_code",  "TestItem",           "test_item_code"),
    ("claim_id",        "Claim",              "claim_id"),
    ("claim_type",      "ClaimType",          "claim_type"),
    ("customer_id",     "Customer",           "customer_id"),
    ("product_code",    "Product",            "product_code"),
    ("raw_lot_id",      "RawMaterialLot",     "raw_lot_id"),
    ("supplier_id",     "Supplier",           "supplier_id"),
]


def _cypher(name: str, label: str, key: str) -> str:
    return (
        f"CREATE CONSTRAINT {name} IF NOT EXISTS "
        f"FOR (n:`{label}`) REQUIRE n.`{key}` IS UNIQUE"
    )


def ensure_graph_constraints() -> int:
    """CONSTRAINTS 를 멱등 생성. 접속은 Neo4jWriter 와 동일 env.

    GRAPH_LABEL_PREFIX(폐기 키 — 300 이 만들지 않아 K8s 에서는 항상 빈 값)가 있으면 라벨과
    제약 '이름' 둘 다에 접두어를 붙인다 — Neo4j 제약 이름은 전역 유일이라, 이름을 그대로
    두면 IF NOT EXISTS 가 기존 무접두 제약(같은 이름·다른 라벨)에 걸려 조용히 건너뛰고,
    접두 라벨 MERGE 가 인덱스 없이(O(N)) 돌게 된다.

    반환값 = 실행한 제약문 수(= len(CONSTRAINTS)). IF NOT EXISTS 라 이미 있으면 no-op.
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
        log.info("graph constraints ensured (count=%s db=%s prefix=%r)",
                 len(CONSTRAINTS), db, prefix)
        return len(CONSTRAINTS)
    finally:
        driver.close()


if __name__ == "__main__":
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format=LOG_FORMAT)
    count = ensure_graph_constraints()
    print(f"OK — ensured {count} graph constraints")
