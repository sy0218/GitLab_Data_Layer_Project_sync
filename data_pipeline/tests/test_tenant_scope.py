"""테넌트 범위 설정 검증 → check_cross_topic_rules / check_coverage / RDB register_from_config + graph 죽은 칸.

레포의 진짜 samsung 토픽 YAML 8개에 메모리에만 있는 가짜 lg 테넌트를 더해 본다(파일은 건드리지 않는다).
check_coverage 가 같음(==) → 포함(⊆) 으로 바뀌어 기동 시점에서 빠진 '죽은 칸' 검출은
GraphDeadCells 가 맡는다 → graph 칸은 pandas 를 import 해서 import 없이 AST 로 읽는다.
"""
from __future__ import annotations

import ast
import copy
import os
import pathlib
import sys
import types
import unittest

import yaml

_ROOT = pathlib.Path(__file__).resolve().parent.parent  # data_pipeline/

# objstore 는 minio 와 버킷 키 경로(env)를 import 시점에 읽는다 → 스텁 + 운영 값(values.common.yaml global.env)
if "minio" not in sys.modules:
    _stub = types.ModuleType("minio")
    _stub.Minio = object
    sys.modules["minio"] = _stub
os.environ.setdefault("CDM_OBJSTORE_TOPIC_CONFIG_PREFIX", "config/topics/")
os.environ.setdefault("CDM_OBJSTORE_CODES_KEY", "config/_codes.yaml")
os.environ.setdefault("CDM_OBJSTORE_RAW_SCHEMA_PREFIX", "schemas/raw/")
os.environ.setdefault("CDM_OBJSTORE_CDM_ENVELOPE_KEY", "schemas/cdm_envelope.avsc")

from data_pipeline.cdm_consumer_rdb import preprocess as rdb  # noqa: E402
from data_pipeline.core import objstore  # noqa: E402
from data_pipeline.core.consumer import preprocess as registry  # noqa: E402
from data_pipeline.core.models import CDMEnvelope, StoreTarget  # noqa: E402


def _real_docs() -> dict[str, dict]:
    return {p.stem: yaml.safe_load(p.read_text(encoding="utf-8"))
            for p in sorted((_ROOT / "config/topics").glob("*.yaml"))}


# 가짜 lg 테넌트 → samsung 과 같은 entity(qm.batch)를 다른 fields 로 선언
_LG_BATCH = {
    "tenant": "lg", "domain": "qm_chemical", "entity": "qm.batch", "id_columns": ["id"],
    "fields": {"batch_id": {"to": "id", "type": "string"}, "lot_code": {"type": "string"}},
    "targets": [{"name": "RDB", "store": "Postgres", "table_or_label": "lg.batches", "conflict_cols": ["id"]},
                {"name": "GRAPH_DB", "store": "Neo4j", "table_or_label": "Batch"}],
}
# 가짜 lg 테넌트 → graph 칸이 없는 entity
_LG_UNKNOWN = {
    "tenant": "lg", "domain": "qm_chemical", "entity": "qm.unknown", "id_columns": ["id"],
    "fields": {"uid": {"to": "id", "type": "string"}},
    "targets": [{"name": "GRAPH_DB", "store": "Neo4j", "table_or_label": "Unknown"}],
}


class _Scoped(unittest.TestCase):
    """topic_configs / 칸 레지스트리를 테스트마다 바꿔치기 (끝나면 되돌림)."""

    def setUp(self):
        self._saved_docs = objstore.topic_configs
        self._saved_reg = dict(registry._REG)
        registry._REG.clear()

    def tearDown(self):
        objstore.topic_configs = self._saved_docs
        registry._REG.clear()
        registry._REG.update(self._saved_reg)

    def _use(self, **extra):
        docs = {**_real_docs(), **extra}
        objstore.topic_configs = lambda: docs


# =============================================================================
# objstore.check_cross_topic_rules → entity 중복은 테넌트 안에서만, 출력 이름 규칙은 전역
# =============================================================================
class CrossTopicTenant(unittest.TestCase):

    def test_same_entity_other_tenant_ok(self):
        objstore.check_cross_topic_rules({**_real_docs(), "raw.lg.batches": _LG_BATCH})

    def test_same_entity_same_tenant_rejected(self):
        dup = {**_LG_BATCH, "tenant": "samsung"}
        with self.assertRaisesRegex(ValueError, "entity 중복 'qm.batch' \\(tenant='samsung'\\)"):
            objstore.check_cross_topic_rules({**_real_docs(), "raw.lg.batches": dup})

    def test_field_rule_is_global(self):
        bad = copy.deepcopy(_LG_BATCH)
        bad["fields"]["batch_start"] = {"type": "string"}  # samsung 은 datetime
        with self.assertRaisesRegex(ValueError, "'batch_start' 의 규칙이 토픽마다 다름"):
            objstore.check_cross_topic_rules({**_real_docs(), "raw.lg.batches": bad})


