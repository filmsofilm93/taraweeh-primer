"""Outside services, each behind one module so it can be swapped.

- quran.py: Quran Foundation API (fills what the QUL files lack: see app/quran_store.py)
- qaf.py:   Qaf, the classical-books library
- llm.py:   Anthropic, the model

The shapes they exchange with the rest of the app are in types.py.

The rest of the app asks for a client here:

    from app.providers import get_qaf, get_llm, get_quran_provider

Each client is built once, from ``get_settings()``, the first time it is
asked for. A missing key raises ``ProviderNotConfigured`` at that moment (a
plain sentence that names the setting, never a key), not when the app starts.
Tests call ``set_providers(...)`` to put fakes in and ``reset_providers()``
to clear them. While pytest runs, a client built here without a stand-in
sends nothing and reads no cache: it behaves like a service that cannot be
reached, so no test can spend a Qaf search or a model call by accident.
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime

from .types import LLM, QafClient, QuranProvider

log = logging.getLogger(__name__)

__all__ = [
    "ProviderNotConfigured",
    "get_quran_provider",
    "get_qaf",
    "get_qaf_offline",
    "get_llm",
    "set_providers",
    "reset_providers",
    "set_cache_enabled",
    "log_event",
    "count_events",
]


class ProviderNotConfigured(RuntimeError):
    """An outside service has no key in the settings, so it cannot be used."""


_lock = threading.Lock()
_instances: dict[str, object] = {}
_cache_enabled = True


def set_cache_enabled(enabled: bool) -> None:
    """Turn the disk cache of API and model answers on or off for clients built after this."""
    global _cache_enabled
    _cache_enabled = bool(enabled)
    reset_providers()


def _disk_cache():
    from ..config import get_settings
    from .http import DiskCache, tests_running

    # While tests run, a client built here neither reads the developer's
    # cache folder nor reaches the network (see http.tests_running).
    return DiskCache(get_settings().cache_dir, enabled=_cache_enabled and not tests_running())


def get_quran_provider() -> QuranProvider:
    """The Quran Foundation API client. Raises ProviderNotConfigured without credentials."""
    with _lock:
        if "quran" not in _instances:
            from ..config import get_settings
            from .quran import QuranFoundationProvider

            settings = get_settings()
            if not (settings.qf_client_id and settings.qf_client_secret):
                raise ProviderNotConfigured(
                    "The Quran Foundation API is not set up: QF_CLIENT_ID and QF_CLIENT_SECRET are missing."
                )
            _instances["quran"] = QuranFoundationProvider(
                client_id=settings.qf_client_id,
                client_secret=settings.qf_client_secret,
                env=settings.qf_env,
                cache=_disk_cache(),
            )
        return _instances["quran"]  # type: ignore[return-value]


def get_qaf() -> QafClient:
    """The Qaf client. Raises ProviderNotConfigured without a key."""
    with _lock:
        if "qaf" not in _instances:
            from ..config import get_settings
            from .qaf import QafApiClient

            settings = get_settings()
            if not settings.qaf_api_key:
                raise ProviderNotConfigured("Qaf is not set up: QAF_API_KEY is missing.")
            _instances["qaf"] = QafApiClient(api_key=settings.qaf_api_key, cache=_disk_cache())
        return _instances["qaf"]  # type: ignore[return-value]


def get_qaf_offline() -> QafClient:
    """A Qaf client for dry runs: saved answers only, nothing sent, and no key needed."""
    from .qaf import offline_client

    return offline_client(_disk_cache())


def get_llm() -> LLM:
    """The model client. Raises ProviderNotConfigured without a key."""
    with _lock:
        if "llm" not in _instances:
            from ..config import get_settings
            from .llm import AnthropicLLM

            settings = get_settings()
            if not settings.anthropic_api_key:
                raise ProviderNotConfigured(
                    "The model is not set up: ANTHROPIC_API_KEY (or PRIMER_ANTHROPIC_API_KEY) is missing."
                )
            _instances["llm"] = AnthropicLLM(
                api_key=settings.anthropic_api_key,
                model=settings.llm_model,
                cache=_disk_cache(),
            )
        return _instances["llm"]  # type: ignore[return-value]


def set_providers(
    *,
    quran: QuranProvider | None = None,
    qaf: QafClient | None = None,
    llm: LLM | None = None,
) -> None:
    """Put ready-made clients in place (tests use this for fakes)."""
    with _lock:
        for name, instance in (("quran", quran), ("qaf", qaf), ("llm", llm)):
            if instance is not None:
                _instances[name] = instance


def reset_providers() -> None:
    """Forget every built client, so the next ``get_*`` builds a fresh one."""
    with _lock:
        _instances.clear()


# --------------------------------------------------------------------------
# Event rows (Qaf searches, model calls)


def log_event(kind: str, scope: str, data: dict) -> bool:
    """Write one ``event_log`` row in its own short session.

    Works from a request, a script or the worker thread. Returns False
    instead of raising when the row cannot be written: counting a call must
    never break the call that was just paid for.
    """
    from .. import db
    from ..models import EventLog

    try:
        with db.session_scope() as session:
            session.add(EventLog(kind=kind, scope=scope, data=data))
        return True
    except Exception as exc:  # noqa: BLE001 - any database trouble is the same to the caller
        log.warning("could not write a %s event (%s)", kind, type(exc).__name__)
        return False


def count_events(kind: str, since: datetime, scope: str | None = None) -> int:
    """How many ``event_log`` rows of a kind were written at or after ``since``."""
    from sqlalchemy import func, select

    from .. import db
    from ..models import EventLog

    query = select(func.count()).select_from(EventLog).where(
        EventLog.kind == kind, EventLog.created_at >= since
    )
    if scope is not None:
        query = query.where(EventLog.scope == scope)
    with db.session_scope() as session:
        return int(session.execute(query).scalar_one())
