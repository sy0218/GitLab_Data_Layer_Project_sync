"""데이터레이어 객체 관리 — data-layer-api /api/objects/* 의 백엔드 로직.

설정 버킷(cdm.core.objstore)에 든 오브젝트를 화면에서 보고, 도메인 설정만 편집한다.

    보기(4종)  config/*.yaml · schemas/*.avsc · schemas/raw/*.json · debezium/connect_json/*.json
    쓰기(1종)  config/*.yaml 만
    (위 경로는 기본값 → 실제 prefix 는 CDM_OBJSTORE_* env, 원본 values.common.yaml global.env)

쓰기를 도메인 설정으로 좁힌 이유:
    - *.avsc 는 와이어 계약이다. 바꾸면 mapper/consumer 코드도 같이 바뀌어야 해서
      화면에서 고칠 수 있게 하면 파이프라인이 조용히 깨진다.
    - schemas/raw/*.json 은 이미 'raw 스키마' 화면(/api/quality)이 검증·SR 등록·매퍼
      재기동까지 묶어서 담당한다. 두 화면이 같은 오브젝트를 쓰면 규칙 판정이 갈린다.
    - connect_json 은 'CDC 등록' 화면이 붙여넣어 쓰는 예시일 뿐 코드가 읽지 않는다.

검증은 SourceMap.from_text 를 그대로 쓴다 — mapper 가 기동 시 하는 판정과 갈리면
"화면에선 저장됐는데 매퍼가 안 뜬다"가 되기 때문이다.

저장은 버킷만 바꾼다 — 워커는 도메인 설정을 기동 시 1회 읽으므로 재기동해야 반영된다.
재기동은 이 모듈이 하지 않는다(운영 명령으로만): docker compose restart <서비스>.

전제: CDM_OBJSTORE_* env → 300 ConfigMap data-layer-env / Secret data-layer-secrets (화면 분류 prefix 2개 포함).
"""
from __future__ import annotations

import logging
import re

import yaml

from cdm.core import objstore
from cdm.core.env import _env
from cdm.data_layer_mappers.mapper import SourceMap

log = logging.getLogger("cdm.config_admin")

# 도메인명 = 오브젝트 키의 파일명이자 매퍼 워커가 넘기는 인자다. 소문자/숫자/밑줄로 좁힌다.
_DOMAIN_RE = re.compile(r"^[a-z][a-z0-9_]*$")

# 신규 도메인 뼈대.
# ⚠ targets 를 일부러 비워 둔다 — 여기에 타겟을 적는 순간 그 store 의 컨슈머는
#   대응하는 전처리 칸(cdm_consumer_*/preprocess)이 없으면 기동 검증(check_coverage)에서
#   죽는다. 즉 '설정 먼저, 칸은 나중'이 안전한 순서다. 칸을 만든 뒤 targets 를 채울 것.
DOMAIN_TEMPLATE = """\
# =============================================================================
# {domain} 도메인 설정
# =============================================================================
# defaults  : 4-Tier 키의 앞 2티어 (tenant / domain)
# entities  : entity_type -> 원천 토픽 + 표준화 선언(fields) + UPSERT 충돌키 + 적재 목적지
#
# fields    : 표준화 선언 — 왼쪽 = raw 컬럼명, 오른쪽 = 무엇으로 바꾸나.
#   cdm_field: X → CDM 표준 이름 X 로 개명 + _common.yaml common_fields.X 규칙 적용
#   type: T      → 타입 캐스팅 (string|int|float|bool|datetime|csv)
#   code: C      → _common.yaml codes.C 코드사전으로 값 표준화
#   선언 안 한 컬럼은 그대로 통과. id_columns/conflict_cols 는 CDM 이름(표준화 이후) 기준.
#   RDB 타겟을 쓰려면 적재할 컬럼 전부를 fields 에 선언할 것(제네릭 칸이 fields 만 투영).
#
# ⚠ targets 는 비어 있다. Postgres 타겟은 fields 선언만으로 제네릭 칸이 자동 등록되지만,
#   Neo4j 등 그래프 타겟은 전처리 칸을 먼저 만들어야 한다 — 칸 없이 targets 만 늘리면
#   그 컨슈머가 기동 검증에서 실패한다.
#   예) - {{ name: RDB, store: Postgres, table_or_label: schema.table, conflict_cols: [id] }}
#       - {{ name: GRAPH_DB, store: Neo4j, table_or_label: Label }}
# =============================================================================

defaults:
  tenant: wonik
  domain: {domain}

entities:
  {domain}.sample:
    topic: raw.{domain}.sample
    id_columns: [sample_id]
    # cdm_field 예) sample_id: {{ cdm_field: id }} — _common.yaml common_fields 에 정의된
    # 이름만 참조 가능. 뼈대는 공용 사전 없이도 검증을 통과하도록 type 만 쓴다.
    fields:
      sample_id: {{ type: string }}
    targets: []
"""

