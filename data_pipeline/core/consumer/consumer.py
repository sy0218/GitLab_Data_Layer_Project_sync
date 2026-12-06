
# =============================================================================
# CDM Consumer 공통 처리 엔진
# - CDM 소비 → Store 필터링 → 역직렬화/검증 → 전처리 → 저장
# - RDB / Graph / Warehouse 컨슈머가 공통 처리 흐름 사용
# - 배치 단위 Commit + 멱등 Write로 At-least-once 처리
#
# [병렬 처리]
# - 저장소별 독립 group.id로 동일 CDM 토픽을 각각 소비
# - 동일 group.id 내에서는 Consumer를 확장하여 병렬 처리
# - store_mask로 담당 메시지만 선별하여 불필요한 역직렬화 방지
#
# [Writer 인터페이스]
# - write(list[IR]) : IR 데이터 일괄 적재
# - close()         : 저장소 연결 종료
# - 신규 저장소는 동일 인터페이스를 구현한 Writer로 확장
# =============================================================================
from __future__ import annotations

import logging
import signal

from confluent_kafka.schema_registry import SchemaRegistryClient
from confluent_kafka.schema_registry.avro import AvroDeserializer
from confluent_kafka.serialization import MessageField, SerializationContext

from .. import objstore
from ..env import LOG_FORMAT, _env
from ..kafka_hook import KafkaConsumerHook, KafkaProducerHook
from ..lineage import LineageEvent
from ..models import CDMEnvelope, STORE_MASK_HEADER
from .preprocess import check_coverage, resolve


# =============================================================================
# DLQ 전송
# - 원본 Avro 바이트와 메시지 키를 유지하여 DLQ로 전달
# - store_mask로 재처리 대상을 해당 Consumer로 한정
# - 전송 실패 시 Consumer 종료
# =============================================================================
def _send_dlq(log, kafka_producer, dlq_topic, mask_header, msg, entity_type, reason: str):
    try:
        kafka_producer.produce(
            dlq_topic,
            value=msg.value(),  # 원본 Avro 바이트 유지
            key=msg.key(),      # 원본 메시지 키 유지
            headers=[
                mask_header,
                ("reason", reason.encode("utf-8")),
                ("entity_type", (entity_type or "").encode("utf-8")),
            ],
        )
    except Exception as e:
        log.exception("[DLQ produce failed → STOP]: %s", e)
        raise SystemExit(1)


# =============================================================================
# Store 비트마스크 필터
# - 메시지 헤더에서 store_mask 추출
# - 담당 Store의 비트만 확인하여 역직렬화 전에 필터링
# =============================================================================
def _store_mask(msg) -> bytes | None:
    for key, value in msg.headers() or ():
        if key == STORE_MASK_HEADER:
            return value
    return None


def _is_mine(mask: bytes, my_bits: list[tuple[int, int]]) -> bool:
    for idx, bit in my_bits:
        if idx < len(mask) and mask[idx] & bit:
            return True
    return False


# =============================================================================
# Avro 역직렬화 및 검증/라우팅
# - Avro 메시지를 CDMEnvelope로 변환
# - 봉투의 targets에서 담당 Store에 해당하는 항목만 추출
# - 역직렬화 및 검증 실패 시 DLQ 전송
# =============================================================================
def _parse(log, msg, deserialize, cdm_topic, stores, kafka_producer, dlq_topic, mask_header):
    try:
        value = deserialize(msg.value(), SerializationContext(cdm_topic, MessageField.VALUE))
    except Exception as exc:
        _send_dlq(log, kafka_producer, dlq_topic, mask_header, msg, None,
                  f"avro 역직렬화 실패: {exc}")
        return None

    try:
        env = CDMEnvelope.from_dict(value)
        targets = [t for t in env.metadata if t.store in stores]
    except Exception as exc:
        _send_dlq(log, kafka_producer, dlq_topic, mask_header, msg, value.get("entity_type"),
                  f"검증/라우팅 실패: {exc}")
        return None

    if not targets:
        return None

    return (msg, env, targets)


