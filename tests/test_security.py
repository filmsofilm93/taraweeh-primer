"""The edit PIN, the wrong-PIN lockout, the lead's session, CSRF and the client's address."""

from __future__ import annotations

import logging
import os
import threading
import time
from collections import Counter
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, func, select

from app import create_app, db, security
from app.config import get_settings, reset_settings
from app.models import EventLog, Mosque
from helpers_lead import OTHER_PIN, PIN, csrf, make_mosque, post, sign_in

T0 = datetime(2026, 12, 10, 20, 0, tzinfo=timezone.utc)
ADDRESS = "203.0.113.7"


def minutes(n: float) -> datetime:
    return T0 + timedelta(minutes=n)


# -- the PIN ------------------------------------------------------------------


def test_pin_is_stored_only_as_a_salted_hash():
    first, second = security.hash_pin(PIN), security.hash_pin(PIN)
    assert PIN not in first
    assert first != second  # a fresh salt each time
    assert security.check_pin(first, PIN)
    assert security.check_pin(second, PIN)
    assert not security.check_pin(first, OTHER_PIN)
    assert not security.check_pin("", PIN)
    assert not security.check_pin(first, "")


@pytest.mark.parametrize(
    "pin, problem",
    [
        ("123456", None),
        ("000000000000", None),
        ("12345", "short"),
        ("", "digits"),
        ("12345a", "digits"),
        ("123 456", "digits"),
        ("١٢٣٤٥٦", "digits"),  # digits, but not the ones a phone keypad sends
        ("1234567890123", "long"),
    ],
)
def test_pin_needs_at_least_six_digits(pin, problem):
    assert security.pin_problem(pin) == problem


# -- the lockout -----------------------------------------------------------------


def test_five_wrong_pins_lock_the_pair_for_fifteen_minutes(session):
    mosque = make_mosque(session)
    for i in range(4):
        result = security.try_pin(session, mosque, OTHER_PIN, ADDRESS, now=minutes(i))
        assert not result.ok and result.locked_until is None
        assert result.tries_left == 4 - i
    fifth = security.try_pin(session, mosque, OTHER_PIN, ADDRESS, now=minutes(4))
    assert not fifth.ok
    assert fifth.locked_until == minutes(4 + security.LOCKOUT_MINUTES)

    # While locked out, even the right PIN is refused, and nothing more is counted.
    during = security.try_pin(session, mosque, PIN, ADDRESS, now=minutes(10))
    assert not during.ok and during.locked_until == minutes(19)
    still = security.try_pin(session, mosque, PIN, ADDRESS, now=minutes(18.9))
    assert not still.ok
    count = session.scalar(select(func.count()).select_from(EventLog))
    assert count == security.MAX_PIN_FAILS

    # Fifteen minutes after the fifth failure the lock is gone.
    after = security.try_pin(session, mosque, PIN, ADDRESS, now=minutes(19))
    assert after.ok
    # A correct PIN clears the count.
    assert session.scalar(select(func.count()).select_from(EventLog)) == 0


def test_after_a_lockout_there_are_five_fresh_tries(session):
    mosque = make_mosque(session)
    for i in range(5):
        security.try_pin(session, mosque, OTHER_PIN, ADDRESS, now=minutes(i))
    for i in range(4):
        result = security.try_pin(session, mosque, OTHER_PIN, ADDRESS, now=minutes(20 + i))
        assert result.locked_until is None
    assert security.try_pin(session, mosque, OTHER_PIN, ADDRESS, now=minutes(24)).locked_until


def test_slow_failures_never_lock(session):
    mosque = make_mosque(session)
    for i in range(8):  # one wrong PIN every 10 minutes: never five within 15
        result = security.try_pin(session, mosque, OTHER_PIN, ADDRESS, now=minutes(10 * i))
        assert result.locked_until is None
    assert security.try_pin(session, mosque, PIN, ADDRESS, now=minutes(81)).ok


def test_lockout_is_for_one_mosque_and_one_address(session):
    one = make_mosque(session, "one")
    two = make_mosque(session, "two")
    for i in range(5):
        security.try_pin(session, one, OTHER_PIN, ADDRESS, now=minutes(i))
    assert not security.try_pin(session, one, PIN, ADDRESS, now=minutes(6)).ok
    assert security.try_pin(session, one, PIN, "198.51.100.9", now=minutes(6)).ok
    assert security.try_pin(session, two, PIN, ADDRESS, now=minutes(6)).ok
    scopes = set(session.scalars(select(EventLog.scope)))
    assert scopes == {f"one|{ADDRESS}"}


def test_failures_are_counted_in_the_event_log(session):
    mosque = make_mosque(session)
    security.try_pin(session, mosque, OTHER_PIN, ADDRESS, now=T0)
    row = session.scalars(select(EventLog)).one()
    assert (row.kind, row.scope) == ("pin_fail", f"test-masjid|{ADDRESS}")
    assert row.data is None  # the PIN that was tried is never written down


