"""raw.qm.qm-chemical.event-logs → cdm-topic 매퍼 워커 (entity_type=qm.event)."""
from __future__ import annotations

from .runner import run

RAW_TOPIC = "raw.qm.qm-chemical.event-logs"
GROUP_ID = "cdm-mapper-qm-chemical-event-logs"
DOMAIN = "qm_chemical"

if __name__ == "__main__":
    run(RAW_TOPIC, GROUP_ID, DOMAIN)
