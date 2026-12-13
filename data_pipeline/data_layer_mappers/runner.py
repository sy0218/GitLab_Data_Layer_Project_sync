# =============================================================================
# [CDM Mapper 실행 엔진]
#   - raw.* 토픽 1개 → <tenant>-cdm-topic (워커 스텁 qm_chemical_*.py 가 run() 호출 / 테넌트 = 토픽 YAML 의 tenant)
#   - 메시지 1건: JSON → 표준화 → CDM 봉투 → lineage → DQ 게이트 → <tenant>-cdm-topic (헤더 store_mask)
#   - 실패는 DLQ 로 격리, 배치 끝에 flush → lineage flush → commit (at-least-once)
# =============================================================================
from __future__ import annotations

import json
import logging
import signal
from datetime import datetime, timedelta, timezone

from ..core import objstore
from ..core.env import _env
from ..core.failure import report_failure
from ..core.kafka_hook import KafkaConsumerHook, KafkaProducerHook
from ..core.lineage import LineageEvent
from .data_quality import DataQualityGate
from .mapper import TransformError, load_source_map

log = logging.getLogger("cdm.mapper")

# tzdata 없이 KST(+09:00) 사용
_KST = timezone(timedelta(hours=9))


# =====================================
# [DLQ 공용 헬퍼 → DQ 위반 / 표준화 실패 / 일반 처리 실패 공통]
# 재투입(dlq_replay)을 위해 value 는 원본 바이트 그대로 두고, 실패 정보는 헤더로만 싣는다.
# kind = 실패 분류(reason_kind 헤더). → 재투입 정책을 종류별로 다르게 걸기 위한 구분입니다.
#   schema_violation  → DQ 규칙 위반 (원천 데이터 / 규칙 수정 후 재투입)
#   transform_failed  → 표준화 실패 → 날짜 파싱 불가 / 코드사전 미등록 값 (사전 보강 후 재투입)
#   error             → 그 외 처리 예외
# =====================================
def _send_dlq(
    kafka_producer, 
    dlq_topic, 
    msg, 
    reason: str, 
    entity_key: str | None = None,
    kind: str = "error"
):
    try:
        kafka_producer.produce(
            dlq_topic,
            value=msg.value(),  # 원본 바이트 그대로
            key=msg.key(), # DLQ 전송 시 원본 메시지의 Key를 그대로 유지한다.
            headers=[
                ("origin_topic", msg.topic().encode("utf-8")),
                ("entity_key", (entity_key or "").encode("utf-8")),
                ("reason", reason.encode("utf-8")),      # 실패 이유
                ("reason_kind", kind.encode("utf-8")),   # 실패 분류
            ],
        )
    except Exception as e:
        log.exception("[DLQ produce failed → STOP]: %s", e)
        raise SystemExit(1)


# =====================================
# [lineage emit 헬퍼] 이력 기록 실패 시 프로세스 종료
# - Lineage 기록도 데이터 처리만큼 중요하므로 실패 시 처리를 중단한다.
# - Kafka commit을 막아 재기동 시 배치를 다시 처리한다.
# - 멱등 처리가 가능하므로 재처리해도 안전하다.
# - SystemExit은 except Exception에 잡히지 않아 프로세스를 종료한다.
# =====================================
def _emit_lineage(lineage, *args, **kwargs) -> None:
    try:
        lineage.emit(*args, **kwargs)
    except Exception as le:
        log.exception("[lineage emit failed → STOP]: %s", le)
        raise SystemExit(1)


# =====================================
# [lineage 출처] origin 헤더를 기준으로 데이터 출처를 구분한다.
# - origin 헤더가 있으면 source_type과 source_detail로 분리한다.
# - 헤더가 없으면 기본값 ("producing", "producing")을 사용한다. → 추후 변경 고민..
# =====================================
def _lineage_source(msg) -> tuple[str, str]:
    raw_origin = dict(msg.headers() or []).get("origin")
    if not raw_origin:
        return "producing", "producing"
    origin = raw_origin.decode("utf-8")
    return origin.split(".")[0], origin


# =====================================
# [raw 진입 시각]
#   - Kafka 메시지 적재 시각을 KST(한국 시간) ISO 형식으로 변환한다.
# =====================================
def _ingest_ts(msg) -> str:
    _, timestamp_ms = msg.timestamp()
    return datetime.fromtimestamp(timestamp_ms / 1000, _KST).isoformat()