# =============================================================================
# core.consumer.preprocess.check_coverage → 내 테넌트 YAML 타겟 ⊆ 등록 칸
# =============================================================================
class CoverageTenant(_Scoped):

    def _register_graph_like(self):
        """graph 처럼 '전 엔티티 칸'을 등록 (pandas 없이 이름만)."""
        for entity in {d["entity"] for d in _real_docs().values()}:
            registry.prep(entity, "GRAPH_DB")(lambda env, t: None)

    def test_extra_cells_of_other_tenant_ok(self):
        self._register_graph_like()
        self._use(**{"raw.lg.batches": _LG_BATCH})
        registry.check_coverage(("Neo4j",), "samsung")
        registry.check_coverage(("Neo4j",), "lg")  # samsung 전용 칸 7개가 남아도 통과

    def test_missing_cell_blocks_only_that_tenant(self):
        self._register_graph_like()
        self._use(**{"raw.lg.batches": _LG_BATCH, "raw.lg.unknown": _LG_UNKNOWN})
        with self.assertRaisesRegex(RuntimeError, "칸 없는 YAML 타겟\\(tenant=lg.*qm.unknown"):
            registry.check_coverage(("Neo4j",), "lg")
        registry.check_coverage(("Neo4j",), "samsung")  # 다른 테넌트 문제에 영향 없음

    def test_tenant_key_required(self):
        no_tenant = {k: v for k, v in _LG_BATCH.items() if k != "tenant"}
        self._use(**{"raw.lg.batches": no_tenant})
        with self.assertRaisesRegex(ValueError, "'tenant'/'entity'/'targets' 키가 필요함: raw.lg.batches"):
            registry.check_coverage(("Neo4j",), "samsung")


# =============================================================================
# cdm_consumer_rdb.preprocess.register_from_config → 내 테넌트만, 자기 fields 로
# =============================================================================
class RdbRegisterTenant(_Scoped):

    def _columns(self) -> list[str]:
        env = CDMEnvelope("x", "x", "qm.batch", "k", {"id": "B1"}, "ts")
        return list(registry.resolve("qm.batch", "RDB")(env, StoreTarget("RDB", "Postgres", "t", ["id"])).row)

    def test_samsung(self):
        self._use(**{"raw.lg.batches": _LG_BATCH})
        self.assertEqual(rdb.register_from_config(("Postgres",), tenant="samsung"), 8)
        registry.check_coverage(("Postgres",), "samsung")
        self.assertEqual(self._columns(),
                         ["entity_key", "id", "unit_id", "batch_start", "batch_end", "shift", "ingest_ts"])

    def test_lg(self):
        self._use(**{"raw.lg.batches": _LG_BATCH})
        self.assertEqual(rdb.register_from_config(("Postgres",), tenant="lg"), 1)
        registry.check_coverage(("Postgres",), "lg")
        self.assertEqual(self._columns(), ["entity_key", "id", "lot_code", "ingest_ts"])

    def test_tenant_is_keyword_only(self):
        """옛 호출 register_from_config(STORES) → 조용히 0개 등록이 아니라 TypeError."""
        with self.assertRaises(TypeError):
            rdb.register_from_config(("Postgres",))


# =============================================================================
# graph 죽은 칸 → 전 테넌트 YAML 의 Neo4j 선언 합집합 == @prep 칸 (기동 검증이 ⊆ 라 여기서 본다)
# =============================================================================
def _graph_cells() -> set[tuple[str, str]]:
    """cdm_consumer_graph/preprocess/qm_*.py 의 @prep("entity", "name") 를 import 없이 읽는다."""
    cells = set()
    for path in (_ROOT / "cdm_consumer_graph/preprocess").glob("qm_*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "prep":
                cells.add(tuple(arg.value for arg in node.args))
    return cells


class GraphDeadCells(unittest.TestCase):

    def test_cells_equal_declared_union(self):
        declared = {(d["entity"], t["name"])
                    for d in _real_docs().values() for t in d["targets"] if t["store"] == "Neo4j"}
        # 칸만 있음 = 죽은 칸 / YAML 만 있음 = 그 테넌트 graph 컨슈머 기동 실패 예정
        self.assertEqual(_graph_cells(), declared)


if __name__ == "__main__":
    unittest.main()
