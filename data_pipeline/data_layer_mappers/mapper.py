# =============================================================================
# [CDM Mapper]
#   - Kafka Raw 데이터를 CDM 표준 구조로 변환
#   - 토픽별 변환 규칙은 객체 스토리지 → config/topics/<토픽>.yaml 에서 관리
#   - 공용 코드사전은 객체 스토리지 → config/_codes.yaml 에서 관리
#   - 데이터 저장은 별도 Consumer(cdm_consumer_*)가 담당
#   - Avro Schema로 최종 데이터 형식 검증
# =============================================================================

from __future__ import annotations
import yaml

from .transform import EntityTransform, TransformError, compile_codes, compile_entity
from ..core.models import STORE_MASK_HEADER

__all__ = ["SourceMap", "TransformError", "load_source_map"]

# 토픽 설정에 쓸 수 있는 키 → 오타나 옛 형식(entities / defaults)은 기동 때 막는다
_REQUIRED_KEYS = {"tenant", "domain", "entity", "id_columns", "kafka_key", "targets"}
_ALLOWED_KEYS = _REQUIRED_KEYS | {"fields", "tz"}

# 공용 코드사전(_codes.yaml)에 쓸 수 있는 키
_CODES_KEYS = {"tz", "on_unknown_code", "codes"}


