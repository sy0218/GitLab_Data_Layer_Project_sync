"""Kafka 토픽 조회 — 브로커 메타데이터를 그대로 노출한다(읽기 전용, 변경 API 없음)."""

from fastapi import APIRouter, HTTPException, status

from data_layer_api import kafka_admin
from data_layer_api.kafka_admin import KafkaUnavailable
from data_layer_api.schemas import TopicDetail, TopicListOut

router = APIRouter(prefix="/kafka", tags=["kafka"])


@router.get("/topics", response_model=TopicListOut)
def list_topics(include_internal: bool = False) -> TopicListOut:
    """토픽 목록 + 클러스터 정보. include_internal=true 면 __consumer_offsets 등도 포함한다."""
    try:
        return kafka_admin.topic_list(include_internal=include_internal)
    except KafkaUnavailable as exc:
        # 브로커 장애는 이 API 의 버그가 아니다 → 503 으로 내려 화면이 안내 문구를 띄우게 한다
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc


@router.get("/topics/{topic}", response_model=TopicDetail)
def get_topic(topic: str) -> TopicDetail:
    """파티션별 오프셋 + 토픽 설정 + 컨슈머 그룹 lag."""
    try:
        detail = kafka_admin.topic_detail(topic)
    except KafkaUnavailable as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    if detail is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"토픽 '{topic}' 을(를) 찾을 수 없습니다")
    return detail
