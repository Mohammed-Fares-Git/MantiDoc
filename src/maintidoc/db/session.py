"""SQLAlchemy engine and session factory supporting PostgreSQL and SQLite."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from maintidoc.config import Settings, get_settings
from maintidoc.db.models import Base


def create_db_engine(dsn: str) -> Engine:
    connect_args = {}
    if dsn.startswith("sqlite"):
        db_path = dsn.replace("sqlite:///", "", 1)
        if db_path and db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        connect_args["check_same_thread"] = False
    return create_engine(dsn, future=True, pool_pre_ping=True, connect_args=connect_args)


class DatabaseManager:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.engine = create_db_engine(self.settings.postgres_dsn)
        self.SessionLocal = sessionmaker(bind=self.engine, autoflush=False, autocommit=False)

    def init_db(self) -> None:
        Base.metadata.create_all(bind=self.engine)

    def get_session(self) -> Generator[Session, None, None]:
        session = self.SessionLocal()
        try:
            yield session
        finally:
            session.close()
