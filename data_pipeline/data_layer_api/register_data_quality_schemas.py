"""DQ 규칙 등록 스크립트 — MinIO schemas/raw/*.schema.json → Schema Registry (one-shot).

규칙의 단일 원본은 MinIO 설정 버킷이다(로컬 파일 아님 — cdm.core.objstore).
오브젝트 이름 = raw 토픽명 (subject 자동 도출):
    schemas/raw/<topic>.schema.json  →  subject <topic>-value (schemaType=JSON)

등록 전 전수 교차검증(하나라도 실패 = 아무것도 등록 안 함):
    1. 규칙이 JSON Schema 로 유효한가 (Draft202012Validator.check_schema)
    2. 토픽 설정 config/topics/<토픽>.yaml 이 있는가 (mapper 가 모르는 토픽 방지)
    3. required ⊇ id_columns 인가 (id 컬럼 빠진 행이 게이트를 통과해 consumer 에서
       깨지는 drift 방지 — consumer check_coverage 와 같은 사상)

등록:
    PUT  /config/<subject>            {"compatibility": "NONE"}
        — DQ 규칙 추가(required/pattern)는 '더 엄격 = breaking' 이라 backward 게이트가
          오히려 방해. 글로벌 backward 는 유지하고 raw subject 만 해제.
    POST /subjects/<subject>/versions {"schemaType": "JSON", "schema": ...}
        — 동일 스키마 재등록은 SR 이 기존 버전 반환(멱등). 규칙 변경만 새 버전.

실행 (api 파드 안 → PYTHONPATH=/app 에 cdm 패키지가 있어야 한다 / CDM_OBJSTORE_* env 필요):
    python -m data_layer_api.register_data_quality_schemas            # SCHEMA_REGISTRY_URL 필요
    python -m data_layer_api.register_data_quality_schemas --check    # 교차검증만 (SR 접속 안 함)
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request

from jsonschema import Draft202012Validator

from cdm.core import objstore


# =====================================
# raw 규칙 오브젝트 색인 → {topic: key}. 규칙 목록/저장(quality_admin)도 이걸 쓴다.
# =====================================
def raw_schema_keys() -> dict[str, str]:
    return {
        key.removeprefix(objstore.RAW_SCHEMA_PREFIX).removesuffix(".schema.json"): key
        for key in objstore.list_keys(objstore.RAW_SCHEMA_PREFIX)
        if key.endswith(".schema.json")
    }


def raw_schema_key(topic: str) -> str:
    return f"{objstore.RAW_SCHEMA_PREFIX}{topic}.schema.json"


# =====================================
# 규칙 1장 검증 — 오류 메시지 리스트 반환 (빈 리스트 = 통과).
#   PUT /quality/schemas (UI 저장) 도 같은 규칙으로 판정한다.
# =====================================
def validate_schema(topic: str, schema: dict, source_topics: dict[str, list[str]]) -> list[str]:
    try:
        Draft202012Validator.check_schema(schema)
    except Exception as exc:  # 스키마 문법 불량
        return [f"{topic}: JSON Schema 불량 — {exc}"]
    if topic not in source_topics:
        return [f"{topic}: 토픽 설정(config/topics/<토픽>.yaml)이 없는 토픽"]
    required = set(schema.get("required") or [])
    missing = set(source_topics[topic]) - required
    if missing:  # required ⊇ raw id_columns 강제 (CDM 이름 아님 — raw 행 검증 규칙이므로)
        return [f"{topic}: required 에 raw id_columns 누락 {sorted(missing)}"]
    return []


# =====================================
# 교차검증 — ([(topic, schema_dict)], [오류]) 반환 (/quality 적용이 재사용).
#   topics=None : 전수 (등록 CLI / 변경분 전체 적용)
#   topics={..} : 지정한 토픽만 (화면에서 고른 토픽 하나만 적용할 때)
#                 → 고르지 않은 파일의 오류가 남의 적용을 막지 않는다.
# =====================================
def validate_entries(topics: set[str] | None = None) -> tuple[list[tuple[str, dict]], list[str]]:
    # DQ 규칙(required)은 표준화 '이전'의 raw 행을 검증하므로, CDM 이름(id_columns)을
    # fields 역매핑으로 raw 컬럼명으로 되돌린 objstore 인덱스를 그대로 쓴다.
    source_topics = objstore.topic_raw_id_columns()
    by_topic = raw_schema_keys()
    if not by_topic:
        return [], [f"규칙 오브젝트 없음: {objstore.RAW_SCHEMA_PREFIX}"]

    if topics is not None:
        missing = sorted(topics - by_topic.keys())
        if missing:
            return [], [f"{t}: 규칙 없음" for t in missing]
        by_topic = {t: by_topic[t] for t in sorted(topics)}

    ok: list[tuple[str, dict]] = []
    errors: list[str] = []
    for topic, key in sorted(by_topic.items()):
        try:
            schema = objstore.get_json(key)
        except Exception as exc:  # JSON 문법 불량 / 조회 실패
            errors.append(f"{key}: 규칙 로드 실패 — {exc}")
            continue
        errs = validate_schema(topic, schema, source_topics)
        if errs:
            errors.extend(errs)
        else:
            ok.append((topic, schema))
    return ok, errors


def _validate_all() -> list[tuple[str, dict]]:
    ok, errors = validate_entries()
    if errors:
        print("교차검증 실패 — 아무것도 등록하지 않음:", file=sys.stderr)
        for e in errors:
            print(f"  ✗ {e}", file=sys.stderr)
        raise SystemExit(1)
    return ok


# =====================================
# SR REST 헬퍼 (표준 라이브러리만 — 이 스크립트는 컨테이너 밖에서도 돌아야 한다)
# =====================================
def _sr_request(url: str, method: str, payload: dict) -> dict:
    req = urllib.request.Request(
        url, method=method,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/vnd.schemaregistry.v1+json"},
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read())


def main() -> None:
    check_only = "--check" in sys.argv
    entries = _validate_all()
    print(f"교차검증 통과: {len(entries)}개 토픽")
    if check_only:
        return

    sr_url = os.environ.get("SCHEMA_REGISTRY_URL")
    if not sr_url:
        raise SystemExit("missing env: SCHEMA_REGISTRY_URL")
    sr_url = sr_url.rstrip("/")

    for topic, schema in entries:
        subject = f"{topic}-value"
        _sr_request(f"{sr_url}/config/{subject}", "PUT", {"compatibility": "NONE"})
        res = _sr_request(
            f"{sr_url}/subjects/{subject}/versions", "POST",
            {"schemaType": "JSON", "schema": json.dumps(schema, ensure_ascii=False)},
        )
        print(f"  ✓ {subject} (schema id={res.get('id')})")
    print("등록 완료")


if __name__ == "__main__":
    main()
