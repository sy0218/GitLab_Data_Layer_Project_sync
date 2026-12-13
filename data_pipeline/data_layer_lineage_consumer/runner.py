# ====================================================
# [CDM Lineage Consumer 워커] 
#   → lineage-topic의 Avro 이벤트를 TimescaleDB에 적재.
#
# 처리 흐름:
#     Kafka consume → Avro 역직렬화 → DB Bulk UPSERT → DB commit
#     → DLQ flush → Kafka offset commit
#
# - 역직렬화 실패: 해당 메시지만 DLQ로 전달
# - DB 적재 실패: Kafka 미커밋 → 배치 재처리 (UPSERT 멱등성 보장)
# - DLQ 전송 실패: 안전한 오프셋 처리를 위해 워커 중단
# - 종료 시그널: 현재 배치 처리 후 리소스 정리
#
# 테이블: data_pipeline.data_lineage (per-edge)
# - PK: entity_key + ingest_ts + source_detail + target_detail
# - 최초 이벤트 정보는 유지하고 재처리 이력만 갱신
# - event_ts: 이벤트 발생 시각, last_event_ts: 마지막 재처리 시각
# - process_count: 재처리 횟수
#
# 설정은 .env에서 관리하며 필수값 누락 시 기동하지 않는다.
# ====================================================

from __future__ import annotations

import logging
import signal

import os
from ..core.failure import report_failure

import psycopg
from confluent_kafka.schema_registry import SchemaRegistryClient
from confluent_kafka.schema_registry.avro import AvroDeserializer
from confluent_kafka.serialization import MessageField, SerializationContext

from ..core.env import _env
from ..core.kafka_hook import KafkaConsumerHook, KafkaProducerHook

log = logging.getLogger("cdm.lineage")

# PK 충돌 시 재처리 이력만 갱신한다.
# 동일 이벤트 재전송은 제외하고 새로운 event_ts만 재처리로 집계한다.
_INSERT = """
INSERT INTO data_pipeline.data_lineage
  (entity_key, ingest_ts, event_ts, source_type, source_detail, target_type, target_detail)
VALUES (%s, %s, %s, %s, %s, %s, %s)
ON CONFLICT (entity_key, ingest_ts, source_detail, target_detail) DO UPDATE
SET last_event_ts = EXCLUDED.event_ts,
    process_count = data_lineage.process_count + 1
WHERE EXCLUDED.event_ts IS DISTINCT FROM data_lineage.event_ts
  AND EXCLUDED.event_ts IS DISTINCT FROM data_lineage.last_event_ts
"""


# =====================================
# [DLQ 전송]
# 원본 메시지를 그대로 전달하며 전송 실패 시 워커를 중단한다.
# =====================================
def _send_dlq(producer, dlq_topic, msg, reason: str) -> None:
    try:
        producer.produce(
            dlq_topic,
            value=msg.value(),
            key=msg.key(),
            headers=[("reason", reason.encode("utf-8"))],
        )
    except Exception as e:
        log.exception("[DLQ produce failed → STOP]: %s", e)
        raise SystemExit(1)


# =====================================
# [Lineage Consumer]
# =====================================
def run() -> None:
    logging.basicConfig(level=_env("LOG_LEVEL"), format=_env("LOG_FORMAT"))

    # 종료 시그널 수신 후 현재 배치를 마무리한다.
    running = True

    def _stop(*_):
        nonlocal running
        running = False
        log.info("종료 신호 수신 — 드레인 후 종료")

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    # 환경 설정
    bootstrap = _env("KAFKA_BOOTSTRAP")
    topic = _env("LINEAGE_TOPIC")
    dlq_topic = _env("LINEAGE_DLQ_TOPIC")
    group_id = _env("LINEAGE_GROUP")
    batch_size = int(_env("LINEAGE_BATCH_SIZE"))
    batch_timeout = float(_env("LINEAGE_BATCH_TIME"))
    pg_dsn = _env("LINEAGE_PG_DSN")
    sr_url = _env("SCHEMA_REGISTRY_URL")

    # TimescaleDB 연결 (배치 단위 트랜잭션)
    conn = psycopg.connect(pg_dsn)
    log.info("timescaledb 연결 완료")

    # Kafka Consumer / DLQ Producer
    kafka_consumer = KafkaConsumerHook(
        bootstrap, group_id,
        auto_offset_reset="earliest", enable_auto_commit=False)
    kafka_consumer.subscribe([topic])

    kafka_producer = KafkaProducerHook(bootstrap)
    kafka_producer.producer_connect()

    # 메시지의 Schema ID로 Avro 스키마를 조회한다.
    deserialize = AvroDeserializer(SchemaRegistryClient({"url": sr_url}))

    try:
        log.info("cdm-lineage started topic=%s group=%s (DLQ=%s)", topic, group_id, dlq_topic)

        while running:

            # 배치 소비
            msgs = kafka_consumer.consume(num_messages=batch_size, timeout=batch_timeout)
            if not msgs:
                log.info("empty batch (no messages)")
                continue

            # 1. Avro 역직렬화 및 DB 적재 데이터 구성
            rows = []
            for msg in msgs:
                if msg is None or msg.error():
                    log.error("consume 오류: %s", msg.error() if msg else "None")
                    continue
                try:
                    ev = deserialize(msg.value(), SerializationContext(topic, MessageField.VALUE))
                    rows.append((
                        ev["entity_key"], ev["ingest_ts"], ev["event_ts"],
                        ev["source_type"], ev["source_detail"],
                        ev["target_type"], ev["target_detail"],
                    ))
                except Exception as exc:
                    _send_dlq(kafka_producer, dlq_topic, msg, f"파싱 실패: {exc}")

            # 2. DB Bulk UPSERT 및 commit
            # 실패 시 Kafka offset을 커밋하지 않아 배치를 재처리한다.
            if rows:
                with conn.cursor() as cur:
                    cur.executemany(_INSERT, rows)
                conn.commit()

            # 3. DLQ 전송 완료 대기 후 Kafka offset commit
            kafka_producer.flush()
            kafka_consumer.commit()
            log.info("batch commit OK size=%s (inserted=%s)", len(msgs), len(rows))

    finally:
        # 종료 시 미전송 메시지를 flush하고 리소스를 해제한다.
        log.info("리소스 해제")
        kafka_producer.flush()
        kafka_consumer.close()
        conn.close()


if __name__ == "__main__":
    try:
        run()
    except BaseException as exc:
        # 장애 보고 후 원래 예외를 다시 발생시킨다.
        report_failure("lineage", os.getenv("LINEAGE_GROUP", "-"), exc)
        raise