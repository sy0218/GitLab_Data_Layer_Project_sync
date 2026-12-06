"""골든 테스트 → 실제 config/_codes.yaml + config/topics/*.yaml 로 8개 엔티티 검증.

레포의 진짜 설정 파일을 로드해 (버킷과 같은 내용 → 시드는 mc pipe 로 레포 사본을 올린다), 실측 raw 행
(2026-08-01 kafka 토픽 샘플 기반) 1건씩을 표준화한 결과를 고정한다. 설정을 바꾸면 여기가
같이 깨진다 → 그게 목적이다(회귀 고정).
"""
from __future__ import annotations

import os
import pathlib
import sys
import types
import unittest

import yaml

from data_pipeline.data_layer_mappers.mapper import SourceMap

_CONF = pathlib.Path(__file__).resolve().parent.parent / "config"
_RAW_SCHEMAS = pathlib.Path(__file__).resolve().parent.parent / "schemas" / "raw"


def _topic_docs() -> dict[str, dict]:
    """{토픽: 토픽 설정} → 파일 이름 = 토픽 이름."""
    return {
        path.name.removesuffix(".yaml"): yaml.safe_load(path.read_text(encoding="utf-8"))
        for path in sorted((_CONF / "topics").glob("*.yaml"))
    }


def _load() -> dict[str, SourceMap]:
    """{토픽: SourceMap} → 매퍼가 기동 때 하는 로드와 같다(토픽 파일 1개 + 공용 코드사전)."""
    codes = yaml.safe_load((_CONF / "_codes.yaml").read_text(encoding="utf-8"))
    return {
        path.name.removesuffix(".yaml"): SourceMap.from_text(
            path.read_text(encoding="utf-8"), f"config/topics/{path.name}", codes=codes)
        for path in sorted((_CONF / "topics").glob("*.yaml"))
    }


