"""데이터레이어 객체 관리 — data-layer-api /api/objects/* 의 백엔드 로직.

설정 버킷(cdm.core.objstore)에 든 오브젝트를 화면에서 보고, 토픽 설정만 편집한다.

    보기(5종)  config/topics/*.yaml / config/_codes.yaml / schemas/*.avsc / schemas/raw/*.json / debezium/connect_json/*.json
    쓰기(1종)  config/topics/*.yaml 만 (파일 1개 = 토픽 1개, 파일 이름 = 토픽 이름)
    (위 경로는 기본값 → 실제 prefix 는 CDM_OBJSTORE_* env, 원본 values.common.yaml global.env)

쓰기를 토픽 설정으로 좁힌 이유:
    - _codes.yaml 은 모든 토픽이 같이 쓴다. 바꾸면 전 매퍼 재기동이 전제라 레포 + 시드(mc pipe) 경로로만 간다.
    - *.avsc 는 와이어 계약이다. 바꾸면 mapper/consumer 코드도 같이 바뀌어야 해서
      화면에서 고칠 수 있게 하면 파이프라인이 조용히 깨진다.
    - schemas/raw/*.json 은 이미 'raw 스키마' 화면(/api/quality)이 검증·SR 등록·매퍼
      재기동까지 묶어서 담당한다. 두 화면이 같은 오브젝트를 쓰면 규칙 판정이 갈린다.
    - connect_json 은 'CDC 등록' 화면이 붙여넣어 쓰는 예시일 뿐 코드가 읽지 않는다.

검증은 SourceMap.from_text 를 그대로 쓴다 → mapper 가 기동 시 하는 판정과 갈리면
"화면에선 저장됐는데 매퍼가 안 뜬다"가 되기 때문이다. 토픽 파일끼리의 규칙(entity 중복 /
같은 이름은 같은 type / code)은 objstore.check_cross_topic_rules 로 컨슈머 기동과 같게 본다.

저장은 버킷만 바꾼다 → 워커는 토픽 설정을 기동 시 1회 읽으므로 재기동해야 반영된다.
재기동은 이 모듈이 하지 않는다(운영 명령으로만).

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

# 토픽 이름 = 오브젝트 키의 파일명이자 매퍼 워커의 RAW_TOPIC 이다. Kafka 토픽 이름 규칙으로 좁힌다.
_TOPIC_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

# 신규 토픽 뼈대.
# ⚠ targets 를 일부러 비워 둔다 — 여기에 타겟을 적는 순간 그 store 의 컨슈머는
#   대응하는 전처리 칸(cdm_consumer_*/preprocess)이 없으면 기동 검증(check_coverage)에서
#   죽는다. 즉 '설정 먼저, 칸은 나중'이 안전한 순서다. 칸을 만든 뒤 targets 를 채울 것.
# entity 는 토픽끼리 겹치면 안 돼서 뼈대에는 토픽 이름을 넣어 둔다(겹치지 않는 임시값).
TOPIC_TEMPLATE = """\
# =============================================================================
# [{topic}]
#   - 파일 이름 = 토픽 이름 (DQ 규칙 schemas/raw/<토픽>.schema.json 과 같은 이름)
#   - fields : 왼쪽 = Raw 컬럼 / 오른쪽 = {{ to: 바꿀 이름(바꿀 때만), type 또는 code }}
#              type = string / int / float / bool / datetime / csv, code = _codes.yaml 의 사전 이름
#   - id_columns / kafka_key / conflict_cols 는 표준화 후 이름 (to 를 적용한 이름)
#   - kafka_key : Kafka 메시지 키 (순서 키) → id_columns 안에서 고른다, [] = off (파티션 무작위)
#   - RDB 타겟을 쓰려면 적재할 컬럼을 전부 fields 에 적는다 (제네릭 칸이 fields 만 투영)
#   - 작성법 : config/README.md
#
# ⚠ targets 는 비어 있다. Postgres 타겟은 fields 만으로 제네릭 칸이 자동 등록되지만,
#   Neo4j 타겟은 전처리 칸을 먼저 만들어야 한다 → 칸 없이 targets 만 늘리면 그 컨슈머가 기동 검증에서 실패한다
#   예) - {{ name: RDB, store: Postgres, table_or_label: schema.table, conflict_cols: [id] }}
#       - {{ name: GRAPH_DB, store: Neo4j, table_or_label: Label }}
# =============================================================================
tenant: samsung                         # 테넌트 → RustFS config/<tenant>_bitmapping.yaml 이 있어야 매퍼가 뜬다
domain: change_me                       # 도메인 (예: qm_chemical)
entity: {topic}    # 엔티티 이름 → 토픽끼리 겹치지 않게 (예: qm.batch)
id_columns: [id]                        # 표준화 후 이름
kafka_key: [id]                         # 순서 키 → id_columns 안에서, [] = off

