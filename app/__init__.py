"""Layali (formerly Taraweeh Primer): tonight's taraweeh in 2 minutes.

``create_app`` builds the app and runs the start-up steps:

1. create the tables;
2. import the stored Quran from ``data/qul/`` (a no-op once it is loaded);
3. upsert the pre-generated primers from ``data/primers/``;
4. make sure the demo mosque is there (``DEMO_PIN`` only opens its edit page);
5. start the background worker that writes queued primers.

In production several server processes start at the same moment on the same
database, sometimes a brand-new one. On Postgres the steps therefore run one
process at a time (an advisory lock): the first process does the work and the
others find it done. Every step is also safe on its own to run twice.

A step that fails is logged and the app still starts: pages then show what
is stored, and the next start tries again. Only the tables are essential.
"""

from __future__ import annotations

import logging
import secrets
import time
from contextlib import contextmanager
from typing import Callable, Iterator

from flask import Flask, request
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from . import db
from .config import get_settings

log = logging.getLogger(__name__)

#: Any number will do, as long as every process of this app uses the same one.
_STARTUP_LOCK = 7_210_126_001
#: How long a process waits for another one's start-up before going ahead anyway.
_LOCK_WAIT_SECONDS = 120.0
#: Tries at creating the tables (a database that has just been started may
#: refuse the first connection or two).
_TABLE_TRIES = 5

_SECRET_META_KEY = "session_secret"


@contextmanager
def _one_process_at_a_time(engine: Engine) -> Iterator[None]:
    """On Postgres, hold an advisory lock while the start-up steps run.

    The lock belongs to one database connection and Postgres frees it when
    that connection ends, so a process that dies mid-way cannot leave it
    held. If the lock cannot be had in time the steps run anyway: each one
    is safe to run twice, only slower. Other databases (SQLite on one
    machine) need no lock.
    """
    if engine.dialect.name != "postgresql":
        yield
        return
    connection = None
    held = False
    try:
        connection = engine.connect()
        deadline = time.monotonic() + _LOCK_WAIT_SECONDS
        while True:
            held = bool(
                connection.execute(
                    text("SELECT pg_try_advisory_lock(:key)"), {"key": _STARTUP_LOCK}
                ).scalar()
            )
            connection.commit()
            if held or time.monotonic() >= deadline:
                break
            time.sleep(0.25)
        if not held:
            log.warning("another process is still starting up: going ahead without waiting")
    except SQLAlchemyError:
        log.exception("could not take the start-up lock: starting without it")
    try:
        yield
    finally:
        if connection is not None:
            try:
                if held:
                    connection.execute(
                        text("SELECT pg_advisory_unlock(:key)"), {"key": _STARTUP_LOCK}
                    )
                    connection.commit()
            except SQLAlchemyError:
                connection.invalidate()  # closing the connection frees the lock too
            finally:
                connection.close()


def _create_tables() -> None:
    """Create the tables, trying again when the database is not answering yet.

    Without tables the app cannot serve a page, so the last failure is
    raised: the host then restarts the process, which is the right cure.
    """
    for attempt in range(1, _TABLE_TRIES + 1):
        try:
            db.create_all()
            return
        except SQLAlchemyError:
            if attempt == _TABLE_TRIES:
                raise
            log.warning("could not create the tables (try %d of %d)", attempt, _TABLE_TRIES)
            time.sleep(min(2.0 * attempt, 5.0))


def _shared_secret() -> str:
    """The cookie-signing secret to use when SECRET_KEY is not set.

    Each server process would otherwise invent its own, and a lead's session
    (and every form's CSRF token) would stop working whenever a request
    landed on another process or the app restarted. So one random secret is
    kept in the ``meta`` table and shared. Setting SECRET_KEY is still the
    better way: it keeps the secret out of the database.
    """
    from sqlalchemy.exc import IntegrityError

    from .models import Meta

    def stored() -> str | None:
        with db.session_scope() as s:
            record = s.get(Meta, _SECRET_META_KEY)
            value = record.value if record is not None else None
            return value if isinstance(value, str) and len(value) >= 32 else None

    try:
        secret = stored()
        if secret is None:
            try:
                with db.session_scope() as s:
                    s.merge(Meta(key=_SECRET_META_KEY, value=secrets.token_hex(32)))
            except IntegrityError:
                pass  # another process wrote one at the same moment: use that
            secret = stored()
        if secret:
            return secret
    except SQLAlchemyError:
        log.exception("could not read the shared session secret")
    log.warning("using a session secret that lasts only until this process restarts")
    return secrets.token_hex(32)


