# =======================================================
# CDM Warehouse Consumer
#   - <tenant>-cdm-topic → 전처리 → Iceberg 적재
#   - 메시지 소비는 공통 Consumer가 담당한다.
# → IcebergWriter를 연결해 레이크하우스에 적재한다.
# =======================================================

from __future__ import annotations

from ..core.consumer import consumer
from . import preprocess  # noqa: F401 → 전처리 함수 등록
from .iceberg import IcebergWriter

# 처리 대상 저장소
STORE = "Iceberg"


def run() -> None:
    # 공통 Consumer와 Iceberg Writer 실행
    consumer.run("warehouse", STORE, IcebergWriter())


if __name__ == "__main__":
    run()