# =====================================
# [메시지 1건 처리] Raw JSON → 표준화 → CDM 변환 → DQ 검사 → CDM 토픽 전송
# - 일반 처리 실패는 DLQ로 격리하고 다음 메시지를 처리한다.
# - DLQ 또는 Lineage 전송 실패 시 프로세스를 종료하고 배치를 재처리한다.
# =====================================
def _map_message(
    msg, 
    cdm_rules, 
    quality_gate, 
    kafka_producer, 
    lineage,
    cdm_topic: str, 
    cdm_dlq_topic: str, 
    quality_dlq_topic: str,
    cdm_headers: list[tuple[str, bytes]]
) -> None:
    # -------------------------------------
    # 1) 데이터 표준화 및 CDM 봉투 생성
    # - 원본 JSON을 파싱하고 출처와 적재 시각을 조회한다.
    # - 표준화 후 CDM 봉투를 생성한다.
    # - 실패 시 유형별 DLQ로 전송하고 처리를 종료한다.
    # -------------------------------------
    try:
        row = json.loads(msg.value())
        source_type, source_detail = _lineage_source(msg)
        ingest_ts = _ingest_ts(msg)

        # 원본 데이터는 유지하고 필드명, 타입, 날짜, 코드값을 표준화한다.
        std_row = cdm_rules.standardize(row)

        # 표준화된 데이터를 CDM 봉투로 변환한다.
        envelope = cdm_rules.canonicalize(std_row, ingest_ts)

    except TransformError as exc:
        # 표준화 실패 → DQ DLQ로 전송한다.
        _send_dlq(kafka_producer, quality_dlq_topic, msg, str(exc), kind="transform_failed")
        return
    except Exception as exc:
        # 그 외 처리 실패 → CDM DLQ로 전송한다.
        _send_dlq(kafka_producer, cdm_dlq_topic, msg, str(exc))
        return

    # -------------------------------------
    # 2) CDM 봉투 생성 이후 처리
    # - entity_key를 기준으로 데이터 처리 이력을 기록한다.
    # - DQ 검사 통과 시 CDM 토픽으로 전송한다.
    # -------------------------------------
    entity_key = envelope["entity_key"]
    raw_detail = f"kafka.{msg.topic()}"  # 원본 Raw 토픽

    try:
        # 데이터의 최초 유입 경로를 Lineage에 기록한다.
        _emit_lineage(lineage, entity_key, ingest_ts, source_type, source_detail,
                      "kafka", raw_detail, event_ts=ingest_ts)

        # 표준화 이전의 원본 데이터로 DQ 검사를 수행한다.
        violations = quality_gate.violations(row)
        if violations:
            # DQ 위반 → DQ DLQ로 격리하고 실패 이력을 기록한다.
            _send_dlq(kafka_producer, quality_dlq_topic, msg, "; ".join(violations), entity_key,
                      kind="schema_violation")
            _emit_lineage(lineage, entity_key, ingest_ts, "kafka", raw_detail,
                          "dlq", quality_dlq_topic)
            return

        # 메시지 키는 토픽 YAML 의 kafka_key 로 만든다 → 같은 키는 같은 파티션 (kafka_key: [] 면 None).
        kafka_producer.produce_avro(
            cdm_topic,
            envelope,
            key=cdm_rules.kafka_key(std_row),
            headers=cdm_headers
        )

    except Exception as exc:
        # CDM 처리 실패 → CDM DLQ로 격리하고 실패 이력을 기록한다.
        _send_dlq(kafka_producer, cdm_dlq_topic, msg, str(exc), entity_key)
        _emit_lineage(lineage, entity_key, ingest_ts, "kafka", raw_detail,
                      "dlq", cdm_dlq_topic)
        return

    # CDM 토픽 전송 성공 이력을 Lineage에 기록한다.
    _emit_lineage(lineage, entity_key, ingest_ts, "kafka", raw_detail,
                  "kafka", f"kafka.{cdm_topic}")


# =====================================
# [공통 장애 처리]
#   - _run 실패 시 장애 보고 후 원래 예외를 다시 발생시킨다.
#   - 8개 매퍼가 공통 진입점(run)을 사용하므로 장애 처리를 일원화한다.
# =====================================
def run(raw_topic: str, group_id: str):
    try:
        _run(raw_topic, group_id)
    except BaseException as exc:
        report_failure("mapper", raw_topic, exc)
        raise


