# =============================================================================
# [CDM Mapper]
#   - Kafka Raw 데이터를 CDM 표준 구조로 변환
#   - 도메인별 변환 규칙은 객체 스토리지 → config/<domain>.yaml 에서 관리
#   - 공통 코드사전 및 필드는 객체 스토리지 → config/_common.yaml 에서 관리
#   - 데이터 저장은 별도 Consumer(cdm_consumer_*)가 담당
#   - Avro Schema로 최종 데이터 형식 검증
# =============================================================================

from __future__ import annotations
import yaml

from .transform import CodeSet, EntityTransform, TransformError, compile_codes, compile_entity

__all__ = ["SourceMap", "CanonicalizeError", "TransformError", "load_source_map"]


# =============================================================================
# [CanonicalizeError]
#   - 사용자 정의 예외
# =============================================================================
class CanonicalizeError(ValueError):
    """등록되지 않은 Raw 토픽으로 CDM 변환에 실패한 경우."""


# =============================================================================
# [SourceMap]
#   - 도메인 YAML 설정을 메모리에 적재하고 Mapper에 변환 규칙 제공
#   - 토픽별 Entity 정보와 표준화 변환기 관리
# =============================================================================
class SourceMap:

    def __init__(
        self,
        defaults: dict,
        topics: dict[str, dict],
        transforms: dict[str, EntityTransform] | None = None
    ) -> None:
        self._defaults = defaults
        self._topics = topics
        self._transforms = transforms or {}

    # -------------------------------------------------------------------------
    # 2-1. YAML 설정 로드 및 변환 규칙 초기화
    # - 도메인 설정과 공통 설정 병합
    # - 필수 항목 및 중복 토픽 검증
    # - Entity별 표준화 변환기 컴파일
    # - 설정 오류는 애플리케이션 기동 시점에 검출
    # -------------------------------------------------------------------------
    @classmethod
    def from_text(cls, text: str, origin: str, common: dict | None = None) -> "SourceMap":
        raw = yaml.safe_load(text) or {}
        common = common or {}

        # 기본 설정 및 Entity 정의 추출
        defaults = raw.get("defaults") or {
            k: raw[k] for k in ("tenant", "domain") if k in raw
        }
        entities = raw.get("entities") or {}

        # -------------------------------
        # YAML 계약 규칙 검증
        # -------------------------------
        # 1. 필수 설정 검증
        for need in ("tenant", "domain"):
            if need not in defaults:
                raise ValueError(f"defaults.{need} 누락: {origin}")
        if not entities:
            raise ValueError(f"빈 엔티티 맵: {origin}")

        # 2. 공통 설정은 _common.yaml 에서만 관리
        for banned in ("codes", "common_fields"):
            if banned in raw:
                raise ValueError(f"{banned} 는 _common.yaml 에서만 정의: {origin}")

        # -------------------------------
        # 공통 코드사전 및 타임존 초기화
        # -------------------------------
        tz_name = raw.get("tz") or common.get("tz") or "Asia/Seoul"
        on_unknown = common.get("on_unknown_code") or "reject"
        if on_unknown not in ("reject", "passthrough"):
            raise ValueError(f"on_unknown_code: reject|passthrough 만 허용 ({on_unknown!r})")

        codesets: dict[str, CodeSet] = compile_codes(common.get("codes"), on_unknown)
        common_fields = common.get("common_fields") or {}

        # ---------------------------------------------------------------------
        # Entity → Raw 토픽 역인덱스 구성
        # - 토픽을 기준으로 Entity 설정을 조회할 수 있도록 구성
        # ---------------------------------------------------------------------
        topics: dict[str, dict] = {}
        transforms: dict[str, EntityTransform] = {}

        for entity_type, spec in entities.items():

            # Entity 필수 설정 검증
            if not isinstance(spec, dict) or not {"topic", "id_columns", "targets"} <= spec.keys():
                raise ValueError(f"{entity_type!r}: 'topic'/'id_columns'/'targets' 키가 필요함")

            topic = spec["topic"]

            # 토픽 중복 등록 방지
            if topic in topics:
                raise ValueError(f"토픽 중복: {topic!r} (엔티티 {entity_type!r})")

            topics[topic] = {**spec, "entity_type": entity_type}

            # fields 선언이 있는 Entity만 표준화 변환기 생성
            fields = spec.get("fields") or {}
            if not fields:
                continue

            transforms[topic] = compile_entity(entity_type, fields, common_fields, codesets, tz_name)

            # -----------------------------------------------------------------
            # 표준화 결과 기준 ID 컬럼 검증
            # - id_columns 및 Postgres conflict_cols 는 CDM 출력 컬럼이어야 함
            # - 잘못된 키 설정으로 entity_key 및 DB 충돌 처리가 깨지는 것을 방지
            # -----------------------------------------------------------------
            out_names = transforms[topic].output_names

            bad = [c for c in spec["id_columns"] if c not in out_names]
            if bad:
                raise ValueError(
                    f"{entity_type!r}: id_columns {bad} 가 fields 의 출력 이름에 없음 "
                    f"(fields 산출: {sorted(out_names)})")

            for target in spec["targets"]:
                if (target or {}).get("store") != "Postgres":
                    continue

                bad = [c for c in (target.get("conflict_cols") or []) if c not in out_names]
                if bad:
                    raise ValueError(
                        f"{entity_type!r}: target {target.get('name')!r} conflict_cols {bad} 가 "
                        f"fields 의 출력 이름에 없음")

        return cls(defaults, topics, transforms)

    # -------------------------------------------------------------------------
    # 2-2. Raw 데이터 표준화
    # - fields 설정에 따라 컬럼명, 타입, 날짜, 코드값 변환
    # - 원본 row 는 변경하지 않음
    # - 변환 실패 시 TransformError 발생
    # -------------------------------------------------------------------------
    def standardize(self, topic: str, row: dict) -> dict:
        transform = self._transforms.get(topic)
        return transform.apply(row) if transform is not None else row

    # -------------------------------------------------------------------------
    # 2-3. CDM 표준 구조 생성
    # - Raw 토픽에 등록된 Entity 설정 적용
    # - entity_key 및 적재 목적지(targets) 생성
    # - 최종 결과는 Avro 직렬화 가능한 CDM 구조
    # -------------------------------------------------------------------------
    def canonicalize(self, topic: str, row: dict, ingest_ts: str) -> dict:

        # 등록된 Raw 토픽인지 확인
        try:
            spec = self._topics[topic]
        except KeyError:
            raise CanonicalizeError(
                f"미등록 raw 토픽: {topic} (등록됨: {sorted(self._topics)})"
            ) from None

        tenant = self._defaults["tenant"]
        domain = self._defaults["domain"]
        entity = spec["entity_type"]

        # 복합 ID 컬럼을 결합하여 Entity 고유 키 생성
        # - None 은 빈 문자열로 처리
        # - 날짜/시간의 공백은 ISO 구분자(T)로 변환
        id_part = ":".join(
            ("" if (v := row.get(col)) is None else str(v)).replace(" ", "T")
            for col in spec["id_columns"]
        )
        entity_key = f"{tenant}:{domain}:{entity}:{id_part}"

        # 데이터 저장 목적지 정보 구성
        # - 실제 저장은 Consumer가 담당
        targets = [
            {
                "name": target_dict["name"],
                "store": target_dict["store"],
                "table_or_label": target_dict["table_or_label"],
                "conflict_cols": target_dict.get("conflict_cols") or [],
            }
            for target_dict in spec["targets"]
        ]

        # ---------------------------------------------------------------------
        # 최종 CDM Envelope 생성
        # - 식별 정보: tenant_id, domain_id, entity_type, entity_key
        # - data: 표준화된 데이터
        # - metadata: 수집 시각 및 적재 목적지
        # - Avro Schema 검증 후 CDM 토픽으로 발행
        # ---------------------------------------------------------------------
        return {
            "tenant_id": tenant,
            "domain_id": domain,
            "entity_type": entity,
            "entity_key": entity_key,
            "data": row,
            "metadata": {
                "ingest_ts": ingest_ts,
                "targets": targets,
            },
        }


# =============================================================================
# 3. SourceMap 로더
# - 객체 스토리지 설정 버킷에서 도메인 YAML 및 공통 설정 로드
# - Mapper 기동 시 필요한 계약을 → SourceMap으로 초기화
# =============================================================================

def load_source_map(domain: str) -> SourceMap:
    from ..core import objstore

    key = f"{objstore.CONFIG_PREFIX}{domain}.yaml"
    return SourceMap.from_text(objstore.get_text(key), key, common=objstore.common_doc())