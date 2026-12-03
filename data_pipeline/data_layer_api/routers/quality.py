"""raw 토픽 DQ 규칙 — 목록/저장/적용.

규칙(MinIO schemas/raw/*.schema.json) 편집 · 교차검증 · Schema Registry 등록 ·
변경된 토픽의 매퍼 재기동까지 이 서비스가 직접 수행한다.

검증/등록/재기동 로직은 quality_admin 을 그대로 쓴다 — 규칙 판정이
register_data_quality_schemas(등록 CLI)와 갈라지면 안 되기 때문이다. 이 라우터는
HTTP 표면만 담당한다.

전제 (compose data-layer-api 서비스):
    - CDM_OBJSTORE_*        규칙(rw) + 교차검증 기준 토픽 설정(파일 이름 = topic / id_columns)
    - /var/run/docker.sock  변경분 매퍼 재기동
    - SCHEMA_REGISTRY_URL
"""

from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from data_layer_api import quality_admin

router = APIRouter(prefix="/quality", tags=["quality"])


class ApplyIn(BaseModel):
    # 지정하면 그 토픽만 등록/재기동한다. 생략(null)하면 변경된 규칙 전체가 대상.
    topics: list[str] | None = None


@router.get("/schemas")
def list_schemas() -> dict[str, Any]:
    """규칙 목록 — 파일 내용 + SR 등록 버전 + 적용 대기(changed) 여부."""
    return quality_admin.list_schemas()


@router.put("/schemas/{topic}")
def save_schema(topic: str, schema: dict[str, Any]) -> dict[str, Any]:
    """규칙 저장. 검증 실패 시 ok:false + errors 로 내려가고 파일은 그대로다."""
    return quality_admin.save_schema(topic, schema)


@router.post("/apply")
def apply(body: ApplyIn | None = None) -> dict[str, Any]:
    """적용 — 검증 → 변경분만 SR 등록 → 그 토픽의 매퍼만 재기동.

    body.topics 로 대상을 좁힌다(화면의 '선택 토픽 적용'). 매퍼 재기동은 배치
    드레인(기본 180초)을 기다리므로 응답이 길어질 수 있다.
    """
    try:
        return quality_admin.apply_all(body.topics if body else None)
    except Exception as exc:  # 예상 못 한 실패도 화면이 사유를 보여줄 수 있게
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR, f"적용 중 오류: {exc}"
        ) from exc