# =============================================================================
# [SourceMap]
#   - 토픽 1개의 YAML 설정을 메모리에 적재하고 Mapper에 변환 규칙 제공
#   - 표준화 변환기와 entity_key / 적재 목적지(targets) 정보 관리
# =============================================================================
class SourceMap:

    def __init__(self, doc: dict, transform: EntityTransform) -> None:
        self._tenant = doc["tenant"]
        self._domain = doc["domain"]
        self._entity_type = doc["entity"]
        self._id_columns = doc["id_columns"]
        self._kafka_key = doc["kafka_key"]
        self._targets = doc["targets"]
        self._transform = transform

    # -------------------------------------------------------------------------
    # 2-1. YAML 설정 로드 및 변환 규칙 초기화
    # - 토픽 설정과 공용 코드사전 병합
    # - 필수 항목 및 알 수 없는 키 검증
    # - 표준화 변환기 컴파일
    # - 설정 오류는 애플리케이션 기동 시점에 검출
    # -------------------------------------------------------------------------
    @classmethod
    def from_text(cls, text: str, origin: str, codes: dict | None = None) -> "SourceMap":
        doc = yaml.safe_load(text) or {}
        codes = codes or {}

        # -------------------------------
        # YAML 계약 규칙 검증
        # -------------------------------
        if not isinstance(doc, dict):
            raise ValueError(f"YAML 최상위는 매핑이어야 함: {origin}")

        # 1. 알 수 없는 키 (오타 / 옛 형식) → 허용 목록을 같이 보여 줘야 원인이 바로 보여서 먼저 본다
        unknown = doc.keys() - _ALLOWED_KEYS
        if unknown:
            raise ValueError(f"알 수 없는 키 {sorted(unknown)} — 허용: {sorted(_ALLOWED_KEYS)} ({origin})")

        # 2. 필수 키
        missing = _REQUIRED_KEYS - doc.keys()
        if missing:
            raise ValueError(f"{sorted(missing)} 키가 필요함: {origin}")

        # 3. Kafka 메시지 키 (순서 키) → raw 진입 + raw→cdm 두 구간이 같이 쓴다, [] = off
        #    엔티티마다 안 바뀌는 값이어야 같은 엔티티가 한 파티션에 모인다 → id_columns 안에서만 고른다
        #    (YAML 의 off 는 False 로 읽혀서 리스트인지 먼저 본다)
        kafka_key = doc["kafka_key"]
        if not isinstance(kafka_key, list):
            raise ValueError(f"kafka_key 는 리스트여야 함 → 끄려면 [] ({kafka_key!r}, {origin})")
        bad = [c for c in kafka_key if c not in doc["id_columns"]]
        if bad:
            raise ValueError(f"kafka_key {bad} 는 id_columns 안에서만 고를 수 있음 "
                             f"(id_columns: {doc['id_columns']}, {origin})")

        unknown = codes.keys() - _CODES_KEYS
        if unknown:
            raise ValueError(f"_codes.yaml 에 알 수 없는 키 {sorted(unknown)} — 허용: {sorted(_CODES_KEYS)}")

        # -------------------------------
        # 공통 코드사전 및 타임존 초기화
        # -------------------------------
        tz_name = doc.get("tz") or codes.get("tz") or "Asia/Seoul"
        on_unknown = codes.get("on_unknown_code") or "reject"
        if on_unknown not in ("reject", "passthrough"):
            raise ValueError(f"on_unknown_code: reject|passthrough 만 허용 ({on_unknown!r})")

        codesets = compile_codes(codes.get("codes"), on_unknown)

        # -------------------------------
        # 표준화 변환기 (fields 가 없으면 Raw 컬럼 그대로 통과)
        # -------------------------------
        entity_type = doc["entity"]
        fields = doc.get("fields") or {}
        transform = compile_entity(entity_type, fields, codesets, tz_name)

        # ---------------------------------------------------------------------
        # 표준화 결과 기준 ID 컬럼 검증
        # - id_columns 및 Postgres conflict_cols 는 CDM 출력 컬럼이어야 함
        # - 잘못된 키 설정으로 entity_key 및 DB 충돌 처리가 깨지는 것을 방지
        # ---------------------------------------------------------------------
        if fields:
            out_names = transform.output_names

            bad = [c for c in doc["id_columns"] if c not in out_names]
            if bad:
                raise ValueError(
                    f"{entity_type!r}: id_columns {bad} 가 fields 의 출력 이름에 없음 "
                    f"(fields 산출: {sorted(out_names)})")

            for target in doc["targets"]:
                if (target or {}).get("store") != "Postgres":
                    continue

                bad = [c for c in (target.get("conflict_cols") or []) if c not in out_names]
                if bad:
                    raise ValueError(
                        f"{entity_type!r}: target {target.get('name')!r} conflict_cols {bad} 가 "
                        f"fields 의 출력 이름에 없음")

        return cls(doc, transform)

    # -------------------------------------------------------------------------
    # 2-2. Raw 데이터 표준화
    # - fields 설정에 따라 컬럼명, 타입, 날짜, 코드값 변환
    # - 원본 row 는 변경하지 않음
    # - 변환 실패 시 TransformError 발생
    # -------------------------------------------------------------------------
    def standardize(self, row: dict) -> dict:
        return self._transform.apply(row)

    # -------------------------------------------------------------------------
    # 2-2-1. CDM 토픽 메시지 키 (순서 키)
    # - kafka_key 컬럼으로 entity_key 와 같은 모양을 만든다
    #   → kafka_key == id_columns 이면 entity_key 와 바이트까지 같다 (파티션 그대로)
    # - kafka_key 가 [] 이면 None → 파티션 무작위 (순서 보장 없음)
    # -------------------------------------------------------------------------
    def kafka_key(self, row: dict) -> str | None:
        if not self._kafka_key:
            return None
        key_part = ":".join(
            ("" if (v := row.get(col)) is None else str(v)).replace(" ", "T")
            for col in self._kafka_key
        )
        return f"{self._tenant}:{self._domain}:{self._entity_type}:{key_part}"

    # -------------------------------------------------------------------------
    # 2-3. CDM 표준 구조 생성
    # - entity_key 및 적재 목적지(targets) 생성
    # - 최종 결과는 Avro 직렬화 가능한 CDM 구조
    # -------------------------------------------------------------------------
    def canonicalize(self, row: dict, ingest_ts: str) -> dict:

        # 복합 ID 컬럼을 결합하여 Entity 고유 키 생성
        # - None 은 빈 문자열로 처리
        # - 날짜/시간의 공백은 ISO 구분자(T)로 변환
        id_part = ":".join(
            ("" if (v := row.get(col)) is None else str(v)).replace(" ", "T")
            for col in self._id_columns
        )
        entity_key = f"{self._tenant}:{self._domain}:{self._entity_type}:{id_part}"

        # 데이터 저장 목적지 정보 구성
        # - 실제 저장은 Consumer가 담당
        targets = [
            {
                "name": target_dict["name"],
                "store": target_dict["store"],
                "table_or_label": target_dict["table_or_label"],
                "conflict_cols": target_dict.get("conflict_cols") or [],
            }
            for target_dict in self._targets
        ]

        # ---------------------------------------------------------------------
        # 최종 CDM Envelope 생성
        # - 식별 정보: tenant_id, domain_id, entity_type, entity_key
        # - data: 표준화된 데이터
        # - metadata: 수집 시각 및 적재 목적지
        # - Avro Schema 검증 후 CDM 토픽으로 발행
        # ---------------------------------------------------------------------
        return {
            "tenant_id": self._tenant,
            "domain_id": self._domain,
            "entity_type": self._entity_type,
            "entity_key": entity_key,
            "data": row,
            "metadata": {
                "ingest_ts": ingest_ts,
                "targets": targets,
            },
        }
    
    
    @property
    def tenant(self) -> str:
        return self._tenant

    # -------------------------------------------------------------------------
    # 2-4. Store 비트마스크 헤더 생성
    # - targets에 등록된 Store의 비트를 활성화하여 바이너리 헤더 생성
    # - 토픽별 대상 Store는 고정되므로 생성한 헤더를 재사용
    # → 비트 매핑이 없는 Store는 설정 오류로 기동 실패
    # -------------------------------------------------------------------------
    def store_headers(self, bits: dict[str, int], width: int) -> list[tuple[str, bytes]]:
        mask = 0
        for target in self._targets:
            store = target["store"]
            if store not in bits:
                raise ValueError(f"{self._tenant}: store {store!r} 가 비트 매핑에 없음")
            mask |= 1 << bits[store]
        return [(STORE_MASK_HEADER, mask.to_bytes(width, "little"))]


# =============================================================================
# 3. SourceMap 로더
# - 객체 스토리지 설정 버킷에서 토픽 YAML 및 공용 코드사전 로드
# - 토픽 설정이 없으면(미등록 토픽) NoSuchKey 로 기동 실패
# =============================================================================

def load_source_map(topic: str) -> SourceMap:
    from ..core import objstore

    key = objstore.topic_config_key(topic)
    return SourceMap.from_text(objstore.get_text(key), key, codes=objstore.codes_doc())
