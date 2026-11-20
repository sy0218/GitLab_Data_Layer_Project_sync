"""raw.qm.qm-chemical.sensor-timeseries → cdm-topic 매퍼 워커 (entity_type=qm.sensor_reading)."""
from __future__ import annotations

from .runner import run

RAW_TOPIC = "raw.qm.qm-chemical.sensor-timeseries"
GROUP_ID = "cdm-mapper-qm-chemical-sensor-timeseries"
DOMAIN = "qm_chemical"

if __name__ == "__main__":
    run(RAW_TOPIC, GROUP_ID, DOMAIN)
