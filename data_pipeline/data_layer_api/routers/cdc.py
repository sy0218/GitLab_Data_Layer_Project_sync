"""CDC 등록 — Debezium 커넥터 JSON 을 받아 Kafka Connect 에 등록한다.

TCP 소켓(realtime.py)과 같은 realtime_source 테이블을 쓰되 source_type='CDC' 행만 다룬다.
저장 규칙(패스워드 암호화, 응답 마스킹)도 배치/TCP 와 같다.

다른 점은 반영 경로다 — TCP 는 수집기가 DB 를 주기적으로 재조회해 리스너를 맞추지만,
CDC 는 여기서 Connect REST 를 그 자리에서 부른다:

    등록/수정 (enabled=true)   → Connect 에 PUT
    상태 끄기 (enabled=false)  → Connect 에서 DELETE (목록 행은 남는다)
    삭제                       → Connect 에서 DELETE 후 행 삭제

⚠ Connect 를 먼저 맞추고 DB 를 쓴다. 커넥터 등록이 실패하면 행도 저장되지 않아서,
  '목록에는 있는데 실제로는 안 도는' 상태가 생기지 않는다.
"""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from data_layer_api.connect_admin import (
    ConnectError,
    get_config,
    list_connectors,
    register,
    unregister,
)
from data_layer_api.db import get_session
from data_layer_api.models import RealtimeSource
from data_layer_api.routers import stored_config
from data_layer_api.schemas import (
    CDC_PASSWORD_KEY,
    CDC_SOURCE_TYPE,
    CdcIn,
    CdcOut,
    ConnectStatus,
)
from data_layer_api.settings import settings
from data_layer_api.service import to_masked_config, to_plain_config

router = APIRouter(prefix="/cdc", tags=["cdc"])


def _topic_of(config: dict[str, Any]) -> str:
    """목록에 보여줄 도착 토픽.

    route SMT 의 replacement 가 실제 목적지다. 그게 없으면 Debezium 이
    <topic.prefix>.<스키마>.<테이블> 로 토픽을 만든다 → prefix 만이라도 보여준다.
    """
    return config.get("transforms.route.replacement") or config.get("topic.prefix") or "-"


def _to_out(source: RealtimeSource) -> CdcOut:
    return CdcOut.model_validate(source).model_copy(
        update={"config": to_masked_config(source.config, CDC_PASSWORD_KEY)}
    )


def _require(session: Session, source_id: int) -> RealtimeSource:
    source = session.get(RealtimeSource, source_id)
    # 유형까지 확인한다 — TCP 소스 id 를 이 경로로 지우면 커넥터 없는 삭제가 된다
    if source is None or source.source_type != CDC_SOURCE_TYPE:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"source_id={source_id} 를 찾을 수 없습니다")
    return source


def _check_name(session: Session, name: str, exclude_id: int | None = None) -> None:
    """이름 중복(UNIQUE 제약)을 IntegrityError 전에 사람 말로 잡는다.

    TCP 소스와도 같은 테이블이라 이름은 수집 방식을 통틀어 유일해야 한다.
    """
    stmt = select(RealtimeSource).where(RealtimeSource.source_name == name)
    if exclude_id is not None:
        stmt = stmt.where(RealtimeSource.source_id != exclude_id)
    if session.scalars(stmt).first() is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"이름 '{name}' 은 이미 사용 중입니다")


def _stored(config: dict[str, Any], existing: dict[str, Any] | None = None) -> dict[str, Any]:
    # 공용 래퍼에 CDC 전용 패스워드 필드명만 고정해서 쓴다
    return stored_config(config, existing, CDC_PASSWORD_KEY)


def _sync(name: str, config: dict[str, Any] | None, enabled: bool) -> None:
    """Connect 를 목표 상태로 맞춘다. 실패는 502 로 올려 DB 쓰기를 막는다."""
    try:
        if enabled and config is not None:
            # Connect 는 URL 의 이름과 config.name 이 같아야 한다 → 여기서 한 번만 채운다.
            # 저장본은 암호문이므로 보낼 때만 평문으로 되돌린다.
            register(name, {**to_plain_config(config, CDC_PASSWORD_KEY), "name": name})
        else:
            unregister(name)
    except ConnectError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc


