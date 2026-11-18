# ==========================================================
# [CDM 표준화 변환 엔진]
# - config/<domain>.yaml 의 entities.<entity>.fields 선언을 기동 시 1회 컴파일해
#   필드별 클로저 리스트로 만든다 (행마다 YAML 해석 금지 — sensor_reading 급 고volume 대비.
#   data_quality.py 의 fastjsonschema.compile 과 같은 전략).
# - 연산자는 닫힌 어휘 3개뿐: cdm_field / type / code. 표현식 엔진 금지.
#     cdm_field: X  → raw 컬럼을 CDM 표준 이름 X 로 바꾸고 _common.yaml
#                     common_fields.X 의 규칙(type/code)을 적용한다. 단독 키만 허용.
#     type: T       → string | int | float | bool | datetime | csv 캐스팅
#     code: C       → _common.yaml codes.C 사전으로 코드값 표준화
# - 선언 안 된 raw 컬럼은 손대지 않고 통과한다("선언은 바꿀 것만").
# - 변환 실패 = TransformError → mapper 가 DLQ(reason_kind=transform_failed)로 보낸다.
#   결측(None/빈 문자열)은 실패가 아니라 None 이다 — 필수 여부 판정은 DQ 게이트(required) 몫.
# - 이 모듈은 순수 stdlib 만 쓴다(objstore/minio import 금지) — 단위 테스트가 인프라 없이 돈다.
# ==========================================================
from __future__ import annotations

from datetime import datetime, tzinfo
from zoneinfo import ZoneInfo


class TransformError(ValueError):
    """표준화 실패 — 필드/이유를 담아 DLQ reason 으로 그대로 실린다."""

    def __init__(self, field: str, reason: str) -> None:
        super().__init__(f"{field}: {reason}")
        self.field = field
        self.reason = reason


# 허용 연산자/타입 — 목록 밖의 키는 로딩(컴파일) 시점에 죽인다("설정 누락 시 기동 실패").
_FIELD_KEYS = {"cdm_field", "type", "code"}
_COMMON_KEYS = {"type", "code"}
_TYPES = {"string", "int", "float", "bool", "datetime", "csv"}

# bool 별칭 표 — 구 cdm_consumer_graph/preprocess/qm_qc_result._to_bool 을 흡수(단일 출처).
_BOOL_TRUE = {"true", "t", "1", "yes", "y"}
_BOOL_FALSE = {"false", "f", "0", "no", "n"}

# datetime 폴백 포맷 — fromisoformat(py3.11+)이 ISO 계열('2025-07-01 00:00:00', '20250701',
# offset 포함)을 다 받으므로 나머지 관측 형태만 폴백으로 둔다.
_DT_FORMATS = ("%Y/%m/%d %H:%M:%S", "%Y/%m/%d", "%Y%m%d%H%M%S")


def _missing(value) -> bool:
    """결측 판정 — None / 공백뿐인 문자열. (숫자 0, False 는 결측이 아니다.)"""
    return value is None or (isinstance(value, str) and not value.strip())


# ==========================================================
# 타입 캐스터 — 전부 (field, value) -> value. 결측은 None, 파싱 불가는 TransformError.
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
        # "3.0" 같은 정수값 실수 표기는 허용, "3.5" 는 정보 손실이라 거부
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
    """콤마 구분 코드 문자열 정규화 — trim / 빈값·'nan' 제거 / 순서 보존 dedupe.
    ⚠ 리스트를 만들지 않는다 — CDM Avro data 는 map<union{...,string}> 이라 배열을 못 싣는다.
    리스트화(_split)는 여전히 소비 칸의 구조 변환 몫이고, 여기선 입력만 깨끗하게 한다."""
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
        """raw 시각 → ISO8601(+오프셋 포함) 문자열.
        naive 입력은 tz(기본 Asia/Seoul) 벽시계로 간주, aware 입력은 tz 로 환산.
        저장도 이 tz 다(UTC 변환 안 함) — 기존 kst_dt/kst_off 와 동일 좌표라 마이그레이션 0."""
        if _missing(value):
            return None
        if not isinstance(value, str):
            # epoch 숫자는 초/밀리초 모호성이 커서 받지 않는다 — 원천에서 문자열로 보낼 것.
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


_CASTERS = {
    "string": _to_string,
    "int": _to_int,
    "float": _to_float,
    "bool": _to_bool,
    "csv": _to_csv,
    # datetime 은 tz 를 물고 있어 _make_datetime 으로 엔진 컴파일 시점에 만든다.
}


