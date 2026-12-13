from pathlib import Path

from confluent_kafka import Consumer, Producer
from confluent_kafka.schema_registry import SchemaRegistryClient
from confluent_kafka.schema_registry.avro import AvroSerializer
from confluent_kafka.serialization import MessageField, SerializationContext


# =====================================================
# [Producer 공통 설정]
# - 모든 Producer에서 동일한 파티션 분배 및 전송 순서를 사용한다.
# - murmur2_random: 메시지 Key를 기준으로 파티션을 일관되게 분배한다.
# - enable.idempotence: 재시도 시 중복 및 메시지 순서 문제를 방지한다.
# =====================================================
_PRODUCER_BASE_CONF = {
    "partitioner": "murmur2_random",
    "enable.idempotence": True
}


# =====================================================
# [준비 상태 관리]
# - readinessProbe가 파일 존재 여부로 애플리케이션 준비 상태를 확인한다.
# - 컨슈머: Kafka 파티션 할당 완료 시
# - TCP 수집기: DB 조회 성공 시
# =====================================================
READY_FILE = Path("/tmp/ready")


def mark_ready() -> None:
    # 준비 완료 상태를 파일로 표시한다.
    READY_FILE.touch()


class KafkaProducerHook:
    """Kafka Producer 공통 래퍼 (일반 메시지 및 Avro 전송)."""

    def __init__(self, brokers: str):
        self.brokers = brokers
        self.producer: Producer | None = None
        self._avro_serializer: AvroSerializer | None = None
        self._failed: list[str] = []  # 전송 실패 기록 → flush() 가 판정하고 비움

    # -----------------------------------------------------
    # [일반 Producer]
    #   - JSON 또는 원본 bytes 메시지를 Kafka로 전송한다.
    #   - 전송 실패한 메시지만 _on_delivery 로 받는다 (delivery.report.only.error)
    #     → 성공한 메시지는 콜백이 없어 처리 비용이 늘지 않음
    # -----------------------------------------------------
    def producer_connect(self):
        self.producer = Producer({
            "bootstrap.servers": self.brokers, **_PRODUCER_BASE_CONF,
            "on_delivery": self._on_delivery,
            "delivery.report.only.error": True,
        })

    # -----------------------------------------------------
    # [전송 실패 기록]
    # -----------------------------------------------------
    def _on_delivery(self, err, msg):
        if err is not None:
            self._failed.append(f"{msg.topic()} {err.name()}")

    # -----------------------------------------------------
    # [Avro Producer]
    #   - Schema Registry에서 사용할 Avro 직렬화기를 초기화한다.
    #   - 일반 Producer 설정도 함께 초기화한다.
    # -----------------------------------------------------
    def avro_producer_connect(self, schema_registry_url: str, schema_str: str):
        sr_client = SchemaRegistryClient({"url": schema_registry_url})
        self._avro_serializer = AvroSerializer(sr_client, schema_str)
        self.producer_connect()

    # -----------------------------------------------------
    # [Avro 메시지 전송]
    #   - Python dict를 Avro 형식으로 직렬화한 후 Kafka로 전송한다.
    # -----------------------------------------------------
    def produce_avro(self, topic: str, value: dict, key: str | bytes | None = None,
                     headers=None):
        if self._avro_serializer is None:
            raise RuntimeError("avro producer not initialized → avro_producer_connect 먼저 호출")

        payload = self._avro_serializer(
            value, SerializationContext(topic, MessageField.VALUE)
        )
        self.produce(topic, payload, key=key, headers=headers)

    # -----------------------------------------------------
    # [일반 메시지 전송]
    #   - bytes 또는 str 데이터를 Kafka로 전송한다.
    # -----------------------------------------------------
    def produce(self, topic: str, value, key: str | bytes | None = None, headers=None):
        if self.producer is None:
            raise RuntimeError("producer not initialized")

        self.producer.produce(
            topic=topic, value=value, key=key, headers=headers,
        )

    # -----------------------------------------------------
    # [전송 완료 확인]
    #   - Producer에 대기 중인 메시지의 전송을 완료할 때까지 대기한다.
    #   - 미전송 또는 전송 실패가 있으면 예외 발생 → 호출부에서 commit 방지
    #   - flush() 반환값만으로 성공 여부를 판단하지 않고 콜백 실패도 확인한다.
    # -----------------------------------------------------
    def flush(self, timeout: float = 60.0):
        if self.producer is None:
            return

        remaining = self.producer.flush(timeout)
        failed, self._failed = self._failed, []

        if remaining or failed:
            raise RuntimeError(
                f"Kafka 전송 미완료 → 남음 {remaining}건 / 실패 {len(failed)}건"
                f" (첫 실패: {failed[0] if failed else '-'})"
            )


class KafkaConsumerHook:
    """Kafka Consumer 공통 래퍼 (수동 커밋 및 배치 소비)."""

    def __init__(self, brokers: str, group_id: str,
                 auto_offset_reset: str = "earliest", enable_auto_commit: bool = False):
        self.conf = {
            "bootstrap.servers": brokers,
            "group.id": group_id,
            "auto.offset.reset": auto_offset_reset,
            "enable.auto.commit": enable_auto_commit,
        }
        self.consumer: Consumer | None = None

    # -----------------------------------------------------
    # [토픽 구독]
    #   - Consumer를 생성하고 지정한 토픽을 구독한다.
    #   - 파티션 할당 완료 시 준비 상태를 표시한다.
    # -----------------------------------------------------
    def subscribe(self, topics: list[str]):
        self.consumer = Consumer(self.conf)
        self.consumer.subscribe(topics, on_assign=lambda *_: mark_ready())

    # -----------------------------------------------------
    # [메시지 배치 수신]
    #   - 지정한 개수만큼 메시지를 가져온다.
    #   - 역직렬화는 호출하는 쪽에서 처리한다.
    # -----------------------------------------------------
    def consume(self, num_messages: int, timeout: float):
        if self.consumer is None:
            raise RuntimeError("consumer not initialized → subscribe 먼저 호출")
        return self.consumer.consume(num_messages=num_messages, timeout=timeout)

    # -----------------------------------------------------
    # [오프셋 커밋]
    #   - 처리 완료한 메시지의 소비 위치를 Kafka에 저장한다.
    # -----------------------------------------------------
    def commit(self):
        if self.consumer is not None:
            self.consumer.commit()

    # -----------------------------------------------------
    # [Consumer 종료]
    #   - Consumer 연결을 종료하고 리소스를 해제한다.
    # -----------------------------------------------------
    def close(self):
        if self.consumer is not None:
            self.consumer.close()