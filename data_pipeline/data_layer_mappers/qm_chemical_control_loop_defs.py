"""raw.qm.qm-chemical.control-loop-defs → cdm-topic 매퍼 워커 (entity_type=qm.control_loop)."""
from __future__ import annotations

from .runner import run

RAW_TOPIC = "raw.qm.qm-chemical.control-loop-defs"
GROUP_ID = "cdm-mapper-qm-chemical-control-loop-defs"
DOMAIN = "qm_chemical"

if __name__ == "__main__":
    run(RAW_TOPIC, GROUP_ID, DOMAIN)
