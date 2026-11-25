# ==========================================
# QM Chemical Lab Results Mapper
# → Raw 토픽을 CDM 토픽으로 변환하는 매퍼 워커
# → entity_type = qm.lab_result
# ==========================================

from __future__ import annotations
from .runner import run

# ------------------------------------------
# [매퍼 설정]
# ------------------------------------------
RAW_TOPIC = "raw.qm.qm-chemical.lab-results"
GROUP_ID = "cdm-mapper-qm-chemical-lab-results"
DOMAIN = "qm_chemical"

# ------------------------------------------
# [워커 실행]
# ------------------------------------------
if __name__ == "__main__":
    run(RAW_TOPIC, GROUP_ID, DOMAIN)
