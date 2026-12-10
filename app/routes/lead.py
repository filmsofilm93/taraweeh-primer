"""Home, creating a mosque, and the lead's pages behind the edit PIN."""

from __future__ import annotations

from flask import Blueprint

bp = Blueprint("lead", __name__)


@bp.get("/")
def home():
    return "Taraweeh Primer says hello."
