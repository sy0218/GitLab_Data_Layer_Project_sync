"""raw.qm.qm-chemical.claims → cdm-topic 매퍼 워커 (entity_type=qm.claim)."""
from __future__ import annotations

from .runner import run

RAW_TOPIC = "raw.qm.qm-chemical.claims"
GROUP_ID = "cdm-mapper-qm-chemical-claims"
DOMAIN = "qm_chemical"

if __name__ == "__main__":
    run(RAW_TOPIC, GROUP_ID, DOMAIN)
