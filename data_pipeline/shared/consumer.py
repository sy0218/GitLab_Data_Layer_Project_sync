# =======================================
# [CDM Consumer 공통 소비 루프]
#   - cdm-topic 소비 → 검증/라우팅 → 전처리 → bulk 적재.
#   - 3가지 컨슈머가(rdb/graph/warehouse) 같은 흐름을 사용
#   - 배치 단위 commit (at-least-once + 멱등 write)
# 
# [CDM Topic 병렬 처리]
#   - 다른 저장소 컨슈머마다 독립 group.id → 같은 cdm-topic을 각자 소비하고
#   - 같은 group.id로 스케일아웃도 가능하다.
#   - 적재 실패(역직렬화, 검증, 라우팅, 전처리, 적재)는 모두 원본 Avro 바이트 그대로 자기 DLQ로 포워딩
#
# [Writer 인터페이스]
#   - write(list[IR]) : 데이터를 일괄 저장한다. 실패 시 예외를 발생시킨다.
#   - close()         : 커넥션을 정리한다.
#   - 새 저장소(PostgreSQL, MySQL 등)를 추가하려면
#   - 동일한 메서드(write, close)를 구현한 Writer만 추가 + runner 한 줄.
# =======================================
from __future__ import annotations

import logging
import signal

from confluent_kafka.schema_registry import SchemaRegistryClient
from confluent_kafka.schema_registry.avro import AvroDeserializer
from confluent_kafka.serialization import MessageField, SerializationContext

from data_lineage import LineageEvent

from ..env import LOG_FORMAT, _env
from ..kafka_hook import KafkaConsumerHook, KafkaProducerHook
from ..models import CDMEnvelope
from .preprocess import check_coverage, resolve


# =====================================
# DLQ 전용 헬퍼 (원본 Avro 바이트 forward + reason/entity_type 헤더)
# =====================================
def _send_dlq(log, kafka_producer, dlq_topic, msg, entity_type, reason: str):
    try:
        kafka_producer.produce(
            dlq_topic,
            value=msg.value(),  # 원본 Avro 바이트 그대로(스키마 ID 보존 → 재투입 가능)
            # 원본 cdm-topic 키(entity_key) 승계 — dlq_replay 가 이 키로 cdm-topic 에
            # 되돌려야 라이브 트래픽과 같은 파티션에 들어간다.
            # env.entity_key 로 대체 금지: 이 헬퍼는 avro 역직렬화 실패 경로에서도
            # 호출되고 그때는 env 가 없다. .decode() 도 금지(구 무키 메시지 = None).
            key=msg.key(),
            headers=[
                ("reason", reason.encode("utf-8")),
                ("entity_type", (entity_type or "").encode("utf-8")),
            ],
        )
    except Exception as e:
        log.exception("[DLQ produce failed → STOP]: %s", e)
        raise SystemExit(1)


# =====================================
# [Avro 역직렬화 + 검증/라우팅 (자기 store 타겟만 추출)]
#   - 통과 시 (msg, env, targets), 실패 시 DLQ 후 None
#   - 목적지도 mapper 가 봉투에 stamp 해 실어 보내므로(자기기술적 봉투) env.metadata 중
#   - 내 store 것만 골라 라우팅 결과로 쓴다. 다른 store 타겟은 그쪽 컨슈머 몫.
# =====================================
def _parse(log, msg, deserialize, cdm_topic, stores, kafka_producer, dlq_topic):
    try:
        value = deserialize(msg.value(), SerializationContext(cdm_topic, MessageField.VALUE))
    except Exception as exc:
        _send_dlq(log, kafka_producer, dlq_topic, msg, None, f"avro 역직렬화 실패: {exc}")
        return None
    try:
        env = CDMEnvelope.from_dict(value)  # 실패 시 KeyError(봉투 필수 키 누락) → DLQ
        targets = [t for t in env.metadata if t.store in stores]
    except Exception as exc:
        _send_dlq(log, kafka_producer, dlq_topic, msg, value.get("entity_type"),
                  f"검증/라우팅 실패: {exc}")
        return None
    if not targets:
        return None  # 내 store 목적지 없음 → 처리할 것 없이 commit 대상
    return (msg, env, targets)


