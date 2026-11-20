"""raw.qm.qm-chemical.batches → cdm-topic 매퍼 워커 (entity_type=qm.batch)."""
from __future__ import annotations

from .runner import run

RAW_TOPIC = "raw.qm.qm-chemical.batches"
GROUP_ID = "cdm-mapper-qm-chemical-batches"
DOMAIN = "qm_chemical"

if __name__ == "__main__":
    run(RAW_TOPIC, GROUP_ID, DOMAIN)
