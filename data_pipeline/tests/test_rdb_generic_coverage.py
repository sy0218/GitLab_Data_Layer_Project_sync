"""RDB 제네릭 칸 ↔ check_coverage 정합 — 이번 개편의 최대 리스크 지점 회귀 고정.

cdm_consumer_rdb.preprocess.register_from_config 가 실제 config/topics/*.yaml 로
등록한 칸 집합이 core.consumer.preprocess.check_coverage(("Postgres",)) 의 선언 집합과 정확히
일치해야 컨슈머가 뜬다. objstore(minio)는 스텁으로 대체하고 레포의 진짜 YAML 을 먹인다.

또한 제네릭 칸의 Row 투영(컬럼/entity_key/ingest_ts/conflict_cols)을 검증한다.
"""
from __future__ import annotations

import os
import pathlib
import sys
import types
import unittest

import yaml

_CONF = pathlib.Path(__file__).resolve().parent.parent / "config"

# objstore 는 minio 를 모듈 로드 시점에 import — 스텁 주입(테스트는 순수 로직만 쓴다)
if "minio" not in sys.modules:
    _stub = types.ModuleType("minio")
    _stub.Minio = object
    sys.modules["minio"] = _stub

# objstore 는 버킷 키 경로도 import 시점에 env 로 읽는다 → 운영 값(values.common.yaml global.env)과 같은 기본값
os.environ.setdefault("CDM_OBJSTORE_TOPIC_CONFIG_PREFIX", "config/topics/")
os.environ.setdefault("CDM_OBJSTORE_CODES_KEY", "config/_codes.yaml")
os.environ.setdefault("CDM_OBJSTORE_RAW_SCHEMA_PREFIX", "schemas/raw/")
os.environ.setdefault("CDM_OBJSTORE_CDM_ENVELOPE_KEY", "schemas/cdm_envelope.avsc")

from data_pipeline.core import objstore  # noqa: E402
from data_pipeline.core.models import CDMEnvelope, StoreTarget  # noqa: E402
from data_pipeline.core.consumer import preprocess as registry  # noqa: E402
from data_pipeline.cdm_consumer_rdb import preprocess as rdb  # noqa: E402


def _real_docs():
    """{토픽: 토픽 설정} → objstore.topic_configs() 와 같은 모양 (파일 이름 = 토픽 이름)."""
    return {
        path.name.removesuffix(".yaml"): yaml.safe_load(path.read_text(encoding="utf-8"))
        for path in sorted((_CONF / "topics").glob("*.yaml"))
    }


class GenericCoverage(unittest.TestCase):
    def setUp(self):
        self._saved_reg = dict(registry._REG)
        registry._REG.clear()
        self._saved_docs = objstore.topic_configs
        objstore.topic_configs = _real_docs  # monkeypatch → 버킷 대신 레포 YAML

    def tearDown(self):
        objstore.topic_configs = self._saved_docs
        registry._REG.clear()
        registry._REG.update(self._saved_reg)

    def test_registration_matches_yaml_targets(self):
        count = rdb.register_from_config(("Postgres",), tenant="samsung")
        self.assertEqual(count, 8)  # 토픽 8개 × RDB 타겟 1
        # 기동 검증 그대로 — 어긋나면 여기서 RuntimeError (컨슈머가 안 뜨는 그 지점)
        registry.check_coverage(("Postgres",), "samsung")

    def test_hand_written_kan_wins(self):
        registry.prep("qm.batch", "RDB")(lambda env, t: "hand")
        count = rdb.register_from_config(("Postgres",), tenant="samsung")
        self.assertEqual(count, 7)  # qm.batch 는 손 칸 우선 → 제네릭 건너뜀
        registry.check_coverage(("Postgres",), "samsung")

    def test_generic_row_projection(self):
        rdb.register_from_config(("Postgres",), tenant="samsung")
        fn = registry.resolve("qm.batch", "RDB")
        env = CDMEnvelope(
            tenant_id="wonik", domain_id="qm_chemical", entity_type="qm.batch",
            entity_key="wonik:qm_chemical:qm.batch:B1",
            data={"id": "B1", "unit_id": "U-1",
                  "batch_start": "2025-07-01T00:00:00+09:00",
                  "batch_end": "2025-07-01T19:36:07+09:00",
                  "shift": "DAY", "stray": "무시됨"},
            ingest_ts="2026-08-01T10:00:00+09:00",
        )
        t = StoreTarget(name="RDB", store="Postgres",
                        table_or_label="mes.test_batches", conflict_cols=["id"])
        row = fn(env, t)
        self.assertEqual(row.table, "mes.test_batches")
        self.assertEqual(row.conflict_cols, ["id"])
        self.assertEqual(row.row, {
            "entity_key": "wonik:qm_chemical:qm.batch:B1",
            "id": "B1", "unit_id": "U-1",
            "batch_start": "2025-07-01T00:00:00+09:00",
            "batch_end": "2025-07-01T19:36:07+09:00",
            "shift": "DAY",
            "ingest_ts": "2026-08-01T10:00:00+09:00",
        })  # fields 선언 밖 컬럼(stray)은 투영되지 않는다 — DB 컬럼과 1:1


if __name__ == "__main__":
    unittest.main()
