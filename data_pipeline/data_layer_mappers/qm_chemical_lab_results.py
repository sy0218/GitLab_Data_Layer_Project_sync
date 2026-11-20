"""raw.qm.qm-chemical.lab-results → cdm-topic 매퍼 워커 (entity_type=qm.lab_result)."""
from __future__ import annotations

from .runner import run

RAW_TOPIC = "raw.qm.qm-chemical.lab-results"
GROUP_ID = "cdm-mapper-qm-chemical-lab-results"
DOMAIN = "qm_chemical"

if __name__ == "__main__":
    run(RAW_TOPIC, GROUP_ID, DOMAIN)
