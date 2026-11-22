# ==========================================================
# [CDM Mapper]
# - Kafka raw 데이터를 받아 CDM 표준 형식으로 변환하는 컴포넌트.
#
# - 도메인별 변환 규칙은 MinIO 설정 버킷의 config/<domain>.yaml 에서 관리한다 (cdm.core.objstore).
#   전 도메인 공용 사전(코드값·공통필드·tz)은 config/_common.yaml — 로드 시 병합한다.
# - Mapper는 raw 를 표준화(standardize: 이름/타입/날짜/코드값 — fields 선언)한 뒤
#   CDM 구조로 변환하고, 어디에 저장할지(target) 정보까지 함께 기록한다.
# - CDM 데이터만 보면 데이터 구조와 메타정보를 알 수 있다 (data = 표준형).
#
# - 데이터 형식 검증은 Avro Schema가 담당한다.
# - 실제 DB/스토리지 저장은 데이터 소스별 Consumer(cdm_consumer_*)가 담당한다.
# ==========================================================
from __future__ import annotations
import yaml

from .transform import CodeSet, EntityTransform, TransformError, compile_codes, compile_entity

__all__ = ["SourceMap", "CanonicalizeError", "TransformError", "load_source_map"]

# ==========================================================
# 사용자 정의 예외 (아! 캐노니컬 과정에서 실패했구나)
# ==========================================================
class CanonicalizeError(ValueError):
    """미등록 토픽 → raw 를 CDM 봉투 '모양조차' 못 만드는 경우."""


