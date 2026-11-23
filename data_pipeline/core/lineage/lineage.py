"""Lineage Event — 단계별 lineage 이벤트를 lineage 토픽으로 발행.

매퍼/컨슈머 공용 lineage 발행 모듈(core/lineage, pip 설치 없이 이미지에 COPY). 프로듀서를 내장하고,
Avro 스키마(lineage_event.avsc)는 RustFS 설정 버킷에서 받는다 → 파이프라인의 다른 설정/스키마와
같은 자리에서 관리하기 위해서다(이미지 재빌드 없이 교체 가능).

env (LineageEvent 생성 시점에 필요):
- CDM_OBJSTORE_ENDPOINT / CDM_OBJSTORE_ACCESS_KEY / CDM_OBJSTORE_SECRET_KEY
- CDM_OBJSTORE_BUCKET
- CDM_OBJSTORE_LINEAGE_EVENT_KEY → 버킷 안 lineage_event.avsc 키 (300 ConfigMap, 원본 values.common.yaml global.env)
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from confluent_kafka import Producer
from confluent_kafka.schema_registry import SchemaRegistryClient
from confluent_kafka.schema_registry.avro import AvroSerializer
from confluent_kafka.serialization import MessageField, SerializationContext
from minio import Minio

# tzdata 없이 KST(+09:00) 표기 — slim 이미지 호환
_KST = timezone(timedelta(hours=9))


def _env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"missing env: {name}")
    return value


def schema_str() -> str:
    """설정 버킷의 lineage_event.avsc 텍스트 (키 = CDM_OBJSTORE_LINEAGE_EVENT_KEY)."""
    url = urlparse(_env("CDM_OBJSTORE_ENDPOINT"))
    client = Minio(
        url.netloc,
        access_key=_env("CDM_OBJSTORE_ACCESS_KEY"),
        secret_key=_env("CDM_OBJSTORE_SECRET_KEY"),
        secure=url.scheme == "https",
    )
    resp = client.get_object(_env("CDM_OBJSTORE_BUCKET"), _env("CDM_OBJSTORE_LINEAGE_EVENT_KEY"))
    try:
        return resp.read().decode("utf-8")
    finally:
        resp.close()
        resp.release_conn()


class LineageEvent:
    """lineage 토픽 전용 Avro 프로듀서 래퍼. 1 단계 = 1 인스턴스, 배치 끝에 flush.

    value = 설정 버킷의 lineage_event.avsc (Schema Registry 강제 — cdm-topic 과 동일 방침).
    """

    def __init__(self, brokers: str, topic: str, schema_registry_url: str) -> None:
        self._topic = topic
        sr_client = SchemaRegistryClient({"url": schema_registry_url})
        self._serializer = AvroSerializer(sr_client, schema_str())
        # kafka_hook._PRODUCER_BASE_CONF 와 동일 정책이어야 한다 — lineage-topic 에는
        # 이 클래스 말고 dlq_replay(dlq-lineage → lineage-topic 재투입)도 produce 하므로
        # 파티셔너가 갈리면 재투입분이 라이브와 다른 파티션에 떨어진다.
        #   partitioner: librdkafka 기본 consistent_random(CRC32) → Java/kafka-python 호환 murmur2
        #   enable.idempotence: 재시도로 인한 파티션 내부 순서 역전 방지 (acks 는 all 로 강제됨)
        self._producer = Producer({
            "bootstrap.servers": brokers,
            "partitioner": "murmur2_random",
            "enable.idempotence": True,
        })

    # =====================================
    # lineage 이벤트 발행 — 1 호출 = 1 엣지(행). fan-out 은 호출부에서 루프.
    #   payload = data_lineage 컬럼과 1:1.
    #   event_ts = 이 단계가 실제 발생한 시각. 미지정 시 emit 시각(=처리 시각) —
    #   producing 엣지처럼 발생 시각이 따로 있으면 호출부가 명시(event_ts=ingest_ts).
    # =====================================
    def emit(
        self,
        entity_key: str,
        ingest_ts: str,
        source_type: str,
        source_detail: str,
        target_type: str,
        target_detail: str,
        event_ts: str | None = None,
    ) -> None:
        event = {
            "entity_key": entity_key,
            "ingest_ts": ingest_ts,
            "event_ts": event_ts or datetime.now(_KST).isoformat(),
            "source_type": source_type,
            "source_detail": source_detail,
            "target_type": target_type,
            "target_detail": target_detail,
        }
        # key=entity_key — 같은 엔티티의 엣지를 한 파티션에 몰아 발행 순서를 보존한다.
        # (예전 주석은 "consumer 가 ON CONFLICT DO NOTHING 이라 순서 무관"이라 했으나
        #  실제 lineage_consumer 의 SQL 은 DO UPDATE SET last_event_ts=EXCLUDED.event_ts,
        #  process_count=process_count+1 이라 도착 순서에 의존하는 컬럼이 있다.)
        payload = self._serializer(event, SerializationContext(self._topic, MessageField.VALUE))
        self._producer.produce(topic=self._topic, value=payload, key=entity_key)

    # =====================================
    # 배치 끝 드레인 (본 produce/commit 옆에서 호출)
    # =====================================
    def flush(self, timeout: float = 300.0) -> None:
        self._producer.flush(timeout)

    # =====================================
    # 종료 (confluent producer 는 명시 close 없음 — flush 로 드레인)
    # =====================================
    def close(self, timeout: float = 300.0) -> None:
        self._producer.flush(timeout)
