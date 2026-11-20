"""raw.qm.qm-chemical.replacement-history → cdm-topic 매퍼 워커 (entity_type=qm.replacement)."""
from __future__ import annotations

from .runner import run

RAW_TOPIC = "raw.qm.qm-chemical.replacement-history"
GROUP_ID = "cdm-mapper-qm-chemical-replacement-history"
DOMAIN = "qm_chemical"

if __name__ == "__main__":
    run(RAW_TOPIC, GROUP_ID, DOMAIN)
