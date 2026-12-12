# =====================================
# Graph 전처리 모듈 등록
#   - import 시 엔티티별 전처리 함수가 자동 등록된다.
#   - 새 엔티티 추가 시 파일 생성 후 여기에도 import를 추가한다.
#   - 공통 헬퍼는 shared, 엔티티별 변환 로직은 각 모듈에서 관리한다.
# =====================================
from __future__ import annotations

from . import (  # noqa: F401 → import 시 전처리 함수 등록
    qm_batch,
    qm_claim,
    qm_control_loop,
    qm_event,
    qm_lab_result,
    qm_qc_result,
    qm_replacement,
    qm_sensor_reading,
)