class Golden(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.maps = _load()

    def test_batch(self):
        std = self.maps["raw.qm.qm-chemical.batches"].standardize({
            "batch_id": "B00001", "unit_id": "U-1",
            "batch_start": "2025-07-01 00:00:00", "batch_end": "2025-07-01 19:36:07",
            "shift": "evening",
        })
        self.assertEqual(std, {
            "id": "B00001", "unit_id": "U-1",
            "batch_start": "2025-07-01T00:00:00+09:00",
            "batch_end": "2025-07-01T19:36:07+09:00",
            "shift": "EVENING",
        })
        env = self.maps["raw.qm.qm-chemical.batches"].canonicalize(std, "ts")
        self.assertEqual(env["entity_key"], "samsung:qm_chemical:qm.batch:B00001")

    def test_qc_result(self):
        std = self.maps["raw.qm.qm-chemical.qc-results"].standardize({
            "batch_id": "B00001", "qc_ts": "2025-07-05 21:34:49", "unit_id": "U-1",
            "qc_target": "10.0", "qc_score": "7.628767", "qc_deviation": "-2.371233",
            "qc_pass": "True", "defect_list": "SURFACE_PIT,CRACK",
        })
        self.assertEqual(std["id"], "B00001")
        self.assertEqual(std["qc_target"], 10.0)
        self.assertIs(std["qc_pass"], True)
        self.assertEqual(std["defect_list"], "SURFACE_PIT,CRACK")
        self.assertEqual(std["qc_ts"], "2025-07-05T21:34:49+09:00")
        self.assertNotIn("batch_id", std)  # PK 는 id 로 개명 (배치와 1:1 자기 번호)

    def test_event(self):
        std = self.maps["raw.qm.qm-chemical.event-logs"].standardize({
            "event_id": "E-1", "batch_id": "B00001", "ts": "2025-09-18 09:45:29",
            "unit_id": "U-1", "equipment_id": "EQ-7", "event_type": "AUTO_CONTROL",
            "severity": "L", "message": "supplier=acme LOT-RM-001 adjust", "set_delta": "",
        })
        self.assertEqual(std["id"], "E-1")
        self.assertEqual(std["batch_id"], "B00001")     # FK — 이름 유지
        self.assertEqual(std["severity"], "LOW")
        self.assertIsNone(std["set_delta"])              # 실측 '' 다수 → None
        self.assertEqual(std["event_type"], "AUTO_CONTROL")

    def test_replacement(self):
        std = self.maps["raw.qm.qm-chemical.replacement-history"].standardize({
            "replacement_id": "R-1", "equipment_id": "EQ-7", "component_type": "BURNER",
            "component_id": "C-1", "start_ts": "2025-09-08 04:00:20", "end_ts": None,
            "reason_code": "SCHEDULED", "batch_id_first": "B1", "batch_id_last": "B2",
            "comment": "ok",
        })
        self.assertEqual(std["id"], "R-1")
        self.assertEqual(std["start_ts"], "2025-09-08T04:00:20+09:00")
        self.assertIsNone(std["end_ts"])
        self.assertEqual(std["batch_id_first"], "B1")

    def test_control_loop(self):
        std = self.maps["raw.qm.qm-chemical.control-loop-defs"].standardize({
            "control_loop_id": "CL-1", "control_loop_name": "flame", "step_code": "S1",
            "cv_tag": "T-101", "cv_target_tag": "T-102",
            "cv_measurement_equipment_id": "EQ-7", "cv_target_source_equipment_id": "EQ-8",
            "mv_actuator_equipment_ids": " EQ-1 , EQ-2 ,EQ-1", "related_event_type_codes": "A,B",
            "description": "d",
        })
        self.assertEqual(std["id"], "CL-1")
        self.assertEqual(std["sensor_tag"], "T-101")        # cv_tag → sensor_tag
        self.assertEqual(std["equipment_id"], "EQ-7")       # cv_measurement_equipment_id → equipment_id
        self.assertEqual(std["mv_actuator_equipment_ids"], "EQ-1,EQ-2")  # csv 정규화
        self.assertNotIn("cv_tag", std)

    def test_claim(self):
        std = self.maps["raw.qm.qm-chemical.claims"].standardize({
            "claim_id": "CLM-1", "batch_id": "B00001", "claim_date": "2026-07-29 00:12:23",
            "customer_id": "CU-1", "product_code": "P-1",
            "claim_type": "THERMAL_CRACK", "severity": "M", "description": "d",
        })
        self.assertEqual(std["id"], "CLM-1")
        self.assertEqual(std["severity"], "MEDIUM")
        self.assertEqual(std["claim_type"], "THERMAL_CRACK")

    def test_lab_result(self):
        std = self.maps["raw.qm.qm-chemical.lab-results"].standardize({
            "lab_result_id": "L-1", "batch_id": "B00001", "sample_id": "S-1",
            "qc_ts": "2026-07-29 03:27:35", "test_item_code": "FE", "method_code": "ICP_MS",
            "instrument_id": "ICP-01", "result_value": 0.753315, "result_unit": "ppb",
        })
        self.assertEqual(std["id"], "L-1")
        self.assertEqual(std["equipment_id"], "ICP-01")     # instrument_id → equipment_id
        self.assertEqual(std["uom"], "ppb")                 # result_unit → uom (값 보존)
        self.assertEqual(std["result_value"], 0.753315)
        self.assertNotIn("instrument_id", std)

    def test_sensor_reading(self):
        raw = {
            "ts": "2025-07-01 00:00:00", "step_code": "S1", "sensor_tag": "T-101",
            "value": "87.3", "batch_id": "B00001", "unit_id": "U-1",
            "equipment_id": "EQ-7", "unit": "C", "sample_interval_sec": "10",
        }
        std = self.maps["raw.qm.qm-chemical.sensor-timeseries"].standardize(raw)
        self.assertEqual(std["value"], 87.3)                 # 실측: 숫자 '문자열'
        self.assertEqual(std["sample_interval_sec"], 10)
        self.assertEqual(std["uom"], "C")                    # unit → uom
        env = self.maps["raw.qm.qm-chemical.sensor-timeseries"].canonicalize(std, "ts")
        # 조합키 5개 — ts 는 표준화된 ISO(+09:00), 공백 없음
        self.assertEqual(
            env["entity_key"],
            "samsung:qm_chemical:qm.sensor_reading:B00001:S1:EQ-7:T-101:2025-07-01T00:00:00+09:00")

    def test_rdb_columns_cover_test_tables(self):
        """fields 출력 이름(제네릭 RDB 칸의 투영 컬럼) ⊇ test_ 테이블 컬럼 — SQL 과 YAML 정합."""
        expect = {
            "raw.qm.qm-chemical.batches": {"id", "unit_id", "batch_start", "batch_end", "shift"},
            "raw.qm.qm-chemical.qc-results": {
                "id", "qc_ts", "unit_id", "qc_target", "qc_score", "qc_deviation",
                "qc_pass", "defect_list"},
            "raw.qm.qm-chemical.lab-results": {
                "id", "batch_id", "sample_id", "qc_ts", "test_item_code", "method_code",
                "equipment_id", "result_value", "uom"},
        }
        for topic, cols in expect.items():
            self.assertEqual(self.maps[topic]._transform.output_names, cols, topic)

    def test_eight_topics(self):
        self.assertEqual(len(self.maps), 8)

    def test_cross_topic_rules(self):
        """레포 토픽 파일끼리 entity 가 안 겹치고, 같은 출력 이름은 같은 type / code (컨슈머 기동 검증과 같다)."""
        if "minio" not in sys.modules:
            stub = types.ModuleType("minio")
            stub.Minio = object
            sys.modules["minio"] = stub
        os.environ.setdefault("CDM_OBJSTORE_TOPIC_CONFIG_PREFIX", "config/topics/")
        os.environ.setdefault("CDM_OBJSTORE_CODES_KEY", "config/_codes.yaml")
        os.environ.setdefault("CDM_OBJSTORE_RAW_SCHEMA_PREFIX", "schemas/raw/")
        os.environ.setdefault("CDM_OBJSTORE_CDM_ENVELOPE_KEY", "schemas/cdm_envelope.avsc")
        from data_pipeline.core import objstore
        objstore.check_cross_topic_rules(_topic_docs())

    def test_every_topic_has_dq_rule(self):
        """토픽 파일 이름 = DQ 규칙 파일 이름 → 규칙이 없으면 매퍼가 기동하지 않는다."""
        rules = {p.name.removesuffix(".schema.json") for p in _RAW_SCHEMAS.glob("*.schema.json")}
        self.assertEqual(set(self.maps), rules)


if __name__ == "__main__":
    unittest.main()
