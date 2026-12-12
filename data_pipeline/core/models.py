# =============================================================
# CDM 핵심 데이터 모델
#   - StoreTarget : 데이터 적재 대상 정의
#   - CDMEnvelope : 데이터 표준화 및 전달을 위한 공통 봉투
#
# → payload (data) 는 dict로 관리하여 도메인별 모델 추가 없이 확장 가능
# → Avro 스키마 (cdm_envelope.avsc) 로 메시지 구조를 검증
# =============================================================
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any


# -------------------------------------------------------------
# CDM 메시지 헤더
#   - 적재 대상 스토리지를 구분하는 비트마스크
#   - 비트 번호는 테넌트별 bitmapping.yaml 기준
# -------------------------------------------------------------
STORE_MASK_HEADER = "store_mask"


# -------------------------------------------------------------
# StoreTarget
#   → 데이터의 적재 목적지를 정의
#   - store          : 담당 스토리지
#   - table_or_label : 테이블 또는 노드 라벨
#   - conflict_cols  : UPSERT 충돌키 (멱등성 보장)
#   - name           : 적재 대상 고유 식별자
# -------------------------------------------------------------
@dataclass
class StoreTarget:
    name: str
    store: str
    table_or_label: str
    conflict_cols: list[str] = field(default_factory=list)


# -------------------------------------------------------------
# CDMEnvelope
#   → Raw 데이터를 표준화한 공통 메시지 봉투
#   - tenant_id  : 테넌트 식별자
#   - domain_id  : 도메인 식별자
#   - entity_type: 엔티티 유형
#   - entity_key : 엔티티 고유 식별자
#   - data       : 실제 데이터 본문 (dict)
#   - ingest_ts  : Raw 데이터 유입 시각
#   - metadata   : 적재 대상 정보 (StoreTarget 목록)
# -------------------------------------------------------------
@dataclass
class CDMEnvelope:
    tenant_id: str
    domain_id: str
    entity_type: str
    entity_key: str
    data: dict[str, Any]
    ingest_ts: str
    metadata: list[StoreTarget] = field(default_factory=list)

    # -------------------------------------------------------------
    # Avro 역직렬화 결과 → CDMEnvelope 변환
    #   - 필요한 필드만 추출
    #   - 중첩 metadata에서 ingest_ts와 targets 추출
    #   - targets를 StoreTarget 객체로 변환
    #   - 알 수 없는 필드는 무시
    # -------------------------------------------------------------
    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> CDMEnvelope:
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
