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

from datetime import datetime, tzinfo
from zoneinfo import ZoneInfo


class TransformError(ValueError):
    """필드 변환 실패 — 대상 필드와 실패 사유를 보존한다."""

    def __init__(self, field: str, reason: str) -> None:
        super().__init__(f"{field}: {reason}")
        self.field = field
        self.reason = reason


# 허용 연산자와 타입
_FIELD_KEYS = {"cdm_field", "type", "code"}
_COMMON_KEYS = {"type", "code"}
_TYPES = {"string", "int", "float", "bool", "datetime", "csv"}

# bool 입력 별칭
_BOOL_TRUE = {"true", "t", "1", "yes", "y"}
_BOOL_FALSE = {"false", "f", "0", "no", "n"}

# ISO8601 외 datetime 입력 지원 포맷
_DT_FORMATS = ("%Y/%m/%d %H:%M:%S", "%Y/%m/%d", "%Y%m%d%H%M%S")


def _missing(value) -> bool:
    """None 또는 공백 문자열 판정 (0과 False는 유효값)."""
    return value is None or (isinstance(value, str) and not value.strip())


# ==========================================================
# 타입 캐스터 — 결측은 None, 변환 실패는 TransformError
# ==========================================================
def _to_string(field: str, value):
    if _missing(value):
        return None
    return str(value).strip()


def _to_int(field: str, value):
    if _missing(value):
        return None
    if isinstance(value, bool):
        raise TransformError(field, f"int 캐스팅 불가: {value!r}")
    try:
        return int(str(value).strip()) if not isinstance(value, int) else value
    except ValueError:
        # 정수형 실수 표기(3.0)는 허용하고 소수부가 있는 값은 거부
        try:
            f = float(str(value).strip())
        except ValueError:
            raise TransformError(field, f"int 캐스팅 불가: {value!r}") from None
        if not f.is_integer():
            raise TransformError(field, f"int 캐스팅 불가(소수부 존재): {value!r}")
        return int(f)


def _to_float(field: str, value):
    if _missing(value):
        return None
    if isinstance(value, bool):
        raise TransformError(field, f"float 캐스팅 불가: {value!r}")
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).strip())
    except ValueError:
        raise TransformError(field, f"float 캐스팅 불가: {value!r}") from None


def _to_bool(field: str, value):
    if _missing(value):
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    s = str(value).strip().lower()
    if s in _BOOL_TRUE:
        return True
    if s in _BOOL_FALSE:
        return False
    raise TransformError(field, f"bool 캐스팅 불가: {value!r}")


def _to_csv(field: str, value):
    """CSV 문자열 정규화 — 공백·빈값·nan 제거 및 중복 제거 (순서 유지).
    Avro 저장 구조에 맞춰 리스트가 아닌 문자열로 반환한다."""
    if _missing(value):
        return None
    seen: dict[str, None] = {}
    for code in str(value).split(","):
        c = code.strip()
        if c and c.lower() != "nan":
            seen.setdefault(c, None)
    return ",".join(seen)


def _make_datetime(tz: tzinfo):
    def _to_datetime(field: str, value):
        """문자열 시각을 지정 시간대의 ISO8601 문자열로 변환한다.
        naive 입력은 지정 시간대 기준, aware 입력은 지정 시간대로 환산한다."""
        if _missing(value):
            return None
        if not isinstance(value, str):
            raise TransformError(field, f"datetime 은 문자열이어야 함: {value!r}")
        s = value.strip()
        dt = None
        try:
            dt = datetime.fromisoformat(s)
        except ValueError:
            for fmt in _DT_FORMATS:
                try:
                    dt = datetime.strptime(s, fmt)
                    break
                except ValueError:
                    continue
        if dt is None:
            raise TransformError(field, f"datetime 파싱 실패: {value!r}")
        dt = dt.replace(tzinfo=tz) if dt.tzinfo is None else dt.astimezone(tz)
        return dt.isoformat()

    return _to_datetime


