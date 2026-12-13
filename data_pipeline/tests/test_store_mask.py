"""store_mask 헤더 → 비트 매핑(objstore.store_bits) / mapper 헤더 생성 / consumer 헤더 필터.

테넌트 cdm 토픽 안에서 컨슈머는 헤더 store_mask 의 내 비트 1개만 보고 역직렬화 여부를 정한다.
인프라 없이 돈다 → 설치 안 된 외부 모듈(confluent_kafka / fastjsonschema / jsonschema / minio)만
스텁으로 바꾸고, 설정은 레포의 진짜 config/samsung_bitmapping.yaml + config/topics/*.yaml 을 먹인다.
"""
from __future__ import annotations

import importlib
import json
import os
import pathlib
import signal
import sys
import types
import unittest
from unittest import mock

import yaml

_ROOT = pathlib.Path(__file__).resolve().parent.parent  # data_pipeline/
_TENANT = "samsung"
_BATCHES = "raw.qm.qm-chemical.batches"


def _stub_missing() -> None:
    """설치 안 된 외부 모듈만 스텁 → 설치된 환경에선 진짜를 쓴다."""
    attrs = dict(Consumer=object, Producer=object, SchemaRegistryClient=object, AvroSerializer=object,
                 AvroDeserializer=object, MessageField=object, SerializationContext=object,
                 Draft202012Validator=object, FormatChecker=object, Minio=object)
    for name in ("minio", "fastjsonschema", "jsonschema", "confluent_kafka",
                 "confluent_kafka.schema_registry", "confluent_kafka.schema_registry.avro",
                 "confluent_kafka.serialization"):
        try:
            importlib.import_module(name)
        except ImportError:
            module = types.ModuleType(name)
            module.__dict__.update(attrs)
            sys.modules[name] = module
    # objstore 는 버킷 키 경로를 import 시점에 env 로 읽는다 → 운영 값(values.common.yaml global.env)과 같은 기본값
    for key, value in {
        "CDM_OBJSTORE_TOPIC_CONFIG_PREFIX": "config/topics/",
        "CDM_OBJSTORE_CODES_KEY": "config/_codes.yaml",
        "CDM_OBJSTORE_RAW_SCHEMA_PREFIX": "schemas/raw/",
        "CDM_OBJSTORE_CDM_ENVELOPE_KEY": "schemas/cdm_envelope.avsc",
        "CDM_OBJSTORE_STORE_BITS_KEY": "config/{tenant}_bitmapping.yaml",
    }.items():
        os.environ.setdefault(key, value)


_stub_missing()

from data_pipeline.core import objstore  # noqa: E402
from data_pipeline.core.consumer import consumer as consumer_mod  # noqa: E402
from data_pipeline.core.consumer import preprocess as registry  # noqa: E402
from data_pipeline.data_layer_mappers import runner as mapper_runner  # noqa: E402
from data_pipeline.data_layer_mappers.mapper import SourceMap  # noqa: E402


def _read(key: str) -> str:
    return (_ROOT / key).read_text(encoding="utf-8")


def _real_docs() -> dict[str, dict]:
    """{토픽: 토픽 설정} → objstore.topic_configs() 와 같은 모양 (파일 이름 = 토픽 이름)."""
    return {p.stem: yaml.safe_load(p.read_text(encoding="utf-8"))
            for p in sorted((_ROOT / "config/topics").glob("*.yaml"))}


def _source_map(topic: str = _BATCHES) -> SourceMap:
    return SourceMap.from_text(_read(f"config/topics/{topic}.yaml"), topic,
                               codes=yaml.safe_load(_read("config/_codes.yaml")))


def _mask(value: int) -> bytes:
    return value.to_bytes(8, "little")


_RAW_ROW = {"batch_id": "B00001", "unit_id": "U1", "batch_start": "2025-07-01 00:00:00",
            "batch_end": "2025-07-01 08:00:00", "shift": "D"}


class _RepoBucket(unittest.TestCase):
    """objstore.get_yaml / topic_configs 를 레포 파일로 바꿔치기 (끝나면 되돌림)."""

    def setUp(self):
        self._saved = (objstore.get_yaml, objstore.topic_configs)
        objstore.get_yaml = lambda key: yaml.safe_load(_read(key))
        objstore.topic_configs = _real_docs

    def tearDown(self):
        objstore.get_yaml, objstore.topic_configs = self._saved


# =============================================================================
# 1단계 → objstore.store_bits
# =============================================================================
class StoreBits(_RepoBucket):

    def _with(self, **override):
        doc = {**yaml.safe_load(_read(f"config/{_TENANT}_bitmapping.yaml")), **override}
        objstore.get_yaml = lambda key: doc

    def test_real_mapping(self):
        self.assertEqual(objstore.store_bits(_TENANT), ({"Postgres": 0, "Neo4j": 1, "Iceberg": 2}, 8))

    def test_duplicate_bit_rejected(self):
        self._with(stores={"Postgres": 0, "Neo4j": 0})
        with self.assertRaisesRegex(ValueError, "비트 번호 중복"):
            objstore.store_bits(_TENANT)

    def test_out_of_width_rejected(self):
        self._with(stores={"Postgres": 64})
        with self.assertRaisesRegex(ValueError, "0 ~ 63"):
            objstore.store_bits(_TENANT)

    def test_empty_stores_rejected(self):
        self._with(stores={})
        with self.assertRaisesRegex(ValueError, "stores 가 비어 있음"):
            objstore.store_bits(_TENANT)


