from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.settings import settings


class Base(DeclarativeBase):
    pass


def _engine_options(url: str) -> dict:
    if url.startswith("sqlite"):
        return {"connect_args": {"check_same_thread": False}}
    return {}


engine = create_engine(settings.database_url, **_engine_options(settings.database_url))
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def create_database() -> None:
    from app import models  # noqa: F401

    if settings.database_url.startswith("sqlite:///"):
        db_path = settings.database_url.removeprefix("sqlite:///")
        if db_path != ":memory:" and not db_path.startswith("/"):
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(bind=engine)


@event.listens_for(Session, "before_flush")
def prevent_history_edits(session: Session, _flush_context, _instances) -> None:
    from app.models import AuditLog, Message

    for obj in session.dirty:
        if isinstance(obj, (AuditLog, Message)) and session.is_modified(obj, include_collections=True):
            raise ValueError(f"{type(obj).__name__} records are append-only")
    for obj in session.deleted:
        if isinstance(obj, (AuditLog, Message)):
            raise ValueError(f"{type(obj).__name__} records are append-only")


@event.listens_for(Session, "do_orm_execute")
def prevent_bulk_history_edits(execute_state) -> None:
    if not (execute_state.is_update or execute_state.is_delete):
        return
    table = getattr(execute_state.statement, "table", None)
    if table is None:
        return
    from app.models import AuditLog, Message

    if getattr(table, "name", None) in {
        AuditLog.__tablename__,
        Message.__tablename__,
    }:
        raise ValueError(f"{table.name} records are append-only")