# ==========================================================
# [SourceMap 클래스]
# → YAML 설정을 메모리에 올려놓는 객체입니다.
#
# [객체 생성 방식]
# 1) 직접 생성
#     - SourceMap(defaults, topics)
# 2) YAML 기반 생성
#     - SourceMap.from_text(yaml_text, origin)
#
# YAML 기반 생성은 @classmethod로 구현하여 → 복잡한 변환 로직을 클래스 내부에 숨긴다.
# 사용자는 YAML 본문만 전달하면 SourceMap 객체를 생성할 수 있다.
#
# [장점]
# - 객체 생성 책임을 클래스가 가지며 → 복잡한 변환 로직을 숨기며 + 호출 코드가 단순해짐
# - 객체 생성 방식을 여러 개 둘수 있다.
#
# [단점]
# - 추상화가 늘어남 → 내부에서 무슨 일을 하는지 바로 보이지 않음
# ==========================================================
class SourceMap:

    def __init__(self, defaults: dict, topics: dict[str, dict],
                 transforms: dict[str, EntityTransform] | None = None) -> None:
        self._defaults = defaults
        self._topics = topics
        self._transforms = transforms or {}

    # ==========================================================
    # 도메인 YAML 한 장(본문) → SourceMap (기동 시 1회).
    # origin 은 오류 메시지용 출처 표기(오브젝트 키).
    # common 은 config/_common.yaml 파싱본(코드사전·공통필드·tz) — 없으면 빈 사전.
    # 선언 오류(미정의 코드셋/공통필드 참조, 알 수 없는 연산자, id_columns 불일치)는
    # 전부 여기서 죽는다 — entity_key 가 빈 키로 조용히 붕괴하는 사고를 기동 시점에 막는다.
    # ==========================================================
    @classmethod
    def from_text(cls, text: str, origin: str, common: dict | None = None) -> "SourceMap":
        raw = yaml.safe_load(text) or {}
        common = common or {}
        # tenant/domain 은 defaults 블록(구형) 또는 최상위 키(신형) 어느 쪽이든 허용
        defaults = raw.get("defaults") or {
            k: raw[k] for k in ("tenant", "domain") if k in raw
        }
        entities = raw.get("entities") or {}

        # defaults 2종(tenant/domain) Check
        for need in ("tenant", "domain"):
            if need not in defaults:
                raise ValueError(f"defaults.{need} 누락: {origin}")
        if not entities:
            raise ValueError(f"빈 엔티티 맵: {origin}")

        # 코드사전/공통필드의 단일 출처는 _common.yaml — 도메인 문서에 두면 정본이 갈린다
        for banned in ("codes", "common_fields"):
            if banned in raw:
                raise ValueError(f"{banned} 는 _common.yaml 에서만 정의: {origin}")

        # 공용 사전 컴파일 — tz 만 도메인 override 허용(해외 원천 대비)
        tz_name = raw.get("tz") or common.get("tz") or "Asia/Seoul"
        on_unknown = common.get("on_unknown_code") or "reject"
        if on_unknown not in ("reject", "passthrough"):
            raise ValueError(f"on_unknown_code: reject|passthrough 만 허용 ({on_unknown!r})")
        codesets: dict[str, CodeSet] = compile_codes(common.get("codes"), on_unknown)
        common_fields = common.get("common_fields") or {}

        # ==========================================================
        # entity_type 키 → topic 키로 역인덱스.
        # topics = {
        #   "raw.qm.qm-chemical.batches": {
        #     "topic": "raw.qm.qm-chemical.batches",
        #     "id_columns": ["id"],
        #     "targets": [...],
        #     "entity_type": "qm.batch"
        #   },
        #
        #   "raw.qm.qm-chemical.qc-results": {
        #     "topic": "raw.qm.qm-chemical.qc-results",
        #     "id_columns": ["id"],
        #     "targets": [...],
        #     "entity_type": "qm.qc_result"
        #   },
        #   ...
        # }
        # ==========================================================
        topics: dict[str, dict] = {}
        transforms: dict[str, EntityTransform] = {}
        for entity_type, spec in entities.items():

            if not isinstance(spec, dict) or not {"topic", "id_columns", "targets"} <= spec.keys():
                raise ValueError(f"{entity_type!r}: 'topic'/'id_columns'/'targets' 키가 필요함")
            topic = spec["topic"]

            if topic in topics:
                raise ValueError(f"토픽 중복: {topic!r} (엔티티 {entity_type!r})")
            topics[topic] = {**spec, "entity_type": entity_type} # 키였던 entity_type 을 본문에 주입

            # fields 선언 → 표준화 변환기 컴파일 (없으면 레거시 passthrough 도메인)
            fields = spec.get("fields") or {}
            if not fields:
                continue
            transforms[topic] = compile_entity(entity_type, fields, common_fields, codesets, tz_name)

            # id_columns / Postgres conflict_cols 는 CDM 이름 — 표준화 결과에 실제로 존재하는
            # 이름인지 기동 시 검증한다. 어긋나면 entity_key 가 빈 값으로 전부 같은 키가 되고
            # (row.get(col,"")), 파티션 키·lineage 앵커까지 조용히 붕괴하기 때문.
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

    # =====================================
    # raw 행 → 표준화된 새 dict (fields 선언이 없으면 원본 그대로).
    # 원본 row 는 절대 변형하지 않는다 — DQ 게이트가 raw 원본을 계속 검증해야 하고,
    # DLQ 재투입도 원본 바이트 기준이다. 실패는 TransformError → mapper 가 DLQ 로.
    # =====================================
    def standardize(self, topic: str, row: dict) -> dict:
        transform = self._transforms.get(topic)
        return transform.apply(row) if transform is not None else row

    # =====================================
    # raw 한 행 → CDM 표준화 / 미등록 토픽 이면 CanonicalizeError
    # 반환 dict는 Avro 스키마와 같은 구조 → 바로 Avro 직렬화 가능
    # =====================================
    def canonicalize(self, topic: str, row: dict, ingest_ts: str) -> dict:
        try:
            spec = self._topics[topic]
        except KeyError:
            raise CanonicalizeError(
                f"미등록 raw 토픽: {topic} (등록됨: {sorted(self._topics)})"
            ) from None # from None로 → KeyError 내용을 숨긴다.

        tenant = self._defaults["tenant"]
        domain = self._defaults["domain"]
        entity = spec["entity_type"]

        # id 추출: id_columns 를 ':' 로 결합(복합키 지원). 컬럼이 없거나 None 이면 '' 로
        # 들어간다 — str(None)="None" 리터럴이 키/파티션에 박히는 것 방지 (표준화가
        # 빈 문자열을 None 으로 접으므로 결측 표현을 부재와 동일하게 맞춘다).
        # ts 의 'YYYY-MM-DD HH:MM:SS' 공백은 키에 그대로 두면 안 되므로 ISO 'T' 로 바꾼다
        # (키 문자열만 — data(payload)는 원본 그대로 둔다).
        id_part = ":".join(
            ("" if (v := row.get(col)) is None else str(v)).replace(" ", "T")
            for col in spec["id_columns"]
        )
        entity_key = f"{tenant}:{domain}:{entity}:{id_part}"

        # 적재 목적지 → 해당 raw를 "어디에 저장할지"에 대한 정보
        targets = [
            {
                "name": target_dict["name"],
                "store": target_dict["store"],
                "table_or_label": target_dict["table_or_label"],
                "conflict_cols": target_dict.get("conflict_cols") or [],
            }
            for target_dict in spec["targets"]
        ]

        # ==========================================================
        # [최종 CDM 표준화]
        #   - data 는 raw 행 그대로
        #   - 스키마 검증은 Avro 가 produce 때 체크 (raw.kafka → CDM Topic)
        #   - 신원 + data = top-level
        #   - metadata = 데이터를 설명하는 부가 정보 (예: 수집 시간, 저장 위치 등)
        # ==========================================================
        return {
            "tenant_id": tenant,
            "domain_id": domain,
            "entity_type": entity,
            "entity_key": entity_key,
            "data": row,
            "metadata": {
                "ingest_ts": ingest_ts,  # kafka raw 진입 시각
                "targets": targets,      # 적재 목적지 → consumer 가 이 값으로 라우팅
            },
        }


# ==========================================================
# 도메인 이름으로 config/<domain>.yaml + config/_common.yaml 로드 (MinIO 설정 버킷)
#   objstore 는 여기서만 지연 import — SourceMap/transform 단위 테스트가 minio 없이 돈다.
# ==========================================================
def load_source_map(domain: str) -> SourceMap:
    from ..core import objstore

    key = f"{objstore.CONFIG_PREFIX}{domain}.yaml"
    return SourceMap.from_text(objstore.get_text(key), key, common=objstore.common_doc())