# =====================================
# mappers 본체 (kafka-raw → <tenant>-cdm-topic)
# =====================================
def _run(raw_topic: str, group_id: str):
    # =====================================
    # logging 표준화
    # =====================================
    logging.basicConfig(level=_env("LOG_LEVEL"), format=_env("LOG_FORMAT"))


    # =====================================
    # 기동 상태 + 종료 시그널 (SIGINT / SIGTERM)
    # =====================================
    running = True

    def _stop(*_):
        nonlocal running
        running = False
        log.info("종료 신호 수신 → 처리 중인 작업을 마무리한 뒤 종료합니다.")

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)


    # =====================================
    # 환경 변수
    # =====================================
    # 카프카 부트스트랩
    kafka_bootstrap = _env("KAFKA_BOOTSTRAP")

    # avro 스키마 관련 (봉투 스키마는 오브젝트 스토리지 설정 버킷 → cdm.core.objstore)
    schema_registry_url = _env("SCHEMA_REGISTRY_URL")

    # raw topic → CDM 변환 규칙 로드
    cdm_rules = load_source_map(raw_topic)

    # kafka 토픽 관련
    cdm_topic = _env("CDM_TOPIC").format(tenant=cdm_rules.tenant)
    cdm_headers = cdm_rules.store_headers(*objstore.store_bits(cdm_rules.tenant))
    lineage_topic = _env("LINEAGE_TOPIC")
    cdm_dlq_topic = _env("CDM_DLQ_TOPIC")
    quality_dlq_topic = _env("DATA_QUALITY_DLQ_TOPIC")

    # kafka consume 폴링 관련
    consume_batch_size = int(_env("CDM_WORK_BATCH_SIZE"))
    consume_batch_timeout_sec = float(_env("CDM_WORK_BATCH_TIME"))


    # =====================================
    # Kafka Consumer Hook (kafka raw.* 토픽 구독)
    # =====================================
    kafka_consumer = KafkaConsumerHook(
        kafka_bootstrap, 
        group_id,
        auto_offset_reset="earliest", 
        enable_auto_commit=False
    )
    kafka_consumer.subscribe([raw_topic])


    # =====================================
    # Kafka Producer Hook (Avro Producer → CDM 토픽 생산)
    # =====================================
    kafka_producer = KafkaProducerHook(kafka_bootstrap)
    kafka_producer.avro_producer_connect(
        schema_registry_url,
        objstore.get_text(objstore.CDM_ENVELOPE_KEY),
    )


    # =====================================
    # Lineage Event (독립 토픽, Avro → 4-Tier 키 완성 시점부터 단계 기록)
    # =====================================
    lineage = LineageEvent(kafka_bootstrap, lineage_topic, schema_registry_url)


    # =====================================
    # [Data Quality Gate] → SR JSON Schema 규칙
    # 기동 시 1회 로드 → 규칙 변경 반영은 mapper restart. 미등록 subject = 기동 실패.
    # =====================================
    quality_gate = DataQualityGate(schema_registry_url, raw_topic)


    # =====================================
    # 메인 루프
    # =====================================
    try:
        log.info("cdm-mapper started topic=%s → %s group=%s", raw_topic, cdm_topic, group_id)

        while running:
            # =====================================
            # bulk consume (성능 최적화 → 네트워크 왕복 최적화)
            # =====================================
            msgs = kafka_consumer.consume(
                num_messages=consume_batch_size,
                timeout=consume_batch_timeout_sec
            )

            # =====================================
            # 수신된 메시지가 없음
            # =====================================
            if not msgs:
                log.info("No Messages Received (topic=%s, group=%s)", raw_topic, group_id)
                continue

            # =====================================
            # message processing
            # 모든 Raw 데이터를 → 공통 데이터 모델로 표준화 (1건 처리 = _map_message)
            # =====================================
            for msg in msgs:

                # =====================================
                # consumer 에러 이벤트 → 로그 + skip (payload 없음 → DLQ 대상 아님)
                # =====================================
                if msg is None or msg.error():
                    log.error("consume 오류: %s", msg.error() if msg else "Message is None")
                    continue

                _map_message(
                    msg, cdm_rules, 
                    quality_gate, kafka_producer, 
                    lineage, cdm_topic, 
                    cdm_dlq_topic, quality_dlq_topic,
                    cdm_headers
                )

            # =====================================
            # flush + commit (batch atomic)
            #   lineage.flush() 를 commit 전에 둬야 "커밋된 배치 = 본 데이터 + lineage 둘 다
            #   전송 완료" 가 성립한다(emit 은 비동기 enqueue라 flush 로 전송 확정).
            # =====================================
            kafka_producer.flush()
            lineage.flush()
            kafka_consumer.commit()

            log.info("batch committed: %d messages (topic=%s, group=%s)", len(msgs), raw_topic, group_id)

    finally:
        # =====================================
        # Cleanup resources
        # =====================================
        log.info("리소스 해제")

        kafka_producer.flush()
        lineage.close()
        kafka_consumer.close()