def _run_step(name: str, step: Callable, *args) -> None:
    """Run one start-up step in its own database session. A failure is logged, never raised."""
    try:
        with db.session_scope() as s:
            step(s, *args)
    except Exception:  # noqa: BLE001  (the app must start and serve what it has)
        log.exception("start-up step failed: %s. The app starts without it.", name)


def create_app(config: dict | None = None) -> Flask:
    """Build the app.

    ``config`` may set DATABASE_URL (tests use "sqlite:///:memory:"),
    SECRET_KEY, and the switches LOAD_QURAN, LOAD_SEEDS, LOAD_DEMO and
    START_WORKER. The switches are on by default (START_WORKER follows the
    environment variable of the same name) and all off under TESTING.
    """
    settings = get_settings()
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=settings.secret_key or None,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=settings.is_production,
        DATABASE_URL=None,
        LOAD_QURAN=True,
        LOAD_SEEDS=True,
        LOAD_DEMO=True,
        START_WORKER=settings.start_worker,
    )
    app.config.update(config or {})
    testing = bool(app.config.get("TESTING"))

    engine = db.init_engine(app.config["DATABASE_URL"])

    from . import demo, generation, i18n, moon, quran_store, security
    from .routes import credits, day, lead, listen, plan, progress, reader, recite, share_picture, words

    with _one_process_at_a_time(engine):
        _create_tables()
        if not app.config.get("SECRET_KEY"):
            if settings.is_production:
                log.warning("SECRET_KEY is not set: using a secret kept in the database instead")
            app.config["SECRET_KEY"] = _shared_secret()
        if not testing:
            # In this order: the seeds add word data and audio links to verse
            # rows, which the Quran import creates.
            if app.config["LOAD_QURAN"]:
                _run_step("import the Quran files", quran_store.load_local)
            if app.config["LOAD_SEEDS"]:
                _run_step("load the pre-generated primers", generation.load_seeds)
            if app.config["LOAD_DEMO"]:
                _run_step("set up the demo mosque", demo.ensure_demo)

    security.init_app(app)
    # Compressed pages and files, versioned style sheets and scripts kept by the
    # browser (Qasim, 13 Dec 2026: "the launch and refresh time ... is very slow").
    from . import speed

    speed.init_app(app)
    app.register_blueprint(lead.bp)
    app.register_blueprint(reader.bp)
    app.register_blueprint(recite.bp)
    app.register_blueprint(progress.bp)
    app.register_blueprint(share_picture.bp)
    app.register_blueprint(words.bp)
    app.register_blueprint(listen.bp)
    app.register_blueprint(plan.bp)
    app.register_blueprint(credits.bp)
    app.register_blueprint(day.bp)
    app.jinja_env.globals.update(t=i18n.t, languages=i18n.LANGUAGES, text_dir=i18n.text_dir)
    # The last ten nights glow wherever a night is shown (moon.is_last_ten).
    app.jinja_env.globals.update(last_ten=moon.is_last_ten, last_ten_odd=moon.is_last_ten_odd)
    # The language menu offers the Quran's second script when its file is listed.
    app.jinja_env.globals["quran_scripts"] = "text_indopak" in quran_store.script_columns()

    @app.get("/healthz")
    def healthz():
        """Says the app is up and which kind of database it is using, and nothing else about it."""
        kind = db.get_engine().dialect.name
        return {"ok": True, "database": kind if kind in ("sqlite", "postgresql") else "other"}

    @app.after_request
    def _not_for_search(response):
        """Mosque pages are shared by link, not found by search.

        The header asks search engines not to list them. It does not stop a
        chat app from fetching a pasted link to draw its preview, which a
        "Disallow" in robots.txt would for the apps that obey that file.
        """
        if request.path.startswith(("/m/", "/og/")):
            response.headers.setdefault("X-Robots-Tag", "noindex")
        return response

    @app.teardown_appcontext
    def _close_session(exc):
        db.session.remove()

    if app.config["START_WORKER"] and not testing:
        try:
            generation.start_worker(app)
        except Exception:  # noqa: BLE001  (pages still serve every stored primer)
            log.exception("the background worker did not start")

    return app
