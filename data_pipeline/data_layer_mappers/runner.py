# =============================================================================
# [CDM Mapper 실행 엔진]
#   - raw.* 토픽 1개 → cdm-topic (워커 스텁 qm_chemical_*.py 가 run() 호출)
#   - 메시지 1건: JSON → 표준화 → CDM 봉투 → lineage → DQ 게이트 → cdm-topic
#   - 실패는 DLQ 로 격리, 배치 끝에 flush → lineage flush → commit (at-least-once)
# =============================================================================
from __future__ import annotations

import json
import logging
import signal
from datetime import datetime, timedelta, timezone

from ..core import objstore
from ..core.env import LOG_FORMAT, _env
from ..core.kafka_hook import KafkaConsumerHook, KafkaProducerHook
from ..core.lineage import LineageEvent
from .data_quality import DataQualityGate
from .mapper import CanonicalizeError, TransformError, load_source_map

log = logging.getLogger("cdm.mapper")

# tzdata 없이 KST(+09:00) 사용
_KST = timezone(timedelta(hours=9))


# =====================================
# [DLQ 공용 헬퍼 → DQ 위반 / 표준화 실패 / 일반 처리 실패 공통]
# 재투입(dlq_replay)을 위해 value 는 원본 바이트 그대로 두고, 실패 정보는 헤더로만 싣는다.
# kind = 실패 분류(reason_kind 헤더). 재투입 정책을 종류별로 다르게 걸기 위한 구분이다:
#   schema_violation  → DQ 규칙 위반 (원천 데이터/규칙 수정 후 재투입)
#   transform_failed  → 표준화 실패 — 날짜 파싱 불가·코드사전 미등록 값 (사전 보강 후 재투입)
#   error             → 그 외 처리 예외
# =====================================
def _send_dlq(kafka_producer, dlq_topic, msg, reason: str, entity_key: str | None = None,
              kind: str = "error"):
    try:
        kafka_producer.produce(
            dlq_topic,
            value=msg.value(),  # 원본 바이트 그대로
            # ⚠ '원본 raw 메시지의 키' 를 승계한다. entity_key(4-Tier) 를 쓰면 안 된다 —
            #    이 DLQ(dlq.raw / dlq-cdm-topic)의 value 는 raw JSON 이라 재투입 목적지가
            #    raw.* 토픽이고, 그 토픽의 키 공간은 Airflow publisher 가 정하는 업무키다.
            #    두 키 체계를 섞으면 같은 레코드가 라이브와 재투입에서 다른 파티션으로 갈린다.
            #    entity_key 는 지금처럼 관측용 헤더로만 싣는다.
            key=msg.key(),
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
# [토픽 매핑 검증 헬퍼] 기동 시 1회
# → 소비할 raw_topic 이 config/<domain>.yaml 에 미등록이면 즉시 종료
# =====================================
def _validate_topic_mapping(cdm_rules, raw_topic: str) -> None:
    try:
        cdm_rules.canonicalize(raw_topic, {}, "")  # 기동 검증용
    except CanonicalizeError as e:
        raise SystemExit(f"기동 중단 → {e}")


# =====================================
# [lineage emit 헬퍼] emit 실패 = STOP
# → lineage 도 본 데이터급 at-least-once 대상. emit 실패 시 멈춰야 commit 이 안 되고,
#   재기동 시 배치 통째 재처리된다(멱등이라 안전). SystemExit 은 BaseException 계열이라
#   메시지 루프의 except Exception 에 안 잡히고 그대로 프로세스를 종료시킨다.
# =====================================
def _emit_lineage(lineage, *args, **kwargs) -> None:
    try:
        lineage.emit(*args, **kwargs)
    except Exception as le:
        log.exception("[lineage emit failed → STOP]: %s", le)
        raise SystemExit(1)


# =====================================
# [lineage 출처] origin 헤더(어디서 왔는지 출처) → (source_type, source_detail)
#   예) origin=airflow.sftp → ("airflow", "airflow.sftp") / 헤더 없으면 ("producing", "producing")
# =====================================
def _lineage_source(msg) -> tuple[str, str]:
    raw_origin = dict(msg.headers() or []).get("origin")
    if not raw_origin:
        return "producing", "producing"
    origin = raw_origin.decode("utf-8")
    return origin.split(".")[0], origin


# =====================================
# [raw 진입 시각] raw 토픽 적재 시각(브로커 LogAppendTime) → KST ISO 문자열
# =====================================
def _ingest_ts(msg) -> str:
    _, timestamp_ms = msg.timestamp()
    return datetime.fromtimestamp(timestamp_ms / 1000, _KST).isoformat()


# =====================================
# [메시지 1건 처리] raw JSON → 표준화 → CDM 봉투 → DQ 게이트 → cdm-topic
#   - 실패는 DLQ 로 보내고 다음 메시지로 넘어간다 (배치는 계속)
#   - DLQ / lineage 전송 실패만 멈춘다 (헬퍼가 SystemExit → commit 전이라 배치 재처리)
# =====================================
def _map_message(msg, cdm_rules, quality_gate, kafka_producer, lineage,
                 cdm_topic: str, cdm_dlq_topic: str, quality_dlq_topic: str) -> None:
    # -------------------------------------
    # 1) 봉투 만들기
    #    → 여기서 실패하면 entity_key 가 아직 없다: DLQ 헤더는 빈 값, lineage 도 생략
    # -------------------------------------
    try:
        row = json.loads(msg.value())
        source_type, source_detail = _lineage_source(msg)
        ingest_ts = _ingest_ts(msg)

        # 표준화 (이름/타입/날짜/코드값 — config fields 선언) → 새 dict.
        # canonicalize 앞에 와야 한다: id_columns 가 CDM 표준 이름이라
        # entity_key 조립이 표준화 결과를 전제한다. row(원본)는 불변 —
        # 아래 DQ 게이트가 raw 원본을 계속 검증한다.
        std_row = cdm_rules.standardize(msg.topic(), row)

        # 표준화된 행 → CDM 봉투
        envelope = cdm_rules.canonicalize(msg.topic(), std_row, ingest_ts)

    except TransformError as exc:
        # 표준화 실패는 데이터 내용 문제(파싱 불가·미등록 코드값)이므로 DQ DLQ 로
        # 보내되 reason_kind 로 스키마 위반과 구분한다.
        _send_dlq(kafka_producer, quality_dlq_topic, msg, str(exc), kind="transform_failed")
        return
    except Exception as exc:
        _send_dlq(kafka_producer, cdm_dlq_topic, msg, str(exc))
        return

    # -------------------------------------
    # 2) 봉투 이후
    #    → entity_key(4-Tier 키)가 생겼으니 시작점 + 결과(cdm-topic 또는 DLQ)를 lineage 로 남긴다
    # -------------------------------------
    entity_key = envelope["entity_key"]
    raw_detail = f"kafka.{msg.topic()}"  # raw 토픽
    try:
        # 모든 데이터의 시작점(Raw → Kafka Raw 토픽)을 Data Lineage에 기록
        _emit_lineage(lineage, entity_key, ingest_ts, source_type, source_detail,
                      "kafka", raw_detail, event_ts=ingest_ts)

        # Data Quality 검사 — 표준화 '이전'의 raw 원본을 검증한다
        # (규칙 subject 는 raw 토픽 기준, required 도 raw 컬럼명).
        # → 규칙 위반 시 DLQ("quality_dlq_topic") 로 보내고 다음 메시지 처리
        violations = quality_gate.violations(row)
        if violations:
            _send_dlq(kafka_producer, quality_dlq_topic, msg, "; ".join(violations), entity_key,
                      kind="schema_violation")
            _emit_lineage(lineage, entity_key, ingest_ts, "kafka", raw_detail,
                          "dlq", quality_dlq_topic)
            return  # 다음 메시지

        # CDM Envelope를 → Kafka CDM 토픽으로 전송
        # key=entity_key 필수 — 같은 엔티티의 이벤트를 항상 같은 파티션에 몰아
        # 순서를 보장한다(hash(key) % partitions). 키가 없으면 라운드로빈으로
        # 흩어져, 컨슈머(cdm_consumer_*)를 N replica 로 띄웠을 때 같은 row 의 UPDATE 가
        # 역순 적용될 수 있다(CDC 도입 시 치명적). 파티션 수를 늘리면 해싱이 재배치되므로
        # 파티션 수는 운영 중 변경하지 않는다 — scripts/kafka/kafka.conf 의 PARTITIONS 참조.
        kafka_producer.produce_avro(
            cdm_topic,
            envelope,
            key=entity_key
        )

    except Exception as exc:
        _send_dlq(kafka_producer, cdm_dlq_topic, msg, str(exc), entity_key)
        _emit_lineage(lineage, entity_key, ingest_ts, "kafka", raw_detail,
                      "dlq", cdm_dlq_topic)
        return

    # produce 성공 후 기록 (raw.kafka → cdm.mapper)
    _emit_lineage(lineage, entity_key, ingest_ts, "kafka", raw_detail,
                  "kafka", f"kafka.{cdm_topic}")


# =====================================
# mappers 본체 (kafka-raw → cdm-topic)
# =====================================
def run(raw_topic: str, group_id: str, domain: str):
    # =====================================
    # logging 표준화
    # =====================================
    logging.basicConfig(level=_env("LOG_LEVEL"), format=LOG_FORMAT)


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

    # avro 스키마 관련 (봉투 스키마는 MinIO 설정 버킷 — cdm.core.objstore)
    schema_registry_url = _env("SCHEMA_REGISTRY_URL")

    # kafka 토픽 관련
    cdm_topic = _env("CDM_TOPIC")
    lineage_topic = _env("LINEAGE_TOPIC")
    cdm_dlq_topic = _env("CDM_DLQ_TOPIC")
    quality_dlq_topic = _env("DATA_QUALITY_DLQ_TOPIC")

    # kafka consume 폴링 관련
    consume_batch_size = int(_env("CDM_WORK_BATCH_SIZE"))
    consume_batch_timeout_sec = float(_env("CDM_WORK_BATCH_TIME"))


    # =====================================
    # raw topic → CDM 변환 규칙 로드
    # =====================================
    cdm_rules = load_source_map(domain)


    # =====================================
    # 토픽 매핑 검증 (미등록이면 즉시 종료)
    # =====================================
    _validate_topic_mapping(cdm_rules, raw_topic)


    # =====================================
    # Kafka Consumer Hook (kafka raw.* 토픽 구독)
    # =====================================
    kafka_consumer = KafkaConsumerHook(
        kafka_bootstrap, group_id,
        auto_offset_reset="earliest", enable_auto_commit=False)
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
        log.info("cdm-mapper started topic=%s group=%s", raw_topic, group_id)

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

                _map_message(msg, cdm_rules, quality_gate, kafka_producer, lineage,
                             cdm_topic, cdm_dlq_topic, quality_dlq_topic)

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
