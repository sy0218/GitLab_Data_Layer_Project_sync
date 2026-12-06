"""data_layer_mappers/transform.py → 표준화 연산자(to/type/code) 단위 테스트."""
from __future__ import annotations

import unittest

from data_pipeline.data_layer_mappers.transform import (
    CodeSet,
    TransformError,
    compile_codes,
    compile_entity,
)

_TZ = "Asia/Seoul"


def _entity(fields, codes=None, on_unknown="reject"):
    codesets = compile_codes(codes or {}, on_unknown)
    return compile_entity("t.entity", fields, codesets, _TZ)


class TypeCasting(unittest.TestCase):
    def test_string_trims(self):
        t = _entity({"a": {"type": "string"}})
        self.assertEqual(t.apply({"a": "  B00001  "}), {"a": "B00001"})

    def test_int_from_string(self):
        t = _entity({"a": {"type": "int"}})
        self.assertEqual(t.apply({"a": "1000"}), {"a": 1000})
        self.assertEqual(t.apply({"a": "3.0"}), {"a": 3})

    def test_int_rejects_fraction(self):
        t = _entity({"a": {"type": "int"}})
        with self.assertRaises(TransformError):
            t.apply({"a": "3.5"})

    def test_float_from_string_and_empty(self):
        t = _entity({"a": {"type": "float"}})
        self.assertEqual(t.apply({"a": "-7.9278"}), {"a": -7.9278})
        self.assertEqual(t.apply({"a": ""}), {"a": None})   # 실측: set_delta '' 다수
        self.assertEqual(t.apply({"a": None}), {"a": None})

    def test_float_rejects_garbage(self):
        t = _entity({"a": {"type": "float"}})
        with self.assertRaises(TransformError):
            t.apply({"a": "abc"})

    def test_bool_aliases(self):
        t = _entity({"a": {"type": "bool"}})
        self.assertEqual(t.apply({"a": "True"}), {"a": True})    # 실측 qc_pass
        self.assertEqual(t.apply({"a": "False"}), {"a": False})
        self.assertEqual(t.apply({"a": "1"}), {"a": True})
        self.assertEqual(t.apply({"a": True}), {"a": True})
        with self.assertRaises(TransformError):
            t.apply({"a": "maybe"})

    def test_csv_normalizes(self):
        t = _entity({"a": {"type": "csv"}})
        self.assertEqual(
            t.apply({"a": " SURFACE_PIT , CRACK ,, nan ,CRACK "}),
            {"a": "SURFACE_PIT,CRACK"})
        self.assertEqual(t.apply({"a": ""}), {"a": None})


class DatetimeCasting(unittest.TestCase):
    def test_naive_wallclock_gets_kst_offset(self):
        t = _entity({"a": {"type": "datetime"}})
        # 실측 형태 '2025-07-01 00:00:00' (naive) → KST 벽시계로 간주, 오프셋 부여
        self.assertEqual(t.apply({"a": "2025-07-01 00:00:00"}), {"a": "2025-07-01T00:00:00+09:00"})

    def test_compact_date(self):
        t = _entity({"a": {"type": "datetime"}})
        self.assertEqual(t.apply({"a": "20260801"}), {"a": "2026-08-01T00:00:00+09:00"})

    def test_aware_input_converts_to_kst(self):
        t = _entity({"a": {"type": "datetime"}})
        # UTC 라벨이 붙어 오면 같은 순간의 KST 로 환산 (날짜가 밀려 보여도 같은 시각)
        self.assertEqual(t.apply({"a": "2026-07-31T15:00:00+00:00"}), {"a": "2026-08-01T00:00:00+09:00"})

    def test_garbage_rejected(self):
        t = _entity({"a": {"type": "datetime"}})
        with self.assertRaises(TransformError):
            t.apply({"a": "어제"})

    def test_missing_is_none(self):
        t = _entity({"a": {"type": "datetime"}})
        self.assertEqual(t.apply({"a": None}), {"a": None})
        self.assertEqual(t.apply({"a": "  "}), {"a": None})


