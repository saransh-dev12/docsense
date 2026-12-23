"""Database engine and session plumbing."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import NullPool

from docsense.config import get_settings


class Base(DeclarativeBase):
    pass


def make_engine(database_url: str, *, nullpool: bool, pool_size: int) -> Engine:
    if nullpool:
        return create_engine(database_url, poolclass=NullPool, pool_pre_ping=True)
    return create_engine(
        database_url,
        pool_size=pool_size,
        max_overflow=0,
        pool_pre_ping=True,
    )


@lru_cache
def get_engine() -> Engine:
    settings = get_settings()
    return make_engine(
        settings.database_url,
        nullpool=settings.db_nullpool,
        pool_size=settings.db_pool_size,
    )


@lru_cache
def _session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False, autoflush=False)


def reset_engine_cache() -> None:
    """Forget the cached engine (used by tests that switch databases)."""
    get_engine.cache_clear()
    _session_factory.cache_clear()


def get_session() -> Iterator[Session]:
    """FastAPI dependency: one session per request, rolled back unless a handler commits."""
    session = _session_factory()()
    try:
        yield session
    finally:
        session.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    """A standalone transaction, used for writes that must survive a rollback elsewhere.

    Traces and the daily LLM-call counter use this so that a failed ingestion does not erase the
    record that a model call was made and paid for.
    """
    session = _session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
