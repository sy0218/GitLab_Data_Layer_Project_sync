"""CDM Lineage Consumer 워커 — lineage-topic(Avro) → TimescaleDB 적재 (본 데이터와 독립).

흐름(배치 단위):
    consume(Avro) → 역직렬화 → bulk INSERT ON CONFLICT DO UPDATE(재처리 이력만 갱신) → db commit → flush(DLQ) + kafka commit
    - 역직렬화 실패(malformed, 구 JSON 잔량 포함) → dlq-lineage forward (해당 1건만)
    - 적재 실패 → 미커밋 → 배치 재처리 (INSERT ON CONFLICT 멱등이라 안전, at-least-once)

테이블: data_pipeline.data_lineage (per-edge)
    (entity_key, ingest_ts, event_ts, source_type, source_detail, target_type, target_detail)
    - PK (entity_key, ingest_ts, source_detail, target_detail) → ON CONFLICT 시 본 컬럼 불변,
      재처리 이력(last_event_ts/process_count)만 UPSERT — 멱등
    - event_ts 는 이벤트 payload 값(단계 실제 발생 시각 — producing 엣지=ingest_ts, 그 외=처리 시각).
      구 스키마 메시지는 event_ts 키가 없어(writer 스키마 디코딩) 파싱 실패 → DLQ (1회성 잔량)

조회: entity_key + ingest_ts(일) 로 계보 / ingest_ts 범위 + GROUP BY target_type 로 정합성.
설정은 전부 .env (누락 시 기동 실패). 적재 전용 워커.
"""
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

# 배치 멱등 적재 — PK 충돌(재처리분)은 재처리 이력만 UPSERT.
# event_ts 는 최초 처리 시각으로 고정(트레이스 타임라인 보존), 재처리는 last_event_ts/process_count 에 기록.
# WHERE 가드 2줄: event_ts 까지 동일한 "같은 메시지 재전송"(컨슈머 재시도)은 no-op —
# "재처리"(파이프라인 재발행 = 새 event_ts)만 세고 "재전송"은 안 센다.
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
# DLQ 전용 헬퍼 (원본 바이트 forward + reason 헤더). DLQ 조차 실패하면 STOP.
# =====================================
def _send_dlq(producer, dlq_topic, msg, reason: str) -> None:
    try:
        producer.produce(
            dlq_topic,
            value=msg.value(),  # 원본 lineage 이벤트 바이트 그대로(재투입 가능)
            # 원본 키 승계 — lineage-topic 은 key=entity_key 로 발행되므로(core/lineage)
            # 재투입 시 같은 파티션이 유지된다. 구 무키 잔량 메시지는 None 그대로(무해).
            key=msg.key(),
            headers=[("reason", reason.encode("utf-8"))],
        )
    except Exception as e:
        log.exception("[DLQ produce failed → STOP]: %s", e)
        raise SystemExit(1)


# =====================================
# lineage consumer 본체
# =====================================
def run() -> None:
    logging.basicConfig(level=_env("LOG_LEVEL"), format=_env("LOG_FORMAT"))

    # 기동 상태 + 종료 시그널
    running = True

    def _stop(*_):
        nonlocal running
        running = False
        log.info("종료 신호 수신 — 드레인 후 종료")

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    # 환경 변수
    bootstrap = _env("KAFKA_BOOTSTRAP")
    topic = _env("LINEAGE_TOPIC")
    dlq_topic = _env("LINEAGE_DLQ_TOPIC")
    group_id = _env("LINEAGE_GROUP")
    batch_size = int(_env("LINEAGE_BATCH_SIZE"))
    batch_timeout = float(_env("LINEAGE_BATCH_TIME"))
    pg_dsn = _env("LINEAGE_PG_DSN")
    sr_url = _env("SCHEMA_REGISTRY_URL")

    # TimescaleDB 커넥션 (autocommit=False → 배치 단위 commit)
    conn = psycopg.connect(pg_dsn)
    log.info("timescaledb 연결 완료")

    # Kafka Consumer (lineage-topic 소비) + Producer (DLQ forward)
    kafka_consumer = KafkaConsumerHook(
        bootstrap, group_id,
        auto_offset_reset="earliest", enable_auto_commit=False)
    kafka_consumer.subscribe([topic])

    kafka_producer = KafkaProducerHook(bootstrap)
    kafka_producer.producer_connect()

    # Avro Deserializer (스키마는 메시지의 schema ID 로 Schema Registry 조회)
    deserialize = AvroDeserializer(SchemaRegistryClient({"url": sr_url}))

    try:
        log.info("cdm-lineage started topic=%s group=%s (DLQ=%s)", topic, group_id, dlq_topic)

        while running:

            # bulk consume
            msgs = kafka_consumer.consume(num_messages=batch_size, timeout=batch_timeout)
            if not msgs:
                log.info("empty batch (no messages)")
                continue

            # 1) 건별 Avro 역직렬화 → rows(튜플). 역직렬화 실패는 DLQ(해당 1건만).
            rows = []  # [(entity_key, ingest_ts, event_ts, source_type, source_detail, target_type, target_detail)]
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

            # 2) bulk INSERT(멱등) + db commit. 실패 시 예외 전파 → kafka 미커밋 → 배치 재처리.
            if rows:
                with conn.cursor() as cur:
                    cur.executemany(_INSERT, rows)
                conn.commit()

            # 3) flush(DLQ) + kafka commit (batch atomic, at-least-once)
            kafka_producer.flush()
            kafka_consumer.commit()
            log.info("batch commit OK size=%s (inserted=%s)", len(msgs), len(rows))

    finally:
        log.info("리소스 해제")
        kafka_producer.flush()
        kafka_consumer.close()
        conn.close()


if __name__ == "__main__":
    try:
        run()
    except BaseException as exc:
        # 죽기 직전 장애 보고 → 원래 예외는 그대로 다시 던진다
        report_failure("lineage", os.getenv("LINEAGE_GROUP", "-"), exc)
        raise