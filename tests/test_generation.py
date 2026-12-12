"""The generation queue, its caps, the worker and the seed bundles. No network."""

from __future__ import annotations

import hashlib
import json
import shutil
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select, update
from sqlalchemy.orm import Session

from app import db, generation, nights, schedule, versions
from app.config import reset_settings
from app import providers
from app.generation import CapReached, NotSetUp
from app.models import Chapter, EventLog, Meta, Mosque, Passage, Primer, Verse
from app.pipeline import build_range, bundles, current_primer_key
from app.providers import ProviderNotConfigured
from app.providers.types import QafBudgetReached
from tests.helpers_pipeline import en_and_ur_only  # noqa: F401 - a fixture
from tests.helpers_pipeline import (
    FROM_KEY,
    TO_KEY,
    FakeLLM,
    FakeQaf,
    dictionary_passage,
    entry_on,
    good_outline,
    main_passage,
    seed_verses,
)


#: Written for English and Urdu; Arabic beside them: tests/test_arabic_pipeline.py.
pytestmark = pytest.mark.usefixtures("en_and_ur_only")

#: The real function, kept before the fixture below puts stand-ins in its place.
REAL_PROVIDERS = generation._providers
KEY_SETTINGS = ("QAF_API_KEY", "PRIMER_ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY", "QF_CLIENT_ID", "QF_CLIENT_SECRET")


@pytest.fixture(autouse=True)
def no_outside_calls(monkeypatch):
    """Generation tests never reach Qaf, the model or the Quran API."""
    monkeypatch.setattr(generation, "_qaf_searches_this_week", lambda: 0)
    monkeypatch.setattr("app.quran_store.ensure_range", lambda session, a, b: [])
    fakes = {"qaf": FakeQaf(), "llm": FakeLLM()}
    monkeypatch.setattr(generation, "_providers", lambda: (fakes["qaf"], fakes["llm"]))
    return fakes


def make_mosque(session, slug="test-masjid", **fields) -> Mosque:
    mosque = Mosque(
        slug=slug, name="[mosque name]", timezone="America/Edmonton", pin_hash="[hash]",
        preset="juz", first_night=date(2026, 12, 1), **fields,
    )
    session.add(mosque)
    session.commit()
    return mosque


def statuses(session) -> dict[str, str]:
    session.expire_all()
    return {f"{p.from_key}-{p.to_key}|{p.language}": p.status for p in session.scalars(select(Primer))}


def runs(session) -> list[EventLog]:
    return list(session.scalars(select(EventLog).where(EventLog.kind == EventLog.GENERATION)))


# -- queueing -----------------------------------------------------------------


def test_enqueue_range_queues_every_language_once(session):
    primers = generation.enqueue_range(session, FROM_KEY, TO_KEY)
    assert [(p.language, p.status) for p in primers] == [("en", "queued"), ("ur", "queued")]
    assert primers[0].primer_key == current_primer_key(FROM_KEY, TO_KEY, "en")
    assert primers[0].stage_versions == versions.stage_versions_string()
    assert len(runs(session)) == 1

    again = generation.enqueue_range(session, FROM_KEY, TO_KEY)
    assert [p.id for p in again] == [p.id for p in primers]
    assert len(runs(session)) == 1  # nothing new, so no run is counted
    assert len(session.scalars(select(Primer)).all()) == 2


def test_enqueue_range_refuses_a_range_that_is_not_real(session):
    with pytest.raises(ValueError):
        generation.enqueue_range(session, "2:5", "1:1")
    with pytest.raises(ValueError):
        generation.enqueue_range(session, "1:1", "1:99")


def _schedule(mosque, tonight: int, state: str = schedule.ACTIVE) -> schedule.Schedule:
    return schedule.Schedule(
        mosque_id=mosque.id, tonight=tonight, state=state,
        nights=tuple(nights.compute_nights("juz", {}, {})),
    )


def test_enqueue_for_mosque_queues_tonight_and_tomorrow_as_one_run(session, monkeypatch):
    mosque = make_mosque(session)
    monkeypatch.setattr(schedule, "get_schedule", lambda s, m, now_utc=None: _schedule(m, 3))
    primers = generation.enqueue_for_mosque(session, mosque)
    all_nights = nights.compute_nights("juz", {}, {})
    wanted = {(n.from_key, n.to_key) for n in all_nights[2:4]}
    assert {(p.from_key, p.to_key) for p in primers} == wanted
    assert sorted(p.language for p in primers) == ["en", "en", "ur", "ur"]
    events = runs(session)
    assert len(events) == 1 and events[0].scope == "test-masjid"


def test_enqueue_for_mosque_does_nothing_for_the_demo(session, monkeypatch):
    demo = make_mosque(session, slug="demo", fixed_night=8)
    monkeypatch.setattr(schedule, "get_schedule", lambda *a, **k: pytest.fail("not needed"))
    assert generation.enqueue_for_mosque(session, demo) == []
    assert session.scalars(select(Primer)).all() == [] and runs(session) == []


def test_before_the_first_night_night_one_is_queued(session, monkeypatch):
    mosque = make_mosque(session)
    monkeypatch.setattr(
        schedule, "get_schedule", lambda s, m, now_utc=None: _schedule(m, -5, schedule.BEFORE)
    )
    primers = generation.enqueue_for_mosque(session, mosque)
    assert {(p.from_key, p.to_key) for p in primers} == {("1:1", "2:141")}


def test_after_the_khatm_nothing_is_queued(session, monkeypatch):
    mosque = make_mosque(session)
    monkeypatch.setattr(
        schedule, "get_schedule", lambda s, m, now_utc=None: _schedule(m, 31, schedule.COMPLETE)
    )
    assert generation.enqueue_for_mosque(session, mosque) == []


def test_enqueue_for_mosque_with_the_real_schedule(session):
    mosque = make_mosque(session)
    try:
        mosque.first_night = schedule.taraweeh_date(mosque)
        session.commit()
        primers = generation.enqueue_for_mosque(session, mosque)
    except NotImplementedError:
        pytest.skip("the schedule module is not built yet")
    assert {(p.from_key, p.to_key) for p in primers} == {("1:1", "2:141"), ("2:142", "2:252")}


# -- caps ---------------------------------------------------------------------


def _ranges(count: int) -> list[tuple[str, str]]:
    return [(f"2:{n}", f"2:{n}") for n in range(1, count + 1)]


def test_a_mosque_gets_three_runs_a_day(session):
    mosque = make_mosque(session)
    other = make_mosque(session, slug="other-masjid")
    for a, b in _ranges(3):
        generation.enqueue_range(session, a, b, mosque=mosque)
    with pytest.raises(CapReached) as stopped:
        generation.enqueue_range(session, "2:10", "2:10", mosque=mosque)
    assert stopped.value.reason == "mosque_day"
    assert session.scalar(select(Primer).where(Primer.from_key == "2:10")) is None
    # A range that already exists costs nothing, and another mosque is not affected.
    assert len(generation.enqueue_range(session, "2:1", "2:1", mosque=mosque)) == 2
    assert len(generation.enqueue_range(session, "2:10", "2:10", mosque=other)) == 2


def test_runs_older_than_a_day_do_not_count(session):
    mosque = make_mosque(session)
    for a, b in _ranges(3):
        generation.enqueue_range(session, a, b, mosque=mosque)
    session.execute(
        update(EventLog).values(created_at=datetime.now(timezone.utc) - timedelta(hours=25))
    )
    session.commit()
    assert len(generation.enqueue_range(session, "2:10", "2:10", mosque=mosque)) == 2


def test_the_app_gets_forty_runs_a_day(session):
    for n in range(generation.MAX_RUNS_PER_DAY):
        session.add(EventLog(kind=EventLog.GENERATION, scope=f"masjid-{n}", data={}))
    # Runs by the pre-generation script are recorded but never count against the cap.
    for _ in range(5):
        session.add(EventLog(kind=EventLog.GENERATION, scope=generation.SCRIPT_SCOPE, data={}))
    session.commit()
    assert generation.runs_today(session) == 40
    with pytest.raises(CapReached) as stopped:
        generation.enqueue_range(session, FROM_KEY, TO_KEY, mosque=make_mosque(session))
    assert stopped.value.reason == "app_day"


def test_the_weekly_qaf_stop_blocks_new_runs(session, monkeypatch):
    monkeypatch.setattr(generation, "_qaf_searches_this_week", lambda: 2000)
    with pytest.raises(CapReached) as stopped:
        generation.enqueue_range(session, FROM_KEY, TO_KEY)
    assert stopped.value.reason == "qaf_week"
    monkeypatch.setattr(generation, "_qaf_searches_this_week", lambda: 1999)
    assert len(generation.enqueue_range(session, FROM_KEY, TO_KEY)) == 2


# -- a copy of the app with no service keys --------------------------------------


