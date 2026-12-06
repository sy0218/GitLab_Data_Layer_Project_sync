
# =============================================================================
# [Object Storage]
#   - 설정 / 스키마의 단일 원본은 Object Storage(S3)
#   - 토픽 설정, 공용 코드사전, Avro Schema, Raw DQ 규칙을 버킷에서 관리
#   - 컨테이너는 로컬 파일이나 볼륨 마운트 없이 Object Storage에서 직접 조회
#   - 초기 데이터는 init 서비스가 레포 파일을 버킷에 복사
#   - 이후 설정 변경은 API 또는 mc를 통해 버킷에 직접 반영
#   - 필수 환경변수 누락 시 기동 실패 (빈 설정으로 대체하지 않음)
#
#   ENV:
#     CDM_OBJSTORE_ENDPOINT            : S3 엔드포인트
#     CDM_OBJSTORE_ACCESS_KEY          : 접근 키
#     CDM_OBJSTORE_SECRET_KEY          : 비밀 키
#     CDM_OBJSTORE_BUCKET              : 설정 버킷
#     CDM_OBJSTORE_TOPIC_CONFIG_PREFIX : 토픽 설정 YAML prefix (config/topics/)
#     CDM_OBJSTORE_CODES_KEY           : 공용 코드사전 키 (config/_codes.yaml)
#     CDM_OBJSTORE_RAW_SCHEMA_PREFIX   : Raw DQ 규칙 prefix (schemas/raw/)
#     CDM_OBJSTORE_CDM_ENVELOPE_KEY    : CDM Envelope Avro Schema 키 (schemas/cdm_envelope.avsc)
#     CDM_OBJSTORE_STORE_BITS_KEY      : 테넌트 store 비트 매핑 키 템플릿 (config/{tenant}_bitmapping.yaml)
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


# -----------------------
# Object Storage 키 경로
#   - 값은 300 ConfigMap(data-layer-env) → 원본은 values.common.yaml 의 global.env
#   - import 시점에 읽는다 → 누락이면 워커가 기동하지 못한다
# -----------------------
TOPIC_CONFIG_PREFIX = _env("CDM_OBJSTORE_TOPIC_CONFIG_PREFIX")  # 토픽 설정 YAML (파일 이름 = 토픽 이름)
CODES_KEY = _env("CDM_OBJSTORE_CODES_KEY")                      # 공용 코드사전 / 기본 시간대
RAW_SCHEMA_PREFIX = _env("CDM_OBJSTORE_RAW_SCHEMA_PREFIX")      # Raw DQ JSON Schema
CDM_ENVELOPE_KEY = _env("CDM_OBJSTORE_CDM_ENVELOPE_KEY")        # CDM Envelope Avro Schema
# lineage_event.avsc는 lineage 모듈에서 별도 관리


# -----------------------
# Object Storage 클라이언트
# -----------------------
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
    return _env("CDM_OBJSTORE_BUCKET")


# -----------------------
# Object 조회
# -----------------------
def get_text(key: str) -> str:
    resp = _client().get_object(bucket_name(), key)
    try:
        return resp.read().decode("utf-8")
    finally:
        resp.close()
        resp.release_conn()


def get_json(key: str) -> dict:
    return json.loads(get_text(key))


def get_yaml(key: str) -> dict:
    return yaml.safe_load(get_text(key)) or {}


# -----------------------
# Object 저장
# -----------------------
def put_text(key: str, text: str, content_type: str = "text/plain") -> None:
    """동일 키에 PUT하여 기존 Object를 교체한다."""
    body = text.encode("utf-8")
    _client().put_object(bucket_name(), key, io.BytesIO(body), len(body), content_type=content_type)


def put_json(key: str, obj: dict) -> None:
    put_text(key, json.dumps(obj, ensure_ascii=False, indent=2) + "\n", "application/json")


# -----------------------
# Object 목록 조회
# -----------------------
class ObjectInfo(NamedTuple):
    """Object 목록의 한 항목. 튜플이라 `key, size, modified = info` 로도 풀린다."""
    key: str
    size: int
    modified: str    # 최종 수정 시각 (ISO 8601, 없으면 빈 문자열)


