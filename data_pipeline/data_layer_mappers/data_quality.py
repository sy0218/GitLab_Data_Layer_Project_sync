# =============================================================================
# [Data Quality Gate] 
#   — Raw 데이터를 JSON Schema 규칙으로 검증한다.
#
# 규칙 관리:
# - Schema Registry에서 토픽별 최신 규칙을 조회한다.
# - mapper 기동 시 규칙을 로드하고 캐시한다.
# - 규칙 변경 시 mapper 재시작이 필요하다.
#
# 검증 정책:
# - 규칙이 없으면 기동을 중단한다.
# - 정상 데이터는 fastjsonschema로 빠르게 검증한다.
# - 위반 데이터는 jsonschema로 전체 오류를 수집한다.
# - ipv4, date-time 등의 format 검증을 활성화한다.
# =============================================================================
from __future__ import annotations

import json
import logging

import fastjsonschema
from confluent_kafka.schema_registry import SchemaRegistryClient
from jsonschema import Draft202012Validator, FormatChecker

log = logging.getLogger("cdm.data_quality")


# =============================================================================
# [DQ 규칙 조회] Schema Registry에서 최신 규칙 조회
# - 규칙이 없거나 조회에 실패하면 기동을 중단한다.
# =============================================================================
def _fetch_latest_rule(schema_registry_url: str, subject: str):
    sr_client = SchemaRegistryClient({"url": schema_registry_url})

    try:
        return sr_client.get_latest_version(subject)
    except Exception as exc:
        raise RuntimeError(
            f"DQ 규칙 조회 실패 — subject={subject}. "
            f"api 파드에서 python -m data_layer_api.register_data_quality_schemas "
            f"로 먼저 등록할 것: {exc}"
        ) from exc


# =============================================================================
# [빠른 검증기 생성] JSON Schema를 Python 코드로 컴파일
# - 컴파일 실패 시 jsonschema 검증기로 대체한다.
# - 검증 과정에서 기본값을 데이터에 주입하지 않는다.
# =============================================================================
def _compile_fast(schema: dict, subject: str):
    try:
        return fastjsonschema.compile(schema, use_default=False)
    except Exception as exc:  # noqa: BLE001 — 폴백이 목적, 원인은 로그로만 남긴다
        log.warning(
            "fastjsonschema 컴파일 실패 subject=%s → jsonschema 단독: %s",
            subject,
            exc,
        )
        return None


# =============================================================================
# [위반 메시지 변환] 오류 위치와 내용을 문자열로 변환
# - 루트 데이터 오류는 '$'로 표시한다.
# =============================================================================
def _violation_message(err) -> str:
    path = ".".join(map(str, err.path)) or "$"
    return f"{path}: {err.message}"


# =============================================================================
# Data Quality Gate
# - Raw 토픽별 JSON Schema 규칙을 로드하고 데이터를 검증한다.
# =============================================================================
class DataQualityGate:
    """Raw 토픽별 JSON Schema 검증기."""

    def __init__(self, schema_registry_url: str, raw_topic: str) -> None:
        # 토픽에 대응하는 Schema Registry subject를 조회한다.
        self._subject = f"{raw_topic}-value"
        latest = _fetch_latest_rule(schema_registry_url, self._subject)
        schema = json.loads(latest.schema.schema_str)

        # JSON Schema 자체가 유효하지 않으면 기동을 중단한다.
        Draft202012Validator.check_schema(schema)

        # 전체 위반 내용과 format 검증을 담당한다.
        self._detail_validator = Draft202012Validator(
            schema,
            format_checker=FormatChecker(),
        )

        # 정상 데이터의 빠른 검증을 담당한다.
        self._fast_validate = _compile_fast(schema, self._subject)

        log.info(
            "DQ 규칙 로드 subject=%s v%s (fast=%s)",
            self._subject,
            latest.version,
            self._fast_validate is not None,
        )

    # =============================================================================
    # [데이터 검증] JSON Schema 규칙 위반 항목 전체 반환
    # - 빈 리스트([]) = 검증 통과
    # - 위반이 있으면 오류 위치와 내용을 반환한다.
    # =============================================================================
    def violations(self, row: dict) -> list[str]:
        # 빠른 검증 통과 시 즉시 종료한다.
        if self._fast_validate is not None:
            try:
                self._fast_validate(row)
                return []
            except fastjsonschema.JsonSchemaException:
                pass  # 위반 상세 정보는 아래 검증기에서 수집한다.

        # 위반 항목 전체를 수집한다.
        return [
            _violation_message(err)
            for err in self._detail_validator.iter_errors(row)
        ]
