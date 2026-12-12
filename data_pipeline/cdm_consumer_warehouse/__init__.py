# =================================================================
# [CDM Warehouse Consumer]
# =================================================================
# → <tenant>-cdm-topic을 소비해 레이크하우스에 적재한다.
#
# - runner.py: Writer 구성 및 공통 Consumer 실행
# - ir.py: Row 데이터 구조 정의
# - iceberg.py: IcebergWriter → 데이터 일괄 적재
# - preprocess/: 엔티티별 레이크하우스 전처리 함수 관리

# 레이크하우스 적재 추가:
#   1. config/topics YAML에 Iceberg 타겟을 선언한다.
#   2. preprocess/qm_<entity>.py에 전처리 함수를 작성하고 import한다.

# 저장소 변경:
#   동일한 write(list[Row]) / close() 인터페이스의 Writer로 교체한다.
#   전처리 로직과 공통 Consumer는 변경하지 않는다.

# 실행:
#     python -m cdm.cdm_consumer_warehouse.runner