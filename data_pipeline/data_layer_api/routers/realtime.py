"""realtime_source CRUD — 실시간 수집 소스(TCP 소켓 / CDC) 등록.

배치(jobs.py)와 같은 규칙을 따른다: password 는 저장 시 암호화, 응답에서 마스킹.
다른 점은 두 가지다 —
  · run_hours / processor 가 없다 (상주형, 스트림 한 줄 = 메시지 1건)
  · TCP 소켓은 포트가 곧 자원이라 중복 검사를 한다 (한 프로세스가 전부 bind 하므로
    포트가 겹치면 나중 리스너가 조용히 안 뜬다)

⚠ 수집기(tcp-socket-collector)는 이 테이블을 **주기적으로 재조회**한다
  (TCP_SOCKET_REFRESH_INTERVAL 초) → 저장이 곧 반영이다. 삭제하거나 enabled 를 끄면
  수집기가 그 리스너를 닫는다(진행 중인 커넥션까지 끊는다). 재기동은 필요 없다.
"""

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from data_layer_api import job_options
from data_layer_api.db import get_session
from data_layer_api.models import RealtimeSource
from data_layer_api.routers import stored_config
from data_layer_api.schemas import (
    REALTIME_TYPES,
    CollectorStatus,
    RealtimeIn,
    RealtimeOptions,
    RealtimeOut,
    RealtimeTypeOption,
)
from data_layer_api.service import to_masked_config
from data_layer_api.settings import settings

router = APIRouter(prefix="/realtime", tags=["realtime"])


def _to_out(source: RealtimeSource) -> RealtimeOut:
    return RealtimeOut.model_validate(source).model_copy(
        update={"config": to_masked_config(source.config)}
    )


def _require(session: Session, source_id: int) -> RealtimeSource:
    source = session.get(RealtimeSource, source_id)
    # CDC 행은 같은 테이블에 있지만 전용 화면(cdc.py)이 Connect 등록까지 함께 다룬다
    # → 여기로 새면 커넥터를 남긴 채 행만 지우는 사고가 난다
    if source is None or source.source_type != "TCP_SOCKET":
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"source_id={source_id} 를 찾을 수 없습니다")
    return source


def _check_conflicts(session: Session, payload: RealtimeIn, exclude_id: int | None = None) -> None:
    """이름 중복(UNIQUE 제약)과 TCP 포트 중복을 IntegrityError 전에 사람 말로 잡는다."""
    stmt = select(RealtimeSource)
    if exclude_id is not None:
        stmt = stmt.where(RealtimeSource.source_id != exclude_id)

    port = payload.config.get("port") if payload.source_type == "TCP_SOCKET" else None
    for other in session.scalars(stmt):
        if other.source_name == payload.source_name:
            raise HTTPException(
                status.HTTP_409_CONFLICT, f"소스명 '{payload.source_name}' 은 이미 사용 중입니다"
            )
        if port is not None and other.source_type == "TCP_SOCKET":
            if (other.config or {}).get("port") == port:
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    f"포트 {port} 는 이미 '{other.source_name}' 이(가) 쓰고 있습니다",
                )


@router.get("", response_model=list[RealtimeOut])
def list_sources(
    enabled: bool | None = None, session: Session = Depends(get_session)
) -> list[RealtimeOut]:
    # CDC 행은 제외 — 전용 화면(cdc.py)이 따로 보여준다
    stmt = (
        select(RealtimeSource)
        .where(RealtimeSource.source_type == "TCP_SOCKET")
        .order_by(RealtimeSource.source_id)
    )
    if enabled is not None:
        stmt = stmt.where(RealtimeSource.enabled.is_(enabled))
    return [_to_out(source) for source in session.scalars(stmt)]


@router.get("/options", response_model=RealtimeOptions)
def get_options() -> RealtimeOptions:
    """폼 선택지 — 소스 유형(+개발 중 여부) / 발행 토픽.

    ⚠ "/{source_id}" 보다 먼저 선언해야 한다 (뒤에 두면 source_id=options 로 잡혀 422).
    """
    return RealtimeOptions(
        source_types=[RealtimeTypeOption(**t) for t in REALTIME_TYPES],
        topics=job_options.topics(),  # 배치와 같은 출처(config/topics/*.yaml)
    )


