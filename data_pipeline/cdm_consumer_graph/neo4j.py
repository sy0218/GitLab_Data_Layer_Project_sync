# ====================================================================
# [Neo4jWriter]
#   → GraphUpsert 데이터를 Neo4j에 일괄 적재한다.
#
# - 노드는 (label, key), 관계는 노드 식별 정보와 관계 유형으로 그룹화한다.
# - UNWIND로 그룹별 일괄 MERGE를 수행한다.
# - 노드를 먼저 적재한 뒤 관계를 연결한다.
# - MERGE를 사용해 재처리 시 중복 생성을 방지한다.
# - 엔티티별 쿼리 없이 공통 GraphUpsert 구조로 처리한다.
#
# GRAPH_LABEL_PREFIX (선택):
# - 모든 노드 라벨에 접두어를 추가한다.
# - 기본값은 빈 문자열이다.
# - 제약조건 생성에도 동일한 설정을 적용한다.
# ====================================================================

from __future__ import annotations

import os
from collections import defaultdict

from neo4j import GraphDatabase

from .ir import GraphUpsert

# Cypher 쿼리 템플릿
_NODE = "UNWIND $rows AS r MERGE (n:`{label}` {{`{key}`: r.k}}) SET n += r.props"
_EDGE = (
    "UNWIND $rows AS r "
    "MATCH (a:`{sl}` {{`{sk}`: r.s}}), (b:`{dl}` {{`{dk}`: r.d}}) "
    "MERGE (a)-[:`{t}`]->(b)"
)


class Neo4jWriter:
    """GraphUpsert를 Neo4j에 일괄 적재한다."""

    def __init__(self) -> None:
        self._driver = GraphDatabase.driver(
            os.environ["NEO4J_URI"],
            auth=(os.environ["NEO4J_USER"], os.environ["NEO4J_PASSWORD"]),
        )
        self._db = os.environ.get("NEO4J_DATABASE", "neo4j")
        self._prefix = os.environ.get("GRAPH_LABEL_PREFIX", "")

    def write(self, payloads: list[GraphUpsert]) -> None:
        p = self._prefix
        nodes: dict[tuple, list[dict]] = defaultdict(list)  # (label, key)별 그룹
        edges: dict[tuple, list[dict]] = defaultdict(list)  # 관계 유형별 그룹

        for g in payloads:
            for n in g.nodes:
                nodes[(p + n.label, n.key)].append({"k": n.val, "props": n.props})
            for e in g.edges:
                sl, sk, sv = e.src
                dl, dk, dv = e.dst
                edges[(p + sl, sk, e.type, p + dl, dk)].append({"s": sv, "d": dv})

        with self._driver.session(database=self._db) as session:
            for (label, key), rows in nodes.items():
                session.run(_NODE.format(label=label, key=key), rows=rows)

            for (sl, sk, t, dl, dk), rows in edges.items():
                session.run(_EDGE.format(sl=sl, sk=sk, t=t, dl=dl, dk=dk), rows=rows)

    def close(self) -> None:
        self._driver.close()