# 타입별 변환 함수
_CASTERS = {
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
        self.on_unknown = spec.pop("on_unknown", None) or default_unknown
        if self.on_unknown not in ("reject", "passthrough"):
            raise ValueError(f"codes.{name}.on_unknown: reject|passthrough 만 허용 ({self.on_unknown!r})")

        # 정본을 먼저 등록해 별칭과 정본 간 충돌을 선언 순서와 무관하게 검출
        self._exact: dict[str, str] = {}
        self._folded: dict[str, str] = {}
        canonicals = [str(c) for c in spec]
        for can in canonicals:
            self._exact[can] = can
            self._folded.setdefault(can.casefold(), can)

        # 별칭을 정본에 연결하고 중복 매핑 검증
        for canonical, aliases in spec.items():
            can = str(canonical)
            if aliases is None:
                continue
            if not isinstance(aliases, (list, tuple)):
                raise ValueError(f"codes.{name}.{canonical}: 별칭은 리스트여야 함")
            for alias in aliases:
                a = str(alias).strip()
                if not a:
                    continue
                if self._exact.get(a, can) != can:
                    raise ValueError(f"codes.{name}: 별칭 {a!r} 이 두 정본에 걸림")
                self._exact[a] = can
                self._folded.setdefault(a.casefold(), can)

    def apply(self, field: str, value):
        """정본/별칭 매핑 후 미등록 값은 정책에 따라 거부하거나 유지한다."""
        if _missing(value):
            return None
        s = str(value).strip()
        hit = self._exact.get(s) or self._folded.get(s.casefold())
        if hit is not None:
            return hit
        if self.on_unknown == "passthrough":
            return s
        raise TransformError(field, f"코드사전 '{self.name}' 미등록 값: {value!r}")


def compile_codes(codes: dict | None, default_unknown: str) -> dict[str, CodeSet]:
    """코드사전 전체를 기동 시 컴파일한다."""
    return {name: CodeSet(name, dict(spec or {}), default_unknown) for name, spec in (codes or {}).items()}


# ==========================================================
# 엔티티 변환기 — 필드 선언을 변환 단계로 컴파일
# ==========================================================
class EntityTransform:
    def __init__(self, steps: list[tuple[str, str, object]]) -> None:
        self._steps = steps
        self.output_names = {out for _, out, _ in steps}

    def apply(self, row: dict) -> dict:
        """원본을 보존한 새 dict에 필드명 변경 및 값 변환을 적용한다."""
        out = dict(row)
        for raw_name, out_name, fn in self._steps:
            if raw_name not in out:
                continue
            value = out.pop(raw_name)
            try:
                out[out_name] = fn(raw_name, value)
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
    to_datetime = _make_datetime(ZoneInfo(tz_name))

    def _resolve(where: str, spec: dict):
        """type/code 선언을 실제 변환 함수로 연결한다."""
        unknown = set(spec) - _COMMON_KEYS
        if unknown:
            raise ValueError(f"{where}: 알 수 없는 키 {sorted(unknown)} — 허용: {sorted(_COMMON_KEYS)}")
        if "type" in spec and "code" in spec:
            raise ValueError(f"{where}: type 과 code 는 동시 사용 불가")
        if "code" in spec:
            cs = codesets.get(spec["code"])
            if cs is None:
                raise ValueError(f"{where}: 미정의 코드사전 참조 '{spec['code']}' — _common.yaml codes 확인")
            return cs.apply
        type_name = spec.get("type", "string")
        if type_name not in _TYPES:
            raise ValueError(f"{where}: 알 수 없는 type '{type_name}' — 허용: {sorted(_TYPES)}")
        return to_datetime if type_name == "datetime" else _CASTERS[type_name]

    steps: list[tuple[str, str, object]] = []
    seen_out: dict[str, str] = {}

    for raw_name, fspec in (fields or {}).items():
        fspec = fspec or {}
        if not isinstance(fspec, dict):
            raise ValueError(f"{entity_type}.fields.{raw_name}: 매핑이어야 함")
        unknown = set(fspec) - _FIELD_KEYS
        if unknown:
            raise ValueError(
                f"{entity_type}.fields.{raw_name}: 알 수 없는 키 {sorted(unknown)} — 허용: {sorted(_FIELD_KEYS)}")

        # cdm_field는 공통 필드 규칙을 참조하며 단독으로 선언
        if "cdm_field" in fspec:
            if set(fspec) != {"cdm_field"}:
                raise ValueError(
                    f"{entity_type}.fields.{raw_name}: cdm_field 는 단독 키여야 함 "
                    f"(규칙은 _common.yaml common_fields 가 단일 출처)")
            out_name = str(fspec["cdm_field"])
            cspec = common_fields.get(out_name)
            if cspec is None:
                raise ValueError(
                    f"{entity_type}.fields.{raw_name}: 미정의 공통필드 참조 '{out_name}' — "
                    f"_common.yaml common_fields 확인")
            fn = _resolve(f"common_fields.{out_name}", dict(cspec or {}))
        else:
            out_name = raw_name
            fn = _resolve(f"{entity_type}.fields.{raw_name}", dict(fspec))

        # 여러 raw 필드가 동일한 CDM 필드로 매핑되는 것 방지
        if out_name in seen_out:
            raise ValueError(
                f"{entity_type}: 출력 이름 충돌 '{out_name}' ← {seen_out[out_name]!r}, {raw_name!r}")
        seen_out[out_name] = raw_name
        steps.append((raw_name, out_name, fn))

    # 출력 이름이 다른 선언의 raw 이름과 겹치는 개명 체인 방지
    declared_raw = {raw for raw, _, _ in steps}
    for raw_name, out_name, _ in steps:
        if out_name != raw_name and out_name in declared_raw:
            raise ValueError(
                f"{entity_type}: 개명 체인 금지 — {raw_name!r} 의 출력 '{out_name}' 이 "
                f"다른 선언 필드의 raw 이름과 겹침")

    return EntityTransform(steps)