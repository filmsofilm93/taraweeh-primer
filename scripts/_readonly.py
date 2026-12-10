"""Opening a database to read it, for scripts and dry runs that must write nothing.

A report, a check or a ``--dry-run`` may not leave anything behind: no new
database file, no new table, no row. SQLite creates a missing file the
moment it is opened, and ``db.create_all()`` creates tables, so those
scripts open the database through this module instead:

    url = readonly_url()          # None: there is no database yet
    if url is not None:
        db.init_engine(url)       # a write through this engine is refused by SQLite

A local SQLite file is opened in SQLite's own read-only mode, so a write is
an error and not a habit to be trusted. Any other database (Postgres in
production) is opened as usual; the scripts that use this only read.
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.pool import NullPool

ROOT = Path(__file__).resolve().parent.parent


def sqlite_readonly_url(path: str | Path) -> str:
    """The SQLAlchemy URL that opens one SQLite file read-only (it must exist)."""
    return f"sqlite:///file:{Path(path).resolve()}?mode=ro&uri=true"


def configured_file() -> Path | None:
    """The local SQLite file the settings name, or None when they name another kind of database.

    Nothing is created: not the file, and not the ``instance`` folder.
    """
    from app.config import get_settings

    url = get_settings().database_url
    if not url:
        return ROOT / "instance" / "primer.db"
    parsed = make_url(url)
    if not parsed.drivername.startswith("sqlite"):
        return None
    name = parsed.database or ""
    if name in ("", ":memory:") or name.startswith("file:"):
        return None
    return Path(name)


def readonly_url() -> str | None:
    """How to open the database the settings name without changing it; None when there is none yet."""
    from app import db
    from app.config import get_settings

    path = configured_file()
    if path is None:
        return db.normalize_url(get_settings().database_url)
    return sqlite_readonly_url(path) if path.exists() else None


def open_file(path: str | Path) -> Engine:
    """A read-only engine on one SQLite file. Raises FileNotFoundError when it is not there."""
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"there is no database file at {path}")
    return create_engine(
        sqlite_readonly_url(path), future=True, poolclass=NullPool,
        connect_args={"check_same_thread": False},
    )


def tables(engine: Engine) -> set[str]:
    """The names of the tables a database holds (an empty set for a brand-new one)."""
    return set(inspect(engine).get_table_names())
