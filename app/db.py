"""Database engine and sessions: Postgres in production, SQLite locally."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, scoped_session, sessionmaker
from sqlalchemy.pool import StaticPool

from .config import ROOT, get_settings


class Base(DeclarativeBase):
    pass


_engine: Engine | None = None
#: Thread-local session. Routes use ``db.session``; background work uses
#: ``session_scope()``.
session: scoped_session[Session] = scoped_session(sessionmaker(expire_on_commit=False))


def normalize_url(url: str) -> str:
    """Turn a host's DATABASE_URL into one SQLAlchemy can open with psycopg 3."""
    if not url:
        instance = ROOT / "instance"
        instance.mkdir(exist_ok=True)
        return f"sqlite:///{instance / 'primer.db'}"
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def init_engine(url: str | None = None) -> Engine:
    """Create (or replace) the engine. Call once at startup; tests pass their own URL."""
    global _engine
    final = normalize_url(get_settings().database_url if url is None else url)
    kwargs: dict = {"future": True}
    if final.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        if ":memory:" in final:
            kwargs["poolclass"] = StaticPool
    else:
        kwargs["pool_pre_ping"] = True
    session.remove()
    if _engine is not None:
        _engine.dispose()
    _engine = create_engine(final, **kwargs)
    session.configure(bind=_engine)
    return _engine


def get_engine() -> Engine:
    if _engine is None:
        return init_engine()
    return _engine


def create_all() -> None:
    from . import models  # noqa: F401  (registers the tables)

    Base.metadata.create_all(get_engine())


@contextmanager
def session_scope() -> Iterator[Session]:
    """A short-lived session for scripts and background work."""
    get_engine()
    factory = sessionmaker(bind=_engine, expire_on_commit=False)
    s = factory()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()
