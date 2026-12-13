"""KafkaProducerHook.flush() 전송 판정 → 못 보냈거나 실패했으면 예외(호출부가 commit 하지 않게).

confluent_kafka 의 flush() 반환값은 '아직 큐에 남은 건수'라서, 재시도를 다 쓰고 실패한 메시지는
큐에서 빠져 0 이 된다 → 실패는 전송 콜백으로만 알 수 있다. 인프라 없이 가짜 Producer 로 돈다.
"""
from __future__ import annotations

import importlib
import sys
import types
import unittest
from unittest import mock


def _stub_missing() -> None:
    """설치 안 된 confluent_kafka 만 스텁 → 설치된 환경에선 진짜를 쓴다 (test_store_mask 와 같은 방식)."""
    attrs = dict(Consumer=object, Producer=object, SchemaRegistryClient=object, AvroSerializer=object,
                 AvroDeserializer=object, MessageField=object, SerializationContext=object)
    for name in ("confluent_kafka", "confluent_kafka.schema_registry",
                 "confluent_kafka.schema_registry.avro", "confluent_kafka.serialization"):
        try:
            importlib.import_module(name)
        except ImportError:
            module = types.ModuleType(name)
            module.__dict__.update(attrs)
            sys.modules[name] = module


_stub_missing()
from data_pipeline.core import kafka_hook  # noqa: E402


class _Err:
    def __init__(self, name: str) -> None:
        self._name = name

    def name(self) -> str:
        return self._name


class _Msg:
    def __init__(self, topic: str) -> None:
        self._topic = topic

    def topic(self) -> str:
        return self._topic


class _FakeProducer:
    """flush() 때 fail 에 든 토픽을 전송 실패로 콜백하고, remaining 을 남은 건수로 돌려준다."""

    def __init__(self, conf: dict) -> None:
        self.conf = conf
        self.remaining = 0
        self.fail: list[str] = []

    def produce(self, topic, value, key=None, headers=None) -> None:
        pass

    def flush(self, timeout) -> int:
        for topic in self.fail:
            self.conf["on_delivery"](_Err("_MSG_TIMED_OUT"), _Msg(topic))
        self.fail = []
        return self.remaining


class ProducerDeliveryTest(unittest.TestCase):
    def setUp(self) -> None:
        patcher = mock.patch.object(kafka_hook, "Producer", _FakeProducer)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.hook = kafka_hook.KafkaProducerHook("x")
        self.hook.producer_connect()
        self.fake = self.hook.producer

    def test_conf_reports_only_errors(self):
        conf = self.fake.conf
        self.assertEqual(conf["on_delivery"], self.hook._on_delivery)
        self.assertIs(conf["delivery.report.only.error"], True)
        # 공통 설정(파티션 / 멱등)은 그대로, 콜백은 tcp 도 쓰는 공통 설정에 섞지 않는다
        for key, value in kafka_hook._PRODUCER_BASE_CONF.items():
            self.assertEqual(conf[key], value)
        self.assertNotIn("on_delivery", kafka_hook._PRODUCER_BASE_CONF)

    def test_all_delivered_no_raise(self):
        self.hook.produce("dlq-x", b"v")
        self.hook.flush(1)

    def test_remaining_raises(self):
        self.fake.remaining = 2
        with self.assertRaisesRegex(RuntimeError, "남음 2건"):
            self.hook.flush(1)

    def test_delivery_failure_raises_even_if_flush_returns_zero(self):
        self.fake.fail = ["dlq-x", "lineage-topic"]
        with self.assertRaisesRegex(RuntimeError, r"실패 2건 \(첫 실패: dlq-x _MSG_TIMED_OUT\)"):
            self.hook.flush(1)

    def test_failures_cleared_after_raise(self):
        self.fake.fail = ["dlq-x"]
        with self.assertRaises(RuntimeError):
            self.hook.flush(1)
        self.hook.flush(1)  # 옛 실패가 다음 배치로 넘어가지 않는다

    def test_flush_before_connect_is_noop(self):
        kafka_hook.KafkaProducerHook("x").flush(1)


if __name__ == "__main__":
    unittest.main()