def _no_keys():
    raise ProviderNotConfigured("[a service is not set up]")


def test_without_service_keys_nothing_is_queued_and_no_run_is_counted(session, monkeypatch, no_outside_calls):
    mosque = make_mosque(session)
    mosque.first_night = schedule.taraweeh_date(mosque)
    session.commit()
    monkeypatch.setattr(generation, "_providers", _no_keys)
    assert not generation.can_write_primers()

    # More tries than the mosque has runs in a day: each is refused the same way.
    for _ in range(generation.MAX_RUNS_PER_MOSQUE_PER_DAY + 2):
        with pytest.raises(NotSetUp):
            generation.enqueue_for_mosque(session, mosque)
        with pytest.raises(NotSetUp):
            generation.enqueue_range(session, FROM_KEY, TO_KEY, mosque=mosque)
    assert statuses(session) == {} and runs(session) == []
    assert generation.runs_today(session, mosque.slug) == 0
    assert generation.run_pending() == 0  # and so the worker has nothing to fail

    # The keys arrive: the day's three runs are all still there.
    monkeypatch.setattr(generation, "_providers", lambda: (no_outside_calls["qaf"], no_outside_calls["llm"]))
    assert generation.can_write_primers()
    assert len(generation.enqueue_for_mosque(session, mosque)) == 4  # two nights, two languages
    assert len(runs(session)) == 1
    for a, b in _ranges(2):
        generation.enqueue_range(session, a, b, mosque=mosque)
    with pytest.raises(CapReached):
        generation.enqueue_range(session, "2:10", "2:10", mosque=mosque)


def test_without_service_keys_a_range_that_is_already_written_is_still_found(session, monkeypatch):
    primers = generation.enqueue_range(session, FROM_KEY, TO_KEY)
    monkeypatch.setattr(generation, "_providers", _no_keys)
    # Nothing new would be queued, so there is nothing to refuse.
    assert [p.id for p in generation.enqueue_range(session, FROM_KEY, TO_KEY)] == [p.id for p in primers]
    assert len(runs(session)) == 1


def test_without_service_keys_try_again_leaves_the_primer_failed_and_counts_nothing(session, monkeypatch):
    mosque = make_mosque(session)
    english, urdu = generation.enqueue_range(session, FROM_KEY, TO_KEY, mosque=mosque)
    for row in (english, urdu):
        row.status, row.error = Primer.FAILED, "[why it failed]"
    session.commit()
    monkeypatch.setattr(generation, "_providers", _no_keys)

    for _ in range(generation.MAX_RUNS_PER_MOSQUE_PER_DAY + 2):
        for row in (english, urdu):
            with pytest.raises(NotSetUp):
                generation.retry_failed(session, row, mosque=mosque)
    assert set(statuses(session).values()) == {"failed"}
    assert {p.error for p in session.scalars(select(Primer))} == {"[why it failed]"}
    assert len(runs(session)) == 1  # the save that queued them, and nothing since

    # A primer made under older prompts goes the other way round (it is queued
    # afresh), and is refused just the same.
    english.primer_key = "[an older key]"
    session.commit()
    with pytest.raises(NotSetUp):
        generation.retry_failed(session, english, mosque=mosque)
    assert len(runs(session)) == 1
    # A primer that did not fail is handed back as it is, keys or no keys.
    urdu.status = Primer.READY
    session.commit()
    assert generation.retry_failed(session, urdu, mosque=mosque) is urdu


@pytest.mark.parametrize(
    "qaf_key, model_key, able",
    [
        ("", "", False),
        ("", "[a made-up model key]", False),  # Qaf alone is missing
        ("[a made-up Qaf key]", "", False),  # the model alone is missing
        ("[a made-up Qaf key]", "[a made-up model key]", True),
    ],
)
def test_the_app_can_write_primers_only_with_both_the_qaf_key_and_the_model_key(
    monkeypatch, qaf_key, model_key, able
):
    """The question is the worker's own first step, asked of the real settings."""
    monkeypatch.setattr(generation, "_providers", REAL_PROVIDERS)
    try:
        for name in KEY_SETTINGS:  # set to empty: a deleted variable would be refilled from .env
            monkeypatch.setenv(name, "")
        monkeypatch.setenv("QAF_API_KEY", qaf_key)
        monkeypatch.setenv("PRIMER_ANTHROPIC_API_KEY", model_key)
        reset_settings()
        providers.reset_providers()
        assert generation.can_write_primers() is able
        assert generation.can_write_primers() is able  # asked twice, answered the same
    finally:
        monkeypatch.undo()
        reset_settings()
        providers.reset_providers()


def test_a_fault_that_is_not_a_missing_key_is_not_taken_for_one(monkeypatch):
    def broken():
        raise RuntimeError("[something else is wrong]")

    monkeypatch.setattr(generation, "_providers", broken)
    with pytest.raises(RuntimeError):
        generation.can_write_primers()


# -- running the queue --------------------------------------------------------


def test_run_pending_builds_english_then_its_translation(session, no_outside_calls):
    seed_verses(session)
    generation.enqueue_range(session, FROM_KEY, TO_KEY)
    assert generation.run_pending() == 2
    assert statuses(session) == {"1:1-2:5|en": "ready", "1:1-2:5|ur": "ready"}
    kinds = [c["kind"] for c in no_outside_calls["llm"].calls]
    assert kinds[0] == "outline" and kinds.index("strings") > kinds.index("outline")
    assert generation.run_pending() == 0
    english = generation.find_primer(session, FROM_KEY, TO_KEY, "en")
    assert english.content["lesson"]["passage_id"] == main_passage().id


def test_max_jobs_limits_one_pass(session):
    seed_verses(session)
    generation.enqueue_range(session, FROM_KEY, TO_KEY)
    assert generation.run_pending(max_jobs=1) == 1
    assert statuses(session) == {"1:1-2:5|en": "ready", "1:1-2:5|ur": "queued"}


def test_a_job_is_claimed_once(session):
    generation.enqueue_range(session, FROM_KEY, TO_KEY)
    first = generation._claim_next()
    assert first[1:] == (FROM_KEY, TO_KEY, "en")
    # The English primer is being made, so its translation waits; nothing else can be taken.
    assert generation._claim_next() is None
    assert statuses(session) == {"1:1-2:5|en": "generating", "1:1-2:5|ur": "queued"}


def test_a_failed_outline_fails_the_primer_and_its_translation(session, no_outside_calls):
    seed_verses(session)
    bad = good_outline()
    bad["themes"][1]["from_key"] = "1:7"
    no_outside_calls["llm"] = FakeLLM(outline=[bad])
    generation.enqueue_range(session, FROM_KEY, TO_KEY)
    assert generation.run_pending() == 1
    assert statuses(session) == {"1:1-2:5|en": "failed", "1:1-2:5|ur": "failed"}
    english = generation.find_primer(session, FROM_KEY, TO_KEY, "en")
    assert "overlaps" in english.error and english.content is None


def test_a_primer_with_no_stored_verses_fails_cleanly(session):
    generation.enqueue_range(session, FROM_KEY, TO_KEY)
    generation.run_pending()
    english = generation.find_primer(session, FROM_KEY, TO_KEY, "en")
    assert english.status == "failed" and "0 of the 12 verses" in english.error


def test_retry_puts_failed_primers_back_as_one_run(session, no_outside_calls):
    seed_verses(session)
    mosque = make_mosque(session)
    bad = good_outline()
    bad["themes"][1]["from_key"] = "1:7"
    no_outside_calls["llm"] = FakeLLM(outline=[bad])
    generation.enqueue_range(session, FROM_KEY, TO_KEY, mosque=mosque)
    generation.run_pending()
    assert set(statuses(session).values()) == {"failed"}

    urdu = generation.find_primer(session, FROM_KEY, TO_KEY, "ur")
    assert generation.retry_failed(session, urdu, mosque=mosque).status == "queued"
    assert set(statuses(session).values()) == {"queued"}  # its English primer went back too
    assert len(runs(session)) == 2
    english = generation.find_primer(session, FROM_KEY, TO_KEY, "en")
    generation.retry_failed(session, english, mosque=mosque)  # already queued: nothing to do
    assert len(runs(session)) == 2

    no_outside_calls["llm"] = FakeLLM()
    assert generation.run_pending() == 2
    assert set(statuses(session).values()) == {"ready"}


def test_retry_respects_the_caps(session, monkeypatch):
    mosque = make_mosque(session)
    generation.enqueue_range(session, FROM_KEY, TO_KEY, mosque=mosque)
    generation.run_pending()  # fails: no verses stored
    for _ in range(2):
        session.add(EventLog(kind=EventLog.GENERATION, scope=mosque.slug, data={}))
    session.commit()
    english = generation.find_primer(session, FROM_KEY, TO_KEY, "en")
    with pytest.raises(CapReached) as stopped:
        generation.retry_failed(session, english, mosque=mosque)
    assert stopped.value.reason == "mosque_day"
    assert english.status == "failed"


