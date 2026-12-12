# =============================================================================
# [Lineage Event]
#   - Kafka 데이터 처리 단계별 이력을 → Kafka로 발행
#   - Mapper / Consumer 공통 사용
#   - KafkaProducerHook으로 공통 발행 정책 적용
#   - Avro Schema는 → Object Storage에서 조회
#   - 스키마 변경 시 이미지 재빌드 없이 반영 가능
#
# ENV:
#   CDM_OBJSTORE_LINEAGE_EVENT_KEY : Lineage Avro Schema Object Key
#   → 기타 Object Storage 설정은 core/objstore 참조
# =============================================================================

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .. import objstore
from ..env import _env
from ..kafka_hook import KafkaProducerHook


# -----------------------------------------------------------------------------
# 한국 시간대 (KST, UTC+09:00)
# -----------------------------------------------------------------------------
_KST = timezone(timedelta(hours=9))


# -----------------------------------------------------------------------------
# Avro Schema 조회
# -----------------------------------------------------------------------------
def schema_str() -> str:
    """Object Storage에서 Lineage Avro Schema를 조회한다."""
    return objstore.get_text(_env("CDM_OBJSTORE_LINEAGE_EVENT_KEY"))


# -----------------------------------------------------------------------------
# Lineage Producer
# -----------------------------------------------------------------------------
class LineageEvent:
    """Kafka 데이터 처리 이력을 → Kafka로 발행하는 Producer."""

    def __init__(self, brokers: str, topic: str, schema_registry_url: str) -> None:
        self._topic = topic

        # 공용 Producer Hook을 통해 발행 정책과 파티셔닝을 통일한다.
        self._producer = KafkaProducerHook(brokers)
        self._producer.avro_producer_connect(schema_registry_url, schema_str())

    # -----------------------------------------------------------------------------
    # 이벤트 발행
    #   - 1회 호출 = 1개 이벤트 발행
    #   - 동일 Entity는 동일 Kafka Partition으로 전달
    #   - event_ts 미지정 시 현재 KST 사용
    # -----------------------------------------------------------------------------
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

        # 동일 엔티티는 같은 파티션으로 발행해 이벤트 순서를 보존한다.
        self._producer.produce_avro(self._topic, event, key=entity_key)

    # -----------------------------------------------------------------------------
    # 메시지 전송
    #   - Producer 내부 버퍼의 미전송 메시지를 전송한다.
    #   - 배치 처리 완료 후 호출
    # -----------------------------------------------------------------------------
    def flush(self, timeout: float = 300.0) -> None:
        self._producer.flush(timeout)

    # -----------------------------------------------------------------------------
    # Producer 종료
    #   - 남은 메시지를 전송한 후 종료 처리
    # -----------------------------------------------------------------------------
    def close(self, timeout: float = 300.0) -> None:
        self.flush(timeout)
