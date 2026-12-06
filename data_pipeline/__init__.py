"""CDM (Canonical Data Model) 런타임 패키지.

도메인 데이터를 단일 전역 키(4-Tier)와 통일 봉투(CDMEnvelope)로 표준화한다.

    raw.* → [Mapper] → <tenant>-cdm-topic → [Consumer ×3] → RDB / Graph / Warehouse
            canonicalize            materialize

- core/                  : 워커 공용 (env / kafka_hook / models = 공유 데이터 계약 / objstore)
  core/consumer/         : 컨슈머 공통 소비 루프 + 전처리 레지스트리 + 헬퍼
  core/lineage/          : lineage-topic 발행 (매퍼 + 컨슈머)
- data_layer_mappers/    : raw.* 소비 → canonicalize
- cdm_consumer_rdb/      : <tenant>-cdm-topic 소비 → RDB(PostgreSQL) 적재
- cdm_consumer_graph/    : <tenant>-cdm-topic 소비 → 그래프 DB(Neo4j) 적재
- cdm_consumer_warehouse/: <tenant>-cdm-topic 소비 → 웨어하우스(Iceberg) 적재

core.models 는 표준 라이브러리(dataclasses)만 쓰므로 어느 워커가 import 해도 부담이 없다.
"""

from __future__ import annotations

from .core.models import CDMEnvelope, StoreTarget

# "from cdm import *" / "cdm.CDMEnvelope" 시 공개할 항목
__all__ = [
    "CDMEnvelope",  # 데이터 통일 봉투
    "StoreTarget",  # 단일 저장소 적재 타겟 (rdb/graph/warehouse)
]
