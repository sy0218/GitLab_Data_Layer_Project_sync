"""data_layer_mappers/mapper.py → SourceMap 검증/standardize/canonicalize + objstore 토픽 규칙 단위 테스트."""
from __future__ import annotations

import os
import sys
import types
import unittest

from data_pipeline.data_layer_mappers.mapper import SourceMap, TransformError

CODES = {
    "tz": "Asia/Seoul",
    "on_unknown_code": "reject",
    "codes": {"work_shift": {"DAY": ["day"], "NIGHT": ["night"]}},
}

TOPIC_YAML = """
tenant: wonik
domain: qm_chemical
entity: qm.batch
id_columns: [id]

fields:
  batch_id:    { to: id, type: string }
  batch_start: { type: datetime }
  shift:       { code: work_shift }

targets:
  - { name: RDB,      store: Postgres, table_or_label: mes.test_batches, conflict_cols: [id] }
  - { name: GRAPH_DB, store: Neo4j,    table_or_label: Batch }
"""

# 옛 형식(도메인 파일 하나에 엔티티 여럿)
OLD_DOMAIN_YAML = """
tenant: wonik
domain: qm_chemical
entities:
  qm.batch:
    topic: raw.t.batches
    id_columns: [id]
    targets: []
"""


class FromText(unittest.TestCase):
    def test_tenant_domain_entity_in_envelope(self):
        sm = SourceMap.from_text(TOPIC_YAML, "test", codes=CODES)
        env = sm.canonicalize({"id": "B1"}, "ts")
        self.assertEqual(env["tenant_id"], "wonik")
        self.assertEqual(env["domain_id"], "qm_chemical")
        self.assertEqual(env["entity_type"], "qm.batch")

    def test_required_keys(self):
        bad = TOPIC_YAML.replace("entity: qm.batch\n", "")
        with self.assertRaisesRegex(ValueError, r"\['entity'\] 키가 필요함"):
            SourceMap.from_text(bad, "test", codes=CODES)

    def test_old_domain_format_rejected(self):
        with self.assertRaisesRegex(ValueError, r"알 수 없는 키 \['entities'\]"):
            SourceMap.from_text(OLD_DOMAIN_YAML, "test", codes=CODES)

    def test_key_typo_shows_allowed_keys(self):
        bad = TOPIC_YAML.replace("id_columns:", "id_column:")
        with self.assertRaisesRegex(ValueError, r"알 수 없는 키 \['id_column'\] — 허용: .*'id_columns'"):
            SourceMap.from_text(bad, "test", codes=CODES)

    def test_unknown_top_level_key_rejected(self):
        with self.assertRaisesRegex(ValueError, r"알 수 없는 키 \['codes'\]"):
            SourceMap.from_text(TOPIC_YAML + "\ncodes: {x: {A: [a]}}\n", "test", codes=CODES)

    def test_codes_doc_unknown_key_rejected(self):
        # 옛 _common.yaml 의 common_fields 가 남아 있으면 조용히 무시하지 않고 막는다
        codes = {**CODES, "common_fields": {"id": {"type": "string"}}}
        with self.assertRaisesRegex(ValueError, "_codes.yaml"):
            SourceMap.from_text(TOPIC_YAML, "test", codes=codes)

    def test_id_columns_must_exist_in_outputs(self):
        bad = TOPIC_YAML.replace("id_columns: [id]", "id_columns: [batch_id]")
        with self.assertRaisesRegex(ValueError, "id_columns"):
            SourceMap.from_text(bad, "test", codes=CODES)

    def test_pg_conflict_cols_must_exist_in_outputs(self):
        bad = TOPIC_YAML.replace("conflict_cols: [id]", "conflict_cols: [batch_id]")
        with self.assertRaisesRegex(ValueError, "conflict_cols"):
            SourceMap.from_text(bad, "test", codes=CODES)

    def test_undefined_codeset_reference_dies_at_load(self):
        with self.assertRaisesRegex(ValueError, "코드사전"):
            SourceMap.from_text(TOPIC_YAML, "test", codes={"codes": {}})

    def test_topic_tz_overrides_codes_tz(self):
        sm = SourceMap.from_text(TOPIC_YAML + "\ntz: UTC\n", "test", codes=CODES)
        std = sm.standardize({"batch_start": "2025-07-01 00:00:00"})
        self.assertEqual(std["batch_start"], "2025-07-01T00:00:00+00:00")


