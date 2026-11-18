"""CDM Mapper 워커 패키지.

토픽별 워커는 data_layer_mappers/<domain>_<entity>.py 에 1개씩 있고, 각자
runner.run(raw_topic, group_id, domain) 만 호출한다(엔진 공유, 토픽/그룹만 다름). 실행:

    python -m cdm.data_layer_mappers.qm_chemical_batches   # raw.qm.qm-chemical.batches 전담

각 워커는 독립 consumer group 이라 토픽별로 따로 스케일/배포한다.
"""
