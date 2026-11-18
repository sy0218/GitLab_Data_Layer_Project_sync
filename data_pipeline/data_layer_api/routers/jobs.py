"""collect_job CRUD — 저장 시 config.password 를 암호화하고, 응답에서는 마스킹한다."""

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from data_layer_api import job_options
from data_layer_api.db import get_session
from data_layer_api.models import CollectJob
from data_layer_api.routers import stored_config
from data_layer_api.schemas import JobIn, JobOptions, JobOut
from data_layer_api.service import to_masked_config
from data_layer_api.settings import settings

router = APIRouter(prefix="/jobs", tags=["jobs"])


def _to_out(job: CollectJob) -> JobOut:
    return JobOut.model_validate(job).model_copy(update={"config": to_masked_config(job.config)})


def _require(session: Session, job_id: int) -> CollectJob:
    job = session.get(CollectJob, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"job_id={job_id} 를 찾을 수 없습니다")
    return job


@router.get("", response_model=list[JobOut])
def list_jobs(enabled: bool | None = None, session: Session = Depends(get_session)) -> list[JobOut]:
    stmt = select(CollectJob).order_by(CollectJob.job_id)
    if enabled is not None:
        stmt = stmt.where(CollectJob.enabled.is_(enabled))
    return [_to_out(job) for job in session.scalars(stmt)]


@router.get("/options", response_model=JobOptions)
def get_options() -> JobOptions:
    """폼 선택지 — 등록 가능한 수집 방식/프로세서/발행 토픽.

    ⚠ "/{job_id}" 보다 먼저 선언해야 한다 — 뒤에 두면 job_id=options 로 잡혀 422 가 난다.
    """
    return JobOptions(
        collector_types=job_options.collector_types(),
        processors=job_options.processors(),
        topics=job_options.topics(),
        airflow_url=settings.airflow_ui_url or None,
    )


@router.get("/{job_id}", response_model=JobOut)
def get_job(job_id: int, session: Session = Depends(get_session)) -> JobOut:
    return _to_out(_require(session, job_id))


@router.post("", response_model=JobOut, status_code=status.HTTP_201_CREATED)
def create_job(payload: JobIn, session: Session = Depends(get_session)) -> JobOut:
    data = payload.model_dump()
    data["config"] = stored_config(payload.config)
    job = CollectJob(**data)
    session.add(job)
    session.commit()
    session.refresh(job)
    return _to_out(job)


@router.put("/{job_id}", response_model=JobOut)
def replace_job(
    job_id: int, payload: JobIn, session: Session = Depends(get_session)
) -> JobOut:
    """전체 교체. password 에 "***" 를 보내면 기존 암호문을 유지한다."""
    job = _require(session, job_id)
    data = payload.model_dump()
    data["config"] = stored_config(payload.config, job.config)
    for field, value in data.items():
        setattr(job, field, value)
    session.commit()
    session.refresh(job)
    return _to_out(job)


@router.delete("/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_job(job_id: int, session: Session = Depends(get_session)) -> Response:
    session.delete(_require(session, job_id))
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
