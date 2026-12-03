# ===============================================
# [CDM RDB Consumer]
#   - cdm-topic → RDB(멱등 UPSERT) 적재.
#   - writer 만 여기서 조립하고 소비 루프는 core.consumer 가 담당한다.
# ==================s=============================
from __future__ import annotations

from ..core.consumer import consumer
from . import preprocess
from .postgres import PostgresWriter

# 이 컨슈머가 담당하는 봉투 target.store 값. 다른 RDB 로 갈아탈 때 라벨을 추가/교체한다.
STORES = ("Postgres",)


def run() -> None:
    # 제네릭 칸 등록 → config/topics/*.yaml 의 Postgres 타겟 전부. import 부수효과가 아니라
    # 명시 호출이다(objstore I/O). 직후 consumer.run 안의 check_coverage 가
    # YAML ↔ 등록 칸 1:1 을 재검증한다.
    preprocess.register_from_config(STORES)
    consumer.run("rdb", STORES, PostgresWriter())


if __name__ == "__main__":
    run()