fields:
  sample_id: {{ to: id, type: string }}

targets: []
"""

# 화면 분류 → (키 prefix, 확장자, 편집 가능 여부)
# prefix 는 전부 env → 앞 둘은 파이프라인과 공용이라 objstore 상수, 뒤 둘은 이 화면만 써서 여기서 읽는다
_KINDS = (
    ("topic_config", objstore.TOPIC_CONFIG_PREFIX, ".yaml", True),
    ("raw_rule", objstore.RAW_SCHEMA_PREFIX, ".schema.json", False),
    ("avro_schema", _env("CDM_OBJSTORE_AVRO_SCHEMA_PREFIX"), ".avsc", False),
    ("connector_json", _env("CDM_OBJSTORE_CONNECTOR_JSON_PREFIX"), ".json", False),
)


def _kind_of(key: str) -> tuple[str, bool] | None:
    # 공용 코드사전은 읽기 전용 → 모든 토픽의 매퍼 재기동이 전제라 레포 + 시드(mc pipe) 경로로만 고친다
    if key == objstore.CODES_KEY:
        return "codes_config", False
    for kind, prefix, suffix, editable in _KINDS:
        if key.startswith(prefix) and key.endswith(suffix):
            return kind, editable
    return None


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


def _validate(topic: str, text: str) -> list[str]:
    """mapper 기동 판정(SourceMap) + 토픽끼리의 규칙 → 오류 메시지 리스트(빈 리스트 = 통과).

    공용 코드사전(_codes.yaml)을 같이 넘긴다 → code 참조 검증까지 매퍼 기동 판정과
    동일해야 "화면에선 저장됐는데 매퍼가 안 뜬다"가 안 생긴다.
    """
    key = objstore.topic_config_key(topic)
    try:
        SourceMap.from_text(text, key, codes=objstore.codes_doc())
        try:
            others = objstore.topic_configs()
        except RuntimeError:  # 버킷에 토픽 설정이 하나도 없다 → 첫 토픽이라 비교할 상대가 없다
            others = {}
        objstore.check_cross_topic_rules({**others, topic: yaml.safe_load(text)})
    except yaml.YAMLError as exc:
        return [f"YAML 형식 오류 — {exc}"]
    except (ValueError, TypeError) as exc:
        return [str(exc)]
    return []


# =====================================
# 저장 — 검증 통과분만 오브젝트 교체 (실패 시 원본 불변)
# =====================================
def save_topic_config(topic: str, text: str) -> dict:
    errors = _validate(topic, text)
    if errors:
        return {"ok": False, "errors": errors}
    key = objstore.topic_config_key(topic)
    if key not in objstore.list_keys(objstore.TOPIC_CONFIG_PREFIX):
        return {"ok": False, "errors": [f"토픽 설정 없음: {topic}"]}
    objstore.put_text(key, text, "application/yaml")
    log.info("토픽 설정 저장 %s", key)
    return {"ok": True, "topic": topic}


# =====================================
# 신규 토픽 → 이름 검증 후 뼈대 생성. 이미 있으면 거부(덮어쓰기는 저장으로만).
# =====================================
def create_topic_config(topic: str) -> dict:
    if not _TOPIC_RE.match(topic):
        return {"ok": False, "errors": [
            f"토픽 이름 형식 오류: {topic!r} — 영문/숫자로 시작하고 영문/숫자/. _ - 만 (예: raw.qm.qm-chemical.batches)"]}
    key = objstore.topic_config_key(topic)
    if key in objstore.list_keys(objstore.TOPIC_CONFIG_PREFIX):
        return {"ok": False, "errors": [f"이미 있는 토픽입니다: {topic}"]}

    text = TOPIC_TEMPLATE.format(topic=topic)
    errors = _validate(topic, text)  # 뼈대가 깨지면 빈 껍데기를 버킷에 남기지 않는다
    if errors:
        return {"ok": False, "errors": errors}
    objstore.put_text(key, text, "application/yaml")
    log.info("토픽 설정 생성 %s", key)
    return {"ok": True, "topic": topic, "key": key}
