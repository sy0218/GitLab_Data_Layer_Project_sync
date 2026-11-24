# ==========================================================
# [CDM 표준화 변환 엔진]
# - 도메인 YAML의 fields 선언을 기동 시 컴파일해 필드별 변환 함수 생성
# - 행 처리 시 YAML 해석 없이 사전 컴파일된 함수만 실행 (고처리량 대응)
# - 허용 연산자: cdm_field / type / code
#   cdm_field : _common.yaml의 공통 필드 규칙 참조 (단독 선언)
#   type      : string / int / float / bool / datetime / csv 캐스팅
#   code      : 공통 코드사전 기반 값 표준화
# - 미선언 필드는 원본 그대로 유지
# - 설정 오류는 기동 시 검출, 데이터 변환 오류는 TransformError로 처리
# - 결측값은 None으로 변환하며 필수 여부 검증은 DQ 게이트에서 수행
# - 외부 인프라 의존성 없이 실행 가능한 순수 변환 모듈
# ==========================================================
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, tzinfo
from typing import Any
from zoneinfo import ZoneInfo


class TransformError(ValueError):
    """필드 변환 실패 — 대상 필드와 실패 사유를 보존한다."""

    def __init__(self, field: str, reason: str) -> None:
        super().__init__(f"{field}: {reason}")
        self.field = field
        self.reason = reason


# 변환 함수: (필드 이름, 값) → 변환된 값
Converter = Callable[[str, Any], Any]

# 허용 연산자 (허용 타입은 아래 _CASTERS)
_FIELD_KEYS = {"cdm_field", "type", "code"}  # fields.<필드> 선언에 쓰는 키
_RULE_KEYS = {"type", "code"}                # 값 변환 규칙 키 (common_fields 도 이 키만)

# bool 입력 별칭
_BOOL_TRUE = {"true", "t", "1", "yes", "y"}
_BOOL_FALSE = {"false", "f", "0", "no", "n"}

# ISO8601 외 datetime 입력 지원 포맷
_DT_FORMATS = ("%Y/%m/%d %H:%M:%S", "%Y/%m/%d", "%Y%m%d%H%M%S")


def _is_missing(value) -> bool:
    """None 또는 공백 문자열 판정 (0과 False는 유효값)."""
    return value is None or (isinstance(value, str) and not value.strip())


# ==========================================================
# 타입 캐스터 — 결측은 None, 변환 실패는 TransformError
# ==========================================================
def _to_string(field: str, value) -> str | None:
    if _is_missing(value):
        return None
    return str(value).strip()


def _to_int(field: str, value) -> int | None:
    if _is_missing(value):
        return None
    if isinstance(value, bool):
        raise TransformError(field, f"int 캐스팅 불가: {value!r}")
    if isinstance(value, int):
        return value

    text = str(value).strip()
    try:
        return int(text)
    except ValueError:
        pass

    # 정수형 실수 표기(3.0)는 허용하고 소수부가 있는 값은 거부
    try:
        number = float(text)
    except ValueError:
        raise TransformError(field, f"int 캐스팅 불가: {value!r}") from None
    if not number.is_integer():
        raise TransformError(field, f"int 캐스팅 불가(소수부 존재): {value!r}")
    return int(number)


def _to_float(field: str, value) -> float | None:
    if _is_missing(value):
        return None
    if isinstance(value, bool):
        raise TransformError(field, f"float 캐스팅 불가: {value!r}")
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).strip())
    except ValueError:
        raise TransformError(field, f"float 캐스팅 불가: {value!r}") from None


def _to_bool(field: str, value) -> bool | None:
    if _is_missing(value):
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    text = str(value).strip().lower()
    if text in _BOOL_TRUE:
        return True
    if text in _BOOL_FALSE:
        return False
    raise TransformError(field, f"bool 캐스팅 불가: {value!r}")


def _to_csv(field: str, value) -> str | None:
    """CSV 문자열 정규화 — 공백·빈값·nan 제거 및 중복 제거 (순서 유지).
    Avro 저장 구조에 맞춰 리스트가 아닌 문자열로 반환한다."""
    if _is_missing(value):
        return None
    unique: dict[str, None] = {}  # 키만 쓰는 dict → 처음 나온 순서를 유지한 채 중복 제거
    for part in str(value).split(","):
        item = part.strip()
        if item and item.lower() != "nan":
            unique[item] = None
    return ",".join(unique)


