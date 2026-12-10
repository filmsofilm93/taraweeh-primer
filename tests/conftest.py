"""Shared test fixtures. Tests use an in-memory database and never call an outside service."""

from __future__ import annotations

import pytest

from app import create_app, db


@pytest.fixture()
def app():
    app = create_app({"TESTING": True, "DATABASE_URL": "sqlite:///:memory:", "SECRET_KEY": "test"})
    yield app
    db.session.remove()


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def session(app):
    """A database session bound to the test app's in-memory database."""
    yield db.session
    db.session.rollback()
    db.session.remove()
