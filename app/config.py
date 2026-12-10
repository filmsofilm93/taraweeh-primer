"""Settings, read once from the environment (and from a local .env file).

Secrets never live in the code. Locally they sit in a git-ignored ".env";
in production they sit in the host's secrets store.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"

DEFAULT_MODEL = "claude-sonnet-5-5"
#: No host puts more proxies than this in front of an app; a larger number is a typing mistake.
MAX_PROXY_HOPS = 5


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def _flag(name: str, default: bool = True) -> bool:
    """A switch from the environment: "0", "false", "no" and "off" turn it off."""
    raw = _env(name).lower()
    if not raw:
        return default
    return raw not in ("0", "false", "no", "off")


def _count(name: str, most: int) -> int | None:
    """A small whole number from the environment (0 to ``most``), or None when it is not set."""
    try:
        return min(max(int(_env(name)), 0), most)
    except ValueError:
        return None


def _qf_env(raw: str) -> str:
    """Accept "production", "prelive" and "pre-live"; default to production."""
    value = raw.lower().replace("-", "").replace("_", "")
    return "prelive" if value == "prelive" else "production"


@dataclass(frozen=True)
class Settings:
    qf_client_id: str
    qf_client_secret: str
    qf_env: str  # "production" or "prelive"
    qaf_api_key: str
    anthropic_api_key: str
    llm_model: str
    database_url: str  # empty means the local SQLite file
    secret_key: str
    base_url: str  # public address, no trailing slash
    report_email: str
    setup_code: str
    #: The demo mosque's edit PIN. Empty means there is no demo mosque.
    demo_pin: str = ""
    #: Whether this process runs the background worker that writes primers.
    start_worker: bool = True
    #: TRUSTED_PROXY_HOPS as it was set, or None when it was not (see ``proxy_hops``).
    trusted_proxy_hops: int | None = None
    data_dir: Path = DATA_DIR
    cache_dir: Path = DATA_DIR / "cache"

    @property
    def is_production(self) -> bool:
        return self.base_url.startswith("https://")

    @property
    def proxy_hops(self) -> int:
        """How many proxies in front of the app are trusted to report a visitor's address.

        The wrong-PIN lock counts against that address (``app/security.py``).
        TRUSTED_PROXY_HOPS sets the number. When it is not set: 1 at a public
        https address (the host's proxy ends the https connection, so there
        is at least one), 0 on a developer's machine.
        """
        if self.trusted_proxy_hops is not None:
            return self.trusted_proxy_hops
        return 1 if self.is_production else 0


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    load_dotenv(ROOT / ".env")
    return Settings(
        qf_client_id=_env("QF_CLIENT_ID"),
        qf_client_secret=_env("QF_CLIENT_SECRET"),
        qf_env=_qf_env(_env("QF_ENV", "production")),
        qaf_api_key=_env("QAF_API_KEY"),
        # PRIMER_ANTHROPIC_API_KEY wins, so a hosted coding session's own key
        # is never used by accident.
        anthropic_api_key=_env("PRIMER_ANTHROPIC_API_KEY") or _env("ANTHROPIC_API_KEY"),
        llm_model=_env("LLM_MODEL", DEFAULT_MODEL),
        database_url=_env("DATABASE_URL"),
        secret_key=_env("SECRET_KEY"),
        base_url=_env("BASE_URL", "http://localhost:5000").rstrip("/"),
        report_email=_env("REPORT_EMAIL"),
        setup_code=_env("SETUP_CODE"),
        demo_pin=_env("DEMO_PIN"),
        start_worker=_flag("START_WORKER"),
        trusted_proxy_hops=_count("TRUSTED_PROXY_HOPS", MAX_PROXY_HOPS),
    )


def reset_settings() -> None:
    """Forget the cached settings (tests use this after changing the environment)."""
    get_settings.cache_clear()