def _reconcile(session: Session, rows: list[RealtimeSource]) -> None:
    """목록을 Connect 의 실제 상태에 맞춘다 — 두 방향 모두 어긋날 수 있어서 둘 다 본다.

      · Connect 에만 있음 → 목록으로 흡수. 화면을 안 거치고 curl 로 등록한 커넥터가
        화면에서 통째로 안 보이는 걸 막는다(그러면 '몇 개 떠 있나'를 화면으로 알 수 없다).
      · enabled 값이 실제와 다름 → 실제를 따른다. 커넥터를 Connect 에서 직접 지웠는데
        화면만 '수집 중'으로 남는 상황을 자동으로 바로잡는다.

    Connect 에 못 닿으면 아무것도 하지 않는다 — 그때 '전부 중지됨'으로 덮어쓰면
    멀쩡한 등록 상태를 잃는다. (화면은 /cdc/connect 로 그 사실을 따로 알린다)
    """
    try:
        live = set(list_connectors())
    except ConnectError:
        return

    known = {row.source_name for row in rows}
    # 이름은 테이블 전체에서 유일해야 한다 → TCP 소스와 겹치는 이름은 흡수하지 않는다
    taken = set(session.scalars(select(RealtimeSource.source_name)))

    for name in sorted(live - known):
        if name in taken:
            continue
        config = _stored(get_config(name))
        row = RealtimeSource(
            source_name=name,
            source_type=CDC_SOURCE_TYPE,
            topic=_topic_of(config),
            config=config,
            enabled=True,
        )
        session.add(row)
        rows.append(row)

    for row in rows:
        expected = row.source_name in live
        if row.enabled != expected:
            row.enabled = expected

    session.commit()


@router.get("", response_model=list[CdcOut])
def list_sources(session: Session = Depends(get_session)) -> list[CdcOut]:
    stmt = (
        select(RealtimeSource)
        .where(RealtimeSource.source_type == CDC_SOURCE_TYPE)
        .order_by(RealtimeSource.source_id)
    )
    rows = list(session.scalars(stmt))
    _reconcile(session, rows)
    return [_to_out(row) for row in rows]


@router.get("/connect", response_model=ConnectStatus)
def get_connect_status() -> ConnectStatus:
    """Connect 도달 여부 — 목록의 '수집 중'은 Connect 를 읽어 판정하므로,
    못 읽었을 때 그 사실을 화면이 알아야 '전부 중지됨'으로 오해하지 않는다."""
    try:
        return ConnectStatus(url=settings.kafka_connect_url, ok=True, count=len(list_connectors()))
    except ConnectError as exc:
        return ConnectStatus(url=settings.kafka_connect_url, ok=False, error=str(exc))


@router.post("", response_model=CdcOut, status_code=status.HTTP_201_CREATED)
def create_source(payload: CdcIn, session: Session = Depends(get_session)) -> CdcOut:
    _check_name(session, payload.source_name)
    config = _stored(payload.connector)
    _sync(payload.source_name, config, payload.enabled)

    source = RealtimeSource(
        source_name=payload.source_name,
        source_type=CDC_SOURCE_TYPE,
        topic=_topic_of(config),
        config=config,
        enabled=payload.enabled,
    )
    session.add(source)
    session.commit()
    session.refresh(source)
    return _to_out(source)


@router.put("/{source_id}", response_model=CdcOut)
def replace_source(
    source_id: int, payload: CdcIn, session: Session = Depends(get_session)
) -> CdcOut:
    """전체 교체. database.password 에 "***" 를 보내면 기존 암호문을 유지한다."""
    source = _require(session, source_id)
    _check_name(session, payload.source_name, exclude_id=source_id)
    config = _stored(payload.connector, source.config)

    # Connect 에는 rename 이 없다 → 이름이 바뀌면 옛 커넥터를 먼저 지운다
    # (안 지우면 지워지지 않는 고아 커넥터가 계속 돈다)
    if source.source_name != payload.source_name:
        _sync(source.source_name, None, False)
    _sync(payload.source_name, config, payload.enabled)

    source.source_name = payload.source_name
    source.topic = _topic_of(config)
    source.config = config
    source.enabled = payload.enabled
    session.commit()
    session.refresh(source)
    return _to_out(source)


@router.delete("/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_source(source_id: int, session: Session = Depends(get_session)) -> Response:
    source = _require(session, source_id)
    _sync(source.source_name, None, False)
    session.delete(source)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