# =============================================================================
# 2단계 → mapper 헤더 생성 / _map_message 전달
# =============================================================================
class StoreHeaders(_RepoBucket):

    def test_all_real_topics(self):
        """토픽 8개 전부 Postgres | Neo4j → 03 00 00 00 00 00 00 00."""
        bits, width = objstore.store_bits(_TENANT)
        for topic in _real_docs():
            with self.subTest(topic=topic):
                sm = _source_map(topic)
                self.assertEqual(sm.tenant, _TENANT)
                self.assertEqual(sm.store_headers(bits, width), [("store_mask", _mask(0b011))])

    def test_unmapped_store_rejected(self):
        with self.assertRaisesRegex(ValueError, "'Neo4j' 가 비트 매핑에 없음"):
            _source_map().store_headers({"Postgres": 0}, 8)


class MapMessageHeaders(unittest.TestCase):
    """회귀: cdm_headers 가 _map_message 로 안 넘어가면 NameError → except 가 잡아 전부 DLQ 로 샌다."""

    def test_headers_reach_produce(self):
        headers = [("store_mask", _mask(0b011))]
        sent = []

        class Producer:
            def produce_avro(self, topic, value, key=None, headers=None):
                sent.append(("cdm", topic, headers))

            def produce(self, topic, value, key=None, headers=None):
                sent.append(("dlq", topic, dict(headers).get("reason")))

        class Msg:
            def value(self): return json.dumps(_RAW_ROW).encode()
            def topic(self): return _BATCHES
            def key(self): return b"B00001"
            def headers(self): return [("origin", b"airflow.sftp")]
            def timestamp(self): return (1, 1751295600000)

        gate = types.SimpleNamespace(violations=lambda row: [])
        lineage = types.SimpleNamespace(emit=lambda *a, **k: None)
        mapper_runner._map_message(Msg(), _source_map(), gate, Producer(), lineage,
                                   "samsung-cdm-topic", "dlq-cdm-topic", "dlq.raw", headers)
        self.assertEqual(sent, [("cdm", "samsung-cdm-topic", headers)])


# =============================================================================
# 3단계 → consumer 헤더 필터 / DLQ 헤더
# =============================================================================
class _Msg:
    def __init__(self, value: bytes = b"v", headers=None, offset: int = 0):
        self._value, self._headers, self._offset = value, headers, offset

    def value(self): return self._value
    def key(self): return b"samsung:qm_chemical:qm.batch:B00001"
    def headers(self): return self._headers
    def partition(self): return 0
    def offset(self): return self._offset
    def error(self): return None


class ConsumerFilter(unittest.TestCase):
    BITS = {"Postgres": (0, 0b001), "Neo4j": (0, 0b010), "Iceberg": (0, 0b100)}

    def test_is_mine_by_bit(self):
        for mask, expected in ((0b011, {"Postgres": True, "Neo4j": True, "Iceberg": False}),
                               (0b100, {"Postgres": False, "Neo4j": False, "Iceberg": True})):
            for store, mine in expected.items():
                with self.subTest(mask=bin(mask), store=store):
                    self.assertIs(consumer_mod._is_mine(_mask(mask), self.BITS[store]), mine)

    def test_short_header_is_not_mine(self):
        """내 바이트가 없는 짧은 헤더 → IndexError 로 컨슈머가 죽지 않고 '내 것 아님'."""
        self.assertFalse(consumer_mod._is_mine(b"\x01", (1, 0b001)))

    def test_store_mask_lookup(self):
        self.assertEqual(consumer_mod._store_mask(_Msg(headers=[("origin", b"x"), ("store_mask", _mask(3))])), _mask(3))
        self.assertIsNone(consumer_mod._store_mask(_Msg(headers=None)))
        self.assertIsNone(consumer_mod._store_mask(_Msg(headers=[("origin", b"x")])))

    def test_dlq_carries_my_bit_first(self):
        sent = []
        producer = types.SimpleNamespace(produce=lambda topic, value, key, headers: sent.append(headers))
        mask_header = ("store_mask", _mask(0b001))
        consumer_mod._send_dlq(None, producer, "dlq-cdm-consumer-rdb-samsung", mask_header, _Msg(), "qm.batch", "이유")
        self.assertEqual(sent[0][0], mask_header)
        self.assertEqual(dict(sent[0])["reason"], "이유".encode())


class _Stop(Exception):
    """가짜 consume() 이 두 번째 호출에서 던져 run() 의 무한 루프를 끝낸다."""


