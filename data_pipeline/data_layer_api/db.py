"""SQLAlchemy 엔진 / 요청 스코프 세션."""

from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from data_layer_api.settings import settings

engine = create_engine(settings.db_url, pool_pre_ping=True, pool_size=5, max_overflow=5)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def get_session() -> Iterator[Session]:
    """with 종료 시 close — 커밋은 변경이 있는 라우터가 명시적으로 호출한다."""
    with SessionLocal() as session:
        yield session
