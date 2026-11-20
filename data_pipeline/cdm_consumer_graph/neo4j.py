"""Neo4jWriter — GraphUpsert 를 노드/엣지 종류별로 묶어 bulk MERGE.

엔티티별 손쓴 CYPHER 는 없다. GraphUpsert 의 nodes 를 (label, key)별로, edges 를
(src_label, src_key, type, dst_label, dst_key)별로 group 해 그룹당 UNWIND 1쿼리.
노드 먼저 MERGE 한 뒤 엣지를 MATCH+MERGE 하므로 차원노드도 안전하게 연결된다.
MERGE 라 재처리 멱등. 엔티티를 모르고 GraphUpsert 만 안다.

GRAPH_LABEL_PREFIX(선택, 기본 없음): 모든 노드 라벨 앞에 붙는 접두어 — 폐기 키다.
개발/운영 Neo4j 가 서로 다른 인스턴스라 접두어 분리가 필요 없고 300 도 이 키를 만들지
않아 미설정 = 빈 접두어로 돈다. 코드 경로는 남긴다 — 차원 노드 라벨이 칸에 하드코딩돼 있어
분리가 다시 필요해지면 칸이 아니라 writer 한 곳에서 켜야 한다(constraints.py 도 같은 env).
"""
from __future__ import annotations

import os
from collections import defaultdict

from neo4j import GraphDatabase

from .ir import GraphUpsert

# Cypher(Neo4j 쿼리) 템플릿
_NODE = "UNWIND $rows AS r MERGE (n:`{label}` {{`{key}`: r.k}}) SET n += r.props"
_EDGE = (
    "UNWIND $rows AS r "
    "MATCH (a:`{sl}` {{`{sk}`: r.s}}), (b:`{dl}` {{`{dk}`: r.d}}) "
    "MERGE (a)-[:`{t}`]->(b)"
)


class Neo4jWriter:
    """graph(Neo4j) bulk MERGE DAO."""

    def __init__(self) -> None:
        self._driver = GraphDatabase.driver(
            os.environ["NEO4J_URI"],
            auth=(os.environ["NEO4J_USER"], os.environ["NEO4J_PASSWORD"]),
        )
        self._db = os.environ.get("NEO4J_DATABASE", "neo4j")
        self._prefix = os.environ.get("GRAPH_LABEL_PREFIX", "")

    def write(self, payloads: list[GraphUpsert]) -> None:
        p = self._prefix
        nodes: dict[tuple, list[dict]] = defaultdict(list)  # (label, key) → rows
        edges: dict[tuple, list[dict]] = defaultdict(list)  # (sl,sk,type,dl,dk) → rows
        for g in payloads:
            for n in g.nodes:
                nodes[(p + n.label, n.key)].append({"k": n.val, "props": n.props})
            for e in g.edges:
                sl, sk, sv = e.src
                dl, dk, dv = e.dst
                edges[(p + sl, sk, e.type, p + dl, dk)].append({"s": sv, "d": dv})

        with self._driver.session(database=self._db) as session:
            for (label, key), rows in nodes.items():  # 노드 먼저
                session.run(_NODE.format(label=label, key=key), rows=rows)
            for (sl, sk, t, dl, dk), rows in edges.items():  # 그 다음 관계
                session.run(_EDGE.format(sl=sl, sk=sk, t=t, dl=dl, dk=dk), rows=rows)

    def close(self) -> None:
        self._driver.close()