def _make_datetime_caster(tz: tzinfo) -> Converter:
    def _to_datetime(field: str, value) -> str | None:
        """문자열 시각을 지정 시간대의 ISO8601 문자열로 변환한다.
        naive 입력은 지정 시간대 기준, aware 입력은 지정 시간대로 환산한다."""
        if _is_missing(value):
            return None
        if not isinstance(value, str):
            raise TransformError(field, f"datetime 은 문자열이어야 함: {value!r}")
        dt = _parse_datetime(value.strip())
        if dt is None:
            raise TransformError(field, f"datetime 파싱 실패: {value!r}")
        dt = dt.replace(tzinfo=tz) if dt.tzinfo is None else dt.astimezone(tz)
        return dt.isoformat()

    return _to_datetime


def _parse_datetime(text: str) -> datetime | None:
    """ISO8601 을 먼저 시도하고 실패하면 _DT_FORMATS 를 차례로 시도한다 (모두 실패하면 None)."""
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        pass
    for fmt in _DT_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


# 타입별 변환 함수
_CASTERS: dict[str, Converter] = {
    "string": _to_string,
    "int": _to_int,
    "float": _to_float,
    "bool": _to_bool,
    "csv": _to_csv,
    # datetime은 엔진의 시간대 설정을 반영해 별도 생성
}


# ==========================================================
# 코드사전 
#   — 기동 시 정본/별칭 역인덱스 생성
# ==========================================================
class CodeSet:
    def __init__(self, name: str, spec: dict, default_unknown: str) -> None:
        if not isinstance(spec, dict) or not spec:
            raise ValueError(f"codes.{name}: 'canonical: [별칭...]' 매핑이 필요함")
        self.name = name
        self.on_unknown = spec.get("on_unknown") or default_unknown
        if self.on_unknown not in ("reject", "passthrough"):
            raise ValueError(f"codes.{name}.on_unknown: reject|passthrough 만 허용 ({self.on_unknown!r})")

        # on_unknown 은 정책 키라 정본에서 제외 (입력 spec 은 바꾸지 않음)
        canonical_aliases = [(str(key), aliases) for key, aliases in spec.items() if key != "on_unknown"]

        # 정본을 먼저 등록해 별칭과 정본 간 충돌을 선언 순서와 무관하게 검출
        self._exact: dict[str, str] = {}   # 입력값 그대로 → 정본
        self._folded: dict[str, str] = {}  # casefold 한 입력값 → 정본 (먼저 등록한 쪽 우선)
        for canonical, _ in canonical_aliases:
            self._exact[canonical] = canonical
            self._folded.setdefault(canonical.casefold(), canonical)

        # 별칭을 정본에 연결하고 중복 매핑 검증
        for canonical, aliases in canonical_aliases:
            if aliases is None:
                continue
            if not isinstance(aliases, (list, tuple)):
                raise ValueError(f"codes.{name}.{canonical}: 별칭은 리스트여야 함")
            for item in aliases:
                alias = str(item).strip()
                if not alias:
                    continue
                if self._exact.get(alias, canonical) != canonical:
                    raise ValueError(f"codes.{name}: 별칭 {alias!r} 이 두 정본에 걸림")
                self._exact[alias] = canonical
                self._folded.setdefault(alias.casefold(), canonical)

    def apply(self, field: str, value):
        """정본/별칭 매핑 후 미등록 값은 정책에 따라 거부하거나 유지한다."""
        if _is_missing(value):
            return None
        text = str(value).strip()
        canonical = self._exact.get(text) or self._folded.get(text.casefold())
        if canonical is not None:
            return canonical
        if self.on_unknown == "passthrough":
            return text
        raise TransformError(field, f"코드사전 '{self.name}' 미등록 값: {value!r}")


def compile_codes(codes: dict | None, default_unknown: str) -> dict[str, CodeSet]:
    """코드사전 전체를 기동 시 컴파일한다."""
    return {name: CodeSet(name, dict(spec or {}), default_unknown) for name, spec in (codes or {}).items()}


# ==========================================================
# 엔티티 변환기 — 필드 선언을 변환 단계로 컴파일
# ==========================================================
# 변환 단계: (raw 이름, 출력 이름, 변환 함수)
# 행마다 언패킹하는 핫패스라 NamedTuple 대신 일반 tuple (NamedTuple 은 언패킹이 2배 이상 느림)
FieldStep = tuple[str, str, Converter]


class EntityTransform:
    def __init__(self, steps: list[FieldStep]) -> None:
        self._steps = steps
        self.output_names = {out for _, out, _ in steps}

    def apply(self, row: dict) -> dict:
        """원본을 보존한 새 dict에 필드명 변경 및 값 변환을 적용한다."""
        out = dict(row)
        for raw_name, out_name, convert in self._steps:
            if raw_name not in out:
                continue
            value = out.pop(raw_name)
            try:
                out[out_name] = convert(raw_name, value)
            except TransformError:
                raise
            except Exception as exc:
                # 예상하지 못한 캐스터 오류도 변환 실패로 통일
                raise TransformError(raw_name, f"{type(exc).__name__}: {exc}") from exc
        return out


