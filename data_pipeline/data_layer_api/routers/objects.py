"""데이터레이어 객체 → 설정 버킷 조회 + 토픽 설정 편집.

목록/본문/저장 로직은 config_admin 을 그대로 쓴다 → 토픽 설정 판정이
mapper 기동 시 판정(SourceMap)과 갈리면 "화면에선 저장됐는데 매퍼가 안 뜬다"가 된다.
이 라우터는 HTTP 표면만 담당한다.

    GET  /objects                  버킷 전체 목록 (분류 + 편집 가능 여부)
    GET  /objects/content?key=..   본문 1건 (모든 분류 조회 가능)
    POST /objects/topic            신규 토픽 설정 생성 (뼈대 YAML)
    PUT  /objects/topic/{topic}    토픽 설정 저장 (토픽 yaml 만 → 나머지는 읽기 전용)

키에 '/' 가 들어가서 본문 조회는 path 가 아니라 query 로 받는다.

저장은 버킷만 바꾼다 → 워커는 토픽 설정을 기동 시 1회 읽으므로 재기동해야 반영된다.
재기동은 화면에서 하지 않는다(운영 명령으로만).

전제: CDM_OBJSTORE_* env → 300 ConfigMap data-layer-env / Secret data-layer-secrets.
"""

from fastapi import APIRouter, HTTPException, Query, status

from data_layer_api import config_admin

from data_layer_api.schemas import (
    ObjectContent,
    ObjectListOut,
    SaveResult,
    TopicConfigIn,
    TopicCreateIn,
)

router = APIRouter(prefix="/objects", tags=["objects"])


@router.get("", response_model=ObjectListOut)
def list_objects() -> ObjectListOut:
    """버킷 전체 목록. 본문은 안 읽으므로 오브젝트가 많아도 가볍다."""
    try:
        return ObjectListOut(**config_admin.list_objects())
    except Exception as exc:  # 버킷 미도달도 화면이 사유를 보여줄 수 있게
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"버킷 조회 실패: {exc}") from exc


@router.get("/content", response_model=ObjectContent)
def get_object(key: str = Query(min_length=1)) -> ObjectContent:
    try:
        return ObjectContent(size=0, modified="", **config_admin.get_object(key))
    except Exception as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{key}: 읽지 못했습니다 — {exc}") from exc


@router.post("/topic", response_model=SaveResult)
def create_topic_config(body: TopicCreateIn) -> SaveResult:
    """뼈대 YAML 로 새 토픽 설정을 만든다 (targets 는 비어 있다 → 전처리 칸을 만든 뒤 채울 것).

    이름 형식 오류 / 중복은 ok:false + errors 로 내려간다.
    """
    return SaveResult(**config_admin.create_topic_config(body.topic))


@router.put("/topic/{topic}", response_model=SaveResult)
def save_topic_config(topic: str, body: TopicConfigIn) -> SaveResult:
    """검증 실패 시 ok:false + errors 로 내려가고 오브젝트는 그대로다."""
    return SaveResult(**config_admin.save_topic_config(topic, body.text))