@router.get("/collector", response_model=CollectorStatus)
def get_collector_status() -> CollectorStatus:
    """수집기 Pod 상태 — 등록(DB)만으로는 '실제로 받고 있나'를 알 수 없어서 따로 본다.

    Kubernetes API 클라이언트는 DQ 매퍼 재기동이 쓰는 quality_admin 의 것을 그대로
    쓴다(인증·네임스페이스 해석 구현을 두 벌 두지 않는다).

    ⚠ "/{source_id}" 보다 먼저 선언해야 한다 (뒤에 두면 source_id=collector 로 잡혀 422).
    """
    label = settings.tcp_socket_container
    try:
        from data_layer_api.quality_admin import list_pods, pod_ready

        pods = list_pods(f"app={label}", timeout=5)
    except Exception as exc:
        # 조회 실패는 '중지'가 아니다 — 화면이 둘을 구분해서 표시한다
        return CollectorStatus(
            container=label, found=False, running=False, state="unknown",
            error=f"k8s Pod 조회 실패(ServiceAccount/RBAC 확인): {exc}",
        )

    # 수집기는 hostNetwork(포트=자원)라 사실상 노드당 1개지만, 롤링 중에는 옛 Pod 이
    # 남아 있을 수 있다 → Ready 인 Pod 이 하나라도 있으면 '수신 중'으로 본다.
    chosen, chosen_ready = None, False
    for pod in pods:
        ready = pod_ready(pod)
        if chosen is None or (ready and not chosen_ready):
            chosen, chosen_ready = pod, ready
    if chosen is None:
        return CollectorStatus(container=label, found=False, running=False, state="absent")

    meta = chosen.get("metadata") or {}
    phase = (chosen.get("status") or {}).get("phase") or "unknown"
    # 수집기는 hostNetwork 라 '어느 노드냐'가 장비 설정(대상 IP)과 직결된다 → 함께 노출
    node = (chosen.get("spec") or {}).get("nodeName")
    return CollectorStatus(
        # container 필드는 이제 컨테이너명이 아니라 Pod 이름이다 (라벨로 찾은 실물)
        container=meta.get("name") or label,
        found=True,
        # Running 이어도 Ready 가 아니면 리스너가 안 떠 있을 수 있다 → Ready 를 기준으로
        running=phase == "Running" and chosen_ready,
        state=phase,
        status_text=f"{phase} · {'Ready' if chosen_ready else 'NotReady'}"
                    + (f" · node={node}" if node else ""),
    )


@router.get("/{source_id}", response_model=RealtimeOut)
def get_source(source_id: int, session: Session = Depends(get_session)) -> RealtimeOut:
    return _to_out(_require(session, source_id))


@router.post("", response_model=RealtimeOut, status_code=status.HTTP_201_CREATED)
def create_source(payload: RealtimeIn, session: Session = Depends(get_session)) -> RealtimeOut:
    _check_conflicts(session, payload)
    data = payload.model_dump()
    data["config"] = stored_config(payload.config)
    source = RealtimeSource(**data)
    session.add(source)
    session.commit()
    session.refresh(source)
    return _to_out(source)


@router.put("/{source_id}", response_model=RealtimeOut)
def replace_source(
    source_id: int, payload: RealtimeIn, session: Session = Depends(get_session)
) -> RealtimeOut:
    """전체 교체. password 에 "***" 를 보내면 기존 암호문을 유지한다."""
    source = _require(session, source_id)
    _check_conflicts(session, payload, exclude_id=source_id)
    data = payload.model_dump()
    data["config"] = stored_config(payload.config, source.config)
    for field, value in data.items():
        setattr(source, field, value)
    session.commit()
    session.refresh(source)
    return _to_out(source)


@router.delete("/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_source(source_id: int, session: Session = Depends(get_session)) -> Response:
    session.delete(_require(session, source_id))
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