def compile_entity(
    entity_type: str,
    fields: dict,
    common_fields: dict | None,
    codesets: dict[str, CodeSet],
    tz_name: str,
) -> EntityTransform:
    """YAML 필드 선언을 검증하고 실행 가능한 변환 단계로 컴파일한다."""
    common_fields = common_fields or {}
    # 허용 타입별 변환 함수 (datetime 은 이 엔티티의 시간대로 생성)
    casters = {**_CASTERS, "datetime": _make_datetime_caster(ZoneInfo(tz_name))}

    steps: list[FieldStep] = []
    seen_out: dict[str, str] = {}

    for raw_name, field_spec in (fields or {}).items():
        out_name, convert = _compile_field(entity_type, raw_name, field_spec, common_fields, codesets, casters)

        # 여러 raw 필드가 동일한 CDM 필드로 매핑되는 것 방지
        if out_name in seen_out:
            raise ValueError(
                f"{entity_type}: 출력 이름 충돌 '{out_name}' ← {seen_out[out_name]!r}, {raw_name!r}")
        seen_out[out_name] = raw_name
        steps.append((raw_name, out_name, convert))

    # 출력 이름이 다른 선언의 raw 이름과 겹치는 개명 체인 방지
    declared_raw = {raw for raw, _, _ in steps}
    for raw_name, out_name, _ in steps:
        if out_name != raw_name and out_name in declared_raw:
            raise ValueError(
                f"{entity_type}: 개명 체인 금지 — {raw_name!r} 의 출력 '{out_name}' 이 "
                f"다른 선언 필드의 raw 이름과 겹침")

    return EntityTransform(steps)


def _compile_field(
    entity_type: str,
    raw_name: str,
    field_spec: dict | None,
    common_fields: dict,
    codesets: dict[str, CodeSet],
    casters: dict[str, Converter],
) -> tuple[str, Converter]:
    """필드 선언 1개를 검증하고 (출력 이름, 변환 함수)로 만든다."""
    where = f"{entity_type}.fields.{raw_name}"
    field_spec = field_spec or {}
    if not isinstance(field_spec, dict):
        raise ValueError(f"{where}: 매핑이어야 함")
    unknown = set(field_spec) - _FIELD_KEYS
    if unknown:
        raise ValueError(f"{where}: 알 수 없는 키 {sorted(unknown)} — 허용: {sorted(_FIELD_KEYS)}")

    # cdm_field는 공통 필드 규칙을 참조하며 단독으로 선언
    if "cdm_field" in field_spec:
        if set(field_spec) != {"cdm_field"}:
            raise ValueError(
                f"{where}: cdm_field 는 단독 키여야 함 "
                f"(규칙은 _common.yaml common_fields 가 단일 출처)")
        out_name = str(field_spec["cdm_field"])
        common_rule = common_fields.get(out_name)
        if common_rule is None:
            raise ValueError(f"{where}: 미정의 공통필드 참조 '{out_name}' — _common.yaml common_fields 확인")
        convert = _resolve_converter(f"common_fields.{out_name}", dict(common_rule or {}), codesets, casters)
    else:
        out_name = raw_name
        convert = _resolve_converter(where, field_spec, codesets, casters)

    return out_name, convert


def _resolve_converter(
    where: str,
    rule: dict,
    codesets: dict[str, CodeSet],
    casters: dict[str, Converter],
) -> Converter:
    """type/code 선언을 실제 변환 함수로 연결한다."""
    unknown = set(rule) - _RULE_KEYS
    if unknown:
        raise ValueError(f"{where}: 알 수 없는 키 {sorted(unknown)} — 허용: {sorted(_RULE_KEYS)}")
    if "type" in rule and "code" in rule:
        raise ValueError(f"{where}: type 과 code 는 동시 사용 불가")

    if "code" in rule:
        codeset = codesets.get(rule["code"])
        if codeset is None:
            raise ValueError(f"{where}: 미정의 코드사전 참조 '{rule['code']}' — _common.yaml codes 확인")
        return codeset.apply

    type_name = rule.get("type", "string")
    if type_name not in casters:
        raise ValueError(f"{where}: 알 수 없는 type '{type_name}' — 허용: {sorted(casters)}")
    return casters[type_name]