def test_the_weekly_qaf_stop_fails_everything_waiting(session, no_outside_calls):
    seed_verses(session)
    seed_verses(session, "2:6", "2:7")
    no_outside_calls["qaf"] = FakeQaf(error=QafBudgetReached("2,000 searches this week"))
    generation.enqueue_range(session, FROM_KEY, TO_KEY)
    generation.enqueue_range(session, "2:6", "2:7")
    assert generation.run_pending() == 1  # the first job hits the stop; the rest never run
    assert set(statuses(session).values()) == {"failed"}
    assert generation.find_primer(session, "2:6", "2:7", "en").error == "qaf_week"


def test_the_weekly_qaf_stop_leaves_a_translation_whose_english_primer_is_ready(session, no_outside_calls):
    seed_verses(session)
    seed_verses(session, "2:6", "2:8")
    generation.enqueue_range(session, FROM_KEY, TO_KEY)
    assert generation.run_pending(max_jobs=1) == 1
    assert statuses(session) == {"1:1-2:5|en": "ready", "1:1-2:5|ur": "queued"}

    # From here every search is refused: the week's allowance is used up.
    stopped = FakeQaf(error=QafBudgetReached("2,000 searches this week"))
    outline = good_outline()
    for theme, key in zip(outline["themes"], ["2:6", "2:7", "2:8"]):
        theme["from_key"] = theme["to_key"] = key
    for item, key in zip(outline["listen_for"], ["2:6", "2:7"]):
        item["verse_key"] = key
    no_outside_calls.update(qaf=stopped, llm=FakeLLM(outline=[outline]))
    generation.enqueue_range(session, "2:6", "2:8")
    # The new English primer goes first and hits the stop; the waiting translation is still made.
    assert generation.run_pending() == 2
    assert statuses(session) == {
        "1:1-2:5|en": "ready", "1:1-2:5|ur": "ready", "2:6-2:8|en": "failed", "2:6-2:8|ur": "failed",
    }
    assert generation.find_primer(session, "2:6", "2:8", "en").error == "qaf_week"
    assert generation.find_primer(session, "2:6", "2:8", "ur").error == "qaf_week"
    assert generation.find_primer(session, FROM_KEY, TO_KEY, "ur").error is None
    # Every search of this part of the test was refused, so the translation used none.
    assert stopped.searches and len(stopped.searches) == 1
    assert generation.run_pass() == (0, False)


def _queued(session, from_key: str, english: str | None) -> None:
    """A queued Urdu primer of a one-verse range, with its English primer in the given status."""
    for language, status in (("en", english), ("ur", Primer.QUEUED)):
        if status is not None:
            session.add(Primer(
                primer_key=current_primer_key(from_key, from_key, language), from_key=from_key,
                to_key=from_key, language=language, translation_id=1, status=status,
            ))
    session.commit()


def test_the_weekly_qaf_stop_fails_only_what_needs_a_search(session):
    _queued(session, "2:1", Primer.READY)
    _queued(session, "2:2", Primer.GENERATING)  # another process is making it, and will settle it
    _queued(session, "2:3", Primer.QUEUED)
    _queued(session, "2:4", Primer.FAILED)
    _queued(session, "2:5", None)
    assert generation._fail_queue("qaf_week") == 4
    assert statuses(session) == {
        "2:1-2:1|en": "ready", "2:1-2:1|ur": "queued",
        "2:2-2:2|en": "generating", "2:2-2:2|ur": "queued",
        "2:3-2:3|en": "failed", "2:3-2:3|ur": "failed",
        "2:4-2:4|en": "failed", "2:4-2:4|ur": "failed",
        "2:5-2:5|ur": "failed",
    }
    assert generation.find_primer(session, "2:3", "2:3", "ur").error == "qaf_week"


def test_a_primer_left_generating_by_a_dead_process_is_released(session):
    seed_verses(session)
    generation.enqueue_range(session, FROM_KEY, TO_KEY)
    generation._claim_next()
    assert generation.release_stale() == 0  # still fresh
    assert generation.queue_state() == (1, 1, 0)  # one queued, one being made, none left behind
    long_ago = datetime.now(timezone.utc) - generation.STALE_AFTER - timedelta(minutes=1)
    session.execute(update(Primer).where(Primer.language == "en").values(updated_at=long_ago))
    session.commit()
    assert generation.queue_state() == (1, 1, 1)
    assert generation.release_stale() == 1
    assert statuses(session)["1:1-2:5|en"] == "queued"
    assert generation.run_pending() == 2  # run_pending releases stale jobs by itself too
    assert set(statuses(session).values()) == {"ready"}


def test_one_pass_releases_a_stale_job_and_builds_it(session):
    seed_verses(session)
    generation.enqueue_range(session, FROM_KEY, TO_KEY)
    generation._claim_next()
    long_ago = datetime.now(timezone.utc) - generation.STALE_AFTER - timedelta(minutes=1)
    session.execute(update(Primer).where(Primer.language == "en").values(updated_at=long_ago))
    session.commit()
    assert generation.run_pass(max_jobs=1) == (1, True)
    assert statuses(session) == {"1:1-2:5|en": "ready", "1:1-2:5|ur": "queued"}


# -- an idle worker costs the database almost nothing -------------------------


def _statements(run):
    """What a call returns, and every SQL statement it sent to the database."""
    from sqlalchemy import event

    sent: list[str] = []

    def record(conn, cursor, statement, parameters, context, executemany):
        sent.append(statement.strip().upper())

    engine = db.get_engine()
    event.listen(engine, "before_cursor_execute", record)
    try:
        result = run()
    finally:
        event.remove(engine, "before_cursor_execute", record)
    return result, sent


def test_a_look_at_an_idle_queue_is_one_read_and_no_write(session):
    result, sent = _statements(lambda: generation.run_pass(max_jobs=1))
    assert result == (0, False)
    assert len(sent) == 1 and sent[0].startswith("SELECT")

    # Finished primers, ready or failed, change nothing.
    _row(session)
    _row(session, "ur", status=Primer.FAILED)
    result, sent = _statements(lambda: generation.run_pass(max_jobs=1))
    assert result == (0, False)
    assert len(sent) == 1 and sent[0].startswith("SELECT")


def test_work_another_process_is_doing_costs_reads_only(session):
    generation.enqueue_range(session, FROM_KEY, TO_KEY)
    generation._claim_next()  # as another process would: English is being made, Urdu waits for it
    result, sent = _statements(lambda: generation.run_pass(max_jobs=1))
    assert result == (0, True)  # unfinished: worth another look soon
    assert sent and all(statement.startswith("SELECT") for statement in sent)

    session.execute(update(Primer).where(Primer.language == "ur").values(status=Primer.FAILED))
    session.commit()
    result, sent = _statements(lambda: generation.run_pass(max_jobs=1))
    assert result == (0, True)  # the English primer may yet have to be released as stale
    assert len(sent) == 1 and sent[0].startswith("SELECT")


def test_the_worker_waits_a_minute_for_unfinished_work_and_much_longer_for_none(monkeypatch):
    looks = iter([(0, True), (1, True), (0, False), RuntimeError("the database is away")])
    waits: list[float] = []

    def run_pass(max_jobs=None):
        look = next(looks)
        if isinstance(look, Exception):
            raise look
        return look

    class Wake:
        def wait(self, seconds):
            waits.append(seconds)
            if len(waits) == 3:
                generation._stop.set()

        def clear(self):
            pass

    monkeypatch.setattr(generation, "run_pass", run_pass)
    monkeypatch.setattr(generation, "_wake", Wake())
    generation._stop.clear()
    try:
        generation._work()
    finally:
        generation._stop.clear()
    # No wait after a primer was built; a short one while something is unfinished
    # or the database could not be read; a long one when there is nothing at all.
    assert waits == [
        generation.WORKER_IDLE_SECONDS, generation.WORKER_QUIET_SECONDS, generation.WORKER_IDLE_SECONDS,
    ]
    # The database sleeps after five minutes without a query: the long wait must let it.
    assert generation.WORKER_IDLE_SECONDS >= 60 and generation.WORKER_QUIET_SECONDS >= 6 * 300


def test_a_save_wakes_the_worker_at_once(session):
    generation._wake.clear()
    generation.enqueue_range(session, FROM_KEY, TO_KEY)
    assert generation._wake.is_set()
    generation._wake.clear()


def test_an_error_line_never_carries_a_secret(monkeypatch):
    class Settings:
        qaf_api_key = "qaf-secret-value"
        anthropic_api_key = "model-secret-value"
        qf_client_secret = ""
        qf_client_id = "client-id-value"

    monkeypatch.setattr(generation, "get_settings", lambda: Settings)
    line = generation._safe_error(RuntimeError("401 for key qaf-secret-value / model-secret-value"))
    assert "secret" not in line and line.count("[hidden]") == 2