# =============================================================================
# Consumer 실행
# - name   : Consumer 구분 및 환경변수 prefix
# - stores : 담당 Store 목록
# - writer : IR 데이터를 저장하는 Writer 객체
# =============================================================================
def run(name: str, stores: tuple[str, ...], writer) -> None:

    # -------------------------------------------------------------------------
    # Logging 설정
    # -------------------------------------------------------------------------
    prefix = f"CDM_CONSUMER_{name.upper()}"
    logging.basicConfig(level=_env(f"{prefix}_LOG_LEVEL"), format=LOG_FORMAT)
    log = logging.getLogger(f"cdm.consumer.{name}")

    # -------------------------------------------------------------------------
    # 종료 시그널 처리
    # - SIGINT / SIGTERM 수신 시 현재 배치 처리 후 종료
    # -------------------------------------------------------------------------
    running = True

    def _stop(*_):
        nonlocal running
        running = False
        log.info("종료 신호 수신 → 처리 작업 완료 후 종료")

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    # -------------------------------------------------------------------------
    # 환경변수 로드
    # - 테넌트, Kafka, Schema Registry 및 Consumer 설정
    # -------------------------------------------------------------------------
    tenant = _env("CDM_TENANT")
    bootstrap = _env("KAFKA_BOOTSTRAP")
    sr_url = _env("SCHEMA_REGISTRY_URL")
    cdm_topic = _env("CDM_TOPIC").format(tenant=tenant)
    lineage_topic = _env("LINEAGE_TOPIC")
    group_id = _env(f"{prefix}_GROUP").format(tenant=tenant)
    dlq_topic = _env(f"{prefix}_DLQ_TOPIC").format(tenant=tenant)
    batch_size = int(_env(f"{prefix}_BATCH_SIZE"))
    batch_timeout = float(_env(f"{prefix}_BATCH_TIME"))

    # -------------------------------------------------------------------------
    # Store 비트 매핑 초기화
    # - 담당 Store의 비트 위치 조회
    # - 메시지 필터링용 비트와 DLQ용 헤더 생성
    # - 매핑에 없는 Store는 기동 실패
    # -------------------------------------------------------------------------
    bits, width = objstore.store_bits(tenant)
    missing = [s for s in stores if s not in bits]
    if missing:
        raise ValueError(f"{tenant}: 비트 매핑에 없는 store {missing}")

    my_bits = [(bits[s] // 8, 1 << (bits[s] % 8)) for s in stores]

    my_mask = 0
    for s in stores:
        my_mask |= 1 << bits[s]

    mask_header = (STORE_MASK_HEADER, my_mask.to_bytes(width, "little"))

    # -------------------------------------------------------------------------
    # 전처리 설정 검증
    # - 담당 Store의 전처리 설정 누락 여부 확인
    # -------------------------------------------------------------------------
    check_coverage(stores, tenant)

    # -------------------------------------------------------------------------
    # Avro 역직렬화기 초기화
    # - 메시지의 Schema ID를 기준으로 Schema Registry에서 스키마 조회
    # -------------------------------------------------------------------------
    deserialize = AvroDeserializer(SchemaRegistryClient({"url": sr_url}))

    # -------------------------------------------------------------------------
    # Kafka 연결
    # - CDM Consumer 구독 및 DLQ Producer 연결
    # - 자동 Commit 비활성화 → 배치 처리 후 직접 Commit
    # -------------------------------------------------------------------------
    kafka_consumer = KafkaConsumerHook(
        bootstrap, group_id,
        auto_offset_reset="earliest", enable_auto_commit=False)
    kafka_consumer.subscribe([cdm_topic])

    kafka_producer = KafkaProducerHook(bootstrap)
    kafka_producer.producer_connect()

    # -------------------------------------------------------------------------
    # Lineage 초기화
    # - CDM 처리 단계와 최종 저장 위치 기록
    # -------------------------------------------------------------------------
    lineage = LineageEvent(bootstrap, lineage_topic, sr_url)

    # -------------------------------------------------------------------------
    # 메인 처리 루프
    # -------------------------------------------------------------------------
    try:
        log.info("cdm-consumer-%s started tenant=%s topic=%s group=%s stores=%s (DLQ=%s)",
                 name, tenant, cdm_topic, group_id, stores, dlq_topic)

        while running:

            # =================================================================
            # 1. CDM 메시지 배치 소비
            # =================================================================
            msgs = kafka_consumer.consume(num_messages=batch_size, timeout=batch_timeout)
            if not msgs:
                log.info("empty batch (no messages)")
                continue

            # =================================================================
            # 2. Store 필터링 및 메시지 파싱
            # - store_mask로 담당 메시지 선별
            # - Avro 역직렬화 및 CDM 봉투 검증
            # - 실패 메시지는 DLQ 전송
            # =================================================================
            good = []  # [(msg, env, targets)]

            for msg in msgs:
                if msg is None or msg.error():
                    log.error("consume 오류: %s", msg.error() if msg else "None")
                    continue

                mask = _store_mask(msg)
                if mask is None:
                    _send_dlq(log, kafka_producer, dlq_topic, mask_header, msg, None,
                              "store_mask 헤더 없음")
                    continue

                if not _is_mine(mask, my_bits):
                    continue

                parsed = _parse(log, msg, deserialize, cdm_topic, stores,
                                kafka_producer, dlq_topic, mask_header)
                if parsed is not None:
                    good.append(parsed)

            # =================================================================
            # 실패 집계
            # - Partition / Offset 기준으로 실패 사유 관리
            # - 여러 타겟에서 실패해도 메시지당 DLQ 한 건만 전송
            # =================================================================
            failures: dict[tuple, tuple] = {}

            def _fail(msg, entity_type, reason: str) -> None:
                key = (msg.partition(), msg.offset())
                if key in failures:
                    failures[key][2].append(reason)
                else:
                    failures[key] = (msg, entity_type, [reason])

            # =================================================================
            # 3. 전처리 및 IR 변환
            # - 타겟별 전처리 수행
            # - 실패한 타겟은 사유를 집계하고 나머지는 계속 처리
            # =================================================================
            entries: list[tuple] = []

            for msg, env, targets in good:
                for t in targets:
                    try:
                        payload = resolve(env.entity_type, t.name)(env, t)
                    except Exception as exc:
                        _fail(msg, env.entity_type, f"전처리({t.name}): {exc}")
                        continue

                    entries.append((msg, env, payload))

            # =================================================================
            # 4. Bulk 적재
            # - IR 데이터를 일괄 저장
            # - Bulk 실패 시 단건 재시도로 실패 데이터 격리
            # =================================================================
            if entries:
                try:
                    writer.write([p for _, _, p in entries])
                except Exception:
                    for msg, env, payload in entries:
                        try:
                            writer.write([payload])
                        except Exception as exc:
                            _fail(msg, env.entity_type, f"적재 실패({name}): {exc}")

            # =================================================================
            # 5. DLQ 전송
            # - 메시지별 실패 사유를 합쳐 DLQ로 전달
            # =================================================================
            for msg, entity_type, reasons in failures.values():
                _send_dlq(log, kafka_producer, dlq_topic, mask_header, msg, entity_type,
                          "; ".join(reasons))

            # =================================================================
            # 6. Lineage 기록
            # - 성공한 메시지는 Store별 적재 위치 기록
            # - 실패한 메시지는 DLQ 이동 이력 기록
            # =================================================================
            cdm_detail = f"kafka.{cdm_topic}"

            for msg, env, targets in good:
                try:
                    ing = env.ingest_ts

                    if (msg.partition(), msg.offset()) in failures:
                        lineage.emit(env.entity_key, ing, "kafka", cdm_detail, "dlq", dlq_topic)
                    else:
                        for t in targets:
                            lineage.emit(env.entity_key, ing, "kafka", cdm_detail,
                                         t.store, t.table_or_label)

                except Exception as le:
                    log.exception("[lineage emit failed → STOP]: %s", le)
                    raise SystemExit(1)

            # =================================================================
            # 7. Flush 및 Offset Commit
            # - DLQ와 Lineage 전송 완료 후 Offset Commit
            # - Commit 이전 실패 시 배치 재처리
            # =================================================================
            kafka_producer.flush()
            lineage.flush()
            kafka_consumer.commit()

            log.info("batch commit OK size=%s", len(msgs))

    finally:
        # ---------------------------------------------------------------------
        # 리소스 정리
        # ---------------------------------------------------------------------
        log.info("리소스 해제")
        kafka_producer.flush()
        lineage.close()
        kafka_consumer.close()
        writer.close()
