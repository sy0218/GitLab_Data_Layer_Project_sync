"""collect_job 테이블 매핑.

DDL 소유자는 data_layer_postgres/initdb.d/01_collector_db.sh — 여기서는 매핑만 하고
create_all 은 호출하지 않는다(스키마 정의가 두 곳으로 갈라지는 것 방지).
"""

from sqlalchemy import ARRAY, BigInteger, Boolean, Integer, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from data_layer_api.settings import settings


class Base(DeclarativeBase):
    pass


class CollectJob(Base):
    __tablename__ = "collect_job"
    __table_args__ = {"schema": settings.collector_db_schema}  # 스키마명도 .env 주입

    job_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    job_name: Mapped[str] = mapped_column(String, nullable=False)
    collector_type: Mapped[str] = mapped_column(String, nullable=False)
    processor_name: Mapped[str] = mapped_column(String, nullable=False)
    topic: Mapped[str] = mapped_column(String, nullable=False)
    config: Mapped[dict] = mapped_column(JSONB, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    run_hours: Mapped[list[int]] = mapped_column(ARRAY(Integer), nullable=False)


class RealtimeSource(Base):
    """실시간 수집 소스 — 상주형이라 run_hours 가 없다(enabled 면 항상 수신).

    TCP_SOCKET 행은 tcp-socket-collector 가 TCP_SOCKET_REFRESH_INTERVAL 초마다 재조회해
    config.port 별 리스너를 맞춘다 (등록/수정/삭제/OFF 가 재기동 없이 반영된다).
    """

    __tablename__ = "realtime_source"
    __table_args__ = {"schema": settings.collector_db_schema}

    source_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    source_name: Mapped[str] = mapped_column(String, nullable=False)
    source_type: Mapped[str] = mapped_column(String, nullable=False)
    topic: Mapped[str] = mapped_column(String, nullable=False)
    config: Mapped[dict] = mapped_column(JSONB, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
