# ======================================
# [Lineage Event] 
#   — 단계별 데이터 처리 이력을 → Kafka 토픽으로 발행한다.
#
# 주요 기능:
# → 매퍼와 컨슈머가 공용으로 사용하는 Lineage 발행 모듈
# → Kafka 프로듀서는 공용 KafkaProducerHook 사용
# → Avro 스키마는 RustFS 설정 버킷에서 조회
# → Object Storage 접근은 core/objstore 사용
# → 버킷에서 스키마를 관리하므로 이미지 재빌드 없이 변경 가능
#
# 환경변수:
# → CDM_OBJSTORE_LINEAGE_EVENT_KEY: Avro 스키마 파일의 Object Key
# → 나머지 CDM_OBJSTORE_*: core/objstore 설정을 따름
#
# 주의:
# → 스키마는 LineageEvent 생성 시 조회
# → Object Storage 환경변수 로딩 시점은 core/objstore 정책을 따름
# ======================================

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .. import objstore
from ..env import _env
from ..kafka_hook import KafkaProducerHook


# ======================================
# [시간대 설정] KST(+09:00)
# → tzdata 설치 없이 한국 시간대를 사용한다.
# ======================================
_KST = timezone(timedelta(hours=9))


# ======================================
# [스키마 조회] Object Storage에서 Avro 스키마 조회
# ======================================
def schema_str() -> str:
    """설정 버킷에서 lineage_event.avsc 내용을 읽는다."""
    return objstore.get_text(_env("CDM_OBJSTORE_LINEAGE_EVENT_KEY"))


# ======================================
# Lineage Event
# → 데이터 처리 단계별 이력을 Kafka 토픽으로 발행한다.
# → 하나의 인스턴스로 여러 이벤트를 발행하고 배치 종료 시 flush한다.
# ======================================
class LineageEvent:
    """Lineage 전용 Avro Kafka Producer."""

    def __init__(self, brokers: str, topic: str, schema_registry_url: str) -> None:
        self._topic = topic

        # 공용 Producer Hook을 사용해 Kafka 발행 정책을 통일한다.
        # DLQ 재처리 메시지도 동일한 파티셔닝 정책을 사용해야 한다.
        self._producer = KafkaProducerHook(brokers)
        self._producer.avro_producer_connect(schema_registry_url, schema_str())

    # ======================================
    # [이벤트 발행] 데이터 처리 단계 간 연결 정보를 발행한다.
    # → 1회 호출 = 1개 Lineage 이벤트
    # → 여러 대상에 연결하는 fan-out은 호출부에서 반복 처리한다.
    # → event_ts 미지정 시 현재 시각(KST)을 사용한다.
    # ======================================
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

    # ======================================
    # [메시지 전송] 버퍼에 남아 있는 메시지를 Kafka로 전송한다.
    # → 배치 처리가 끝난 후 호출한다.
    # ======================================
    def flush(self, timeout: float = 300.0) -> None:
        self._producer.flush(timeout)

    # ======================================
    # [리소스 종료] 남은 메시지를 전송한 후 종료한다.
    # → Producer의 명시적인 close 대신 flush를 사용한다.
    # ======================================
    def close(self, timeout: float = 300.0) -> None:
        self.flush(timeout)