def test_old_failure_rows_are_deleted(session):
    mosque = make_mosque(session)
    security.try_pin(session, mosque, OTHER_PIN, ADDRESS, now=T0)
    security.try_pin(session, mosque, OTHER_PIN, "198.51.100.9", now=T0 + timedelta(days=2))
    assert session.scalars(select(EventLog.scope)).all() == ["test-masjid|198.51.100.9"]


def test_wrong_pins_over_http_lock_the_form(client, session):
    make_mosque(session)
    for _ in range(4):
        assert sign_in(client, "test-masjid", OTHER_PIN).status_code == 403
    assert sign_in(client, "test-masjid", OTHER_PIN).status_code == 429
    locked = sign_in(client, "test-masjid", PIN)
    assert locked.status_code == 429
    assert b"wait" in locked.data
    assert client.get("/m/test-masjid/edit").status_code == 303  # still not signed in
    # Opening the PIN page during the lock says so before anyone types.
    opened = client.get("/m/test-masjid/pin")
    assert opened.status_code == 200 and b"wait 15 minutes" in opened.data
    # Another mosque is not locked for this address.
    make_mosque(session, "other-masjid")
    assert b"wrong PINs" not in client.get("/m/other-masjid/pin").data

    # Move the failures 14 minutes into the past: one minute of the lock is left.
    for row in session.scalars(select(EventLog)).all():
        row.created_at = row.created_at - timedelta(minutes=14)
    session.commit()
    assert b"wait a minute" in client.get("/m/test-masjid/pin").data

    # Two more minutes into the past: the lock is over.
    for row in session.scalars(select(EventLog)).all():
        row.created_at = row.created_at - timedelta(minutes=2)
    session.commit()
    assert b"wrong PINs" not in client.get("/m/test-masjid/pin").data
    assert sign_in(client, "test-masjid", PIN).status_code == 303
    assert client.get("/m/test-masjid/edit").status_code == 200


# -- many guesses at the same moment ------------------------------------------------
#
# These tests really run the guesses in parallel threads, each with its own
# database connection, against a database in a file (an in-memory SQLite
# database is one shared connection, which would hide the race). The same
# test runs against PostgreSQL when PRIMER_TEST_POSTGRES_URL names a database
# that may be emptied; without it that case is skipped.

BURST = 24


def _burst_databases(tmp_path) -> dict[str, str]:
    urls = {"sqlite": f"sqlite:///{tmp_path / 'burst.db'}"}
    postgres = os.environ.get("PRIMER_TEST_POSTGRES_URL", "").strip()
    if postgres:
        urls["postgresql"] = postgres
    return urls


@pytest.fixture(params=["sqlite", "postgresql"])
def burst_app(request, tmp_path):
    """The real app on a database that several connections can use at once."""
    urls = _burst_databases(tmp_path)
    if request.param not in urls:
        pytest.skip("PRIMER_TEST_POSTGRES_URL is not set")
    app = create_app({"TESTING": True, "DATABASE_URL": urls[request.param], "SECRET_KEY": "test"})
    assert db.get_engine().dialect.name == request.param
    with app.app_context():
        # A Postgres used for this keeps its rows between runs: start clean.
        db.session.execute(delete(EventLog))
        db.session.execute(delete(Mosque).where(Mosque.slug == "test-masjid"))
        db.session.commit()
        make_mosque(db.session)
        db.session.remove()
    yield app
    with app.app_context():
        db.session.execute(delete(EventLog))
        db.session.execute(delete(Mosque).where(Mosque.slug == "test-masjid"))
        db.session.commit()
    db.session.remove()
    db.get_engine().dispose()


@pytest.fixture()
def compared(monkeypatch):
    """Counts how many PINs are really compared with the stored hash."""
    seen: list[str] = []
    lock = threading.Lock()
    real = security.check_password_hash

    def counting(pin_hash, pin):
        with lock:
            seen.append(pin)
        return real(pin_hash, pin)

    monkeypatch.setattr(security, "check_password_hash", counting)
    return seen


def _guess_at_once(app, pins: list[str]) -> list:
    """Send one PIN per thread, all released at the same moment. Returns the answers' statuses."""
    barrier = threading.Barrier(len(pins))
    answers: list = []
    lock = threading.Lock()

    def guess(pin: str) -> None:
        client = app.test_client()
        token = csrf(client)
        barrier.wait(timeout=30)
        try:
            status = client.post(
                "/m/test-masjid/pin", data={"pin": pin, "csrf_token": token}
            ).status_code
        except Exception as error:  # noqa: BLE001  (a failed request must fail the test, not hang it)
            status = repr(error)
        with lock:
            answers.append(status)

    threads = [threading.Thread(target=guess, args=(pin,)) for pin in pins]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    return answers