# =====================================
# 컨슈머 본체 (cdm-topic → 자기 store 저장)
#   - name   : 컨슈머 이름(rdb/graph/warehouse) — env prefix(CDM_CONSUMER_<NAME>_*)와 로그에 사용
#   - stores : 이 컨슈머가 담당하는 봉투 target.store 값들 (예: ("Postgres",))
#   - writer : IR 리스트를 멱등 bulk 적재하는 객체 (write/close)
# =====================================
def run(name: str, stores: tuple[str, ...], writer) -> None:
    # =====================================
    # logging 표준화 (runner 가 먼저 설정했으면 no-op)
    # =====================================
    prefix = f"CDM_CONSUMER_{name.upper()}"
    logging.basicConfig(level=_env(f"{prefix}_LOG_LEVEL"), format=LOG_FORMAT)
    log = logging.getLogger(f"cdm.consumer.{name}")

    # =====================================
    # 기동 상태 + 종료 시그널 (SIGINT / SIGTERM)
    # =====================================
    running = True

    def _stop(*_):
        nonlocal running
        running = False
        log.info("종료 신호 수신 → 처리 작업 완료 후 종료")

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    # =====================================
    # 환경 변수
    # =====================================
    bootstrap = _env("KAFKA_BOOTSTRAP")
    sr_url = _env("SCHEMA_REGISTRY_URL")
    cdm_topic = _env("CDM_TOPIC")
    lineage_topic = _env("LINEAGE_TOPIC")
    group_id = _env(f"{prefix}_GROUP")
    dlq_topic = _env(f"{prefix}_DLQ_TOPIC")
    batch_size = int(_env(f"{prefix}_BATCH_SIZE"))
    batch_timeout = float(_env(f"{prefix}_BATCH_TIME"))

    # =====================================
    # 전처리 칸 정합성 검증
    # → 내 store 의 config 목적지 ↔ 등록 칸 1:1 (불일치면 기동 실패)
    # =====================================
    check_coverage(stores)

    # =====================================
    # Avro Deserializer (스키마는 메시지의 schema ID 로 Schema Registry 조회)
    # =====================================
    deserialize = AvroDeserializer(SchemaRegistryClient({"url": sr_url}))

    # =====================================
    # Kafka Consumer Hook (cdm-topic 소비) + Producer Hook (DLQ raw bytes forward)
    # =====================================
    kafka_consumer = KafkaConsumerHook(
        bootstrap, group_id,
        auto_offset_reset="earliest", enable_auto_commit=False)
    kafka_consumer.subscribe([cdm_topic])

    kafka_producer = KafkaProducerHook(bootstrap)
    kafka_producer.producer_connect()

    # =====================================
    # Lineage Event (독립 토픽, Avro)
    #   — cdm.mapper → store 단계 기록)
    # =====================================
    lineage = LineageEvent(bootstrap, lineage_topic, sr_url)

    # =====================================
    # 메인 루프
    # =====================================
    try:
        log.info("cdm-consumer-%s started topic=%s group=%s stores=%s (DLQ=%s)",
                 name, cdm_topic, group_id, stores, dlq_topic)

        while running:

            # =====================================
            # bulk consume
            # =====================================
            msgs = kafka_consumer.consume(num_messages=batch_size, timeout=batch_timeout)
            if not msgs:
                log.info("empty batch (no messages)")
                continue

            # =====================================
            # 1) 건별 Avro 역직렬화 + 검증·라우팅 (실패는 DLQ, 내 store 아니면 skip)
            # =====================================
            good = []  # [(msg, env, targets)]
            for msg in msgs:
                if msg is None or msg.error():
                    log.error("consume 오류: %s", msg.error() if msg else "None")
                    continue
                parsed = _parse(log, msg, deserialize, cdm_topic, stores,
                                kafka_producer, dlq_topic)
                if parsed is not None:
                    good.append(parsed)

            # =====================================
            # [실패 집계기 → msg당 DLQ 정확히 1건 보장.]
            #   - 같은 원본 메시지가 여러 타겟으로 팬아웃될 수 있어, 즉시 쏘면 실패한
            #   - 타겟 수만큼 DLQ 가 중복된다. (msg.partition, msg.offset)로 묶어 사유만
            #   - 누적했다가 배치 끝에서 1회 전송한다(사유는 ';' 로 합침).
            #   - write 가 멱등이라 부분실패 재투입도 안전.
            # =====================================
            failures: dict[tuple, tuple] = {}  # (partition, offset) → (msg, entity_type, [reason...])

            def _fail(msg, entity_type, reason: str) -> None:
                key = (msg.partition(), msg.offset())
                if key in failures:
                    failures[key][2].append(reason)
                else:
                    failures[key] = (msg, entity_type, [reason])

            # =====================================
            # 2) 전처리(칸) → IR. (msg, env 동봉 → 적재 실패 시 DLQ 추적용)
            #    전처리 실패는 해당 1건만 집계, 나머지는 계속.
            # =====================================
            entries: list[tuple] = []  # [(msg, env, payload)]
            for msg, env, targets in good:
                for t in targets:
                    try:
                        payload = resolve(env.entity_type, t.name)(env, t)
                    except Exception as exc:
                        _fail(msg, env.entity_type, f"전처리({t.name}): {exc}")
                        continue
                    entries.append((msg, env, payload))

            # =====================================
            # 3) bulk write → 실패 시 단건 재시도(범인 격리 → 집계)
            #    단건 = write([p]) 재사용. 멱등이라 재삽입 안전.
            # =====================================
            if entries:
                try:
                    writer.write([p for _, _, p in entries])  # bulk
                except Exception:
                    for msg, env, payload in entries:  # 범인 격리
                        try:
                            writer.write([payload])  # 단건 재시도
                        except Exception as exc:
                            _fail(msg, env.entity_type, f"적재 실패({name}): {exc}")

            # =====================================
            # 3.5) msg당 DLQ 1건 → 여러 타겟 실패 사유를 한 헤더로 합쳐 전송
            # =====================================
            for msg, entity_type, reasons in failures.values():
                _send_dlq(log, kafka_producer, dlq_topic, msg, entity_type, "; ".join(reasons))

            # =====================================
            # 3.6) lineage emit → 봉투 1건당 1회(성공=내 store 타겟 fan-out, 실패=dlq 1건).
            #   cdm.mapper → 내 store 타겟 목록(다른 store 는 그쪽 컨슈머가 emit).
            #   event_ts 생략 = emit 시각(적재 시각) → 단계 발생 시각으로 기록됨.
            #   lineage 도 at-least-once 보장 → emit 실패 = STOP(commit 전이라 배치 재처리, 멱등 안전).
            # =====================================
            cdm_detail = f"kafka.{cdm_topic}"   # 소스 = cdm-topic (루프 불변)
            for msg, env, targets in good:
                try:
                    ing = env.ingest_ts        # Stage1 전파된 raw 진입 앵커
                    if (msg.partition(), msg.offset()) in failures:
                        # 적재 실패 → DLQ 로 갔음(consumer 는 DLQ 후 커밋, 재처리 X) → DLQ lineage
                        lineage.emit(env.entity_key, ing, "kafka", cdm_detail, "dlq", dlq_topic)
                    else:
                        # 성공 → 타겟 별 fan-out (type=store, detail=table_or_label)
                        for t in targets:
                            lineage.emit(env.entity_key, ing, "kafka", cdm_detail,
                                         t.store, t.table_or_label)
                except Exception as le:
                    log.exception("[lineage emit failed → STOP]: %s", le)
                    raise SystemExit(1)

            # =====================================
            # 4) flush + commit (batch atomic, at-least-once)
            #   lineage.flush() 를 commit 전에 둬야 "커밋된 배치 = 본 데이터 + lineage 둘 다
            #   전송 완료" 가 성립한다.
            # =====================================
            kafka_producer.flush()
            lineage.flush()
            kafka_consumer.commit()
            log.info("batch commit OK size=%s", len(msgs))

    finally:
        # =====================================
        # graceful shutdown
        # =====================================
        log.info("리소스 해제")
        kafka_producer.flush()
        lineage.close()
        kafka_consumer.close()
        writer.close()
