"""설정·스키마 오브젝트 저장소 — MinIO(S3) 하나가 단일 원본.

도메인 설정(config/<domain>.yaml), CDM 봉투 Avro, raw DQ 규칙(JSON Schema)의
단일 원본은 이 버킷이다. 컨테이너는 로컬 파일도 바인드 마운트도 보지 않는다
(그래서 설정을 바꿔도 이미지 재빌드/마운트 변경이 필요 없다).

버킷 채우기는 compose 의 minio-init 서비스(레포 파일 → 버킷 mirror)가 하고,
이후 수정은 화면(도메인 설정 /api/objects · raw DQ 규칙 /api/quality) 또는
mc 로 버킷에 직접 한다.

env (누락 시 첫 접근에서 기동 실패 — '조용한 빈 설정' 금지):
- CDM_OBJSTORE_ENDPOINT   : S3 주소 — 노드 로컬 minio-lb (예: http://127.0.0.1:9002)
- CDM_OBJSTORE_ACCESS_KEY / CDM_OBJSTORE_SECRET_KEY
- CDM_OBJSTORE_BUCKET     : 설정 버킷 (예: config)
"""
from __future__ import annotations

import functools
import io
import json
from urllib.parse import urlparse

import yaml
from minio import Minio

from .env import _env

# 키 레이아웃 = 레포 디렉토리 구조 그대로 (minio-init 이 이 모양으로 mirror 한다)
CONFIG_PREFIX = "config/"                        # config/<domain>.yaml
COMMON_KEY = "config/_common.yaml"               # 전 도메인 공용(코드사전·공통필드) — 도메인 문서 아님
RAW_SCHEMA_PREFIX = "schemas/raw/"               # schemas/raw/<topic>.schema.json
CDM_ENVELOPE_KEY = "schemas/cdm_envelope.avsc"
# lineage_event.avsc 는 data_lineage 휠이 자기 SCHEMA_KEY 로 직접 읽는다(여기 상수 불필요).


@functools.cache
def _client() -> tuple[Minio, str]:
    url = urlparse(_env("CDM_OBJSTORE_ENDPOINT"))
    client = Minio(
        url.netloc,
        access_key=_env("CDM_OBJSTORE_ACCESS_KEY"),
        secret_key=_env("CDM_OBJSTORE_SECRET_KEY"),
        secure=url.scheme == "https",
    )
    return client, _env("CDM_OBJSTORE_BUCKET")


def bucket_name() -> str:
    return _client()[1]


def get_text(key: str) -> str:
    client, bucket = _client()
    resp = client.get_object(bucket, key)
    try:
        return resp.read().decode("utf-8")
    finally:
        resp.close()
        resp.release_conn()


def get_json(key: str) -> dict:
    return json.loads(get_text(key))


def get_yaml(key: str) -> dict:
    return yaml.safe_load(get_text(key)) or {}


def put_text(key: str, text: str, content_type: str = "text/plain") -> None:
    """같은 키 PUT 은 원자적 교체다 — 부분 기록이 보이지 않는다."""
    client, bucket = _client()
    body = text.encode("utf-8")
    client.put_object(bucket, key, io.BytesIO(body), len(body), content_type=content_type)


def put_json(key: str, obj: dict) -> None:
    put_text(key, json.dumps(obj, ensure_ascii=False, indent=2) + "\n", "application/json")


def list_keys(prefix: str) -> list[str]:
    client, bucket = _client()
    return sorted(o.object_name for o in client.list_objects(bucket, prefix=prefix, recursive=True))


def list_objects(prefix: str = "") -> list[tuple[str, int, str]]:
    """(키, 바이트, 최종수정 ISO8601) — 화면 목록용. 본문은 읽지 않는다(키가 많아도 가볍다)."""
    client, bucket = _client()
    return sorted(
        (o.object_name, o.size or 0, o.last_modified.isoformat() if o.last_modified else "")
        for o in client.list_objects(bucket, prefix=prefix, recursive=True)
    )