def test_a_burst_of_wrong_pins_gets_no_more_than_five_looked_at(burst_app, compared):
    answers = _guess_at_once(burst_app, [OTHER_PIN] * BURST)
    assert len(answers) == BURST
    assert set(answers) <= {403, 429}, Counter(answers)
    # The limit is five, however many arrive together. (Before each try was
    # recorded first, about 18 of 24 were compared.)
    assert len(compared) <= security.MAX_PIN_FAILS

    # And the burst ends in a lock: even the right PIN now has to wait.
    client = burst_app.test_client()
    locked = sign_in(client, "test-masjid", PIN)
    assert locked.status_code == 429
    assert len(compared) <= security.MAX_PIN_FAILS  # it was refused without being looked at
    assert client.get("/m/test-masjid/edit").status_code == 303


def test_a_right_pin_in_a_burst_does_not_widen_the_limit_before_it(burst_app, compared):
    pins = [OTHER_PIN] * (BURST - 1) + [PIN]
    answers = _guess_at_once(burst_app, pins)
    assert len(answers) == BURST
    assert set(answers) <= {303, 403, 429}, Counter(answers)
    assert answers.count(303) <= 1
    # A right PIN clears the count, as it always did, so guesses after it start
    # afresh. Up to that point the limit held: the right PIN was one of at
    # most five looked at.
    if PIN in compared:
        assert compared.index(PIN) < security.MAX_PIN_FAILS


def test_two_right_pins_at_the_same_moment_both_open(burst_app, compared):
    # A double tap on the button must not lock the lead out.
    assert _guess_at_once(burst_app, [PIN, PIN]) == [303, 303]
    with burst_app.app_context():
        assert db.session.scalar(select(func.count()).select_from(EventLog)) == 0


def test_guarded_try_holds_for_any_secret_under_a_burst(burst_app):
    """The same guard stands in front of the setup code: five looks, whatever is being guessed."""
    looked: list[int] = []
    lock = threading.Lock()
    barrier = threading.Barrier(BURST)
    results: list = []

    def is_right() -> bool:
        with lock:
            looked.append(1)
        time.sleep(0.05)  # a slow check, so the tries overlap
        return False

    def one_try() -> None:
        barrier.wait(timeout=30)
        try:
            with db.session_scope() as s:
                result = security.guarded_try(s, security.SETUP_FAIL, "203.0.113.7", is_right)
        except Exception as error:  # noqa: BLE001
            result = repr(error)
        with lock:
            results.append(result)

    threads = [threading.Thread(target=one_try) for _ in range(BURST)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)

    assert len(results) == BURST and all(isinstance(r, security.PinResult) for r in results), results
    assert not any(r.ok for r in results)
    assert len(looked) <= security.MAX_PIN_FAILS
    with db.session_scope() as s:
        assert security.locked_until(s, security.SETUP_FAIL, "203.0.113.7") is not None
        again = security.guarded_try(s, security.SETUP_FAIL, "203.0.113.7", lambda: True)
        assert not again.ok and again.tries_left is None  # locked: not looked at


def test_every_try_is_written_down_before_the_pin_is_looked_at(burst_app, monkeypatch):
    """The order that makes the limit hold: record, commit, count, and only then compare."""
    seen_by_another_connection: list[int] = []

    def looking(pin_hash, pin):
        # Another connection already sees this try's row: it was committed first.
        with db.session_scope() as other:
            seen_by_another_connection.append(
                other.scalar(select(func.count()).select_from(EventLog))
            )
        return False

    monkeypatch.setattr(security, "check_password_hash", looking)
    with burst_app.app_context():
        mosque = db.session.scalars(select(Mosque).where(Mosque.slug == "test-masjid")).one()
        result = security.try_pin(db.session, mosque, OTHER_PIN, ADDRESS, now=T0)
        assert not result.ok and result.tries_left == 4
    assert seen_by_another_connection == [1]


# -- tries made during a lock ----------------------------------------------------------
#
# A try made during a lock is written down like any other and taken out again
# once it has found the lock. For that moment its row is on record, and a try
# arriving with it sees the row. Such a row must neither hide the lock (so that
# a secret is looked at after all) nor move its end (so that the wait grows).
#
# The first tests put the other tries' rows on record by hand, which is exactly
# what a second connection sees between a try's commit and its delete, so they
# fail every time the rule is wrong. The last ones really run the tries in
# threads, on a file database and on PostgreSQL (see the burst tests above).

KIND = security.SETUP_FAIL
SCOPE = "198.51.100.7"
#: Five failures and the minute each is made at. Either way the lock ends at minute 15.
ALL_AT_ONCE = (0, 0, 0, 0, 0)
SPREAD_OUT = (-14, -13, -12, -11, 0)
ROUNDS = 5


def _lock_out(s, failures, scope: str = SCOPE) -> None:
    for minute in failures:
        result = security.guarded_try(s, KIND, scope, lambda: False, now=minutes(minute))
    assert result.locked_until == minutes(security.LOCKOUT_MINUTES)