def test_the_worker_starts_once_per_process(monkeypatch):
    calls = []
    monkeypatch.setattr(generation, "run_pass", lambda max_jobs=None: calls.append(1) or (0, True))
    monkeypatch.setattr(generation, "WORKER_IDLE_SECONDS", 0.01)
    try:
        generation.start_worker(None)
        first = generation._worker
        generation.start_worker(None)
        assert generation._worker is first and first.is_alive() and first.daemon
    finally:
        generation.stop_worker()
    assert not first.is_alive() and calls


# -- finding a primer ---------------------------------------------------------


def _row(session, language="en", status=Primer.READY, key=None, days_old=0, content=None) -> Primer:
    row = Primer(
        primer_key=key or current_primer_key(FROM_KEY, TO_KEY, language),
        from_key=FROM_KEY, to_key=TO_KEY, language=language, translation_id=1,
        status=status, content=content or {"summary": key or "current"},
        created_at=datetime.now(timezone.utc) - timedelta(days=days_old),
    )
    session.add(row)
    session.commit()
    return row


def test_find_primer_prefers_the_current_key(session):
    _row(session, key="older-key", days_old=2)
    current = _row(session)
    assert generation.find_primer(session, FROM_KEY, TO_KEY, "en").id == current.id
    assert generation.find_primer(session, FROM_KEY, TO_KEY, "ur") is None
    assert generation.find_primer(session, "1:1", "1:7", "en") is None
    assert generation.find_primer(session, "not", "a range", "en") is None


def test_find_primer_falls_back_to_the_newest_ready_one(session):
    _row(session, key="oldest-key", days_old=5)
    newer = _row(session, key="newer-key", days_old=1)
    _row(session, key="failed-key", status=Primer.FAILED)
    assert generation.find_primer(session, FROM_KEY, TO_KEY, "en").id == newer.id


def test_find_primer_keeps_an_older_ready_primer_while_the_new_one_is_made(session):
    older = _row(session, key="older-key", days_old=1)
    queued = _row(session, status=Primer.QUEUED)
    assert generation.find_primer(session, FROM_KEY, TO_KEY, "en").id == older.id
    session.delete(older)
    session.commit()
    assert generation.find_primer(session, FROM_KEY, TO_KEY, "en").id == queued.id  # any status


# -- seed bundles -------------------------------------------------------------


@pytest.fixture()
def seed_files(session, tmp_path, monkeypatch):
    """Build one range with the fakes, write its bundles, then empty the tables again."""
    seed_verses(session)
    verse = session.get(Verse, "1:5")
    verse.text_uthmani, verse.audio_url = "[uthmani 1:5]", "https://audio.example/1-5.mp3"
    session.add(Chapter(number=1, name_arabic="[name 1]", name_simple="[surah 1]",
                        meanings={"en": "[meaning]"}, revelation_place="makkah", verses_count=7))
    session.commit()
    primers = build_range(session, FROM_KEY, TO_KEY, qaf=FakeQaf(), llm=FakeLLM(), fetch=False)
    monkeypatch.setattr(bundles, "PRIMERS_DIR", tmp_path)
    paths = [bundles.write_bundle(session, primers[lang]) for lang in ("en", "ur")]
    contents = {lang: primers[lang].content for lang in ("en", "ur")}

    for model in (Primer, Passage, Chapter):
        for row in session.scalars(select(model)):
            session.delete(row)
    verse.text_uthmani, verse.audio_url = "", None
    for row in session.scalars(select(Verse)):
        row.words = None
    session.commit()
    return paths, contents


def _counts(session) -> dict:
    session.expire_all()
    return {
        "primers": [(p.primer_key, p.status, json.dumps(p.content, sort_keys=True))
                    for p in session.scalars(select(Primer).order_by(Primer.id))],
        "passages": [(p.passage_id, p.text) for p in session.scalars(select(Passage))],
        "chapters": [c.number for c in session.scalars(select(Chapter))],
        "words": sum(1 for v in session.scalars(select(Verse)) if v.words),
    }


def test_bundles_are_named_by_range_and_language(seed_files):
    paths, _ = seed_files
    assert [p.name for p in paths] == ["1-1_2-5.en.json", "1-1_2-5.ur.json"]
    bundle = json.loads(paths[0].read_text(encoding="utf-8"))
    assert set(bundle) == {"format", "primer", "passages", "verses", "chapters"}
    assert bundle["primer"]["primer_key"] == current_primer_key(FROM_KEY, TO_KEY, "en")
    # Every quoted passage travels with the primer: the tafsir passage, the
    # dictionary's entry and the two occasion entries.
    carried = {p["passage_id"]: p for p in bundle["passages"]}
    assert set(carried) == {
        main_passage().id, dictionary_passage().id, entry_on("1:5").id, entry_on("2:2").id,
    }
    assert carried[main_passage().id]["neighbours"]["before"] and carried[main_passage().id]["sentences"]
    # Only the verses the pages show are carried: listen-for verses, du'as, the
    # word's verse, and the verses the quiz questions cite.
    assert [v["verse_key"] for v in bundle["verses"]] == ["1:2", "1:5", "1:6", "2:2", "2:4", "2:5"]
    assert bundle["verses"][1]["text_uthmani"] == "[uthmani 1:5]" and bundle["verses"][1]["words"]
    assert [c["number"] for c in bundle["chapters"]] == [1]


def test_load_seeds_fills_a_fresh_database(session, seed_files):
    _, contents = seed_files
    assert generation.load_seeds(session) == 2
    session.commit()
    for language in ("en", "ur"):
        primer = generation.find_primer(session, FROM_KEY, TO_KEY, language)
        assert primer.status == Primer.READY and primer.content == contents[language]
    passage = session.get(Passage, main_passage().id)
    assert passage.text == main_passage().text and len(passage.neighbours["after"]) == 2
    verse = session.get(Verse, "1:5")
    assert verse.text_uthmani == "[uthmani 1:5]" and verse.audio_url.endswith("1-5.mp3") and verse.words
    assert session.get(Verse, "1:1").words is None  # not shown by this primer, so not carried
    assert session.get(Chapter, 1).name_simple == "[surah 1]"


def test_load_seeds_twice_changes_nothing(session, seed_files):
    assert generation.load_seeds(session) == 2
    session.commit()
    before = _counts(session)
    record = session.get(Meta, generation.SEEDS_META_KEY).value
    assert generation.load_seeds(session) == 0
    session.commit()
    assert _counts(session) == before
    assert session.get(Meta, generation.SEEDS_META_KEY).value == record
    assert len(before["primers"]) == 2 and len(before["passages"]) == 4


def test_load_seeds_never_replaces_what_a_verse_already_has(session, seed_files):
    verse = session.get(Verse, "1:5")
    verse.text_uthmani, verse.audio_url = "[already stored]", "https://audio.example/kept.mp3"
    session.commit()
    generation.load_seeds(session)
    session.commit()
    session.expire_all()
    verse = session.get(Verse, "1:5")
    assert verse.text_uthmani == "[already stored]" and verse.audio_url.endswith("kept.mp3")
    assert verse.words  # what was missing is still filled


def test_load_seeds_replaces_a_failed_primer_and_reloads_a_changed_file(session, seed_files):
    paths, contents = seed_files
    key = current_primer_key(FROM_KEY, TO_KEY, "en")
    session.add(Primer(primer_key=key, from_key=FROM_KEY, to_key=TO_KEY, language="en",
                       translation_id=1, status=Primer.FAILED, error="[an earlier failure]"))
    session.commit()
    assert generation.load_seeds(session) == 2
    session.commit()
    primer = generation.find_primer(session, FROM_KEY, TO_KEY, "en")
    assert primer.status == Primer.READY and primer.error is None

    bundle = json.loads(paths[0].read_text(encoding="utf-8"))
    bundle["primer"]["content"]["themes"][0]["title"] = "[a corrected title]"
    paths[0].write_text(json.dumps(bundle, ensure_ascii=False), encoding="utf-8")
    assert generation.load_seeds(session) == 1
    session.commit()
    session.expire_all()
    primer = generation.find_primer(session, FROM_KEY, TO_KEY, "en")
    assert primer.content["themes"][0]["title"] == "[a corrected title]"


def test_a_broken_seed_file_is_skipped_and_the_rest_load(session, seed_files, tmp_path):
    paths, _ = seed_files
    (tmp_path / "0-broken.en.json").write_text("{not json", encoding="utf-8")
    bundle = json.loads(paths[1].read_text(encoding="utf-8"))
    bundle["primer"]["content"]["lesson"]["sentences"] = [98, 99]  # no such sentences
    paths[1].write_text(json.dumps(bundle, ensure_ascii=False), encoding="utf-8")
    assert generation.load_seeds(session) == 1
    session.commit()
    assert generation.find_primer(session, FROM_KEY, TO_KEY, "en").status == Primer.READY
    assert generation.find_primer(session, FROM_KEY, TO_KEY, "ur") is None


