# ==========================================================================
# CDM Graph Consumer 진입점 
#   → <tenant>-cdm-topic을 소비해 그래프 DB에 적재한다.
#
# - Writer 생성 및 설정은 여기서 담당한다.
# - 메시지 소비는 공통 Consumer가 담당한다.
# - DB 변경 시 동일한 write/close 인터페이스의 Writer로 교체한다.
# ==========================================================================
from __future__ import annotations

import os
from ..core.failure import report_failure

import logging

from ..core.env import _env
from ..core.consumer import consumer
from . import preprocess  # noqa: F401 → import 시 전처리 함수 등록
from .constraints import ensure_graph_constraints
from .neo4j import Neo4jWriter

log = logging.getLogger("cdm.consumer.graph")

# Consumer가 처리할 target.store 값
STORE = "Neo4j"


def run() -> None:
    logging.basicConfig(level=_env("CDM_CONSUMER_GRAPH_LOG_LEVEL"), format=_env("LOG_FORMAT"))

    # Consumer 시작 전 UNIQUE 제약조건 생성 → MERGE 성능 확보
    # 생성 실패 시 경고만 남기고 Consumer는 계속 실행
    try:
        ensure_graph_constraints()
    except Exception as exc:
        log.warning("graph 제약조건 생성 실패 → 계속 실행: %s", exc)

    consumer.run("graph", STORE, Neo4jWriter())


if __name__ == "__main__":
    try:
        run()
    except BaseException as exc:
        # 죽기 직전 장애 보고 → 원래 예외는 그대로 다시 던진다
        report_failure("consumer-graph", os.getenv("CDM_TENANT", "-"), exc)
        raise