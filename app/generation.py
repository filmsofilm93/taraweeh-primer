"""Primer generation: the queue, the caps and the worker.

Readers never start a generation. The only triggers are a lead saving a
mosque or a range (tonight's primer and tomorrow's are queued) and the
pre-generation script. The unique primer key stops duplicate runs.

Caps (build brief): 3 runs per mosque per day, 40 across the app per day,
and everything stops at 2,000 Qaf searches in a week.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from .models import Mosque, Primer

MAX_RUNS_PER_MOSQUE_PER_DAY = 3
MAX_RUNS_PER_DAY = 40


class CapReached(RuntimeError):
    """A daily generation cap or the weekly Qaf budget stops this run.

    ``reason`` is "mosque_day", "app_day" or "qaf_week".
    """

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def find_primer(session: Session, from_key: str, to_key: str, language: str) -> Primer | None:
    """The primer to show for a range and language, in any status, or None.

    Prefers the primer whose key matches the current translation, authors and
    stage versions. If there is none, returns the newest READY primer for the
    same range and language (an older night keeps the primer it was read with).
    """
    raise NotImplementedError


def enqueue_range(
    session: Session, from_key: str, to_key: str, *, mosque: Mosque | None = None
) -> list[Primer]:
    """Queue the primers of one range (every language) unless they exist already.

    Counts one run against the caps when anything new is queued; raises
    CapReached when a cap stops it. Returns the primers, new or existing.
    """
    raise NotImplementedError


def enqueue_for_mosque(session: Session, mosque: Mosque) -> list[Primer]:
    """Queue tonight's primer and tomorrow's for a mosque. Does nothing for the demo."""
    raise NotImplementedError


def retry_failed(session: Session, primer: Primer, *, mosque: Mosque | None = None) -> Primer:
    """Put a failed primer back in the queue (the lead's retry button)."""
    raise NotImplementedError


def run_pending(max_jobs: int | None = None) -> int:
    """Generate queued primers now, in this thread. Returns how many ran."""
    raise NotImplementedError


def start_worker(app) -> None:
    """Start the background worker thread once per process (no-op if running)."""
    raise NotImplementedError


def load_seeds(session: Session) -> int:
    """Upsert the pre-generated files in data/primers/ into the tables.

    Runs at startup. Keyed by primer key, so a restart or a second instance
    changes nothing. Returns how many primers were added or updated.
    """
    raise NotImplementedError
