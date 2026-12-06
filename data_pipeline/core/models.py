# =============================================================
# CDM 핵심 데이터 계약 2종 (공유 컨테이너).
# payload(data)는 dict → 도메인별 payload 모델은 안 만든다. (유연함 보장)
#
# CDM 스키마 검증은 Avro(schemas/cdm_envelope.avsc)가 produce/consume 시점에 이미 한다.
#
# - StoreTarget  : 이 데이터를 어디에 적재할지 (store / table·label / conflict)
# - CDMEnvelope  : 통일 봉투. 키는 평탄한 문자열, data 는 dict
# =============================================================

from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any

# =====================================
# CDM 메시지 헤더
#   - Store 처리 대상을 나타내는 비트마스크
#   → 비트 번호는 config/{tenant}_bitmapping.yaml 기준
# =====================================
STORE_MASK_HEADER = "store_mask"


# =====================================
# StoreTarget → "이 데이터를 어디에 저장할지" 한 곳
# =====================================
@dataclass
class StoreTarget:
    name: str  # 데이터 스토리지 유일 식별자 (한 엔티티가 같은 스토리지에 타겟을 여러 개 가질 수 있음)
    store: str  # "Postgres" | "Neo4j" | "Iceberg" 중 하나 (담당 컨슈머 분배용)
    table_or_label: str  # Postgres=table / Neo4j=node label / Iceberg=namespace.table
    conflict_cols: list[str] = field(default_factory=list)  # UPSERT 충돌키(멱등 키)


# =====================================
# CDMEnvelope → 데이터 표준화 (데이터 + 출처 + 적재 목적지)
# 전부 '와이어 값'이다 — mapper 가 raw 에서 만들어 <tenant>-cdm-topic 으로 흘려보낸다.
# metadata(적재 목적지)도 mapper 가 config/topics/<토픽>.yaml 의 targets 를 봉투에 stamp 한다
# (→ 이제 Kafka 에 실린다. '자기기술적 봉투'). consumer 는 registry 조회 대신 이 값으로 라우팅.
# 와이어에선 ingest_ts + targets 가 중첩 metadata 안에 있고, 여기서 평탄하게 풀어 쓴다.
# =====================================
@dataclass
class CDMEnvelope:
    tenant_id: str  # 어느 회사 (4-Tier 키 1번째, 예: samsung)
    domain_id: str  # 어떤 도메인 (4-Tier 키 2번째, 예: qm_chemical)
    entity_type: str  # 데이터 종류 (4-Tier 키 3번째, 예: qm.batch)
    entity_key: str  # 4-Tier 키 전체 (예: samsung:qm_chemical:qm.batch:B00001)
    data: dict[str, Any]  # 실제 데이터 본문
    ingest_ts: str  # raw.* 진입 시각(ISO8601, 계보 앵커). mapper 가 raw 토픽 타임스탬프(LogAppendTime)로 스탬프.
    metadata: list[StoreTarget] = field(default_factory=list)  # 이 봉투가 적재될 목적지 (mapper 가 config 에서 stamp → 와이어로 실려옴)

    # =====================================
    # Avro 역직렬화 dict → 봉투.
    #  - 아는 키만 골라 담는다 (avsc 에 필드가 늘어도 안 깨지도록 → 모르는 키는 무시)
    #  - 신원(tenant/domain)은 top-level, ingest_ts·targets 는 중첩 metadata 안 → 여기서
    #    평탄하게 풀어 쓴다. targets 는 봉투에 실려온 목적지 → 그대로 StoreTarget 으로 올린다
    #    (consumer 는 registry 재조회 없이 이 목적지로 라우팅).
    # =====================================
    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "CDMEnvelope":
        meta = value["metadata"]
        return cls(
            tenant_id=value["tenant_id"],
            domain_id=value["domain_id"],
            entity_type=value["entity_type"],
            entity_key=value["entity_key"],
            data=value.get("data") or {},
            ingest_ts=meta["ingest_ts"],
            metadata=[StoreTarget(**t) for t in (meta.get("targets") or [])],
        )
