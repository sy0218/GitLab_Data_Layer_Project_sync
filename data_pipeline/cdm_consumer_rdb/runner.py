# =======================================================
# [CDM RDB Consumer]
#   - <tenant>-cdm-topic → PostgreSQL 멱등 UPSERT 적재
#   - Writer 생성 및 전처리 등록 → 공통 소비 루프에 전달
# =======================================================
from __future__ import annotations

import os
from ..core.failure import report_failure

from ..core.consumer import consumer
from ..core.env import _env
from . import preprocess
from .postgres import PostgresWriter

# 처리 대상 Store
STORE = "Postgres"


def run() -> None:
    # YAML 설정 기반 제네릭 전처리 함수 등록
    preprocess.register_from_config(STORE, tenant=_env("CDM_TENANT"))

    # 공통 Consumer 실행 → 설정 검증 및 메시지 처리
    consumer.run("rdb", STORE, PostgresWriter())


if __name__ == "__main__":
    try:
        run()
    except BaseException as exc:
        # 죽기 직전 장애 보고 → 원래 예외는 그대로 다시 던진다
        report_failure("consumer-rdb", os.getenv("CDM_TENANT", "-"), exc)
        raise