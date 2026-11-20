from pathlib import Path
from confluent_kafka import Consumer, Producer
from confluent_kafka.schema_registry import SchemaRegistryClient
from confluent_kafka.schema_registry.avro import AvroSerializer
from confluent_kafka.serialization import MessageField, SerializationContext


# =====================================================
# 파이프라인 전 confluent 프로듀서 공통 설정
#   (mapper / consumer / dlq_replay / lineage_consumer 가 이 훅을 공유한다)
# =====================================================
_PRODUCER_BASE_CONF = {
    "partitioner": "murmur2_random",
    "enable.idempotence": True
}

# =====================================================
# [준비 신호]
#   - readinessProbe가 파일 존재 여부로 애플리케이션 준비 상태 확인
#   - 컨슈머: 파티션 할당 완료 시
#   - TCP 수집기: DB 재조회 성공 시
# =====================================================
READY_FILE = Path("/tmp/ready")
def mark_ready() -> None:
    READY_FILE.touch()

class KafkaProducerHook:
    """Kafka 프로듀서 공유 래퍼
    (mapper: Avro / consumer: raw bytes forward).
    """

    def __init__(self, brokers: str):
        self.brokers = brokers
        self.producer: Producer | None = None
        self._avro_serializer: AvroSerializer | None = None

    # =====================================================
    # 일반 Producer (raw bytes → consumer DLQ forward / JSON)
    # =====================================================
    def producer_connect(self):
        self.producer = Producer({
            "bootstrap.servers": self.brokers, **_PRODUCER_BASE_CONF,
        })

    # =====================================================
    # Avro Producer (Schema Registry, fastavro 기반)
    # =====================================================
    def avro_producer_connect(self, schema_registry_url: str, schema_str: str):
        sr_client = SchemaRegistryClient({"url": schema_registry_url})
        self._avro_serializer = AvroSerializer(sr_client, schema_str)
        self.producer = Producer({
            "bootstrap.servers": self.brokers, **_PRODUCER_BASE_CONF,
        })

    # =====================================================
    # Avro produce (value = dict → SR 와이어포맷 직렬화)
    # =====================================================
    def produce_avro(self, topic: str, value: dict, key: str | bytes | None = None,
                     headers=None):
        if self._avro_serializer is None:
            raise RuntimeError("avro producer not initialized → avro_producer_connect 먼저 호출")

        payload = self._avro_serializer(
            value, SerializationContext(topic, MessageField.VALUE)
        )
        self.producer.produce(
            topic=topic, value=payload, key=key, headers=headers,
        )

    # =====================================================
    # Raw produce (value = bytes/str → 원본 forward / JSON DLQ)
    # =====================================================
    def produce(self, topic: str, value, key: str | bytes | None = None, headers=None):
        if self.producer is None:
            raise RuntimeError("producer not initialized")

        self.producer.produce(
            topic=topic, value=value, key=key, headers=headers,
        )

    # =====================================================
    # Flush (shutdown 핵심)
    # =====================================================
    def flush(self, timeout: float = 60.0):
        if self.producer:
            self.producer.flush(timeout)


class KafkaConsumerHook:
    """Kafka 컨슈머 공유 래퍼 (mapper/consumer 공용).
    earliest + 수동 커밋 default."""

    def __init__(self, brokers: str, group_id: str,
                 auto_offset_reset: str = "earliest", enable_auto_commit: bool = False):
        self.conf = {
            "bootstrap.servers": brokers,
            "group.id": group_id,
            "auto.offset.reset": auto_offset_reset,
            "enable.auto.commit": enable_auto_commit,
        }
        self.consumer: Consumer | None = None

    # =====================================================
    # 구독 시작 (설정은 생성자 인자로만 → 프로듀서/컨슈머 정책을 한 곳에 고정)
    # =====================================================
    def subscribe(self, topics: list[str]):
        self.consumer = Consumer(self.conf)
        # 파티션 배정 = 그룹 합류 → 준비 신호 (리밸런스마다 다시 불려도 같은 파일)
        self.consumer.subscribe(topics, on_assign=lambda *_: mark_ready())

    # =====================================================
    # 벌크 소비 (raw bytes → 역직렬화는 호출측 책임)
    # =====================================================
    def consume(self, num_messages: int, timeout: float):
        if self.consumer is None:
            raise RuntimeError("consumer not initialized → subscribe 먼저 호출")
        return self.consumer.consume(num_messages=num_messages, timeout=timeout)

    # =====================================================
    # 오프셋 커밋 (batch atomic)
    # =====================================================
    def commit(self):
        if self.consumer:
            self.consumer.commit()

    # =====================================================
    # 종료 (shutdown 핵심)
    # =====================================================
    def close(self):
        if self.consumer:
            self.consumer.close()
