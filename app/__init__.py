"""Taraweeh Primer: tonight's taraweeh in 2 minutes."""

from flask import Flask


def create_app() -> Flask:
    app = Flask(__name__)

    @app.get("/")
    def home():
        return "Taraweeh Primer says hello."

    @app.get("/healthz")
    def healthz():
        return {"ok": True}

    return app