# =====================================
# config/*.yaml 전수 로드 → {키: 파싱된 문서} (도메인 문서만)
#   config 가 비어 있으면 예외 — 설정 누락을 '조용한 빈 인덱스'로 흘려보내지 않는다.
#   파일명이 `_` 로 시작하는 키(_common.yaml)는 도메인이 아니라 공용 사전이므로 제외 —
#   포함시키면 check_coverage 의 'entities 필수' 검증에 걸려 전 컨슈머가 기동 실패한다.
# =====================================
def config_docs() -> dict[str, dict]:
    docs = {
        k: get_yaml(k)
        for k in list_keys(CONFIG_PREFIX)
        if k.endswith(".yaml") and not k.removeprefix(CONFIG_PREFIX).startswith("_")
    }
    if not docs:
        raise RuntimeError(f"도메인 설정 비어있음: {CONFIG_PREFIX} (minio-init 실행 여부 확인)")
    return docs


# =====================================
# 공용 설정(_common.yaml) 로드 — '키 부재'만 빈 dict.
#   공용 사전(코드값·공통필드)을 안 쓰는 도메인만 있을 수 있으므로 부재는 오류가 아니다.
#   도메인 YAML 이 공용 이름을 참조하는데 정의가 없으면 SourceMap 검증이 잡는다.
#   그 외(인증 실패·버킷 없음·네트워크)는 그대로 던진다 — 일시 장애를 '빈 공용 사전'으로
#   위장하면 "미정의 공통필드 참조" 오진이 되고, 모듈 원칙(조용한 빈 설정 금지)에 어긋난다.
# =====================================
def common_doc() -> dict:
    from minio.error import S3Error  # 모듈 상단 import 를 늘리지 않는다(테스트 스텁 호환)

    try:
        return get_yaml(COMMON_KEY)
    except S3Error as exc:
        if exc.code == "NoSuchKey":  # 공용 문서 없음 = 빈 사전
            return {}
        raise


# =====================================
# {raw 토픽: raw id_columns} 인덱스 — 발행(키)·DQ(required) 쪽의 단일 구현.
#
# YAML 의 id_columns 는 CDM 표준 이름이다(mapper 의 entity_key 조립용). 그러나 raw 토픽에
# 키를 싣는 쪽(airflow publisher · tcp_socket)과 raw 행을 검증하는 쪽(DQ required)은
# 표준화 '이전'의 raw 행을 다루므로, fields 의 cdm_field 선언을 역으로 타서 raw 컬럼명으로
# 되돌려 준다. fields 가 없는 레거시 도메인은 id_columns 가 곧 raw 이름이다.
#
# ⚠ 같은 역매핑의 사본이 data_layer_airflow/utils/cdm_config.py 에 하나 더 있다(airflow 이미지에는
#   cdm 패키지가 없어서). 규칙을 바꾸면 그쪽도 같이 고칠 것.
# =====================================
def raw_id_columns(spec: dict) -> list[str]:
    """엔티티 spec 하나의 id_columns(CDM 이름) → raw 컬럼명 리스트."""
    to_raw: dict[str, str] = {}
    for raw_name, fspec in (spec.get("fields") or {}).items():
        out = (fspec or {}).get("cdm_field") or raw_name
        to_raw.setdefault(out, raw_name)
    return [to_raw.get(col, col) for col in (spec.get("id_columns") or [])]


def topic_raw_id_columns() -> dict[str, list[str]]:
    """{raw 토픽명: raw id_columns} — register_data_quality_schemas · tcp_socket 공용."""
    topics: dict[str, list[str]] = {}
    for raw in config_docs().values():
        for spec in (raw.get("entities") or {}).values():
            topic = (spec or {}).get("topic")
            if topic:
                topics[topic] = raw_id_columns(spec)
    return topics
