
# =============================================================================
# [Object Storage]
#   - 설정 / 스키마의 단일 원본은 Object Storage(S3)
#   - 도메인 설정, 공용 설정, Avro Schema, Raw DQ 규칙을 버킷에서 관리
#   - 컨테이너는 로컬 파일이나 볼륨 마운트 없이 Object Storage에서 직접 조회
#   - 초기 데이터는 init 서비스가 레포 파일을 버킷에 복사
#   - 이후 설정 변경은 API 또는 mc를 통해 버킷에 직접 반영
#   - 필수 환경변수 누락 시 기동 실패 (빈 설정으로 대체하지 않음)
#
#   ENV:
#     CDM_OBJSTORE_ENDPOINT           : S3 엔드포인트
#     CDM_OBJSTORE_ACCESS_KEY         : 접근 키
#     CDM_OBJSTORE_SECRET_KEY         : 비밀 키
#     CDM_OBJSTORE_BUCKET             : 설정 버킷
#     CDM_OBJSTORE_CONFIG_PREFIX      : 도메인 설정 YAML prefix (config/)
#     CDM_OBJSTORE_COMMON_KEY         : 공용 설정 키 (config/_common.yaml)
#     CDM_OBJSTORE_RAW_SCHEMA_PREFIX  : Raw DQ 규칙 prefix (schemas/raw/)
#     CDM_OBJSTORE_CDM_ENVELOPE_KEY   : CDM Envelope Avro Schema 키 (schemas/cdm_envelope.avsc)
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
CONFIG_PREFIX = _env("CDM_OBJSTORE_CONFIG_PREFIX")            # 도메인 설정 YAML
COMMON_KEY = _env("CDM_OBJSTORE_COMMON_KEY")                  # 공용 코드사전 / 필드 정의
RAW_SCHEMA_PREFIX = _env("CDM_OBJSTORE_RAW_SCHEMA_PREFIX")    # Raw DQ JSON Schema
CDM_ENVELOPE_KEY = _env("CDM_OBJSTORE_CDM_ENVELOPE_KEY")      # CDM Envelope Avro Schema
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
# 도메인 설정 전체 로드
# -----------------------
def _is_domain_config(key: str) -> bool:
    """도메인 설정 YAML인지 판별한다. `_`로 시작하는 파일(_common.yaml)은 공용 설정이라 제외한다."""
    file_name = key.removeprefix(CONFIG_PREFIX)
    return key.startswith(CONFIG_PREFIX) and file_name.endswith(".yaml") and not file_name.startswith("_")


def config_docs() -> dict[str, dict]:
    """config/*.yaml 로드. 공용 설정(_*.yaml)은 제외한다."""
    docs = {key: get_yaml(key) for key in list_keys(CONFIG_PREFIX) if _is_domain_config(key)}
    if not docs:
        raise RuntimeError(f"도메인 설정 비어있음: {CONFIG_PREFIX} (config 버킷 시드 여부 확인 → 301-rustfs README '버킷')")
    return docs


# -----------------------
# 공용 설정 로드
# -----------------------
def common_doc() -> dict:
    """_common.yaml 로드. Object가 없을 때만 빈 dict를 반환한다."""
    from minio.error import S3Error  # 테스트 스텁 호환을 위해 함수 내부에서 import

    try:
        return get_yaml(COMMON_KEY)
    except S3Error as exc:
        if exc.code == "NoSuchKey":
            return {}
        raise


# -----------------------
# Raw ID 컬럼 매핑
# -----------------------
def raw_id_columns(spec: dict) -> list[str]:
    """CDM 기준 id_columns를 Raw 원본 컬럼명으로 변환한다."""
    to_raw: dict[str, str] = {}
    for raw_name, fspec in (spec.get("fields") or {}).items():
        out = (fspec or {}).get("cdm_field") or raw_name
        to_raw.setdefault(out, raw_name)
    return [to_raw.get(col, col) for col in (spec.get("id_columns") or [])]


# -----------------------
# Topic별 Raw ID 컬럼 인덱스
# -----------------------
def topic_raw_id_columns() -> dict[str, list[str]]:
    """{Raw Topic: Raw ID 컬럼 목록}을 생성한다."""
    topics: dict[str, list[str]] = {}
    for doc in config_docs().values():
        for spec in (doc.get("entities") or {}).values():
            topic = (spec or {}).get("topic")
            if topic:
                topics[topic] = raw_id_columns(spec)
    return topics