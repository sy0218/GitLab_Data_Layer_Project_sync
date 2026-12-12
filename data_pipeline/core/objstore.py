# =============================================================================
# Object Storage (S3)
#
# - 설정 및 스키마의 Single Source of Truth
# - Topic 설정, 코드사전, Raw DQ 규칙, Avro Schema를 중앙 관리
# - 컨테이너는 로컬 파일 없이 Object Storage에서 직접 조회
# - 초기 설정은 init 서비스가 저장하고, 이후 API / mc로 관리
# - 필수 환경변수 또는 필수 설정 누락 시 기동 실패 (Fail Fast)
#
# ENV:
#   CDM_OBJSTORE_ENDPOINT            : S3 엔드포인트
#   CDM_OBJSTORE_ACCESS_KEY          : 접근 키
#   CDM_OBJSTORE_SECRET_KEY          : 비밀 키
#   CDM_OBJSTORE_BUCKET              : 설정 버킷
#   CDM_OBJSTORE_TOPIC_CONFIG_PREFIX : Topic 설정 Prefix
#   CDM_OBJSTORE_CODES_KEY           : 공용 코드사전 Object Key
#   CDM_OBJSTORE_RAW_SCHEMA_PREFIX   : Raw DQ Schema Prefix
#   CDM_OBJSTORE_CDM_ENVELOPE_KEY    : CDM Avro Schema Object Key
#   CDM_OBJSTORE_STORE_BITS_KEY      : 테넌트별 Store Bit Mapping 경로
# =============================================================================
from __future__ import annotations

import functools
import io
import json
from typing import NamedTuple
from urllib.parse import urlparse

import yaml
from minio import Minio

from .env import _env


# -----------------------------------------------------------------------------
# Object Storage 설정 경로
# - Kubernetes ConfigMap(data-layer-env)의 환경변수 참조
# - 모듈 import 시 필수 경로 검증
# -----------------------------------------------------------------------------
TOPIC_CONFIG_PREFIX = _env("CDM_OBJSTORE_TOPIC_CONFIG_PREFIX")
CODES_KEY = _env("CDM_OBJSTORE_CODES_KEY")
RAW_SCHEMA_PREFIX = _env("CDM_OBJSTORE_RAW_SCHEMA_PREFIX")
CDM_ENVELOPE_KEY = _env("CDM_OBJSTORE_CDM_ENVELOPE_KEY")
# lineage_event.avsc는 lineage 모듈에서 별도 관리


# -----------------------------------------------------------------------------
# Object Storage 클라이언트
# -----------------------------------------------------------------------------
@functools.cache
def _client() -> Minio:
    url = urlparse(_env("CDM_OBJSTORE_ENDPOINT"))
    return Minio(
        url.netloc,
        access_key=_env("CDM_OBJSTORE_ACCESS_KEY"),
        secret_key=_env("CDM_OBJSTORE_SECRET_KEY"),
        secure=url.scheme == "https",
    )


def bucket_name() -> str:
    """설정 버킷 이름 반환."""
    return _env("CDM_OBJSTORE_BUCKET")


# -----------------------------------------------------------------------------
# Object 조회
# -----------------------------------------------------------------------------
def get_text(key: str) -> str:
    resp = _client().get_object(bucket_name(), key)
    try:
        return resp.read().decode("utf-8")
    finally:
        resp.close()
        resp.release_conn()


def get_json(key: str) -> dict:
    """Object를 JSON으로 역직렬화한다."""
    return json.loads(get_text(key))


def get_yaml(key: str) -> dict:
    """Object를 YAML로 역직렬화한다."""
    return yaml.safe_load(get_text(key)) or {}


# -----------------------------------------------------------------------------
# Object 저장
# -----------------------------------------------------------------------------
def put_text(key: str, text: str, content_type: str = "text/plain") -> None:
    """지정한 Object Key에 문자열을 저장한다 (기존 Object 교체)."""
    body = text.encode("utf-8")
    _client().put_object(bucket_name(), key, io.BytesIO(body), len(body), content_type=content_type)


def put_json(key: str, obj: dict) -> None:
    """Python dict를 JSON으로 직렬화하여 저장한다."""
    put_text(key, json.dumps(obj, ensure_ascii=False, indent=2) + "\n", "application/json")


# -----------------------------------------------------------------------------
# Object 목록 조회
# -----------------------------------------------------------------------------
class ObjectInfo(NamedTuple):
    """Object 메타데이터."""
    key: str
    size: int
    modified: str    # 최종 수정 시각 (ISO 8601, 없으면 빈 문자열)


def list_objects(prefix: str = "") -> list[ObjectInfo]:
    """Prefix에 해당하는 Object의 키, 크기, 수정 시각을 조회한다."""
    return sorted(
        ObjectInfo(
            key=obj.object_name,
            size=obj.size or 0,
            modified=obj.last_modified.isoformat() if obj.last_modified else "",
        )
        for obj in _client().list_objects(bucket_name(), prefix=prefix, recursive=True)
    )


def list_keys(prefix: str) -> list[str]:
    """Prefix에 해당하는 Object Key 목록을 반환한다."""
    return [info.key for info in list_objects(prefix)]


