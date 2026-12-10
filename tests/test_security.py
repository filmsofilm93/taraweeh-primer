"""The edit PIN, the wrong-PIN lockout, the lead's session, CSRF and the client's address."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from app import security
from app.config import reset_settings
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
    assert PIN not in cookie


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
        with app.test_request_context("/", headers=headers, environ_base={"REMOTE_ADDR": "10.0.0.5"}):
            assert security.client_address() == "10.0.0.5"
    finally:
        monkeypatch.undo()
        reset_settings()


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
        assert not security.creation_open()
        assert not security.setup_code_matches("")
        assert not security.setup_code_matches("anything")
        monkeypatch.setenv("SETUP_CODE", "the-code")
        reset_settings()
        assert security.creation_open()
        assert security.setup_code_matches("the-code")
        assert security.setup_code_matches("  the-code ")  # pasted with spaces around it
        assert not security.setup_code_matches("the-cod")
        assert not security.setup_code_matches("")
    finally:
        monkeypatch.undo()
        reset_settings()
