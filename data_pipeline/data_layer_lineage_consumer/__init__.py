# ===============================================================
# [CDM Lineage Consumer 패키지]
#
# lineage-topic의 Avro 이벤트를 소비해 TimescaleDB(data_pipeline.data_lineage)에 적재한다.
# - entity_key 기준으로 데이터 흐름(source → target)을 기록한다.
# - 중복 이벤트는 UPSERT로 처리해 재처리 이력만 갱신한다.
# ===============================================================