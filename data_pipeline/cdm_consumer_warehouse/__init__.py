"""CDM Warehouse Consumer — <tenant>-cdm-topic 을 소비해 데이터 웨어하우스에 적재하는 독립 워커.

담당 store: "Iceberg" (봉투 target.store 값). 실행: python -m cdm.cdm_consumer_warehouse.runner

runner.py   : 진입점 — writer 조립 + 공통 루프(core.consumer) 실행
ir.py       : Row — 전처리 칸의 출력이자 writer 의 입력 (웨어하우스 종류 무관)
iceberg.py  : IcebergWriter — Row bulk upsert/append (pyiceberg SqlCatalog)
preprocess/ : 엔티티별 웨어하우스 변환 칸 (현재 config 에 Iceberg 타겟이 없어 비어 있음)

엔티티를 웨어하우스로 보내려면:
  1. config/topics/<토픽>.yaml 타겟 추가 → { name: WAREHOUSE, store: Iceberg,
     table_or_label: <namespace.table>, conflict_cols: [<멱등 키>] }
  2. preprocess/qm_<entity>.py 에 @prep("<entity_type>", "WAREHOUSE") 칸 작성 + __init__ import

DB 교체(Iceberg→다른 웨어하우스): 같은 write(list[Row])/close() 계약의 writer 를
하나 새로 구현하고 runner 에서 바꿔 끼우면 된다 — 칸/루프는 그대로.
"""
from __future__ import annotations