def _rows(s, scope: str = SCOPE) -> int:
    return s.scalar(select(func.count()).select_from(EventLog).where(EventLog.scope == scope))


@pytest.mark.parametrize("failures", [ALL_AT_ONCE, SPREAD_OUT], ids=["at-once", "spread-out"])
@pytest.mark.parametrize("beside_it", [1, 2, 3, 4, 7])
def test_a_try_during_a_lock_is_refused_whatever_arrives_with_it(session, failures, beside_it):
    _lock_out(session, failures)
    for _ in range(beside_it):  # other tries made during the lock, not yet taken out again
        session.add(EventLog(kind=KIND, scope=SCOPE, created_at=minutes(10)))
    session.commit()
    looked: list[int] = []

    def is_right() -> bool:
        looked.append(1)
        return True

    during = security.guarded_try(session, KIND, SCOPE, is_right, now=minutes(10))
    # Refused without a look, although it was the right secret. (With the five
    # failures spread out, one to three rows beside it used to hide the lock.)
    assert not during.ok and during.tries_left is None and looked == []
    # The end is counted from the fifth failure, not from a row beside it ...
    assert during.locked_until == minutes(15)
    assert security.locked_until(session, KIND, SCOPE, now=minutes(10)) == minutes(15)
    # ... and its own row is taken out again.
    assert _rows(session) == security.MAX_PIN_FAILS + beside_it

    # Once the others have taken their rows out too, the lock ends when it should.
    session.execute(delete(EventLog).where(EventLog.created_at == minutes(10)))
    session.commit()
    assert _rows(session) == security.MAX_PIN_FAILS
    assert security.locked_until(session, KIND, SCOPE, now=minutes(14.99)) == minutes(15)
    assert security.guarded_try(session, KIND, SCOPE, is_right, now=minutes(15)).ok


def test_two_tries_made_in_the_same_instant_are_put_in_order_by_their_ids(session):
    """Moments can be equal to the microsecond. The row's id then says which try came first."""
    _lock_out(session, ALL_AT_ONCE)
    # Made in the very instant of the five failures, and written down after them:
    # they come before it, so for this try the lock was already complete.
    sixth = security.guarded_try(session, KIND, SCOPE, lambda: True, now=minutes(0))
    assert not sixth.ok and sixth.locked_until == minutes(15)
    assert _rows(session) == security.MAX_PIN_FAILS  # taken out again


def test_a_try_crowded_out_by_one_that_arrived_with_it_stays_on_record(session):
    """Four failures, then two tries at once: the lower one is refused for the upper one's row."""
    for minute in range(4):
        security.guarded_try(session, KIND, SCOPE, lambda: False, now=minutes(minute))
    # The other try: made a moment later, written down a moment sooner.
    session.add(EventLog(kind=KIND, scope=SCOPE, created_at=minutes(4) + timedelta(milliseconds=1)))
    session.commit()
    looked: list[int] = []
    mine = security.guarded_try(session, KIND, SCOPE, lambda: bool(looked.append(1)), now=minutes(4))
    assert not mine.ok and mine.tries_left is None and looked == []
    # Its row stays as the fifth failure: a burst of guesses always ends in a lock.
    assert _rows(session) == 6
    assert security.locked_until(session, KIND, SCOPE, now=minutes(5)) == minutes(19)


def test_a_trys_moment_comes_back_from_the_database_exactly(burst_app):
    """Tries are put in order by moment, then id: the moment read must equal the moment written."""
    moment = T0 + timedelta(microseconds=123457)
    with db.session_scope() as s:
        row_id = security._record_try(s, KIND, SCOPE, moment)
        assert security._tries_on_record(s, KIND, SCOPE, moment) == [(moment, row_id)]
        # Half an hour on it can no longer be part of a lock, and is not read.
        assert security._tries_on_record(s, KIND, SCOPE, moment + timedelta(minutes=30)) == []


