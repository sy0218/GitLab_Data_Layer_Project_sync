"""Kafka 조회 어댑터 — 브로커 메타데이터/오프셋만 읽는다.

읽기 전용이다. AdminClient 의 생성/삭제/설정변경 API 는 쓰지 않으며, 컨슈머를 만들지 않아
컨슈머 그룹 오프셋도 건드리지 않는다(조회는 list_consumer_group_offsets 로만).

- 클라이언트는 모듈 싱글턴. librdkafka 핸들은 스레드 안전하므로 FastAPI 스레드풀에서 공유해도 된다.
- 브로커가 죽어 있어도 생성 자체는 성공한다 → 기동은 막지 않고 조회 시점에만 KafkaUnavailable.
- 특정 토픽만 지정하는 list_topics(topic=...) 는 쓰지 않는다 (브로커 auto.create.topics 설정에
  따라 없는 토픽을 만들어버릴 수 있다). 항상 전체 메타데이터를 받아 로컬에서 찾는다.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from fnmatch import fnmatchcase
from typing import Any, TypeVar

from confluent_kafka import ConsumerGroupTopicPartitions, KafkaException, TopicPartition
from confluent_kafka.admin import (
    AdminClient,
    ConfigResource,
    ConfigSource,
    OffsetSpec,
    ResourceType,
)

from data_layer_api.schemas import (
    BrokerInfo,
    ClusterInfo,
    ConsumerGroupLag,
    ConsumerGroupPartitionLag,
    PartitionInfo,
    TopicConfigEntry,
    TopicDetail,
    TopicListOut,
    TopicSummary,
)
from data_layer_api.settings import settings

logger = logging.getLogger(__name__)

T = TypeVar("T")

# 토픽명 → 화면 분류. 위에서부터 처음 맞는 규칙이 이긴다.
# (dlq 규칙이 cdm/raw 보다 위 — 'dlq-cdm-topic', 'dlq.raw' 는 DLQ 로 잡혀야 한다)
# 접두어가 아니라 패턴 → 테넌트별 cdm 토픽은 테넌트가 앞에 붙는다(<tenant>-cdm-topic)
_CATEGORY_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("internal", ("_*",)),                 # __consumer_offsets, _schemas — Kafka/SR 내부 토픽
    ("dlq", ("dlq*",)),                    # dlq.raw, dlq-cdm-topic, dlq-cdm-consumer-*-<tenant>, dlq-lineage
    ("raw", ("raw.*",)),                   # 수집기가 발행하는 원천 토픽
    ("cdm", ("cdm*", "*-cdm-topic")),      # 매퍼 출력(<tenant>-cdm-topic, 옛 공용 cdm-topic)
    ("lineage", ("lineage*",)),            # 계보 이벤트
)
_DEFAULT_CATEGORY = "etc"

_client: AdminClient | None = None
_client_lock = threading.Lock()


class KafkaUnavailable(RuntimeError):
    """브로커 조회 실패 — 라우터가 503 으로 변환한다."""


# =======================================================
# 클라이언트 / 공통 호출 래퍼
# =======================================================
def _admin() -> AdminClient:
    """지연 생성 싱글턴. 브로커가 없어도 생성은 성공하므로 기동을 막지 않는다."""
    global _client
    if _client is None:
        with _client_lock:
            if _client is None:
                _client = AdminClient(
                    {
                        "bootstrap.servers": settings.kafka_bootstrap,
                        "client.id": "data-layer-api",
                        "socket.timeout.ms": int(settings.kafka_timeout * 1000),
                        # 브로커가 내려가 있을 때 재연결 실패 로그로 stderr 가 도배되지 않도록 error 이상만
                        "log_level": 3,
                    }
                )
    return _client


def _call(what: str, fn: Callable[[], T]) -> T:
    """브로커 호출 1건 — KafkaException 을 화면에 띄울 수 있는 메시지로 바꾼다."""
    try:
        return fn()
    except KafkaException as exc:
        logger.warning("Kafka %s 실패: %s", what, exc)
        raise KafkaUnavailable(
            f"Kafka 브로커에 연결할 수 없습니다 (bootstrap={settings.kafka_bootstrap}) — {what} 실패"
        ) from exc


def categorize(name: str) -> str:
    for category, patterns in _CATEGORY_RULES:
        if any(fnmatchcase(name, pattern) for pattern in patterns):
            return category
    return _DEFAULT_CATEGORY


def _is_internal(name: str) -> bool:
    return name.startswith("_")


# =======================================================
# 오프셋 — 파티션 전체를 한 번에 배치 조회
# =======================================================
def _offsets(
    admin: AdminClient, partitions: list[TopicPartition], spec: OffsetSpec, what: str
) -> dict[tuple[str, int], int | None]:
    """{(topic, partition): offset}. 파티션 단위 실패는 None 으로 두고 전체를 깨지 않는다."""
    if not partitions:
        return {}

    futures = _call(
        what,
        lambda: admin.list_offsets(
            {tp: spec for tp in partitions}, request_timeout=settings.kafka_timeout
        ),
    )
    result: dict[tuple[str, int], int | None] = {}
    for tp, future in futures.items():
        try:
            result[(tp.topic, tp.partition)] = future.result().offset
        except KafkaException as exc:
            logger.warning("Kafka %s 실패 (%s[%d]): %s", what, tp.topic, tp.partition, exc)
            result[(tp.topic, tp.partition)] = None
    return result


def _message_count(low: int | None, high: int | None) -> int | None:
    """오프셋 차이 = 현재 보관 중인 메시지 수. 보존정책으로 지워진 앞부분은 빠진다."""
    if low is None or high is None:
        return None
    return max(high - low, 0)


def _watermarks(
    admin: AdminClient, partitions: list[TopicPartition]
) -> tuple[dict[tuple[str, int], int | None], dict[tuple[str, int], int | None]]:
    # earliest/latest 를 한 dict 에 못 담는다 — TopicPartition 은 (topic, partition) 로 해시돼
    # 같은 파티션의 두 스펙이 서로를 덮어쓴다. 그래서 요청을 두 번 나눠 던진다(각각은 배치).
    low = _offsets(admin, partitions, OffsetSpec.earliest(), "최초 오프셋 조회")
    high = _offsets(admin, partitions, OffsetSpec.latest(), "최신 오프셋 조회")
    return low, high


# =======================================================
# 목록
# =======================================================
def _cluster_info(metadata: Any) -> ClusterInfo:
    controller_id = metadata.controller_id if metadata.controller_id >= 0 else None
    return ClusterInfo(
        bootstrap=settings.kafka_bootstrap,
        cluster_id=metadata.cluster_id,
        controller_id=controller_id,
        brokers=[
            BrokerInfo(
                id=broker.id,
                host=broker.host,
                port=broker.port,
                is_controller=broker.id == controller_id,
            )
            for broker in sorted(metadata.brokers.values(), key=lambda b: b.id)
        ],
        # 미설정이면 화면에서 'Kafka UI 열기' 버튼이 숨는다
        ui_url=settings.kafka_ui_url or None,
    )


def _replication(partitions: list[Any]) -> tuple[int, str]:
    """(복제계수, 상태). 복제계수는 파티션별 replica 수의 최댓값."""
    if not partitions:
        return 0, "error"
    replication = max(len(p.replicas) for p in partitions)
    if any(p.leader < 0 for p in partitions):
        return replication, "offline"           # 리더 없는 파티션 — 읽기/쓰기 불가
    if any(len(p.isrs) < len(p.replicas) for p in partitions):
        return replication, "under_replicated"  # ISR 부족 — 브로커 1대 다운 등
    return replication, "ok"


def _summary(
    topic_metadata: Any,
    low: dict[tuple[str, int], int | None],
    high: dict[tuple[str, int], int | None],
) -> TopicSummary:
    name = topic_metadata.topic
    partitions = list(topic_metadata.partitions.values())
    replication, status = _replication(partitions)

    counts = [
        _message_count(low.get((name, p.id)), high.get((name, p.id))) for p in partitions
    ]
    known = [c for c in counts if c is not None]

    error = str(topic_metadata.error) if topic_metadata.error is not None else None
    return TopicSummary(
        name=name,
        category=categorize(name),
        internal=_is_internal(name),
        partition_count=len(partitions),
        replication_factor=replication,
        min_isr=min((len(p.isrs) for p in partitions), default=0),
        status="error" if error else status,
        message_count=sum(known) if known else None,
        error=error,
    )


def topic_list(include_internal: bool = False) -> TopicListOut:
    admin = _admin()
    metadata = _call("토픽 메타데이터 조회", lambda: admin.list_topics(timeout=settings.kafka_timeout))

    names = [n for n in metadata.topics if include_internal or not _is_internal(n)]
    partitions = [
        TopicPartition(name, partition_id)
        for name in names
        for partition_id in metadata.topics[name].partitions
    ]
    low, high = _watermarks(admin, partitions)

    topics = [_summary(metadata.topics[name], low, high) for name in names]
    # 내부 토픽은 항상 뒤로 — 목록 상단은 파이프라인 토픽이 차지해야 한다
    topics.sort(key=lambda t: (t.internal, t.name))
    return TopicListOut(cluster=_cluster_info(metadata), topics=topics)


# =======================================================
# 상세
# =======================================================
def _config_source(source: Any) -> str:
    """설정 출처 — 브로커는 int 로 내려준다(ConfigSource 값). 이름으로 바꿔 화면이 읽게 한다."""
    try:
        return ConfigSource(source).name
    except ValueError:
        return str(source)


def _topic_configs(admin: AdminClient, name: str) -> list[TopicConfigEntry]:
    resource = ConfigResource(ResourceType.TOPIC, name)
    futures = _call(
        "토픽 설정 조회",
        lambda: admin.describe_configs([resource], request_timeout=settings.kafka_timeout),
    )

    entries: list[TopicConfigEntry] = []
    for future in futures.values():
        try:
            described = future.result()
        except KafkaException as exc:
            # 설정을 못 읽어도 파티션/오프셋은 보여줄 수 있으므로 상세 전체를 실패시키지 않는다
            logger.warning("Kafka 토픽 설정 조회 실패 (%s): %s", name, exc)
            return []
        for entry in described.values():
            entries.append(
                TopicConfigEntry(
                    name=entry.name,
                    value=None if entry.is_sensitive else entry.value,
                    source=_config_source(entry.source),
                    is_default=entry.is_default,
                    is_sensitive=entry.is_sensitive,
                )
            )
    # 기본값이 아닌(= 누군가 지정한) 설정을 위로
    entries.sort(key=lambda e: (e.is_default, e.name))
    return entries


def _consumer_groups(
    admin: AdminClient, topic: str, high: dict[tuple[str, int], int | None]
) -> list[ConsumerGroupLag]:
    """이 토픽에 커밋 오프셋을 가진 그룹만 lag 과 함께 돌려준다."""
    listing = _call(
        "컨슈머 그룹 목록 조회",
        lambda: admin.list_consumer_groups(request_timeout=settings.kafka_timeout).result(),
    )
    states = {
        group.group_id: getattr(getattr(group, "state", None), "name", None)
        for group in (listing.valid or [])
    }

    # list_consumer_group_offsets 는 한 번에 그룹 1개만 받는다 → 요청을 나눠 던지고 future 를 모아 회수
    futures: dict[str, Any] = {}
    for group_id in states:
        try:
            futures.update(
                admin.list_consumer_group_offsets(
                    [ConsumerGroupTopicPartitions(group_id)],
                    request_timeout=settings.kafka_timeout,
                )
            )
        except KafkaException as exc:
            logger.warning("Kafka 그룹 오프셋 요청 실패 (%s): %s", group_id, exc)

    groups: list[ConsumerGroupLag] = []
    for group_id, future in futures.items():
        try:
            committed = future.result()
        except KafkaException as exc:
            logger.warning("Kafka 그룹 오프셋 조회 실패 (%s): %s", group_id, exc)
            continue

        partitions: list[ConsumerGroupPartitionLag] = []
        for tp in committed.topic_partitions or []:
            # offset 이 음수면 커밋 이력이 없는 파티션(OFFSET_INVALID = -1001)
            if tp.topic != topic or tp.offset < 0:
                continue
            latest = high.get((tp.topic, tp.partition))
            partitions.append(
                ConsumerGroupPartitionLag(
                    partition=tp.partition,
                    committed=tp.offset,
                    latest=latest,
                    lag=None if latest is None else max(latest - tp.offset, 0),
                )
            )

        if not partitions:
            continue  # 이 토픽과 무관한 그룹
        lags = [p.lag for p in partitions if p.lag is not None]
        groups.append(
            ConsumerGroupLag(
                group_id=group_id,
                state=states.get(group_id),
                total_lag=sum(lags) if lags else None,
                partitions=sorted(partitions, key=lambda p: p.partition),
            )
        )

    return sorted(groups, key=lambda g: g.group_id)


def topic_detail(name: str) -> TopicDetail | None:
    """없는 토픽이면 None — 라우터가 404 로 바꾼다."""
    admin = _admin()
    metadata = _call("토픽 메타데이터 조회", lambda: admin.list_topics(timeout=settings.kafka_timeout))
    topic_metadata = metadata.topics.get(name)
    if topic_metadata is None:
        return None

    partition_metadata = sorted(topic_metadata.partitions.values(), key=lambda p: p.id)
    low, high = _watermarks(admin, [TopicPartition(name, p.id) for p in partition_metadata])
    summary = _summary(topic_metadata, low, high)

    partitions = [
        PartitionInfo(
            partition=p.id,
            leader=p.leader if p.leader >= 0 else None,
            replicas=list(p.replicas),
            isrs=list(p.isrs),
            earliest=low.get((name, p.id)),
            latest=high.get((name, p.id)),
            message_count=_message_count(low.get((name, p.id)), high.get((name, p.id))),
        )
        for p in partition_metadata
    ]

    return TopicDetail(
        **summary.model_dump(),  # 목록과 같은 9필드 (mode 지정 금지 — 타입 보존)
        partitions=partitions,
        configs=_topic_configs(admin, name),
        consumer_groups=_consumer_groups(admin, name, high),
    )
