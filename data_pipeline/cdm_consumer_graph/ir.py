# ====================================================
# [그래프 적재 데이터 구조]
#
# 전처리 결과를 Node / Edge 형태로 통일한다.
# Writer는 이 구조를 입력받아 그래프 DB에 적재한다.
# ====================================================

from __future__ import annotations
from dataclasses import dataclass, field


@dataclass
class Node:
    """노드 정보: 라벨, 식별 키, 키 값, 속성."""
    label: str
    key: str
    val: object
    props: dict


@dataclass
class Edge:
    """관계 정보: 시작 노드, 관계 유형, 대상 노드."""
    src: tuple[str, str, object]
    type: str
    dst: tuple[str, str, object]


@dataclass
class GraphUpsert:
    """노드와 관계를 묶은 그래프 적재 데이터."""
    nodes: list[Node]
    edges: list[Edge] = field(default_factory=list)