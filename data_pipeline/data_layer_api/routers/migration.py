"""기존 평문 패스워드 일괄 암호화 — 재실행해도 안전(멱등).

대상이 둘이다. 규칙(평문이면 암호화, 이미 암호문이면 건너뜀)은 하나인데 테이블과
패스워드 필드명만 다르다:

    target=jobs : collect_job.config."password"
    target=cdc  : realtime_source(source_type='CDC').config."database.password"

그 차이만 _TARGETS 표에 두고 훑는 로직은 하나로 쓴다 — 규칙이 두 벌로 갈라지면
한쪽만 고쳐진 채 남는다(저장 규칙은 service.to_stored_config 하나인 것과 같은 이유).

TCP 소켓 행은 대상이 아니다 — config 가 port/format/fields 뿐이라 암호화할 값이 없다.
"""

from dataclasses import dataclass
from typing import Any, Literal

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from data_layer_api.crypto import cipher
from data_layer_api.db import get_session
from data_layer_api.models import Base, CollectJob, RealtimeSource
from data_layer_api.schemas import CDC_PASSWORD_KEY, CDC_SOURCE_TYPE, MigrationReport

router = APIRouter(prefix="/migration", tags=["migration"])

MigrationTarget = Literal["jobs", "cdc"]


@dataclass(frozen=True)
class _Target:
    """훑을 목록 — 어느 테이블의, 어느 필드가 패스워드인지."""

    model: type[Base]
    id_column: Any  # 정렬 기준 겸 보고용 식별자 (job_id / source_id)
    password_key: str
    where: Any | None = None  # 한 테이블을 나눠 쓰는 경우의 행 조건


_TARGETS: dict[str, _Target] = {
    "jobs": _Target(model=CollectJob, id_column=CollectJob.job_id, password_key="password"),
    "cdc": _Target(
        model=RealtimeSource,
        id_column=RealtimeSource.source_id,
        password_key=CDC_PASSWORD_KEY,
        # 같은 테이블의 TCP 소켓 행까지 훑으면 '패스워드 없음'이 대상 수로 잡힌다
        where=RealtimeSource.source_type == CDC_SOURCE_TYPE,
    ),
}


@router.post("/encrypt-passwords", response_model=MigrationReport)
def encrypt_passwords(
    target: MigrationTarget = "jobs",
    dry_run: bool = True,
    session: Session = Depends(get_session),
) -> MigrationReport:
    """평문으로 저장된 패스워드를 찾아 암호화. dry_run=true(기본)면 집계만 하고 쓰지 않는다."""
    spec = _TARGETS[target]
    key = spec.password_key

    stmt = select(spec.model).order_by(spec.id_column)
    if spec.where is not None:
        stmt = stmt.where(spec.where)
    if not dry_run:
        # 실제 쓰기일 때만 row 잠금 — 같은 시각 CRUD 수정과 겹쳐 덮어쓰는 것 방지
        stmt = stmt.with_for_update()
    rows = list(session.scalars(stmt))

    with_password = already_encrypted = empty_password = invalid_password = 0
    plaintext_ids: list[int] = []

    for row in rows:
        config = row.config or {}
        if key not in config:
            continue  # 패스워드를 안 쓰는 행 (일부 PROCEDURE 등) — 대상 아님
        with_password += 1

        password = config[key]
        if not isinstance(password, str):
            # 손으로 INSERT 된 숫자 패스워드 등 — 암호화 불가. '빈 값'으로 뭉개지 않고 따로 보고한다
            invalid_password += 1
            continue
        if not password:
            empty_password += 1
            continue
        if cipher.is_encrypted(password):
            already_encrypted += 1
            continue

        plaintext_ids.append(getattr(row, spec.id_column.key))
        if not dry_run:
            # dict 를 새로 대입해야 SQLAlchemy 가 변경으로 인식한다 (in-place 수정은 감지 안 됨)
            row.config = {**config, key: cipher.encrypt(password)}

    if not dry_run:
        session.commit()

    return MigrationReport(
        target=target,
        dry_run=dry_run,
        total_rows=len(rows),
        with_password=with_password,
        already_encrypted=already_encrypted,
        empty_password=empty_password,
        invalid_password=invalid_password,
        plaintext_found=len(plaintext_ids),
        encrypted=0 if dry_run else len(plaintext_ids),
        plaintext_ids=plaintext_ids,
    )
