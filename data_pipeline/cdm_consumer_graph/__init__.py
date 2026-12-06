"""CDM Graph Consumer — <tenant>-cdm-topic 을 소비해 그래프 DB 에 멱등 MERGE 하는 독립 워커.

담당 store: "Neo4j" (봉투 target.store 값). 실행: python -m cdm.cdm_consumer_graph.runner

runner.py      : 진입점 — 제약 선생성 + writer 조립 + 공통 루프(core.consumer) 실행
ir.py          : Node/Edge/GraphUpsert — 전처리 칸의 출력이자 writer 의 입력 (속성 그래프 일반형)
neo4j.py       : Neo4jWriter — GraphUpsert bulk MERGE (bolt)
constraints.py : 노드 UNIQUE 제약 선생성 (MERGE 를 인덱스-백드로)
preprocess/    : 엔티티별 그래프 변환 칸 (import 부수효과 등록)

DB 교체(Neo4j→다른 그래프 DB): 같은 write(list[GraphUpsert])/close() 계약의 writer 를
하나 새로 구현하고 runner 에서 바꿔 끼우면 된다 — 칸/루프는 그대로.
"""
from __future__ import annotations
