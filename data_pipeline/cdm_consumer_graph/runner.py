"""CDM Graph Consumer 진입점 — <tenant>-cdm-topic → 그래프 DB(멱등 MERGE) 적재.

writer 만 여기서 조립하고 소비 루프는 core.consumer 가 담당한다.
DB 교체 = 같은 계약(write/close)의 writer 구현 + 아래 한 줄 교체.
"""
from __future__ import annotations

import logging

from ..core.env import _env
from ..core.consumer import consumer
from . import preprocess  # noqa: F401 — import 부수효과로 그래프 칸 등록
from .constraints import ensure_graph_constraints
from .neo4j import Neo4jWriter

log = logging.getLogger("cdm.consumer.graph")

# 이 컨슈머가 담당하는 봉투 target.store 값. 다른 그래프 DB 로 갈아탈 때 라벨을 추가/교체한다.
STORES = ("Neo4j",)


def run() -> None:
    logging.basicConfig(level=_env("CDM_CONSUMER_GRAPH_LOG_LEVEL"), format=consumer.LOG_FORMAT)

    # 그래프 MERGE를 인덱스 기반으로 수행하기 위해 제약을 선생성한다(멱등).
    # 제약이 없으면 sensor_reading Firehose에서 MERGE가 전체 Label Scan(O(N))으로 수행되어 처리량이 크게 저하된다.
    # Neo4j 장애 중에도 컨슈머 기동은 계속되도록 실패는 경고만 하고 넘어간다.
    # 단, 제약 미생성 상태로 Neo4j가 나중에 복구되면 graph MERGE가 O(N)이 될 수 있으니 복구 후 재기동 권장.
    try:
        ensure_graph_constraints()
    except Exception as exc:
        log.warning("graph 제약 생성 실패(계속): %s", exc)

    consumer.run("graph", STORES, Neo4jWriter())


if __name__ == "__main__":
    run()
