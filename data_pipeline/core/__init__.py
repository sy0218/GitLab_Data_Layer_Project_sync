# =================================================
# [DataPipeline 워커 공용 코어]
# 
# 최상위 .py   → 모든 워커에서 공통 사용하는 모듈 (환경 변수 / Kafka / 모델 / Object Storage)
# consumer/    → Consumer 공통 로직 (메시지 소비 / 전처리 / 헬퍼)
# lineage/     → Mapper 및 Consumer 공통 로직 (Lineage 이벤트 발행)
#
# Dockerfile:
#   - core/*.py 는 모든 워커 이미지에 포함
#   - 하위 디렉터리는 필요한 워커 이미지에만 COPY
# =================================================