class ConsumerRunOneBatch(_RepoBucket):
    """rdb consumer.run() 한 배치 → 헤더로 거르고, 내 것만 역직렬화 / 적재, 헤더 없으면 DLQ (pandas 불필요 경로)."""

    def setUp(self):
        super().setUp()
        self._saved_reg = dict(registry._REG)
        registry._REG.clear()
        self._saved_signals = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)}

    def tearDown(self):
        for s, handler in self._saved_signals.items():
            signal.signal(s, handler)
        registry._REG.clear()
        registry._REG.update(self._saved_reg)
        super().tearDown()

    def test_rdb_batch(self):
        from data_pipeline.cdm_consumer_rdb import preprocess as rdb

        sm = _source_map()
        env_a = sm.canonicalize(sm.standardize(_RAW_ROW), "2025-07-01T00:00:00+09:00")
        env_b = json.loads(json.dumps(env_a))
        env_b["metadata"]["targets"] = [{"name": "WAREHOUSE", "store": "Iceberg",
                                         "table_or_label": "cdm.qm_batch", "conflict_cols": []}]
        env_c = json.loads(json.dumps(env_a))
        env_c["entity_key"] = env_c["entity_key"].replace("B00001", "B00002")
        msg_a = _Msg(json.dumps(env_a).encode(), [("store_mask", _mask(0b011))], 0)  # Postgres | Neo4j
        msg_b = _Msg(json.dumps(env_b).encode(), [("store_mask", _mask(0b100))], 1)  # Iceberg
        msg_c = _Msg(json.dumps(env_c).encode(), None, 2)                            # 헤더 없음
        label = {msg_a.value(): "A", msg_b.value(): "B", msg_c.value(): "C"}
        seen = {"deser": [], "write": [], "dlq": [], "subscribe": None, "group": None}

        class Consumer:
            calls = 0

            def __init__(self, bootstrap, group_id, **kw): seen["group"] = group_id
            def subscribe(self, topics): seen["subscribe"] = topics
            def commit(self): pass
            def close(self): pass

            def consume(self, num_messages, timeout):
                Consumer.calls += 1
                if Consumer.calls > 1:
                    raise _Stop
                return [msg_a, msg_b, msg_c]

        class Producer:
            def __init__(self, *a): pass
            def producer_connect(self): pass
            def flush(self): pass

            def produce(self, topic, value, key=None, headers=None):
                seen["dlq"].append((topic, label[value], headers[0], dict(headers[1:])["reason"]))

        class Lineage:
            def __init__(self, *a): pass
            def emit(self, *a, **k): pass
            def flush(self): pass
            def close(self): pass

        class Writer:
            def write(self, payloads): seen["write"].extend(p.table for p in payloads)
            def close(self): pass

        def deserializer(client):
            return lambda raw, ctx: (seen["deser"].append(label[raw]), json.loads(raw))[1]

        env = {
            "CDM_TENANT": _TENANT, "KAFKA_BOOTSTRAP": "x", "SCHEMA_REGISTRY_URL": "x",
            "LINEAGE_TOPIC": "lineage-topic", "CDM_TOPIC": "{tenant}-cdm-topic",
            "CDM_CONSUMER_RDB_GROUP": "cdm-consumer-rdb-{tenant}",
            "CDM_CONSUMER_RDB_DLQ_TOPIC": "dlq-cdm-consumer-rdb-{tenant}",
            "CDM_CONSUMER_RDB_BATCH_SIZE": "500", "CDM_CONSUMER_RDB_BATCH_TIME": "1",
            "CDM_CONSUMER_RDB_LOG_LEVEL": "WARNING", "LOG_FORMAT": "%(message)s",
        }
        with mock.patch.dict(os.environ, env), \
             mock.patch.multiple(consumer_mod, KafkaConsumerHook=Consumer, KafkaProducerHook=Producer,
                                 LineageEvent=Lineage, AvroDeserializer=deserializer,
                                 SchemaRegistryClient=lambda conf: None,
                                 SerializationContext=lambda *a: None,
                                 MessageField=types.SimpleNamespace(VALUE=None)):
            rdb.register_from_config("Postgres", tenant=_TENANT)
            with self.assertRaises(_Stop):
                consumer_mod.run("rdb", "Postgres", Writer())

        self.assertEqual(seen["subscribe"], ["samsung-cdm-topic"])
        self.assertEqual(seen["group"], "cdm-consumer-rdb-samsung")
        self.assertEqual(seen["deser"], ["A"])                        # B 는 비트로, C 는 헤더 없음으로 안 풂
        self.assertEqual(seen["write"], ["mes.test_batches"])          # A 만 적재
        self.assertEqual(seen["dlq"], [("dlq-cdm-consumer-rdb-samsung", "C",
                                        ("store_mask", _mask(0b001)), "store_mask 헤더 없음".encode())])


if __name__ == "__main__":
    unittest.main()