def _with_book(bundle: dict, kind: str, book_id: str) -> tuple[dict, str]:
    """The bundle with the passage of its first quote of one kind filed under another book."""
    from app.pipeline import checks

    quote = next(q for found, q, _ in checks.iter_quotes(bundle["primer"]["content"]) if found == kind)
    for passage in bundle["passages"]:
        if passage["passage_id"] == quote["passage_id"]:
            passage["book_id"] = book_id
    return bundle, quote["passage_id"]


@pytest.mark.parametrize("kind", ["lesson", "deeper", "word", "occasion"])
def test_a_bundle_that_quotes_a_book_not_pinned_for_that_purpose_is_refused(session, seed_files, kind):
    from app.pipeline import checks

    paths, _ = seed_files
    pinned = checks.pinned_books()
    # A book pinned for another purpose is no better than a book pinned for nothing.
    elsewhere = next(iter(pinned["word" if kind != "word" else "lesson"]))
    for book_id in ("99999999-not-a-pinned-book", "", elsewhere):
        bundle, passage_id = _with_book(json.loads(paths[0].read_text(encoding="utf-8")), kind, book_id)
        with pytest.raises(ValueError, match="quotes a book that is not pinned"):
            with session.begin_nested():
                bundles.import_bundle(session, bundle)
        assert session.scalars(select(Primer)).all() == []
        assert session.get(Passage, passage_id) is None  # nothing of the refused bundle stays

    # At start-up such a file is skipped with a warning, and the other files still load.
    bundle, _ = _with_book(json.loads(paths[0].read_text(encoding="utf-8")), kind, "99999999-not-a-pinned-book")
    paths[0].write_text(json.dumps(bundle, ensure_ascii=False), encoding="utf-8")
    assert generation.load_seeds(session) == 1
    session.commit()
    assert [p.language for p in session.scalars(select(Primer))] == ["ur"]


def test_a_bundle_is_checked_against_the_passage_as_it_is_stored(session, seed_files):
    # The table already holds the lesson's passage under another book. A stored passage
    # is never rewritten, so the bundle's own copy of it does not make the quote pinned.
    paths, _ = seed_files
    bundle = json.loads(paths[0].read_text(encoding="utf-8"))
    lesson = bundle["primer"]["content"]["lesson"]
    raw = next(p for p in bundle["passages"] if p["passage_id"] == lesson["passage_id"])
    session.add(Passage(**{**raw, "book_id": "99999999-not-a-pinned-book"}))
    session.commit()
    with pytest.raises(ValueError, match="quotes a book that is not pinned"):
        with session.begin_nested():
            bundles.import_bundle(session, bundle)


def test_every_shipped_bundle_imports_into_an_empty_database(session):
    # The files in data/primers/ are real stored output. Each must pass the last check
    # and the pinned-book check, or the published app starts without that night.
    files = bundles.read_bundles()
    assert len(files) == len(list(bundles.PRIMERS_DIR.glob("*.json")))  # every file is readable
    for path, bundle in files:
        assert bundles.import_bundle(session, bundle) is True, path.name
    session.commit()
    rows = session.scalars(select(Primer)).all()
    assert len(rows) == len(files) and all(row.status == Primer.READY for row in rows)
    assert {(row.from_key, row.to_key, row.language) for row in rows} == {
        (b["primer"]["from_key"], b["primer"]["to_key"], b["primer"]["language"]) for _, b in files
    }


def test_a_seed_loaded_before_the_verses_is_read_again_later(session, seed_files):
    # No verse rows yet (the QUL import has not run): the primers load, but the
    # bundle's word data has nowhere to go, so the file is not marked as done.
    from app.models import VerseTranslation

    for model in (VerseTranslation, Verse):
        for row in session.scalars(select(model)):
            session.delete(row)
    session.commit()
    assert generation.load_seeds(session) == 2
    session.commit()
    assert session.get(Meta, generation.SEEDS_META_KEY) is None

    seed_verses(session, words=False)
    assert session.get(Verse, "1:5").words is None
    generation.load_seeds(session)
    session.commit()
    assert session.get(Verse, "1:5").words
    assert len(session.get(Meta, generation.SEEDS_META_KEY).value) == 2


def test_load_seeds_with_no_files_does_nothing(session, tmp_path, monkeypatch):
    monkeypatch.setattr(bundles, "PRIMERS_DIR", tmp_path / "none")
    assert generation.load_seeds(session) == 0


# -- the review list and the flag report ---------------------------------------


def test_the_review_list_holds_each_hidden_quote_with_its_arabic_and_translations(seed_files, monkeypatch):
    from app import approvals, quotes
    from app.pipeline import review

    paths, contents = seed_files
    found = [json.loads(path.read_text(encoding="utf-8")) for path in paths]
    monkeypatch.setattr(approvals, "APPROVED_FILE", paths[0].parent / "approved.txt")
    approvals.reset_approvals()
    try:
        text = review.review_markdown(found, {(FROM_KEY, TO_KEY): 1})
        english = contents["en"]
        hidden = [o["id"] for o in english["occasions"]] + [english["word"]["id"]]
        assert sorted(hidden) == sorted(english["report"]["needs_approval"])
        for quote_id in hidden:
            assert text.count(f"- ID: `{quote_id}`") == 1
        assert f"## Night 1: {FROM_KEY} to {TO_KEY}" in text
        assert text.count("waiting for approval (hidden)") == len(hidden)

        # The Arabic is the stored passage's own sentences, and both translations are there.
        occasion = english["occasions"][0]
        passage = entry_on(occasion["verse_key"])
        sliced = quotes.slice_quote(quotes.split_sentences(passage.text), occasion["sentences"])
        assert "\n".join(f"> {line}" for line in sliced.display.splitlines()) in text
        assert occasion["quote_translation"] in text
        assert contents["ur"]["occasions"][0]["quote_translation"] in text
        assert passage.url in text

        # Once Qasim approves an id, the list says so and the flag report stops listing it.
        (paths[0].parent / "approved.txt").write_text(hidden[0] + "\n", encoding="utf-8")
        approvals.reset_approvals()
        text = review.review_markdown(found, {(FROM_KEY, TO_KEY): 1})
        assert text.count("- Status: approved") == 1
        assert f"- waiting for approval: `{hidden[0]}`" not in text
        assert f"- waiting for approval: `{hidden[1]}`" in text
    finally:
        approvals.reset_approvals()


def test_the_flag_report_names_what_was_dropped_and_why(seed_files):
    from app.pipeline import review

    paths, _ = seed_files
    found = [json.loads(path.read_text(encoding="utf-8")) for path in paths]
    report = found[0]["primer"]["content"]["report"]
    report["dropped"] = [{"stage": "lesson", "item": "2:2", "reason": "[a reason]", "passage_id": "p-1"}]
    report["failed_checks"] = [{"stage": "outline", "item": "outline", "attempt": 1, "problems": ["[a problem]"]}]
    report["term_hits"] = [{"stage": "lesson", "item": "2:2", "passage_id": "p-1", "sentences": [1],
                            "terms": ["chain:1"]}]
    text = review.flag_report(found, {(FROM_KEY, TO_KEY): 1})
    assert "- dropped (lesson, 2:2): [a reason] [passage p-1]" in text
    assert "- failed check (outline, outline, try 1): [a problem]" in text
    assert "- term filter (lesson, 2:2): sentences [1] of passage p-1 contain: " in text
    assert "Qaf searches asked for: " in text
    assert review.flag_report([]) == "No primers have been generated yet."


# -- what one fresh build costs --------------------------------------------------


def test_a_fresh_build_is_priced_from_each_stages_fullest_run_not_a_cached_rebuild():
    from types import SimpleNamespace as Row

    from app.pipeline import costs

    start = datetime(2026, 12, 10, tzinfo=timezone.utc)

    def call(minute, stage, tokens):
        return Row(scope=stage, created_at=start + timedelta(minutes=minute), data={
            "label": "1:1-2:5|en", "model": "claude-sonnet-5-5", "input_tokens": tokens, "output_tokens": 0,
        })

    def built(minute):
        return Row(kind=costs.BUILT_EVENT, created_at=start + timedelta(minutes=minute),
                   data={"label": "1:1-2:5|en"})

    calls = [
        call(1, "outline", 1000), call(2, "lesson", 500), call(3, "lesson", 500),  # the first build
        call(11, "lesson", 100),  # a rebuild: one new call, everything else came from the cache
    ]
    fresh = costs.fresh_builds(calls, costs.build_ends([built(5), built(15)]))
    stages = fresh[("1:1-2:5", "en")]
    assert stages["outline"].calls == 1 and stages["lesson"].calls == 2
    assert stages["lesson"].input_tokens == 1000