# 화면 분류 → (키 prefix, 확장자, 편집 가능 여부)
# prefix 는 전부 env → 앞 둘은 파이프라인과 공용이라 objstore 상수, 뒤 둘은 이 화면만 써서 여기서 읽는다
_KINDS = (
    ("domain_config", objstore.CONFIG_PREFIX, ".yaml", True),
    ("raw_rule", objstore.RAW_SCHEMA_PREFIX, ".schema.json", False),
    ("avro_schema", _env("CDM_OBJSTORE_AVRO_SCHEMA_PREFIX"), ".avsc", False),
    ("connector_json", _env("CDM_OBJSTORE_CONNECTOR_JSON_PREFIX"), ".json", False),
)


def _kind_of(key: str) -> tuple[str, bool] | None:
    # `_` 접두 config YAML(_common.yaml 등)은 도메인 설정이 아니다 — 별도 분류 + 읽기전용.
    # 판별은 objstore.is_domain_config 를 그대로 쓴다 → config_docs() 와 같은 함수라 어긋날 수 없다
    # (어긋나면 화면에선 편집 가능해 보이는데 파이프라인은 무시하는 유령 문서가 생긴다).
    # 편집을 막는 이유: 저장 검증(SourceMap)이 도메인 문서 기준이라 공용 문서를 통과시킬 수
    # 없고, 공용 사전 수정은 전 도메인 매퍼 재기동을 전제하므로 레포 + 시드(mc pipe) 경로로만 간다.
    if (key.startswith(objstore.CONFIG_PREFIX) and key.endswith(".yaml")
            and not objstore.is_domain_config(key)):
        return "common_config", False
    for kind, prefix, suffix, editable in _KINDS:
        if key.startswith(prefix) and key.endswith(suffix):
            return kind, editable
    return None


def domain_key(domain: str) -> str:
    return f"{objstore.CONFIG_PREFIX}{domain}.yaml"


# =====================================
# 목록 — 버킷 전체를 분류해서 내려준다 (본문은 안 읽는다)
# =====================================
def list_objects() -> dict:
    items = []
    for key, size, modified in objstore.list_objects():
        matched = _kind_of(key)
        if not matched:  # 분류에 없는 키는 화면 밖(수동 업로드 등) — 숨기지 않고 읽기전용으로 보인다
            matched = ("other", False)
        items.append({
            "key": key, "kind": matched[0], "editable": matched[1],
            "size": size, "modified": modified,
        })
    return {"bucket": objstore.bucket_name(), "items": items}


# =====================================
# 본문 — 편집 가능 여부와 함께
# =====================================
def get_object(key: str) -> dict:
    matched = _kind_of(key) or ("other", False)
    return {"key": key, "kind": matched[0], "editable": matched[1], "text": objstore.get_text(key)}


def _validate(text: str, key: str) -> list[str]:
    """mapper 기동 판정(SourceMap)과 동일한 검증 — 오류 메시지 리스트(빈 리스트 = 통과).

    공용 사전(_common.yaml)을 같이 넘긴다 — cdm_field/code 참조 검증까지 매퍼 기동
    판정과 동일해야 "화면에선 저장됐는데 매퍼가 안 뜬다"가 안 생긴다.
    """
    try:
        SourceMap.from_text(text, key, common=objstore.common_doc())
    except yaml.YAMLError as exc:
        return [f"YAML 형식 오류 — {exc}"]
    except (ValueError, TypeError) as exc:
        return [str(exc)]
    return []


# =====================================
# 저장 — 검증 통과분만 오브젝트 교체 (실패 시 원본 불변)
# =====================================
def save_domain_config(domain: str, text: str) -> dict:
    if domain.startswith("_"):  # 공용 사전(_common) 등 — 도메인 저장 경로로 못 건드린다
        return {"ok": False, "errors": [f"도메인이 아닌 공용 설정입니다: {domain} (레포에서 수정)"]}
    key = domain_key(domain)
    errors = _validate(text, key)
    if errors:
        return {"ok": False, "errors": errors}
    if key not in objstore.list_keys(objstore.CONFIG_PREFIX):
        return {"ok": False, "errors": [f"도메인 설정 없음: {domain}"]}
    objstore.put_text(key, text, "application/yaml")
    log.info("도메인 설정 저장 %s", key)
    return {"ok": True, "domain": domain}


# =====================================
# 신규 도메인 — 이름 검증 후 뼈대 생성. 이미 있으면 거부(덮어쓰기는 저장으로만).
# =====================================
def create_domain_config(domain: str) -> dict:
    if not _DOMAIN_RE.match(domain):
        return {"ok": False, "errors": [
            f"도메인명 형식 오류: {domain!r} — 소문자로 시작하고 소문자/숫자/밑줄만 (예: qm_chemical)"]}
    key = domain_key(domain)
    if key in objstore.list_keys(objstore.CONFIG_PREFIX):
        return {"ok": False, "errors": [f"이미 있는 도메인입니다: {domain}"]}

    text = DOMAIN_TEMPLATE.format(domain=domain)
    errors = _validate(text, key)  # 뼈대가 깨지면 빈 껍데기를 버킷에 남기지 않는다
    if errors:
        return {"ok": False, "errors": errors}
    objstore.put_text(key, text, "application/yaml")
    log.info("도메인 설정 생성 %s", key)
    return {"ok": True, "domain": domain, "key": key}