class CodeMapping(unittest.TestCase):
    CODES = {"work_shift": {"DAY": ["day", "주간"], "NIGHT": ["night"]}}

    def test_alias_and_canonical(self):
        t = _entity({"shift": {"code": "work_shift"}}, codes=self.CODES)
        self.assertEqual(t.apply({"shift": "day"}), {"shift": "DAY"})       # 실측 소문자
        self.assertEqual(t.apply({"shift": "DAY"}), {"shift": "DAY"})       # 정본 자신
        self.assertEqual(t.apply({"shift": "주간"}), {"shift": "DAY"})
        self.assertEqual(t.apply({"shift": "Day"}), {"shift": "DAY"})       # casefold

    def test_unknown_reject(self):
        t = _entity({"shift": {"code": "work_shift"}}, codes=self.CODES)
        with self.assertRaises(TransformError):
            t.apply({"shift": "Z"})

    def test_unknown_passthrough_per_codeset(self):
        codes = {"uom": {"PPB": ["ppb"], "on_unknown": "passthrough"}}
        t = _entity({"u": {"code": "uom"}}, codes=codes)
        self.assertEqual(t.apply({"u": "ppb"}), {"u": "PPB"})
        self.assertEqual(t.apply({"u": "kg/h"}), {"u": "kg/h"})  # 미등록 → 원본 유지

    def test_missing_is_none_not_unknown(self):
        t = _entity({"shift": {"code": "work_shift"}}, codes=self.CODES)
        self.assertEqual(t.apply({"shift": ""}), {"shift": None})

    def test_alias_collision_rejected(self):
        with self.assertRaises(ValueError):
            CodeSet("bad", {"A": ["x"], "B": ["x"]}, "reject")

    def test_alias_shadowing_canonical_rejected_both_orders(self):
        # 리뷰 확정 결함 — 별칭이 '다른 정본' 이름과 겹치면 선언 순서와 무관하게 기동 실패.
        # (1-pass 등록 시절엔 {"A": ["B"], "B": [...]} 가 조용히 B→A 로 접혔다.)
        with self.assertRaisesRegex(ValueError, "두 정본"):
            CodeSet("bad", {"A": ["B"], "B": ["x"]}, "reject")
        with self.assertRaisesRegex(ValueError, "두 정본"):
            CodeSet("bad", {"B": ["x"], "A": ["B"]}, "reject")


class ToRename(unittest.TestCase):
    CODES = {"severity": {"LOW": ["L"], "HIGH": ["H"]}}

    def test_rename_with_type(self):
        t = _entity({"batch_id": {"to": "id", "type": "string"}})
        self.assertEqual(t.apply({"batch_id": " B1 "}), {"id": "B1"})

    def test_rename_with_code(self):
        t = _entity({"sev": {"to": "severity", "code": "severity"}}, codes=self.CODES)
        self.assertEqual(t.apply({"sev": "L"}), {"severity": "LOW"})

    def test_type_or_code_required(self):
        # 값 규칙이 줄에 안 보이면 안 된다 → to 만 적으면 기동 실패
        with self.assertRaisesRegex(ValueError, "하나만"):
            _entity({"a": {"to": "id"}})
        with self.assertRaisesRegex(ValueError, "하나만"):
            _entity({"a": {}})

    def test_type_and_code_together_rejected(self):
        with self.assertRaisesRegex(ValueError, "하나만"):
            _entity({"a": {"type": "string", "code": "severity"}}, codes=self.CODES)

    def test_old_cdm_field_rejected(self):
        # 옛 형식(_common.yaml 참조)은 알 수 없는 키로 막힌다
        with self.assertRaisesRegex(ValueError, "알 수 없는 키"):
            _entity({"a": {"cdm_field": "id"}})

    def test_unknown_type_rejected(self):
        with self.assertRaisesRegex(ValueError, "알 수 없는 type"):
            _entity({"a": {"type": "integer"}})

    def test_undefined_codeset_rejected(self):
        with self.assertRaisesRegex(ValueError, "미정의 코드사전"):
            _entity({"a": {"code": "nope"}})

    def test_unknown_operator_rejected(self):
        with self.assertRaises(ValueError):
            _entity({"a": {"transform": "upper"}})

    def test_duplicate_output_rejected(self):
        with self.assertRaisesRegex(ValueError, "출력 이름 충돌"):
            _entity({"a": {"to": "id", "type": "string"}, "b": {"to": "id", "type": "string"}})

    def test_rename_chain_rejected_both_orders(self):
        # 리뷰 확정 결함 — A→X, X→Y 개명 체인은 선언 순서에 따라 값이 조용히 소실됐다.
        for fields in (
            {"A": {"to": "X", "type": "string"}, "X": {"to": "Y", "type": "string"}},
            {"X": {"to": "Y", "type": "string"}, "A": {"to": "X", "type": "string"}},
        ):
            with self.assertRaisesRegex(ValueError, "개명 체인", msg=str(fields)):
                _entity(fields)


class ApplySemantics(unittest.TestCase):
    def test_undeclared_columns_pass_through(self):
        t = _entity({"a": {"type": "int"}})
        self.assertEqual(t.apply({"a": "1", "extra": "  keep  "}), {"a": 1, "extra": "  keep  "})

    def test_empty_row_stays_empty(self):
        # 선언한 컬럼이 행에 없으면 키를 만들지 않는다
        t = _entity({"a": {"type": "int"}, "b": {"to": "id", "type": "string"}})
        self.assertEqual(t.apply({}), {})

    def test_original_row_not_mutated(self):
        t = _entity({"batch_id": {"to": "id", "type": "string"}})
        row = {"batch_id": "B1", "x": 1}
        out = t.apply(row)
        self.assertEqual(row, {"batch_id": "B1", "x": 1})  # DQ 게이트가 계속 보는 원본
        self.assertEqual(out, {"id": "B1", "x": 1})
        self.assertIsNot(out, row)


if __name__ == "__main__":
    unittest.main()