def list_objects(prefix: str = "") -> list[ObjectInfo]:
    """Object 키, 크기, 최종 수정 시각을 반환한다. 본문은 조회하지 않는다."""
    return sorted(
        ObjectInfo(
            key=obj.object_name,
            size=obj.size or 0,
            modified=obj.last_modified.isoformat() if obj.last_modified else "",
        )
        for obj in _client().list_objects(bucket_name(), prefix=prefix, recursive=True)
    )


def list_keys(prefix: str) -> list[str]:
    """지정 Prefix의 Object 키 목록을 반환한다."""
    return [info.key for info in list_objects(prefix)]


# -----------------------
# 토픽 설정 전체 로드
#   - 파일 1개 = 토픽 1개 → 파일 이름이 곧 토픽 이름 (config/topics/<토픽>.yaml)
# -----------------------
def topic_config_key(topic: str) -> str:
    """토픽 이름 → 토픽 설정 키."""
    return f"{TOPIC_CONFIG_PREFIX}{topic}.yaml"


def topic_configs() -> dict[str, dict]:
    """{토픽: 토픽 설정} → config/topics/*.yaml 전부."""
    docs = {
        key.removeprefix(TOPIC_CONFIG_PREFIX).removesuffix(".yaml"): get_yaml(key)
        for key in list_keys(TOPIC_CONFIG_PREFIX)
        if key.endswith(".yaml")
    }
    if not docs:
        raise RuntimeError(f"토픽 설정 비어있음: {TOPIC_CONFIG_PREFIX} (config 버킷 시드 여부 확인 → 301-rustfs README '버킷')")
    return docs


# -----------------------
# 공용 코드사전 로드
# -----------------------
def codes_doc() -> dict:
    """_codes.yaml 로드. Object가 없을 때만 빈 dict를 반환한다."""
    from minio.error import S3Error  # 테스트 스텁 호환을 위해 함수 내부에서 import

    try:
        return get_yaml(CODES_KEY)
    except S3Error as exc:
        if exc.code == "NoSuchKey":
            return {}
        raise


# -----------------------
# 테넌트 store 비트 매핑 로드
# -----------------------
def store_bits(tenant: str) -> tuple[dict[str, int], int]:
    """{tenant}_bitmapping.yaml 로드 / 검증 → ({store: 비트 번호}, width_bytes)."""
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


# -----------------------
# Raw ID 컬럼 매핑
# -----------------------
def raw_id_columns(spec: dict) -> list[str]:
    """CDM 기준 id_columns를 Raw 원본 컬럼명으로 변환한다 (fields 의 to 를 거꾸로)."""
    to_raw: dict[str, str] = {}
    for raw_name, fspec in (spec.get("fields") or {}).items():
        out = (fspec or {}).get("to") or raw_name
        to_raw.setdefault(out, raw_name)
    return [to_raw.get(col, col) for col in (spec.get("id_columns") or [])]


# -----------------------
# Topic별 Raw ID 컬럼 인덱스
# -----------------------
def topic_raw_id_columns() -> dict[str, list[str]]:
    """{Raw Topic: Raw ID 컬럼 목록}을 생성한다."""
    return {topic: raw_id_columns(doc) for topic, doc in topic_configs().items()}


# -----------------------
# 토픽 설정끼리의 규칙
#   - 파일 하나만 봐서는 모르는 규칙 → 저장 화면(config_admin)과 컨슈머 기동(check_coverage)이 같이 쓴다
#   - 같은 출력 이름 = 같은 type / code → 토픽마다 ts 타입이 달라지는 일을 막는다
# -----------------------
def check_cross_topic_rules(docs: dict[str, dict]) -> None:
    """entity 는 같은 테넌트 안에서 토픽끼리 겹치지 않고, 같은 출력 이름은 테넌트와 상관없이
    어느 토픽에서나 같은 규칙이어야 한다 (어기면 ValueError).

    출력 이름 규칙을 전역으로 두는 이유 → 코드사전(_codes.yaml)을 전 테넌트가 같이 쓰고,
    두 테넌트가 같은 테이블 / 라벨에 쓰면 컬럼 타입이 같아야 한다.
    """
    entity_topic: dict[tuple[str, str], str] = {}  # (tenant, entity) → 처음 선언한 토픽
    field_rule: dict[str, tuple[str, str]] = {}  # 출력 이름 → (규칙, 처음 선언한 토픽)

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