# ==========================================================
# 코드셋 — canonical: [별칭...] 역인덱스. 기동 시 1회 컴파일.
#   매칭: 정본 그대로 → 별칭 그대로 → casefold. 미매핑은 on_unknown 정책
#   (reject=TransformError→DLQ / passthrough=원본 유지).
# ==========================================================
class CodeSet:
    def __init__(self, name: str, spec: dict, default_unknown: str) -> None:
        if not isinstance(spec, dict) or not spec:
            raise ValueError(f"codes.{name}: 'canonical: [별칭...]' 매핑이 필요함")
        self.name = name
        self.on_unknown = spec.pop("on_unknown", None) or default_unknown
        if self.on_unknown not in ("reject", "passthrough"):
            raise ValueError(f"codes.{name}.on_unknown: reject|passthrough 만 허용 ({self.on_unknown!r})")
        # 2-pass 등록 — 정본을 전부 먼저 깔아야 '별칭 ↔ 다른 정본' 충돌이 선언 순서와
        # 무관하게 잡힌다 (1-pass 는 정본이 나중에 나오면 별칭이 조용히 정본을 가림).
        self._exact: dict[str, str] = {}
        self._folded: dict[str, str] = {}
        canonicals = [str(c) for c in spec]
        for can in canonicals:
            self._exact[can] = can                    # 정본 자신도 항상 매칭
            self._folded.setdefault(can.casefold(), can)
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
    return {name: CodeSet(name, dict(spec or {}), default_unknown) for name, spec in (codes or {}).items()}


# ==========================================================
# 엔티티 변환기 — fields 선언 1개당 (raw 이름, 출력 이름, 변환 fn) 하나로 컴파일.
# apply() 는 새 dict 를 만든다(원본 raw dict 불변 — DQ 게이트가 원본을 계속 봐야 하고,
# canonicalize 가 data 로 실을 dict 와 원본이 같은 객체면 안 된다).
# ==========================================================
class EntityTransform:
    def __init__(self, steps: list[tuple[str, str, object]]) -> None:
        self._steps = steps
        self.output_names = {out for _, out, _ in steps}

    def apply(self, row: dict) -> dict:
        out = dict(row)
        for raw_name, out_name, fn in self._steps:
            if raw_name not in out:
                continue  # 결측 컬럼은 키를 만들어내지 않는다 (빈 dict 부팅 프로브도 이 경로)
            value = out.pop(raw_name)
            try:
                out[out_name] = fn(raw_name, value)
            except TransformError:
                raise
            except Exception as exc:  # 캐스터 버그 방어 — 원인 보존해 DLQ reason 으로
                raise TransformError(raw_name, f"{type(exc).__name__}: {exc}") from exc
        return out


def compile_entity(
    entity_type: str,
    fields: dict,
    common_fields: dict | None,
    codesets: dict[str, CodeSet],
    tz_name: str,
) -> EntityTransform:
    """entities.<entity>.fields → EntityTransform. 선언 오류는 전부 여기서(기동 시) 죽는다."""
    common_fields = common_fields or {}
    to_datetime = _make_datetime(ZoneInfo(tz_name))

    def _resolve(where: str, spec: dict):
        """{type|code} 한 장 → 변환 fn. cdm_field 해석 뒤의 공통 경로."""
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
        type_name = spec.get("type", "string")  # 연산자 생략 = string (이름만 바꾸는 선언)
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

        if out_name in seen_out:
            raise ValueError(
                f"{entity_type}: 출력 이름 충돌 '{out_name}' ← {seen_out[out_name]!r}, {raw_name!r}")
        seen_out[out_name] = raw_name
        steps.append((raw_name, out_name, fn))

    # 개명 체인 금지 — 어떤 필드의 출력 이름이 '다른' 필드의 raw 이름과 같으면
    # apply() 의 in-place pop/set 순서에 따라 값이 조용히 덮여 사라진다
    # (선언 순서 의존 데이터 소실). 기동 시점에 죽인다.
    declared_raw = {raw for raw, _, _ in steps}
    for raw_name, out_name, _ in steps:
        if out_name != raw_name and out_name in declared_raw:
            raise ValueError(
                f"{entity_type}: 개명 체인 금지 — {raw_name!r} 의 출력 '{out_name}' 이 "
                f"다른 선언 필드의 raw 이름과 겹침")

    return EntityTransform(steps)