# -- the scripts: a dry run writes nothing, a report only reads ----------------


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _files(folder: Path) -> dict[str, str]:
    """Every file under a folder with the hash of its bytes."""
    return {str(p.relative_to(folder)): _digest(p) for p in sorted(folder.rglob("*")) if p.is_file()}


@pytest.fixture()
def script_env(tmp_path, monkeypatch):
    """Run a script against a database file of the test's own, with no key in the settings.

    Returns a function: give it a file name and it points DATABASE_URL at
    that file in the test's folder (the file is not created).
    """
    for name in ("QAF_API_KEY", "PRIMER_ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY", "QF_CLIENT_ID", "QF_CLIENT_SECRET"):
        monkeypatch.setenv(name, "")

    def use(name: str) -> Path:
        path = tmp_path / name
        monkeypatch.setenv("DATABASE_URL", f"sqlite:///{path}")
        reset_settings()
        return path

    yield use
    db.session.remove()
    monkeypatch.undo()
    reset_settings()


def _database_file(path: Path, fill=None) -> Path:
    """A real SQLite file with the app's tables, filled by ``fill(session)``."""
    from app import models  # noqa: F401  (registers the tables)

    engine = create_engine(f"sqlite:///{path}", future=True)
    db.Base.metadata.create_all(engine)
    if fill is not None:
        with Session(engine) as session:
            fill(session)
            session.commit()
    engine.dispose()
    return path


def test_a_dry_run_of_the_generate_script_writes_nothing(script_env, tmp_path, monkeypatch, capsys):
    from scripts import generate

    review_file = tmp_path / "review.md"
    review_file.write_text("[the review list as it was]", encoding="utf-8")
    monkeypatch.setattr(generate, "REVIEW_FILE", review_file)
    monkeypatch.setattr(bundles, "PRIMERS_DIR", tmp_path / "primers")

    # 1. No database yet: none is created, and every night counts as not built.
    missing = script_env("none.db")
    before = _files(tmp_path)
    assert generate.main(["--nights", "1,2", "--dry-run"]) == 0
    said = capsys.readouterr().out
    assert "To build: 4 primer(s); 0 already ready." in said and "nothing was written" in said
    assert not missing.exists() and _files(tmp_path) == before

    # 2. A database with tables but no primers: read, and left byte for byte as it was.
    _database_file(script_env("empty.db"))
    before = _files(tmp_path)
    assert generate.main(["--nights", "1", "--dry-run"]) == 0
    assert "To build: 2 primer(s)" in capsys.readouterr().out
    assert _files(tmp_path) == before

    # 3. Nothing to build (the case that used to rewrite data/review.md).
    night = nights.compute_nights("juz", {}, {})[0]

    def ready(session):
        for language in versions.LANGUAGES:
            session.add(Primer(
                primer_key=current_primer_key(night.from_key, night.to_key, language),
                from_key=night.from_key, to_key=night.to_key, language=language, translation_id=1,
                status=Primer.READY, content={"summary": "[summary placeholder]"},
            ))

    _database_file(script_env("built.db"), ready)
    before = _files(tmp_path)
    assert generate.main(["--nights", "1", "--dry-run"]) == 0
    said = capsys.readouterr().out
    assert "To build: 0 primer(s); 2 already ready." in said and "Nothing to build." in said
    assert _files(tmp_path) == before
    assert review_file.read_text(encoding="utf-8") == "[the review list as it was]"


def test_a_real_run_loads_the_shipped_nights_before_it_plans(script_env, tmp_path, monkeypatch, capsys):
    """In a folder where the app never started, a shipped night must not be written again."""
    from scripts import generate

    review_file = tmp_path / "review.md"
    monkeypatch.setattr(generate, "REVIEW_FILE", review_file)
    monkeypatch.setattr(bundles, "PRIMERS_DIR", tmp_path / "primers")
    night = nights.compute_nights("juz", {}, {})[0]
    ran = []

    def shipped(session) -> int:
        """Stands in for generation.load_seeds: night 1 arrives ready in both languages."""
        ran.append("seeds")
        for language in versions.LANGUAGES:
            session.add(Primer(
                primer_key=current_primer_key(night.from_key, night.to_key, language),
                from_key=night.from_key, to_key=night.to_key, language=language, translation_id=1,
                status=Primer.READY, content={"summary": "[summary placeholder]"},
            ))
        return len(versions.LANGUAGES)

    monkeypatch.setattr(generation, "load_seeds", shipped)
    fresh = script_env("fresh.db")
    assert not fresh.exists()
    # No key is set: had the plan held a night to build, the run would have asked for one.
    assert generate.main(["--nights", "1"]) == 0
    said = capsys.readouterr().out
    assert ran == ["seeds"]
    assert "Loaded 2 primer(s) shipped in data/primers/" in said
    assert "To build: 0 primer(s); 2 already ready." in said and "Nothing to build." in said


def test_a_dry_run_cannot_write_to_the_database_it_opened(script_env):
    from sqlalchemy.exc import OperationalError

    from scripts import _readonly

    path = _database_file(script_env("some.db"))
    db.init_engine(_readonly.readonly_url())
    with pytest.raises(OperationalError, match="readonly"):
        with db.session_scope() as session:
            session.add(Meta(key="[a key]", value={}))
    assert _readonly.tables(db.get_engine()) >= {"primer", "event_log"}
    assert _readonly.readonly_url() == _readonly.sqlite_readonly_url(path)


#: The block of data/cost_report.md the dry run reads, in the words scripts/cost_report.py
#: writes it in. The numbers are made up, so that no test depends on today's report.
REPORT_AVERAGES = """\
Average for one build of a night, and the projection for 30 nights
  en: $0.200 a night over 4 night(s) -> $6.00 for 30 nights
  ur: $0.050 a night over 1 night(s) -> $1.50 for 30 nights
  xx: $9.000 a night over 4 night(s) -> $270.00 for 30 nights
  All languages: about $7.50 for 30 nights, each built once.
"""


def test_the_measured_average_is_read_from_the_cost_report(tmp_path):
    from scripts import generate

    report = tmp_path / "cost_report.md"
    report.write_text(f"# [a heading]\n\n```text\n{REPORT_AVERAGES}```\n", encoding="utf-8")
    # Dollars a night and the nights they were measured over; a language the app does not have is left out.
    assert generate.reported_averages(report) == {"en": (0.2, 4), "ur": (0.05, 1)}

    # Nothing to read is never an error: the figure is shown for comparison only.
    assert generate.reported_averages(tmp_path / "missing.md") == {}
    assert generate.reported_averages(tmp_path) == {}  # a folder, not a file
    report.write_text("[a report with no averages]\n  en: about a night\n", encoding="utf-8")
    assert generate.reported_averages(report) == {}
    report.write_bytes(b"\xff\xfe not text")
    assert generate.reported_averages(report) == {}
    report.write_text("  en: $0.300 a night over 0 night(s)\n", encoding="utf-8")
    assert generate.reported_averages(report) == {}  # an average over no night is no average


def test_the_shipped_cost_report_gives_an_average_the_dry_run_can_read():
    """If scripts/cost_report.py changes how it writes its averages, this says so."""
    from scripts import generate

    averages = generate.reported_averages()
    assert set(averages) == set(versions.LANGUAGES)
    assert all(dollars > 0 and measured_over > 0 for dollars, measured_over in averages.values())


def test_a_dry_run_shows_the_cautious_figure_and_the_measured_average(script_env, tmp_path, monkeypatch, capsys):
    from scripts import generate

    report = tmp_path / "cost_report.md"
    report.write_text(REPORT_AVERAGES, encoding="utf-8")
    monkeypatch.setattr(generate, "COST_REPORT_FILE", report)
    monkeypatch.setattr(generate, "ESTIMATED_DOLLARS", {"en": 0.5, "ur": 0.25})
    script_env("none.db")
    before = _files(tmp_path)

    # Two nights in two languages. The figure checked against the limit is the cautious one...
    assert generate.main(["--nights", "9,10", "--dry-run"]) == 0
    said = capsys.readouterr().out
    assert "Projected model cost: about $1.50, the figure checked against the $20 limit" in said
    assert "per night: en $0.50, ur $0.25; a cautious estimate" in said
    # ... and the same four primers at the measured average are shown beside it.
    assert "At the measured average: about $0.50" in said
    assert f"en $0.200 over 4 nights, ur $0.050 over 1 night; from {report}" in said

    # English only: the Urdu average plays no part.
    assert generate.main(["--nights", "9,10", "--languages", "en", "--dry-run"]) == 0
    said = capsys.readouterr().out
    assert "Projected model cost: about $1.00," in said and "At the measured average: about $0.40" in said

    # A report that cannot be read costs one plain line; the plan and the limit work as before.
    monkeypatch.setattr(generate, "COST_REPORT_FILE", tmp_path / "missing.md")
    assert generate.main(["--nights", "9,10", "--dry-run"]) == 0
    said = capsys.readouterr().out
    assert "Projected model cost: about $1.50," in said
    assert "At the measured average: not known" in said and "nothing was written" in said
    assert _files(tmp_path) == before


