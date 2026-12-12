# ===============================================================
# [CDM Graph Consumer]
#   - <tenant>-cdm-topic을 소비해 Neo4j에 노드와 관계를 적재하는 워커.
# ===============================================================
# 담당 저장소: Neo4j (target.store)
# 실행: python -m cdm.cdm_consumer_graph.runner

# runner.py      : 실행 진입점 → 제약조건 생성, Writer 구성, 공통 Consumer 실행
# ir.py          : Node/Edge/GraphUpsert → 그래프 데이터 구조 정의
# neo4j.py       : Neo4jWriter → 그래프 데이터 일괄 적재 (MERGE)
# constraints.py : 노드 UNIQUE 제약조건 생성
# preprocess/    : 엔티티별 데이터를 노드와 관계로 변환하고 등록

# DB 교체 (Neo4j → 다른 그래프 DB):
# 동일한 write(list[GraphUpsert>) / close() 인터페이스를 구현한 Writer로 교체한다.
# 전처리 로직과 공통 Consumer는 변경하지 않는다.