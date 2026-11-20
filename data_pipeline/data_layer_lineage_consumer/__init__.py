"""CDM Lineage Consumer 패키지 (본 데이터 경로와 독립).

lineage-topic(Avro 이벤트)을 소비해 TimescaleDB(data_pipeline.data_lineage)에 per-edge 적재한다.
mapper/consumer 의 LineageEvent.emit 이 발행한
{entity_key, ingest_ts, event_ts, source_type, source_detail, target_type, target_detail} 를
INSERT ON CONFLICT DO UPDATE(재처리 이력만 갱신)로 멱등 적재한다.
"""
from __future__ import annotations
