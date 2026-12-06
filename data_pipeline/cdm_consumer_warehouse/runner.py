# =========================================
# [CDM Warehouse Consumer]
# <tenant>-cdm-topic → 전처리 → Iceberg 적재
#
# 소비 루프는 core.consumer가 담당하고,
# → 여기서는 Warehouse Writer만 연결한다.
# =========================================

from __future__ import annotations
from ..core.consumer import consumer
from . import preprocess  # noqa: F401 — 전처리 모듈 등록
from .iceberg import IcebergWriter

# 이 Consumer가 처리할 Warehouse 저장소
STORES = ("Iceberg",)

def run() -> None:
    # Consumer와 Iceberg Writer를 연결한다.
    consumer.run("warehouse", STORES, IcebergWriter())

if __name__ == "__main__":
    run()
