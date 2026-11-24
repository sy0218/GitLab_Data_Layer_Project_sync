"""Data Quality Gate — raw 행을 SR 의 JSON Schema 규칙으로 검증 (mapper 가 cdm-topic 발행 직전 호출).

규칙의 단일 진실은 Schema Registry:
    subject = <raw_topic>-value (schemaType=JSON, compat=NONE)
    등록/관리는 data_layer_api/register_data_quality_schemas.py (schemas/raw/*.schema.json → SR).

mapper 기동 시 latest 를 1회 컴파일해 캐시한다 — 규칙 변경(새 버전 등록) 반영은
mapper restart (config 성격이라 config/<domain>.yaml 수정과 같은 운영 리듬).

정책:
    - subject 미등록 = 기동 실패 (규칙 없는 토픽을 조용히 통과시키지 않는다 —
      "설정 누락 시 기동 실패" 파이프라인 원칙과 동일. 등록 스크립트 먼저 실행).
    - 정상 행은 fastjsonschema(컴파일형) 핫패스로 빠르게 통과, 위반 행만 jsonschema
      iter_errors() 로 전건 수집(첫 건에서 안 끊음 — DLQ reason 진단용). 두 엔진 판정은 동일.
    - format(ipv4/date-time 등)은 FormatChecker 명시 활성화 — 기본은 annotation 취급이라
      켜지 않으면 전부 통과해 버린다.
"""
from __future__ import annotations

import json
import logging

import fastjsonschema
from confluent_kafka.schema_registry import SchemaRegistryClient
from jsonschema import Draft202012Validator, FormatChecker

log = logging.getLogger("cdm.data_quality")


# =====================================
# SR 에서 subject 의 최신 규칙 조회 → 미등록이면 기동 실패
# =====================================
def _fetch_latest_rule(schema_registry_url: str, subject: str):
    sr_client = SchemaRegistryClient({"url": schema_registry_url})
    try:
        return sr_client.get_latest_version(subject)
    except Exception as exc:
        raise RuntimeError(
            f"DQ 규칙 조회 실패 — subject={subject}. "
            f"api 파드에서 python -m data_layer_api.register_data_quality_schemas 로 먼저 등록할 것: {exc}"
        ) from exc


# =====================================
# fastjsonschema 컴파일 (스키마 → 파이썬 코드)
#   컴파일 불가한 스키마는 None → jsonschema 단독 폴백 (그 토픽만 원래 속도로)
#   use_default=False: 게이트는 검증 전용 → 행에 default 주입(mutate) 금지
# =====================================
def _compile_fast(schema: dict, subject: str):
    try:
        return fastjsonschema.compile(schema, use_default=False)
    except Exception as exc:  # noqa: BLE001 — 폴백이 목적, 원인은 로그로만 남긴다
        log.warning(
            "fastjsonschema 컴파일 실패 subject=%s → jsonschema 단독: %s",
            subject, exc,
        )
        return None


# =====================================
# jsonschema 위반 1건 → 'path: message' (루트 위반은 '$')
# =====================================
def _violation_message(err) -> str:
    path = ".".join(map(str, err.path)) or "$"
    return f"{path}: {err.message}"


class DataQualityGate:
    """raw 토픽 1개 = 게이트 1개 (mapper 워커당 1 인스턴스, subject 1:1)."""

    def __init__(self, schema_registry_url: str, raw_topic: str) -> None:
        self._subject = f"{raw_topic}-value"
        latest = _fetch_latest_rule(schema_registry_url, self._subject)
        schema = json.loads(latest.schema.schema_str)
        Draft202012Validator.check_schema(schema)  # 규칙 자체가 불량이면 기동 실패

        # jsonschema — 위반 시 전건 상세 수집(DLQ reason) + format 검증 권위자
        self._detail_validator = Draft202012Validator(schema, format_checker=FormatChecker())
        # fastjsonschema — 정상 행 핫패스. 컴파일 불가면 None (jsonschema 단독)
        self._fast_validate = _compile_fast(schema, self._subject)
        log.info(
            "DQ 규칙 로드 subject=%s v%s (fast=%s)",
            self._subject, latest.version, self._fast_validate is not None,
        )

    # =====================================
    # 검증 — 위반 전부 수집. 빈 리스트 = 통과.
    #   'path: message' 형태(루트 위반은 '$') — DLQ reason 헤더에 그대로 합쳐 쓴다.
    # =====================================
    def violations(self, row: dict) -> list[str]:
        # 정상 행(대다수)은 fastjsonschema 핫패스로 즉시 통과 → 위반 없으면 [].
        if self._fast_validate is not None:
            try:
                self._fast_validate(row)
                return []
            except fastjsonschema.JsonSchemaException:
                pass  # 위반 → 아래 jsonschema 로 전건 상세 수집(DLQ reason)
        return [_violation_message(err) for err in self._detail_validator.iter_errors(row)]