def test_the_figure_checked_against_the_limit_is_never_below_the_measured_average(
    script_env, tmp_path, monkeypatch, capsys
):
    from scripts import generate

    report = tmp_path / "cost_report.md"
    report.write_text(REPORT_AVERAGES, encoding="utf-8")
    monkeypatch.setattr(generate, "COST_REPORT_FILE", report)
    script_env("none.db")

    # The built-in estimate is below what was measured in English: the measured figure is used.
    monkeypatch.setattr(generate, "ESTIMATED_DOLLARS", {"en": 0.1, "ur": 0.25})
    assert generate.main(["--nights", "9,10", "--dry-run"]) == 0
    said = capsys.readouterr().out
    assert "Projected model cost: about $0.90," in said and "per night: en $0.20, ur $0.25;" in said

    # So the 20-dollar ask is still made when the estimate alone would have let the run through.
    monkeypatch.setattr(generate, "ESTIMATED_DOLLARS", {"en": 0.01, "ur": 0.01})
    report.write_text("  en: $0.400 a night over 8 night(s)\n  ur: $0.300 a night over 8 night(s)\n", encoding="utf-8")
    assert generate.main(["--nights", "all", "--dry-run"]) == 2
    said = capsys.readouterr().out
    assert "Projected model cost: about $21.00," in said and "STOPPED before starting" in said
    assert generate.main(["--nights", "all", "--dry-run", "--qasim-approved-cost"]) == 0


def test_the_review_file_is_left_alone_when_only_its_date_would_change(seed_files, tmp_path, monkeypatch, capsys):
    from app.pipeline import review
    from scripts import generate

    review_file = tmp_path / "review.md"
    monkeypatch.setattr(generate, "REVIEW_FILE", review_file)
    assert generate.write_review({}) is True  # first time: written
    written = review_file.read_text(encoding="utf-8")
    assert "Written by `scripts/generate.py` on " in written

    # The same file written at an earlier moment: nothing but the date differs.
    stamp = review._WRITTEN_ON.search(written).group(0)
    earlier = written.replace(stamp, "Written by `scripts/generate.py` on 01 Jan 2026, 00:00 UTC")
    assert earlier != written and review.without_date(earlier) == review.without_date(written)
    review_file.write_text(earlier, encoding="utf-8")
    assert generate.write_review({}) is False
    assert review_file.read_text(encoding="utf-8") == earlier
    assert "left as it was" in capsys.readouterr().out

    # Anything else that differs is written again.
    review_file.write_text(earlier.replace("Review list", "[an older heading]"), encoding="utf-8")
    assert generate.write_review({}) is True
    assert review.without_date(review_file.read_text(encoding="utf-8")) == review.without_date(written)


def test_the_verse_test_dry_run_needs_no_key_sends_nothing_and_writes_nothing(
    script_env, tmp_path, monkeypatch, capsys
):
    from app.providers.qaf import QafError
    from scripts import verse_test

    out_file = tmp_path / "verse_test.md"
    monkeypatch.setattr(verse_test, "OUT", out_file)

    # 1. No database yet: it says what to do, and creates nothing.
    missing = script_env("none.db")
    assert verse_test.main(["--dry-run"]) == 2
    assert "--dry-run creates nothing" in capsys.readouterr().out
    assert not missing.exists() and not out_file.exists()

    # 2. The stored Quran is there, no answer is saved, and there is no Qaf key.
    _database_file(script_env("quran.db"), lambda session: seed_verses(session, "1:1", "2:286", words=False))
    before = _files(tmp_path)
    assert verse_test.main(["--dry-run"]) == 0
    said = capsys.readouterr().out
    assert said.count("- Not searched: no saved answer, and --dry-run sends nothing") == len(verse_test.VERSES)
    assert "Qaf searches this run sent: 0" in said
    assert _files(tmp_path) == before and not out_file.exists()

    # 3. A search is saved but the passage it led to is not: said plainly, no request made.
    class SavedSearchesOnly:
        def search_is_saved(self, query, **filters):
            return True

        def search(self, query, **filters):
            return [main_passage()]

        def get_passage(self, passage_id, radius=0):
            raise QafError("Qaf could not be reached.")

        def searches_this_week(self):
            return 0

    monkeypatch.setattr(verse_test, "get_qaf_offline", SavedSearchesOnly)
    assert verse_test.main(["--dry-run"]) == 0
    said = capsys.readouterr().out
    assert said.count("- Not searched: its top passage is not among the saved answers") == len(verse_test.VERSES)
    assert _files(tmp_path) == before and not out_file.exists()


def test_comparing_the_quarters_with_another_file_writes_nothing(tmp_path, monkeypatch, capsys):
    from scripts import build_quarters

    data = build_quarters.build()
    other = tmp_path / "info.json"
    other.write_text(json.dumps({"maqras": {"references": [
        {"maqra": number, "start": {"chapter": int(key.split(":")[0]), "verse": int(key.split(":")[1])}}
        for number, key in enumerate(data["quarters"], start=1)
    ]}}), encoding="utf-8")
    out_file = tmp_path / "quarters.json"
    monkeypatch.setattr(build_quarters, "OUT", out_file)
    monkeypatch.setattr("sys.argv", ["build_quarters.py", "--compare", str(other)])
    build_quarters.main()
    assert "0 of 240 quarter starts differ" in capsys.readouterr().out
    assert not out_file.exists()


# -- the cost report -------------------------------------------------------------


def _call(minute: int, stage: str, label: str, tokens: int = 1000) -> EventLog:
    return EventLog(
        kind=EventLog.LLM_CALL, scope=stage, created_at=datetime(2026, 12, 1, 10, minute, tzinfo=timezone.utc),
        data={"label": label, "model": "claude-sonnet-5-5", "input_tokens": tokens, "output_tokens": tokens},
    )


def _search(minute: int, label: str) -> EventLog:
    return EventLog(
        kind=EventLog.QAF_SEARCH, scope="week", created_at=datetime(2026, 12, 1, 10, minute, tzinfo=timezone.utc),
        data={"label": label, "query_chars": 20, "results": 5},
    )


def test_the_cost_report_adds_up_several_logs_and_counts_a_copied_call_once(tmp_path, monkeypatch, capsys):
    from scripts import cost_report

    night = nights.compute_nights("juz", {}, {})[0]
    label = f"{night.from_key}-{night.to_key}"
    first = _database_file(tmp_path / "first.db", lambda session: session.add_all([
        _call(1, "outline", f"{label}|en"), _call(2, "lesson", f"{label}|en"), _search(3, f"{label}|en|lesson"),
    ]))
    # The second database began as a copy of the first and went on from there.
    second = tmp_path / "second.db"
    shutil.copy(first, second)
    engine = create_engine(f"sqlite:///{second}", future=True)
    with Session(engine) as session:
        session.add_all([_call(4, "translate", f"{label}|ur"), _search(5, f"{label}|en|deeper")])
        session.commit()
    engine.dispose()
    third = _database_file(tmp_path / "third.db", lambda session: session.add(_search(6, "verse test 2:255")))

    out_file = tmp_path / "cost_report.md"
    monkeypatch.setattr(cost_report, "OUT", out_file)
    before = _files(tmp_path)
    arguments = ["--db", str(first), "--db", str(second), "--db", str(third)]
    assert cost_report.main(arguments) == 0
    said = capsys.readouterr().out
    assert "first.db: 2 model call(s), 1 Qaf search(es)" in said
    assert "second.db: 3 model call(s), 2 Qaf search(es)" in said
    assert "Counted once each: 3 model call(s), 3 Qaf search(es)." in said
    # 3 calls of 1,000 tokens in and out at 2 and 10 dollars a million.
    assert "Model: 3 call(s), $0.04 (3,000 input and 3,000 output tokens)." in said
    assert "Qaf: 3 search(es) really sent." in said and "All searches in the log: 3" in said
    assert f"night 1 ({label}) en" in said and f"night 1 ({label}) ur" in said
    assert "en: $0.024 a night over 1 night(s)" in said and "ur: $0.012 a night over 1 night(s)" in said
    # A report only reads: no file was written, and the databases are byte for byte as they were.
    assert _files(tmp_path) == before and not out_file.exists()

    # --write saves the same text, with the date, as the tracked file.
    assert cost_report.main(arguments + ["--write", "--note", "[what each log is]"]) == 0
    saved = out_file.read_text(encoding="utf-8")
    assert "Written by `scripts/cost_report.py --write` on " in saved and "[what each log is]" in saved
    assert "Counted once each: 3 model call(s), 3 Qaf search(es)." in saved
    assert {name: digest for name, digest in _files(tmp_path).items() if name != "cost_report.md"} == before


