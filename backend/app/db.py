"""SQLite engine (SQLModel). The database lives in backend/data/ (gitignored)."""
from __future__ import annotations

from pathlib import Path

from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from .config import BACKEND_DIR


def make_engine(database_url: str):
    if database_url in ("sqlite://", "sqlite:///:memory:"):
        return create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    if database_url.startswith("sqlite:///"):
        path = Path(database_url.removeprefix("sqlite:///"))
        if not path.is_absolute():  # relative paths are relative to backend/, not the cwd
            path = (BACKEND_DIR / path).resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        database_url = f"sqlite:///{path.as_posix()}"
    return create_engine(database_url, connect_args={"check_same_thread": False})


def init_db(engine) -> None:
    from .cases import models  # noqa: F401  (register tables)
    SQLModel.metadata.create_all(engine)


__all__ = ["Session", "make_engine", "init_db"]