# -----------------------------------------------------------------------------
# Topic 설정 로드
#   - Object 1개 = Topic 1개
#   - Object Key: config/topics/<topic>.yaml
# -----------------------------------------------------------------------------
def topic_config_key(topic: str) -> str:
    """Topic 이름으로 설정 Object Key를 생성한다."""
    return f"{TOPIC_CONFIG_PREFIX}{topic}.yaml"


def topic_configs() -> dict[str, dict]:
    """전체 Topic 설정을 로드하여 {topic: config} 형태로 반환한다."""
    docs = {
        key.removeprefix(TOPIC_CONFIG_PREFIX).removesuffix(".yaml"): get_yaml(key)
        for key in list_keys(TOPIC_CONFIG_PREFIX)
        if key.endswith(".yaml")
    }
    if not docs:
        raise RuntimeError(f"토픽 설정 비어있음: {TOPIC_CONFIG_PREFIX} (config 버킷 시드 여부 확인 → 301-rustfs README '버킷')")
    return docs


# -----------------------------------------------------------------------------
# 공용 코드사전 로드
# -----------------------------------------------------------------------------
def codes_doc() -> dict:
    """공용 코드사전을 조회한다. Object가 없을 때만 빈 dict를 반환한다."""
    from minio.error import S3Error  # 테스트 스텁 호환

    try:
        return get_yaml(CODES_KEY)
    except S3Error as exc:
        if exc.code == "NoSuchKey":
            return {}
        raise


# -----------------------------------------------------------------------------
# Store Bit Mapping 로드
# -----------------------------------------------------------------------------
def store_bits(tenant: str) -> tuple[dict[str, int], int]:
    """테넌트별 Store 비트 매핑을 조회하고 유효성을 검증한다."""
    doc = get_yaml(_env("CDM_OBJSTORE_STORE_BITS_KEY").format(tenant=tenant))
    bits, width = doc["stores"], doc["width_bytes"]
    used = list(bits.values())
    if not used:
        raise ValueError(f"{tenant}: stores 가 비어 있음")
    if len(used) != len(set(used)):
        raise ValueError(f"{tenant}: 비트 번호 중복 {bits}")
    if min(used) < 0 or max(used) >= width * 8:
        raise ValueError(f"{tenant}: 비트 번호는 0 ~ {width * 8 - 1} (width_bytes={width})")
    return bits, width


# -----------------------------------------------------------------------------
# Raw ID 컬럼 매핑
# -----------------------------------------------------------------------------
def raw_id_columns(spec: dict, field: str = "id_columns") -> list[str]:
    """CDM 기준 컬럼 목록(id_columns / kafka_key)을 Raw 원본 컬럼명으로 역매핑한다."""
    # 칸이 빠진 것을 '빈 목록'(kafka_key 에선 = 키 off)으로 흘리지 않는다
    if field not in spec:
        raise ValueError(f"{field} 가 없음 → config/topics/<토픽>.yaml 에 추가할 것")
    to_raw: dict[str, str] = {}
    for raw_name, fspec in (spec.get("fields") or {}).items():
        out = (fspec or {}).get("to") or raw_name
        to_raw.setdefault(out, raw_name)
    return [to_raw.get(col, col) for col in (spec[field] or [])]


# -----------------------------------------------------------------------------
# Topic별 Raw ID 컬럼
# -----------------------------------------------------------------------------
def topic_raw_id_columns(field: str = "id_columns") -> dict[str, list[str]]:
    """전체 Topic의 Raw 컬럼 매핑을 생성한다 (field = id_columns → DQ required / kafka_key → 메시지 키)."""
    return {topic: raw_id_columns(doc, field) for topic, doc in topic_configs().items()}


# -----------------------------------------------------------------------------
# Topic 간 설정 규칙 검증
#   - 동일 테넌트 내 entity 중복 금지
#   - 동일 출력 컬럼은 모든 Topic에서 동일한 type / code 규칙 사용
#   - 설정 저장 API와 Consumer 기동 시 동일한 검증 로직 사용
# -----------------------------------------------------------------------------
def check_cross_topic_rules(docs: dict[str, dict]) -> None:
    """Topic 간 Entity 및 출력 컬럼 규칙의 일관성을 검증한다."""
    entity_topic: dict[tuple[str, str], str] = {}  # (tenant, entity) → 선언 Topic
    field_rule: dict[str, tuple[str, str]] = {}  # 출력 컬럼 → (규칙, 선언 Topic)

    for topic, doc in sorted(docs.items()):
        key = (doc.get("tenant"), doc.get("entity"))
        if key in entity_topic:
            raise ValueError(f"entity 중복 {key[1]!r} (tenant={key[0]!r}): {entity_topic[key]}, {topic}")
        entity_topic[key] = topic

        for raw_name, fspec in (doc.get("fields") or {}).items():
            fspec = fspec or {}
            out = fspec.get("to") or raw_name
            rule = f"code: {fspec['code']}" if "code" in fspec else f"type: {fspec.get('type')}"
            first_rule, first_topic = field_rule.setdefault(out, (rule, topic))
            if rule != first_rule:
                raise ValueError(
                    f"'{out}' 의 규칙이 토픽마다 다름: {first_topic} = {first_rule}, {topic} = {rule}")