class Standardize(unittest.TestCase):
    def setUp(self):
        self.sm = SourceMap.from_text(TOPIC_YAML, "test", codes=CODES)

    def test_full_row(self):
        raw = {"batch_id": "B1", "batch_start": "2025-07-01 00:00:00", "shift": "day", "extra": 7}
        std = self.sm.standardize(raw)
        self.assertEqual(std, {
            "id": "B1",
            "batch_start": "2025-07-01T00:00:00+09:00",
            "shift": "DAY",
            "extra": 7,          # 미선언 컬럼은 그대로 통과
        })
        self.assertIn("batch_id", raw)  # 원본 불변 (DQ 게이트 대상)

    def test_transform_error_bubbles(self):
        with self.assertRaises(TransformError):
            self.sm.standardize({"shift": "Z"})

    def test_entity_key_uses_cdm_names(self):
        std = self.sm.standardize({"batch_id": "B1"})
        env = self.sm.canonicalize(std, "ts")
        self.assertEqual(env["entity_key"], "wonik:qm_chemical:qm.batch:B1")
        self.assertEqual(env["data"], {"id": "B1"})
        self.assertEqual(env["metadata"]["targets"][0], {
            "name": "RDB", "store": "Postgres",
            "table_or_label": "mes.test_batches", "conflict_cols": ["id"]})
        self.assertEqual(env["metadata"]["targets"][1]["conflict_cols"], [])  # 없으면 빈 목록

    def test_empty_id_value_keys_as_empty_not_none_literal(self):
        # 리뷰 확정 결함 — 표준화가 '' 를 None 으로 접은 뒤 str(None)="None" 리터럴이
        # entity_key(파티션 키·lineage 앵커)에 박혔다. 결측은 부재와 동일하게 '' 여야 한다.
        std = self.sm.standardize({"batch_id": ""})
        self.assertIsNone(std["id"])
        env = self.sm.canonicalize(std, "ts")
        self.assertEqual(env["entity_key"], "wonik:qm_chemical:qm.batch:")


def _objstore():
    """objstore 는 minio 와 버킷 키 경로(env)를 import 시점에 읽는다 → 스텁 + 운영 값(values.common.yaml global.env)."""
    if "minio" not in sys.modules:
        stub = types.ModuleType("minio")
        stub.Minio = object
        sys.modules["minio"] = stub
    os.environ.setdefault("CDM_OBJSTORE_TOPIC_CONFIG_PREFIX", "config/topics/")
    os.environ.setdefault("CDM_OBJSTORE_CODES_KEY", "config/_codes.yaml")
    os.environ.setdefault("CDM_OBJSTORE_RAW_SCHEMA_PREFIX", "schemas/raw/")
    os.environ.setdefault("CDM_OBJSTORE_CDM_ENVELOPE_KEY", "schemas/cdm_envelope.avsc")
    from data_pipeline.core import objstore
    return objstore


class RawIdColumns(unittest.TestCase):
    """objstore.raw_id_columns → CDM id_columns → raw 컬럼 역매핑 (발행 키 / DQ required 용)."""

    @classmethod
    def setUpClass(cls):
        cls.objstore = _objstore()

    def test_reverse_maps_renamed(self):
        spec = {
            "id_columns": ["id", "step_code"],
            "fields": {"batch_id": {"to": "id", "type": "string"}, "step_code": {"type": "string"}},
        }
        self.assertEqual(self.objstore.raw_id_columns(spec), ["batch_id", "step_code"])

    def test_spec_without_fields(self):
        spec = {"id_columns": ["batch_id"]}
        self.assertEqual(self.objstore.raw_id_columns(spec), ["batch_id"])

    def test_topic_config_key(self):
        self.assertEqual(self.objstore.topic_config_key("raw.a.b"), "config/topics/raw.a.b.yaml")


class CrossTopicRules(unittest.TestCase):
    """objstore.check_cross_topic_rules → 파일 하나만 봐서는 모르는 규칙 (저장 화면 / 컨슈머 기동 공용)."""

    @classmethod
    def setUpClass(cls):
        cls.objstore = _objstore()

    def _doc(self, entity, **fields):
        return {"entity": entity, "fields": fields}

    def test_same_name_same_rule_ok(self):
        self.objstore.check_cross_topic_rules({
            "raw.a": self._doc("e.a", event_ts={"to": "ts", "type": "datetime"}),
            "raw.b": self._doc("e.b", ts={"type": "datetime"}),
        })

    def test_entity_duplicate_rejected(self):
        with self.assertRaisesRegex(ValueError, "entity 중복 'e.a'"):
            self.objstore.check_cross_topic_rules({
                "raw.a": self._doc("e.a"), "raw.b": self._doc("e.a")})

    def test_type_mismatch_rejected(self):
        with self.assertRaisesRegex(ValueError, "'ts' 의 규칙이 토픽마다 다름"):
            self.objstore.check_cross_topic_rules({
                "raw.a": self._doc("e.a", ts={"type": "datetime"}),
                "raw.b": self._doc("e.b", event_ts={"to": "ts", "type": "string"}),
            })

    def test_code_vs_type_mismatch_rejected(self):
        with self.assertRaisesRegex(ValueError, "'severity' 의 규칙이 토픽마다 다름"):
            self.objstore.check_cross_topic_rules({
                "raw.a": self._doc("e.a", severity={"code": "severity"}),
                "raw.b": self._doc("e.b", severity={"type": "string"}),
            })


if __name__ == "__main__":
    unittest.main()
