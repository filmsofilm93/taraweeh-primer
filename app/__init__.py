"""Taraweeh Primer: tonight's taraweeh in 2 minutes."""

from __future__ import annotations

import logging
import secrets

from flask import Flask

from . import db
from .config import get_settings

log = logging.getLogger(__name__)


def _when_built(step, *args):
    """Run a start-up step, skipping it while that part of the app is still a stub."""
    try:
        return step(*args)
    except NotImplementedError:
        log.info("start-up step %s is not built yet", getattr(step, "__name__", step))
        return None


def create_app(config: dict | None = None) -> Flask:
    """Build the app.

    ``config`` may set DATABASE_URL (tests use "sqlite:///:memory:"),
    LOAD_QURAN, LOAD_SEEDS and START_WORKER (all on by default, off under
    TESTING).
    """
    settings = get_settings()
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=settings.secret_key or secrets.token_hex(32),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=settings.is_production,
        DATABASE_URL=None,
        LOAD_QURAN=True,
        LOAD_SEEDS=True,
        START_WORKER=True,
    )
    app.config.update(config or {})
    if not settings.secret_key and settings.is_production:
        log.warning("SECRET_KEY is not set: lead sessions will end whenever the app restarts")

    db.init_engine(app.config["DATABASE_URL"])
    db.create_all()

    from . import generation, i18n, quran_store, security
    from .routes import lead, reader

    _when_built(security.init_app, app)
    app.register_blueprint(lead.bp)
    app.register_blueprint(reader.bp)
    app.jinja_env.globals.update(t=i18n.t, languages=i18n.LANGUAGES, text_dir=i18n.text_dir)

    @app.get("/healthz")
    def healthz():
        return {"ok": True}

    @app.teardown_appcontext
    def _close_session(exc):
        db.session.remove()

    testing = bool(app.config.get("TESTING"))
    if app.config["LOAD_QURAN"] and not testing:
        with db.session_scope() as s:
            _when_built(quran_store.load_local, s)
    if app.config["LOAD_SEEDS"] and not testing:
        with db.session_scope() as s:
            _when_built(generation.load_seeds, s)
    if app.config["START_WORKER"] and not testing:
        _when_built(generation.start_worker, app)

    return app
