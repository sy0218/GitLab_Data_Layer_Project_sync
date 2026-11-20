"""그래프 적재 IR — 전처리 칸의 출력이자 writer 의 입력.

칸의 출력을 이 모양으로 고정한다 → writer 가 엔티티를 몰라도 generic 하게 적재한다.
속성 그래프(property graph) 일반형이라 Neo4j 외 다른 그래프 DB writer 도 같은 IR 을 받는다.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Node:
    """그래프 노드. (label, key) 로 멱등 MERGE 후 props 를 SET."""
    label: str
    key: str
    val: object
    props: dict


@dataclass
class Edge:
    """그래프 관계. src/dst 는 (label, key, val) 로 노드를 가리킨다."""
    src: tuple[str, str, object]
    type: str
    dst: tuple[str, str, object]


@dataclass
class GraphUpsert:
    """graph 칸의 출력. 노드 N + 관계 M 을 한 봉투로."""
    nodes: list[Node]
    edges: list[Edge] = field(default_factory=list)
