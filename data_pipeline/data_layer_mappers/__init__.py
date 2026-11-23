# =============================================
# [CDM Mapper]
#   - 워커 패키지
#   - raw.* topic (kafka) → cdm topic (kafka) 
# =============================================
# 토픽별 독립적으로, 워커를 실행 합니다.
# 공통 엔진(runner)을 공유하고 → 토픽, Consumer Group만 다르게 설정
#
# 워커 위치: data_layer_mappers/<domain>_<entity>.py
# 실행 방식: runner.run(raw_topic, group_id, domain)
#
# 각 워커는 독립 Consumer Group을 사용하여
# 토픽별 개별 배포 및 스케일링 가능
# 
# 즉, 쿠버네티스 HPA 를 통해 수평 확장이 가능합니다. 
#
# ---------------------------------------------
# [실행 예시 ]
# ---------------------------------------------
# python -m cdm.data_layer_mappers.qm_chemical_batches