def _try_at_once(scope: str, count: int, is_right, now: datetime) -> list:
    """``count`` tries at one secret, each on its own connection, all released together."""
    barrier = threading.Barrier(count)
    results: list = []
    lock = threading.Lock()

    def one_try() -> None:
        barrier.wait(timeout=30)
        try:
            with db.session_scope() as s:
                result = security.guarded_try(s, KIND, scope, is_right, now=now)
        except Exception as error:  # noqa: BLE001  (a failed try must fail the test, not hang it)
            result = repr(error)
        with lock:
            results.append(result)

    threads = [threading.Thread(target=one_try) for _ in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    return results


@pytest.mark.parametrize("failures", [ALL_AT_ONCE, SPREAD_OUT], ids=["at-once", "spread-out"])
@pytest.mark.parametrize("minute", [10, 0], ids=["ten-minutes-in", "with-the-fifth-failure"])
@pytest.mark.parametrize("together", [2, BURST])
def test_tries_together_during_a_lock_leave_five_rows_and_do_not_move_its_end(
    burst_app, failures, minute, together
):
    """The reviewer's case (a locked-out lead tapping twice) and a burst, at made-up times."""
    looked: list[int] = []

    def is_right() -> bool:
        looked.append(1)
        return True

    for round_number in range(ROUNDS):
        scope = f"{SCOPE}|round-{round_number}"
        with db.session_scope() as s:
            _lock_out(s, failures, scope)
        results = _try_at_once(scope, together, is_right, minutes(minute))
        assert len(results) == together
        assert all(isinstance(r, security.PinResult) for r in results), results
        # Every one refused, none looked at, each told the true end of the lock.
        assert not any(r.ok for r in results) and looked == []
        assert {r.locked_until for r in results} == {minutes(15)}
        with db.session_scope() as s:
            assert _rows(s, scope) == security.MAX_PIN_FAILS
            assert security.locked_until(s, KIND, scope, now=minutes(minute)) == minutes(15)
            assert security.locked_until(s, KIND, scope, now=minutes(15)) is None
            # Fifteen minutes after the fifth failure the right secret opens, as promised.
            assert security.guarded_try(s, KIND, scope, lambda: True, now=minutes(15)).ok
            assert _rows(s, scope) == 0


def test_right_pins_sent_together_during_a_lock_change_nothing(burst_app, compared):
    """The same through the PIN page, at the real time: a burst makes the lock, a burst meets it."""
    scope = security.pin_scope("test-masjid", "127.0.0.1")

    def on_record() -> tuple[int, datetime | None]:
        with db.session_scope() as s:
            return _rows(s, scope), security.locked_until(s, EventLog.PIN_FAIL, scope)

    assert set(_guess_at_once(burst_app, [OTHER_PIN] * BURST)) <= {403, 429}
    rows, end = on_record()
    looked_at = len(compared)
    assert rows >= security.MAX_PIN_FAILS and end is not None
    assert looked_at <= security.MAX_PIN_FAILS

    for _ in range(ROUNDS):
        assert _guess_at_once(burst_app, [PIN] * BURST) == [429] * BURST
        assert on_record() == (rows, end)  # no row left behind, the end where it was
        assert len(compared) == looked_at  # and not one of them was compared

    # Move every row 15 minutes into the past: the lock is over, and the right PIN opens.
    with db.session_scope() as s:
        for row in s.scalars(select(EventLog).where(EventLog.scope == scope)).all():
            row.created_at = row.created_at - timedelta(minutes=security.LOCKOUT_MINUTES)
    assert sign_in(burst_app.test_client(), "test-masjid", PIN).status_code == 303


def test_the_setup_code_is_guarded_the_same_way(session, monkeypatch):
    try:
        monkeypatch.setenv("SETUP_CODE", "the-code")
        reset_settings()
        for i in range(4):
            wrong = security.try_setup_code(session, "not-it", ADDRESS, now=minutes(i))
            assert not wrong.ok and wrong.locked_until is None and wrong.tries_left == 4 - i
        fifth = security.try_setup_code(session, "not-it", ADDRESS, now=minutes(4))
        assert fifth.locked_until == minutes(19) and fifth.tries_left == 0
        # Locked: even the right code is refused, unlooked at and uncounted.
        during = security.try_setup_code(session, "the-code", ADDRESS, now=minutes(10))
        assert not during.ok and during.tries_left is None and during.locked_until == minutes(19)
        assert session.scalar(select(func.count()).select_from(EventLog)) == 5
        assert security.try_setup_code(session, "the-code", "198.51.100.9", now=minutes(10)).ok
        after = security.try_setup_code(session, "the-code", ADDRESS, now=minutes(19))
        assert after.ok
        assert session.scalar(select(func.count()).select_from(EventLog)) == 0
    finally:
        monkeypatch.undo()
        reset_settings()


# -- the lead's session -----------------------------------------------------------


def test_a_correct_pin_opens_only_its_own_mosque(client, session):
    make_mosque(session, "one")
    make_mosque(session, "two", pin=OTHER_PIN)
    assert sign_in(client, "one").status_code == 303
    assert client.get("/m/one/edit").status_code == 200
    blocked = client.get("/m/two/edit")
    assert blocked.status_code == 303
    assert blocked.headers["Location"].startswith("/m/two/pin")
    assert client.get("/m/two/poster").status_code == 303
    # The first mosque's PIN is not the second's.
    assert sign_in(client, "two", PIN).status_code == 403


def test_the_pin_form_sends_the_lead_back_to_the_page_asked_for(client, session):
    make_mosque(session)
    asked = client.get("/m/test-masjid/poster")
    assert asked.status_code == 303
    assert asked.headers["Location"] == "/m/test-masjid/pin?next=/m/test-masjid/poster"
    done = post(
        client, "/m/test-masjid/pin", {"pin": PIN, "next": "/m/test-masjid/poster"}
    )
    assert done.headers["Location"] == "/m/test-masjid/poster"


@pytest.mark.parametrize(
    "target",
    [
        "https://example.org/",
        "//example.org/m/test-masjid/edit",
        "/m/other/edit",
        "/m/test-masjid//example.org",
        "/m/test-masjid/\\example.org",
        "/new",
        "",
    ],
)
def test_the_pin_form_never_sends_anyone_off_the_mosques_pages(client, session, target):
    make_mosque(session)
    done = post(client, "/m/test-masjid/pin", {"pin": PIN, "next": target})
    assert done.headers["Location"] == "/m/test-masjid/edit"


def test_sign_out_closes_the_session(client, session):
    make_mosque(session)
    sign_in(client, "test-masjid")
    out = post(client, "/m/test-masjid/signout")
    assert out.status_code == 303
    assert client.get("/m/test-masjid/edit").status_code == 303


def test_a_lead_session_ends_after_its_hours(client, session, monkeypatch):
    make_mosque(session)
    sign_in(client, "test-masjid")
    assert client.get("/m/test-masjid/edit").status_code == 200
    later = security.time.time() + security.LEAD_SESSION_HOURS * 3600 + 5
    monkeypatch.setattr(security.time, "time", lambda: later)
    assert client.get("/m/test-masjid/edit").status_code == 303


def test_a_lead_session_dies_with_its_pin(client, session):
    make_mosque(session)
    sign_in(client, "test-masjid")
    mosque = session.scalars(select(Mosque)).one()  # a fresh copy: the request closed the last one
    mosque.pin_hash = security.hash_pin(OTHER_PIN)
    session.commit()
    assert client.get("/m/test-masjid/edit").status_code == 303


def test_the_session_cookie_is_http_only_and_same_site_lax(client, session):
    make_mosque(session)
    cookie = sign_in(client, "test-masjid").headers["Set-Cookie"]
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie
    assert "Secure" not in cookie  # plain http on a developer's machine
    assert PIN not in cookie


def test_at_an_https_address_the_cookies_are_also_marked_secure(monkeypatch):
    """In production (BASE_URL is https) the browser may send the cookies over https only."""
    try:
        monkeypatch.setenv("BASE_URL", "https://primer.example.org")
        reset_settings()
        app = create_app({"TESTING": True, "DATABASE_URL": "sqlite:///:memory:", "SECRET_KEY": "test"})
        with app.app_context():
            make_mosque(db.session)
        client = app.test_client()
        cookie = sign_in(client, "test-masjid").headers["Set-Cookie"]
        assert cookie.startswith("session=")
        flags = {part.strip() for part in cookie.split(";")[1:]}
        assert {"Secure", "HttpOnly", "SameSite=Lax"} <= flags
        # The language cookie a reader's choice sets is marked the same way.
        chosen = client.get("/m/test-masjid/tonight?lang=ur").headers.getlist("Set-Cookie")
        (language,) = [c for c in chosen if c.startswith("lang=")]
        assert {"Secure", "HttpOnly", "SameSite=Lax"} <= {p.strip() for p in language.split(";")[1:]}
    finally:
        monkeypatch.undo()
        reset_settings()
        db.session.remove()


def test_lead_pages_of_an_unknown_mosque_are_not_found(client):
    for path in ("/m/nobody/edit", "/m/nobody/pin", "/m/nobody/poster", "/m/nobody/created"):
        assert client.get(path).status_code == 404


# -- CSRF --------------------------------------------------------------------------


def _post_paths(app) -> list[str]:
    """One concrete path for every route in the app that takes a POST."""
    paths = []
    for rule in app.url_map.iter_rules():
        if "POST" not in rule.methods:
            continue
        values = {
            name: 1 if type(converter).__name__ == "IntegerConverter" else "test-masjid"
            for name, converter in rule._converters.items()
        }
        paths.append(rule.build(values)[1])
    return paths


def test_every_post_without_a_csrf_token_is_refused(app, client, session):
    make_mosque(session)
    sign_in(client, "test-masjid")
    paths = _post_paths(app)
    assert {"/new", "/m/test-masjid/pin", "/m/test-masjid/edit", "/m/test-masjid/retry",
            "/m/test-masjid/signout"} <= set(paths)
    for path in paths:
        assert client.post(path, data={"pin": PIN}).status_code == 400, path
        wrong = client.post(path, data={"pin": PIN, "csrf_token": "not-the-token"})
        assert wrong.status_code == 400, path
    assert client.get("/m/test-masjid/edit").status_code == 200  # nobody was signed out


def test_a_post_with_no_session_at_all_is_refused(client, session):
    make_mosque(session)
    refused = client.post("/m/test-masjid/pin", data={"pin": PIN, "csrf_token": ""})
    assert refused.status_code == 400
    assert b"expired" in refused.data
    assert client.get("/m/test-masjid/edit").status_code == 303


def test_the_token_is_in_every_form_and_is_accepted(client, session):
    make_mosque(session)
    page = client.get("/m/test-masjid/pin").get_data(as_text=True)
    token = csrf(client)
    assert f'name="csrf_token" value="{token}"' in page
    ok = client.post("/m/test-masjid/pin", data={"pin": PIN, "csrf_token": token})
    assert ok.status_code == 303
    # A script may send it as a header instead.
    out = client.post("/m/test-masjid/signout", headers={"X-CSRF-Token": token})
    assert out.status_code == 303


# -- the client's address ------------------------------------------------------------


def _address(app, hops, forwarded=None, peer="10.0.0.5"):
    app.config["TRUSTED_PROXY_HOPS"] = hops
    headers = {"X-Forwarded-For": forwarded} if forwarded is not None else {}
    with app.test_request_context("/", headers=headers, environ_base={"REMOTE_ADDR": peer}):
        return security.client_address()


def test_without_a_proxy_the_forwarded_header_is_ignored(app):
    assert _address(app, 0, "198.51.100.1", peer="203.0.113.7") == "203.0.113.7"


def test_behind_one_proxy_the_last_entry_is_the_client(app):
    assert _address(app, 1, "203.0.113.7") == "203.0.113.7"
    # Whatever the visitor put in front is not believed.
    assert _address(app, 1, "1.2.3.4, 5.6.7.8, 203.0.113.7") == "203.0.113.7"


def test_behind_two_proxies_the_entry_before_the_last_is_the_client(app):
    assert _address(app, 2, "9.9.9.9, 203.0.113.7, 10.1.1.1") == "203.0.113.7"


def test_a_header_shorter_than_expected_falls_back_to_the_peer(app):
    assert _address(app, 2, "203.0.113.7", peer="10.0.0.5") == "10.0.0.5"
    assert _address(app, 1, None, peer="10.0.0.5") == "10.0.0.5"
    assert _address(app, 1, "not-an-address", peer="10.0.0.5") == "10.0.0.5"


def test_addresses_are_cleaned_before_counting(app):
    assert _address(app, 1, "203.0.113.7:51234") == "203.0.113.7"
    assert _address(app, 1, "::ffff:203.0.113.7") == "203.0.113.7"
    # One home or phone holds a whole IPv6 /64: its addresses count as one.
    one = _address(app, 1, "2001:db8:1:2:aaaa:bbbb:cccc:dddd")
    two = _address(app, 1, "[2001:db8:1:2::1]:443")
    assert one == two == "2001:db8:1:2::/64"


def test_the_default_trusts_one_proxy_only_at_a_public_https_address(app, monkeypatch):
    app.config.pop("TRUSTED_PROXY_HOPS", None)
    monkeypatch.delenv("TRUSTED_PROXY_HOPS", raising=False)
    headers = {"X-Forwarded-For": "203.0.113.7"}
    try:
        monkeypatch.setenv("BASE_URL", "http://localhost:5000")
        reset_settings()
        with app.test_request_context("/", headers=headers, environ_base={"REMOTE_ADDR": "10.0.0.5"}):
            assert security.client_address() == "10.0.0.5"
        monkeypatch.setenv("BASE_URL", "https://primer.example.org")
        reset_settings()
        with app.test_request_context("/", headers=headers, environ_base={"REMOTE_ADDR": "10.0.0.5"}):
            assert security.client_address() == "203.0.113.7"
        monkeypatch.setenv("TRUSTED_PROXY_HOPS", "0")
        reset_settings()
        with app.test_request_context("/", headers=headers, environ_base={"REMOTE_ADDR": "10.0.0.5"}):
            assert security.client_address() == "10.0.0.5"
    finally:
        monkeypatch.undo()
        reset_settings()


@pytest.mark.parametrize(
    "base_url, setting, hops",
    [
        ("http://localhost:5000", "", 0),
        ("https://primer.example.org", "", 1),
        ("https://primer.example.org", "2", 2),
        ("https://primer.example.org", "0", 0),
        ("http://localhost:5000", "1", 1),
        ("https://primer.example.org", "two", 1),  # not a number: the default
        ("https://primer.example.org", "99", 5),  # a typing mistake is capped
        ("https://primer.example.org", "-3", 0),
    ],
)
def test_trusted_proxy_hops_is_a_setting(app, monkeypatch, base_url, setting, hops):
    app.config.pop("TRUSTED_PROXY_HOPS", None)
    try:
        monkeypatch.setenv("BASE_URL", base_url)
        monkeypatch.setenv("TRUSTED_PROXY_HOPS", setting)
        reset_settings()
        assert get_settings().proxy_hops == hops
        with app.test_request_context("/"):
            assert security.proxy_hops() == hops
    finally:
        monkeypatch.undo()
        reset_settings()


# -- the log line that shows what TRUSTED_PROXY_HOPS should be ---------------------------


@pytest.fixture()
def notes(monkeypatch, caplog):
    """The lines ``note_forwarded_chain`` writes, from a process that has written none yet."""
    monkeypatch.setattr(security, "_noted_chains", set())
    caplog.set_level(logging.INFO, logger="app.security")
    return lambda: [r.getMessage() for r in caplog.records if r.name == "app.security"]


def test_more_forwarded_entries_than_trusted_are_noted_once_by_count_only(app, client, session, notes):
    make_mosque(session)
    app.config["TRUSTED_PROXY_HOPS"] = 1
    forwarded = {"X-Forwarded-For": "203.0.113.7, 198.51.100.23"}
    client.get("/m/test-masjid/pin", headers=forwarded)
    (line,) = notes()
    assert "2 address(es) in X-Forwarded-For" in line and "TRUSTED_PROXY_HOPS is 1" in line
    assert "README" in line
    # Never an address, in full or in part.
    for piece in ("203.0.113.7", "198.51.100.23", "203.0", "198.51", "127.0.0.1"):
        assert piece not in line

    # The same finding is not written again: not on the next page view, not on a wrong PIN.
    client.get("/m/test-masjid/pin", headers=forwarded)
    post(client, "/m/test-masjid/pin", {"pin": OTHER_PIN}, headers=forwarded)
    assert len(notes()) == 1


def test_a_chain_that_matches_the_setting_is_not_noted(app, client, session, notes):
    make_mosque(session)
    app.config["TRUSTED_PROXY_HOPS"] = 1
    client.get("/m/test-masjid/pin", headers={"X-Forwarded-For": "203.0.113.7"})
    app.config["TRUSTED_PROXY_HOPS"] = 0
    client.get("/m/test-masjid/pin")  # a developer's machine: no proxy, no header
    assert notes() == []


def test_fewer_forwarded_entries_than_trusted_are_noted_too(app, client, session, notes):
    make_mosque(session)
    app.config["TRUSTED_PROXY_HOPS"] = 2
    client.get("/m/test-masjid/pin", headers={"X-Forwarded-For": "203.0.113.7"})
    (line,) = notes()
    assert "1 address(es)" in line and "fewer than TRUSTED_PROXY_HOPS (2)" in line
    assert "every visitor shares one lock" in line and "203.0.113.7" not in line


def test_made_up_headers_cannot_fill_the_log(app, client, session, notes):
    make_mosque(session)
    app.config["TRUSTED_PROXY_HOPS"] = 1
    for length in range(2, 40):
        made_up = ", ".join(f"10.0.{length}.{i}" for i in range(length))
        client.get("/m/test-masjid/pin", headers={"X-Forwarded-For": made_up})
    lines = notes()
    assert len(lines) <= security.MAX_PROXY_HOPS  # one per different count, and counts are capped
    assert any("more than 5 address(es)" in line for line in lines)
    assert not any("10.0." in line for line in lines)


def test_only_the_pin_page_writes_the_note(app, client, session, notes):
    make_mosque(session)
    app.config["TRUSTED_PROXY_HOPS"] = 1
    forwarded = {"X-Forwarded-For": "203.0.113.7, 198.51.100.23"}
    for path in ("/", "/m/test-masjid/tonight", "/healthz", "/new"):
        client.get(path, headers=forwarded)
    assert notes() == []


def test_the_lockout_follows_the_forwarded_address_not_a_spoofed_one(app, client, session):
    make_mosque(session)
    app.config["TRUSTED_PROXY_HOPS"] = 1
    for i in range(5):
        # The visitor invents a new first entry each time; the proxy's entry stays.
        post(client, "/m/test-masjid/pin", {"pin": OTHER_PIN},
             headers={"X-Forwarded-For": f"10.9.9.{i}, 203.0.113.7"})
    locked = post(client, "/m/test-masjid/pin", {"pin": PIN},
                  headers={"X-Forwarded-For": "10.9.9.99, 203.0.113.7"})
    assert locked.status_code == 429
    elsewhere = post(client, "/m/test-masjid/pin", {"pin": PIN},
                     headers={"X-Forwarded-For": "198.51.100.9"})
    assert elsewhere.status_code == 303


# -- the setup code --------------------------------------------------------------------


def test_the_setup_code_never_matches_when_it_is_not_set(monkeypatch):
    try:
        monkeypatch.setenv("SETUP_CODE", "")
        reset_settings()
        assert not security.setup_code_required()
        assert not security.setup_code_matches("")
        assert not security.setup_code_matches("anything")
        monkeypatch.setenv("SETUP_CODE", "the-code")
        reset_settings()
        assert security.setup_code_required()
        assert security.setup_code_matches("the-code")
        assert security.setup_code_matches("  the-code ")  # pasted with spaces around it
        assert not security.setup_code_matches("the-cod")
        assert not security.setup_code_matches("")
    finally:
        monkeypatch.undo()
        reset_settings()
