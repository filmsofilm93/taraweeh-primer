"""Primer generation: the queue, the caps and the worker.

Readers never start a generation. The only triggers are a lead saving a
mosque or a range (tonight's primer and tomorrow's are queued) and the
pre-generation script. The unique primer key stops duplicate runs.

The queue is the ``primer`` table itself: a row is ``queued``, then
``generating``, then ``ready`` or ``failed``. One background thread per
process takes a job by an atomic status update, so several app processes
can run side by side without building the same primer twice. A primer left
``generating`` by a process that died goes back to ``queued`` after a while.

Caps (build brief): 3 runs per mosque per day, 40 across the app per day,
and everything that needs a search stops at 2,000 Qaf searches in a week.

A copy of the app whose Qaf or model key is not set cannot write a primer
at all. There a save or a retry queues nothing and counts no run
(``NotSetUp``): a primer queued anyway would fail the moment the worker took
it, and three of those would use up the mosque's day.

An idle worker is cheap on purpose. The production database is billed by
compute time and goes to sleep after five minutes with no query, so a look
at an empty queue is one read and no write, and the worker then sleeps for
a long time (``WORKER_QUIET_SECONDS``). A save in this process wakes it at
once.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import NamedTuple

from sqlalchemy import and_, case, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import db, versions
from .config import get_settings
from .models import EventLog, Meta, Mosque, Primer
from .pipeline import bundles
from .pipeline.build import build_language, find_current
from .pipeline.errors import PipelineError
from .pipeline.keys import current_primer_key, normal_range, pinned_author_set
from .providers import ProviderNotConfigured
from .providers.types import QafBudgetReached
from .sources import get_sources

log = logging.getLogger(__name__)

MAX_RUNS_PER_MOSQUE_PER_DAY = 3
MAX_RUNS_PER_DAY = 40
#: The local stop: Qaf allows 2,500 searches a week, the app stops at 2,000.
QAF_WEEKLY_STOP = 2000

#: "Per day" is counted over the last 24 hours, so a cap cannot be doubled
#: by saving just before and just after midnight.
CAP_WINDOW = timedelta(hours=24)
#: A primer still ``generating`` this long after its last sign of life was
#: left behind by a process that died; it goes back in the queue.
STALE_AFTER = timedelta(minutes=30)
#: How long the worker sleeps while something is unfinished that it cannot
#: take yet: a translation waiting for its English primer, or a primer another
#: process is making (which may have to be released as stale).
WORKER_IDLE_SECONDS = 60.0
#: How long it sleeps when nothing at all is queued or being made. Any query
#: wakes a sleeping production database for five more minutes, so this is
#: long. A save in this process wakes the worker at once (``_wake``); the
#: wait only bounds how long a primer queued by ANOTHER process, whose own
#: worker did not take it, can sit before this one looks.
WORKER_QUIET_SECONDS = 3600.0

#: EventLog scope of runs made by scripts/generate.py. They are recorded but
#: do not count against the app's daily cap, which guards live generation.
SCRIPT_SCOPE = "script"
APP_SCOPE = "app"  # a live run with no mosque named

SEEDS_META_KEY = "seeds_loaded"


class CapReached(RuntimeError):
    """A daily generation cap or the weekly Qaf budget stops this run.

    ``reason`` is "mosque_day", "app_day" or "qaf_week".
    """

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class NotSetUp(RuntimeError):
    """This copy of the app cannot write a new primer: Qaf or the model has no key.

    Raised in place of queueing. Nothing was queued and no run was counted.
    """


def _now() -> datetime:
    return datetime.now(timezone.utc)


# --------------------------------------------------------------------------
# Finding a primer


def find_primer(session: Session, from_key: str, to_key: str, language: str) -> Primer | None:
    """The primer to show for a range and language, in any status, or None.

    Prefers the primer whose key matches the current translation, authors and
    stage versions. If there is none, returns the newest READY primer for the
    same range and language (an older night keeps the primer it was read with).

    One refinement: while the current-key primer is still queued, generating
    or failed, a ready older primer of the same range and language is
    returned instead, so readers keep a primer during a regeneration.
    """
    try:
        start, end = normal_range(from_key, to_key)
    except ValueError:
        return None
    current = None
    try:
        current = find_current(session, start, end, language)
    except ValueError:  # no translation named for this language
        pass
    if current is not None and current.status == Primer.READY:
        return current
    older = session.scalar(
        select(Primer)
        .where(
            Primer.from_key == start,
            Primer.to_key == end,
            Primer.language == language,
            Primer.status == Primer.READY,
        )
        .order_by(Primer.created_at.desc(), Primer.id.desc())
        .limit(1)
    )
    return older or current


# --------------------------------------------------------------------------
# Caps


def _qaf_searches_this_week() -> int:
    """Real Qaf searches counted this week, or 0 when Qaf is not set up."""
    try:
        from .providers import get_qaf

        return int(get_qaf().searches_this_week())
    except Exception:  # noqa: BLE001 - an unset or unreachable Qaf must not block a save
        return 0


def qaf_budget_reached() -> bool:
    return _qaf_searches_this_week() >= QAF_WEEKLY_STOP


def runs_today(session: Session, scope: str | None = None) -> int:
    """Live generation runs in the last 24 hours: one mosque's, or the whole app's."""
    query = (
        select(func.count())
        .select_from(EventLog)
        .where(EventLog.kind == EventLog.GENERATION, EventLog.created_at >= _now() - CAP_WINDOW)
    )
    if scope is None:
        query = query.where(EventLog.scope != SCRIPT_SCOPE)
    else:
        query = query.where(EventLog.scope == scope)
    return int(session.scalar(query) or 0)


def check_caps(session: Session, mosque: Mosque | None = None) -> None:
    """Raise CapReached when one more live run is not allowed right now."""
    if qaf_budget_reached():
        raise CapReached("qaf_week")
    if mosque is not None and runs_today(session, mosque.slug) >= MAX_RUNS_PER_MOSQUE_PER_DAY:
        raise CapReached("mosque_day")
    if runs_today(session) >= MAX_RUNS_PER_DAY:
        raise CapReached("app_day")


def _count_run(session: Session, mosque: Mosque | None, trigger: str, ranges) -> None:
    session.add(
        EventLog(
            kind=EventLog.GENERATION,
            scope=mosque.slug if mosque is not None else APP_SCOPE,
            data={"trigger": trigger, "ranges": [f"{a}-{b}" for a, b in ranges]},
        )
    )


# --------------------------------------------------------------------------
# Queueing


def _new_row(from_key: str, to_key: str, language: str) -> Primer:
    sources = get_sources()
    return Primer(
        primer_key=current_primer_key(from_key, to_key, language, sources),
        from_key=from_key,
        to_key=to_key,
        language=language,
        translation_id=sources.translation_id(language),
        author_set=pinned_author_set(sources),
        stage_versions=versions.primer_stage_versions(language),
        status=Primer.QUEUED,
    )


def _enqueue(
    session: Session, ranges: list[tuple[str, str]], mosque: Mosque | None, trigger: str
) -> list[Primer]:
    """Queue the missing primers of some ranges as ONE run against the caps, and commit."""
    ranges = [normal_range(a, b) for a, b in ranges]
    wanted = [(a, b, lang) for a, b in ranges for lang in versions.LANGUAGES]
    missing = [w for w in wanted if find_current(session, *w) is None]
    if missing:
        if not can_write_primers():
            raise NotSetUp()
        check_caps(session, mosque)
        try:
            with session.begin_nested():
                session.add_all(_new_row(*w) for w in missing)
                _count_run(session, mosque, trigger, ranges)
        except IntegrityError:
            # Another process queued the same primer at the same moment: use its rows.
            log.info("primers of %s were queued by another process", ranges)
        session.commit()
        _wake.set()
    return [row for row in (find_current(session, *w) for w in wanted) if row is not None]


def enqueue_range(
    session: Session, from_key: str, to_key: str, *, mosque: Mosque | None = None
) -> list[Primer]:
    """Queue the primers of one range (every language) unless they exist already.

    Counts one run against the caps when anything new is queued; raises
    CapReached when a cap stops it, and NotSetUp (before anything is counted)
    when this copy of the app has no key to write a primer with. Returns the
    primers, new or existing. Commits the session when it queues something,
    so the worker sees the rows.
    """
    return _enqueue(session, [(from_key, to_key)], mosque, "range")


def enqueue_for_mosque(session: Session, mosque: Mosque) -> list[Primer]:
    """Queue tonight's primer and tomorrow's for a mosque. Does nothing for the demo.

    One save is one run against the caps, however many of the two ranges are
    new. Before the first night, when there is no "tonight" or "tomorrow"
    yet, night 1 is queued so the first evening has its primer. Raises
    CapReached or NotSetUp as ``enqueue_range`` does.
    """
    if mosque.is_demo:
        return []
    from . import schedule

    plan = schedule.get_schedule(session, mosque)
    nights = [n for n in (plan.tonight_night, plan.tomorrow_night) if n is not None]
    if not nights and plan.state == schedule.BEFORE and plan.night(1) is not None:
        nights = [plan.night(1)]
    if not nights:
        return []
    return _enqueue(session, [(n.from_key, n.to_key) for n in nights], mosque, "save")


def retry_failed(session: Session, primer: Primer, *, mosque: Mosque | None = None) -> Primer:
    """Put a failed primer back in the queue (the lead's retry button).

    The failed primers of the same range in the other languages go back with
    it, as one run against the caps, because a translation needs its English
    primer. Raises CapReached when a cap stops it, and NotSetUp (the primer
    stays failed, no run is counted) when this copy of the app has no key to
    write a primer with. A primer that is not failed is returned untouched.
    Commits the session.
    """
    if primer.status != Primer.FAILED:
        return primer
    if not can_write_primers():
        raise NotSetUp()
    current_key = current_primer_key(primer.from_key, primer.to_key, primer.language)
    if primer.primer_key != current_key:
        # Made under older sources or prompts: queue today's primers of the range instead.
        rows = _enqueue(session, [(primer.from_key, primer.to_key)], mosque, "retry")
        return next((r for r in rows if r.language == primer.language), primer)

    check_caps(session, mosque)
    # The other languages' failed primers of the range under today's keys. Not
    # matched by their stage string: an Arabic primer's carries a version of
    # its own (versions.LANGUAGE_VERSIONS), so it differs from the English one's.
    candidates = session.scalars(
        select(Primer).where(
            Primer.from_key == primer.from_key,
            Primer.to_key == primer.to_key,
            Primer.author_set == primer.author_set,
            Primer.status == Primer.FAILED,
        )
    ).all()
    siblings = [row for row in candidates if _is_current(row)]
    for row in {primer, *siblings}:
        row.status = Primer.QUEUED
        row.error = None
    _count_run(session, mosque, "retry", [(primer.from_key, primer.to_key)])
    session.commit()
    _wake.set()
    return primer


def _is_current(row: Primer) -> bool:
    """True when the row carries today's key for its range and language."""
    try:
        return row.primer_key == current_primer_key(row.from_key, row.to_key, row.language)
    except ValueError:  # its language names no translation today
        return False


# --------------------------------------------------------------------------
# Running the queue


def _providers():
    """The real Qaf client and model. Tests replace this function."""
    from .providers import get_llm, get_qaf

    return get_qaf(), get_llm()


def can_write_primers() -> bool:
    """Whether this copy of the app can write a new primer at all.

    It cannot while Qaf or the model has no key. The question is put the way
    the worker will put it: its first step for any primer, a translation
    included, is ``_providers()``, and that raises ``ProviderNotConfigured``
    when a key is missing. Asking is cheap and sends nothing: each client is
    built once, and building one reaches no service. Whether a key that is
    set also works is not known until it is used; a primer that fails for
    that reason fails as before.
    """
    try:
        _providers()
    except ProviderNotConfigured:
        return False
    return True


def _safe_error(exc: BaseException) -> str:
    """A short error line for the primer row, with any configured secret cut out."""
    text = f"{type(exc).__name__}: {exc}"
    settings = get_settings()
    for secret in (
        settings.qaf_api_key,
        settings.anthropic_api_key,
        settings.qf_client_secret,
        settings.qf_client_id,
    ):
        if secret:
            text = text.replace(secret, "[hidden]")
    return text[:500]


#: The same, for scripts that print an error.
safe_error = _safe_error


class QueueState(NamedTuple):
    """What one read of the queue found."""

    queued: int
    generating: int
    stale: int  # of those generating: left behind by a process that died


def queue_state(now: datetime | None = None) -> QueueState:
    """How many primers wait, are being made, and were left behind. One read, no write."""
    cutoff = (now or _now()) - STALE_AFTER

    def count(condition):
        return func.coalesce(func.sum(case((condition, 1), else_=0)), 0)

    generating = Primer.status == Primer.GENERATING
    with db.session_scope() as session:
        row = session.execute(
            select(
                count(Primer.status == Primer.QUEUED),
                count(generating),
                count(and_(generating, Primer.updated_at < cutoff)),
            ).where(Primer.status.in_((Primer.QUEUED, Primer.GENERATING)))
        ).one()
    return QueueState(*(int(value) for value in row))


def release_stale(now: datetime | None = None) -> int:
    """Put primers left ``generating`` by a dead process back in the queue."""
    cutoff = (now or _now()) - STALE_AFTER
    with db.session_scope() as session:
        result = session.execute(
            update(Primer)
            .where(Primer.status == Primer.GENERATING, Primer.updated_at < cutoff)
            .values(status=Primer.QUEUED, updated_at=_now())
        )
        return int(result.rowcount or 0)


def _set_status(primer_id: int, status: str, error: str | None = None) -> bool:
    """Move a primer this process is generating to its end state."""
    with db.session_scope() as session:
        result = session.execute(
            update(Primer)
            .where(Primer.id == primer_id, Primer.status == Primer.GENERATING)
            .values(status=status, error=error, updated_at=_now())
        )
        return result.rowcount == 1


def _fail_queue(error: str) -> int:
    """Fail what is waiting for a search (the weekly Qaf stop), so pages stop saying "preparing".

    An English primer is made from searches, so every queued one fails. A
    translation needs none: one whose English primer is ready stays queued
    and the worker carries on with it. So does one whose English primer
    another process is making right now, which that process will settle.
    Returns how many primers were failed.
    """
    failed = 0
    with db.session_scope() as session:
        rows = session.execute(
            select(Primer.id, Primer.from_key, Primer.to_key, Primer.language)
            .where(Primer.status == Primer.QUEUED)
        ).all()
        for row in rows:
            if row.language != versions.SOURCE_LANGUAGE:
                try:
                    english = find_current(
                        session, row.from_key, row.to_key, versions.SOURCE_LANGUAGE
                    )
                except ValueError:
                    english = None
                if english is not None and english.status in (Primer.READY, Primer.GENERATING):
                    continue
            result = session.execute(
                update(Primer)
                .where(Primer.id == row.id, Primer.status == Primer.QUEUED)
                .values(status=Primer.FAILED, error=error, updated_at=_now())
            )
            failed += int(result.rowcount or 0)
    return failed


def _claim_next() -> tuple[int, str, str, str] | None:
    """Take one job: ``(id, from_key, to_key, language)``, or None when nothing can run.

    English primers go first, oldest first. A translation waits until its
    English primer is ready, and fails with it. The claim itself is one
    UPDATE that only succeeds while the row is still queued, so two
    processes can never take the same job.
    """
    with db.session_scope() as session:
        rows = session.execute(
            select(Primer.id, Primer.primer_key, Primer.from_key, Primer.to_key, Primer.language)
            .where(Primer.status == Primer.QUEUED)
            .order_by(Primer.created_at, Primer.id)
        ).all()
        rows.sort(key=lambda row: row.language != versions.SOURCE_LANGUAGE)
        for row in rows:
            verdict = None
            try:
                outdated = row.primer_key != current_primer_key(
                    row.from_key, row.to_key, row.language
                )
            except ValueError:
                outdated = True
            if outdated:
                verdict = "queued under older sources or prompts; save the range again"
            elif row.language != versions.SOURCE_LANGUAGE:
                english = find_current(session, row.from_key, row.to_key, versions.SOURCE_LANGUAGE)
                if english is None or english.status == Primer.FAILED:
                    verdict = "the English primer of this range failed"
                elif english.status != Primer.READY:
                    continue  # its English primer is still being made
            claimed = session.execute(
                update(Primer)
                .where(Primer.id == row.id, Primer.status == Primer.QUEUED)
                .values(
                    status=Primer.FAILED if verdict else Primer.GENERATING,
                    error=verdict,
                    updated_at=_now(),
                )
            )
            session.commit()
            if claimed.rowcount == 1 and not verdict:
                return row.id, row.from_key, row.to_key, row.language
    return None


def _run_job(primer_id: int, from_key: str, to_key: str, language: str) -> None:
    """Build one claimed primer and move it to ready or failed. Never raises."""

    def heartbeat(stage: str) -> None:
        with db.session_scope() as session:
            session.execute(
                update(Primer)
                .where(Primer.id == primer_id, Primer.status == Primer.GENERATING)
                .values(updated_at=_now())
            )

    try:
        qaf, llm = _providers()
        with db.session_scope() as session:
            build_language(
                session, from_key, to_key, language, qaf=qaf, llm=llm, progress=heartbeat
            )
    except QafBudgetReached:
        log.warning("the weekly Qaf stop was reached: primers that need a search stop")
        _set_status(primer_id, Primer.FAILED, "qaf_week")
        _fail_queue("qaf_week")
    except PipelineError as exc:
        log.warning("primer %s-%s %s failed: %s", from_key, to_key, language, exc)
        _set_status(primer_id, Primer.FAILED, _safe_error(exc))
    except Exception as exc:  # noqa: BLE001 - the worker must outlive any one primer
        log.exception("primer %s-%s %s failed", from_key, to_key, language)
        _set_status(primer_id, Primer.FAILED, _safe_error(exc))


def run_pass(max_jobs: int | None = None) -> tuple[int, bool]:
    """One look at the queue: ``(how many primers ran, whether anything is unfinished)``.

    The look is one read. Nothing is written unless a primer has to be
    released as stale or there is something queued to take. "Unfinished"
    means a primer is still queued or being made somewhere, so the queue is
    worth another look soon.

    After the weekly Qaf stop the pass carries on: what needed a search has
    been failed, and the translations left in the queue need none.
    """
    state = queue_state()
    if state.stale:
        release_stale()
    if not (state.queued or state.stale):
        return 0, state.generating > 0
    ran = 0
    while max_jobs is None or ran < max_jobs:
        job = _claim_next()
        if job is None:
            break
        ran += 1
        _run_job(*job)
    return ran, True


def run_pending(max_jobs: int | None = None) -> int:
    """Generate queued primers now, in this thread. Returns how many ran."""
    return run_pass(max_jobs)[0]


# --------------------------------------------------------------------------
# The worker

_worker: threading.Thread | None = None
_worker_lock = threading.Lock()
_wake = threading.Event()
_stop = threading.Event()


def _work() -> None:
    while not _stop.is_set():
        try:
            ran, unfinished = run_pass(max_jobs=1)
        except Exception:  # noqa: BLE001 - keep the thread alive (the database may be away)
            log.exception("the generation worker hit an error")
            ran, unfinished = 0, True
        if not ran:
            # Nothing could be taken. A save in this process ends the wait at once.
            _wake.wait(WORKER_IDLE_SECONDS if unfinished else WORKER_QUIET_SECONDS)
            _wake.clear()


def start_worker(app) -> None:
    """Start the background worker thread once per process (no-op if running)."""
    global _worker
    with _worker_lock:
        if _worker is not None and _worker.is_alive():
            return
        _stop.clear()
        _worker = threading.Thread(target=_work, name="primer-worker", daemon=True)
        _worker.start()


def stop_worker(timeout: float = 5.0) -> None:
    """Ask the worker thread to finish (tests, and a clean shutdown)."""
    global _worker
    with _worker_lock:
        worker, _worker = _worker, None
    if worker is not None:
        _stop.set()
        _wake.set()
        worker.join(timeout)


# --------------------------------------------------------------------------
# Seeds


def load_seeds(session: Session) -> int:
    """Upsert the pre-generated files in data/primers/ into the tables.

    Runs at startup. Keyed by primer key, so a restart or a second instance
    changes nothing. Returns how many primers were added or updated.

    Each file's hash is remembered in ``meta``, so a restart with nothing
    new costs two small queries. A file that cannot be used is skipped with
    a warning and never stops the app from starting.
    """
    files = sorted(bundles.PRIMERS_DIR.glob("*.json"))
    if not files:
        return 0
    record = session.get(Meta, SEEDS_META_KEY)
    loaded: dict = dict(record.value) if record is not None and isinstance(record.value, dict) else {}
    ready = set(session.scalars(select(Primer.primer_key).where(Primer.status == Primer.READY)))

    changed = 0
    seen = dict(loaded)
    for path in files:
        try:
            raw = path.read_bytes()
        except OSError as exc:
            log.warning("seed %s could not be read: %s", path.name, exc)
            continue
        digest = hashlib.sha256(raw).hexdigest()
        known = loaded.get(path.name) or {}
        if known.get("sha") == digest and known.get("key") in ready:
            continue
        try:
            bundle = json.loads(raw.decode("utf-8"))
            with session.begin_nested():
                if bundles.import_bundle(session, bundle):
                    changed += 1
            if bundles.verses_present(session, bundle):
                seen[path.name] = {"sha": digest, "key": bundle["primer"]["primer_key"]}
            else:
                # The verse rows are not there yet, so the bundle's word data and
                # audio links were not stored. Not remembered: read again next start.
                log.info("seed %s will be read again once the verses are stored", path.name)
        except IntegrityError:
            log.info("seed %s is being loaded by another instance", path.name)
        except (ValueError, KeyError, TypeError) as exc:
            log.warning("seed %s was skipped: %s", path.name, exc)

    if seen != loaded:
        try:
            with session.begin_nested():
                if record is None:
                    session.add(Meta(key=SEEDS_META_KEY, value=seen))
                else:
                    record.value = seen
        except IntegrityError:
            log.info("the seed record was written by another instance")
    return changed