def test_the_cost_report_creates_no_database_and_records_no_empty_log(script_env, tmp_path, monkeypatch, capsys):
    from scripts import cost_report

    out_file = tmp_path / "cost_report.md"
    monkeypatch.setattr(cost_report, "OUT", out_file)
    missing = script_env("none.db")
    assert cost_report.main([]) == 0
    assert "The call log is empty" in capsys.readouterr().out and not missing.exists()
    assert cost_report.main(["--write"]) == 1  # nothing to record: the file is not written
    assert not out_file.exists() and not missing.exists()
    assert cost_report.main(["--db", str(tmp_path / "not-there.db")]) == 2
    assert "there is no database file" in capsys.readouterr().out


# -- the bundle check ------------------------------------------------------------


def test_the_bundle_check_finds_every_shipped_bundle_sound_and_changes_nothing(capsys):
    """Over the real files in data/: what Qasim runs before submitting."""
    from app.config import DATA_DIR
    from scripts import check_bundles

    before = _files(DATA_DIR / "primers"), _digest(DATA_DIR / "review.md"), _digest(DATA_DIR / "approved.txt")
    assert check_bundles.main([]) == 0
    said = capsys.readouterr().out
    shipped = len(list((DATA_DIR / "primers").glob("*.json")))
    assert shipped >= 16
    assert f"Sound: {shipped}. With a fault: 0." in said and "FAULT" not in said
    assert f"Key current: {shipped} of {shipped}." in said
    assert f"as a first start does: {shipped} of {shipped}" in said
    assert "RESULT: every shipped bundle is sound." in said
    after = _files(DATA_DIR / "primers"), _digest(DATA_DIR / "review.md"), _digest(DATA_DIR / "approved.txt")
    assert after == before


def test_the_bundle_check_names_each_fault_and_what_waits_for_approval(seed_files, tmp_path, monkeypatch, capsys):
    from app import approvals
    from scripts import check_bundles

    paths, contents = seed_files
    english = contents["en"]
    hidden = sorted([english["word"]["id"], *(o["id"] for o in english["occasions"])])
    monkeypatch.setattr(approvals, "APPROVED_FILE", tmp_path / "approved.txt")
    monkeypatch.setattr(check_bundles, "REVIEW_FILE", tmp_path / "review.md")
    approvals.reset_approvals()
    try:
        # 1. Two sound bundles of a range that is not a night of the one-juz preset.
        assert check_bundles.main(["--quotes"]) == 0
        said = capsys.readouterr().out
        assert "Bundles: 2 (English 1, Urdu 1). Sound: 2. With a fault: 0." in said
        assert "ready primers there: English 1, Urdu 1." in said
        assert "Not a night of the one-juz preset: 1:1 to 2:5" in said
        assert f"Quote ids hidden until approved: {len(hidden)}; approved and showing: 0" in said
        assert all(f"    {quote_id}  (" in said for quote_id in hidden)
        assert said.count("hidden until approved") >= 2 * len(hidden)  # --quotes lists each quote
        assert "English: 1 to 30 (30 of 30 nights)" in said and "data/review.md is missing" in said
        assert "RESULT: every shipped bundle is sound." in said

        # 2. One id approved, and one id in the file that matches nothing.
        (tmp_path / "approved.txt").write_text(f"{hidden[0]}\nword-9-9-9-00000000\n", encoding="utf-8")
        approvals.reset_approvals()
        assert check_bundles.main([]) == 0
        said = capsys.readouterr().out
        assert f"Quote ids hidden until approved: {len(hidden) - 1}; approved and showing: 1; " in said
        assert "ids in data/approved.txt that match nothing: 1." in said and "  word-9-9-9-00000000" in said

        # 3. Faults: a quote from a book that is not pinned, an old key, a file that is not a bundle.
        bundle, _ = _with_book(json.loads(paths[0].read_text(encoding="utf-8")), "lesson", "[another book]")
        paths[0].write_text(json.dumps(bundle, ensure_ascii=False), encoding="utf-8")
        urdu = json.loads(paths[1].read_text(encoding="utf-8"))
        urdu["primer"]["primer_key"] = "[a key made under older prompts]"
        paths[1].write_text(json.dumps(urdu, ensure_ascii=False), encoding="utf-8")
        (tmp_path / "broken.json").write_text("{not json", encoding="utf-8")
        before = _files(tmp_path)
        assert check_bundles.main([]) == 1
        said = capsys.readouterr().out
        assert "Bundles: 3 (English 1, Urdu 1). Sound: 0. With a fault: 3." in said
        assert "FAULT: lesson " in said and "which is not a pinned book for a lesson" in said
        assert "FAULT: the app would skip it at start-up: the primer quotes a book that is not pinned" in said
        assert "FAULT: its key is not current" in said
        assert "FAULT: the file could not be read as a bundle" in said
        assert "Key current: 1 of 3." in said and "RESULT: 3 bundle(s) are NOT sound." in said
        assert _files(tmp_path) == before  # it reads; it never repairs
    finally:
        approvals.reset_approvals()


# -- the in-depth summary and the quiz in bundles --------------------------------


def _english_bundle(paths) -> dict:
    return json.loads(paths[0].read_text(encoding="utf-8"))


def test_a_bundle_without_the_two_new_parts_is_still_a_sound_bundle(session, seed_files):
    paths, _ = seed_files
    bundle = _english_bundle(paths)
    content = bundle["primer"]["content"]
    assert "detail" in content and "quiz" in content
    del content["detail"], content["quiz"]  # the shape every bundle had before the parts existed
    assert bundles.import_bundle(session, bundle) is True
    session.commit()
    primer = generation.find_primer(session, FROM_KEY, TO_KEY, "en")
    assert primer.status == Primer.READY and "quiz" not in primer.content


@pytest.mark.parametrize(
    "spoil",
    [
        lambda content: content["quiz"][0].update(answer=4),
        lambda content: content["quiz"][0].update(to_key="2:1"),
        lambda content: content["quiz"][0].update(id="[typed by hand]"),
        lambda content: content["quiz"][0]["options"].pop(),
        lambda content: content["detail"]["sections"].pop(),
        lambda content: content["detail"]["sections"][0].update(heading="[see 2:5]"),
    ],
)
def test_a_bundle_whose_summary_or_quiz_is_unsound_is_refused(session, seed_files, spoil):
    paths, _ = seed_files
    bundle = _english_bundle(paths)
    spoil(bundle["primer"]["content"])
    with pytest.raises(ValueError):
        with session.begin_nested():
            bundles.import_bundle(session, bundle)
    assert session.scalars(select(Primer)).all() == []


def test_the_flag_report_says_when_a_primer_has_no_summary_or_quiz(seed_files):
    from app.pipeline import review

    paths, _ = seed_files
    found = [json.loads(path.read_text(encoding="utf-8")) for path in paths]
    assert "has no" not in review.flag_report(found, {(FROM_KEY, TO_KEY): 1})
    del found[0]["primer"]["content"]["quiz"], found[1]["primer"]["content"]["detail"]
    text = review.flag_report(found, {(FROM_KEY, TO_KEY): 1})
    assert "- this primer has no quiz" in text and "- this primer has no in-depth summary" in text


def test_the_bundle_check_counts_and_lists_the_two_new_parts(seed_files, tmp_path, monkeypatch, capsys):
    from scripts import check_bundles

    paths, _ = seed_files
    monkeypatch.setattr(check_bundles, "REVIEW_FILE", tmp_path / "review.md")
    assert check_bundles.main(["--parts"]) == 0
    said = capsys.readouterr().out
    assert "With an in-depth summary: 2 of 2; with a quiz: 2 of 2 (8 questions)." in said
    assert "in-depth summary: 3 sections" in said and "quiz: 4 questions" in said
    assert "[question 1]?" in said and "[section 1 heading]" in said

    # A bundle without them is still sound, and is named.
    bundle = _english_bundle(paths)
    del bundle["primer"]["content"]["quiz"]
    paths[0].write_text(json.dumps(bundle, ensure_ascii=False), encoding="utf-8")
    assert check_bundles.main([]) == 0
    said = capsys.readouterr().out
    assert "with a quiz: 1 of 2" in said and "RESULT: every shipped bundle is sound." in said


def test_the_generator_can_be_held_to_saved_qaf_answers(capsys):
    from scripts import generate

    assert generate.main(["--nights", "1", "--saved-searches", "--dry-run"]) == 0
    assert "none can be sent (--saved-searches)" in capsys.readouterr().out
