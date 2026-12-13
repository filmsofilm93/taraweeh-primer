"""The demo mosque: made at start-up, the same after every restart.

It is made with or without DEMO_PIN (Qasim, 13 Dec 2026: "this should be a
complete app WITHOUT having to enter a demo pin"); the setting only opens its
edit page.

The PINs here are made up for the tests.
"""

from __future__ import annotations

import logging
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app import demo, nights, schedule, security
from app.config import reset_settings
from app.models import Mosque, NightSnapshot, Override
from helpers_lead import post

DEMO_PIN = "246813"
NEW_PIN = "97531024"


def demos(session) -> list[Mosque]:
    session.expire_all()
    return list(session.scalars(select(Mosque).where(Mosque.slug == "demo")))


@pytest.fixture()
def demo_pin_setting(monkeypatch):
    """DEMO_PIN as the host's settings would give it."""

    def use(value: str) -> None:
        monkeypatch.setenv("DEMO_PIN", value)
        reset_settings()

    yield use
    monkeypatch.undo()
    reset_settings()


# -- creation ------------------------------------------------------------------


def test_the_demo_is_made_as_the_brief_describes_it(session):
    mosque = demo.ensure_demo(session, DEMO_PIN)
    assert mosque is not None
    (stored,) = demos(session)
    assert stored.name == "Demo Masjid"
    assert stored.slug == "demo"
    assert stored.timezone == "America/Edmonton"
    assert stored.preset == "juz"
    assert stored.show_occasions is True
    assert stored.fixed_night == 8
    assert stored.is_demo
    # Tonight is night 8, whatever the date, with seven past nights behind it.
    now = schedule.get_schedule(session, stored)
    assert now.state == schedule.ACTIVE and now.tonight == 8
    assert stored.first_night == schedule.taraweeh_date(stored) - timedelta(days=7)
    # Its range is the plain one-juz plan: nobody changed a night.
    night = now.night(8)
    plan = {n.number: (n.from_key, n.to_key) for n in nights.compute_nights("juz")}
    assert (night.from_key, night.to_key) == plan[8]


def test_only_the_hash_of_the_pin_is_stored_and_the_pin_is_never_logged(session, caplog):
    with caplog.at_level(logging.DEBUG):
        demo.ensure_demo(session, DEMO_PIN)
    (stored,) = demos(session)
    assert DEMO_PIN not in stored.pin_hash
    assert security.check_pin(stored.pin_hash, DEMO_PIN)
    assert not security.check_pin(stored.pin_hash, NEW_PIN)
    assert DEMO_PIN not in caplog.text
    assert "the demo mosque was created" in caplog.text


def test_the_pin_comes_from_the_setting(session, demo_pin_setting):
    demo_pin_setting(DEMO_PIN)
    assert demo.ensure_demo(session) is not None
    (stored,) = demos(session)
    assert security.check_pin(stored.pin_hash, DEMO_PIN)


# -- no setting, or a setting that cannot be a PIN ------------------------------------


def test_without_the_setting_the_demo_is_there_and_its_edit_page_is_shut(client, session, demo_pin_setting):
    demo_pin_setting("")
    mosque = demo.ensure_demo(session)
    assert mosque is not None and mosque.fixed_night == demo.DEMO_NIGHT
    (stored,) = demos(session)
    assert stored.pin_hash == ""
    home = client.get("/").get_data(as_text=True)
    assert 'href="/m/demo/tonight"' in home and 'href="/m/demo/progress"' in home
    assert client.get("/m/demo/tonight").status_code == 200
    # No PIN opens it: an empty hash matches nothing.
    for pin in (DEMO_PIN, "000000"):
        assert not security.check_pin(stored.pin_hash, pin)
    assert post(client, "/m/demo/pin", {"pin": DEMO_PIN}).status_code == 403


def test_a_pin_set_later_opens_the_demo_made_without_one(client, session, demo_pin_setting):
    demo_pin_setting("")
    first = demo.ensure_demo(session)
    demo_pin_setting(DEMO_PIN)
    assert demo.ensure_demo(session).id == first.id
    (stored,) = demos(session)
    assert security.check_pin(stored.pin_hash, DEMO_PIN)
    assert post(client, "/m/demo/pin", {"pin": DEMO_PIN}).status_code == 303


@pytest.mark.parametrize("bad", ["12345", "12ab56", "1234567890123", "123 456"])
def test_a_setting_that_cannot_be_a_pin_still_makes_a_shut_demo_and_is_not_echoed(session, caplog, bad):
    with caplog.at_level(logging.DEBUG):
        assert demo.ensure_demo(session, bad) is not None
    (stored,) = demos(session)
    assert stored.pin_hash == ""
    assert "DEMO_PIN cannot be used" in caplog.text
    assert bad not in caplog.text


def test_taking_the_setting_away_later_keeps_the_demo_and_its_pin(session, demo_pin_setting):
    demo.ensure_demo(session, DEMO_PIN)
    demo_pin_setting("")
    assert demo.ensure_demo(session) is not None
    (stored,) = demos(session)
    assert security.check_pin(stored.pin_hash, DEMO_PIN)


def test_a_bad_setting_later_keeps_the_pin_it_had(session):
    demo.ensure_demo(session, DEMO_PIN)
    assert demo.ensure_demo(session, "12ab56") is not None
    (stored,) = demos(session)
    assert security.check_pin(stored.pin_hash, DEMO_PIN)


# -- the same after every restart ---------------------------------------------------


def test_a_second_start_changes_nothing(session, caplog):
    first = demo.ensure_demo(session, DEMO_PIN)
    first_id, first_hash, first_night = first.id, first.pin_hash, first.first_night
    with caplog.at_level(logging.INFO):
        for _ in range(3):
            assert demo.ensure_demo(session, DEMO_PIN).id == first_id
    (stored,) = demos(session)
    # Not even the hash is rewritten: a lead session opened before the restart still holds.
    assert (stored.id, stored.pin_hash, stored.first_night) == (first_id, first_hash, first_night)
    assert session.scalar(select(func.count()).select_from(Mosque)) == 1
    assert "created" not in caplog.text and "brought in line" not in caplog.text


def test_a_changed_pin_replaces_the_hash(session, caplog):
    demo.ensure_demo(session, DEMO_PIN)
    old_hash = demos(session)[0].pin_hash
    with caplog.at_level(logging.INFO):
        demo.ensure_demo(session, NEW_PIN)
    (stored,) = demos(session)
    assert stored.pin_hash != old_hash
    assert security.check_pin(stored.pin_hash, NEW_PIN)
    assert not security.check_pin(stored.pin_hash, DEMO_PIN)
    assert "brought in line: pin" in caplog.text
    assert NEW_PIN not in caplog.text and DEMO_PIN not in caplog.text


def test_the_new_pin_opens_the_edit_page_and_the_old_one_no_longer_does(client, session):
    demo.ensure_demo(session, DEMO_PIN)
    assert post(client, "/m/demo/pin", {"pin": DEMO_PIN}).status_code == 303
    assert client.get("/m/demo/edit").status_code == 200

    demo.ensure_demo(session, NEW_PIN)
    # The session opened with the old PIN ended with it.
    assert client.get("/m/demo/edit").status_code == 303
    assert post(client, "/m/demo/pin", {"pin": DEMO_PIN}).status_code == 403
    assert post(client, "/m/demo/pin", {"pin": NEW_PIN}).status_code == 303
    assert client.get("/m/demo/edit").status_code == 200


def test_a_demo_that_drifted_is_brought_back_in_line(session):
    mosque = demo.ensure_demo(session, DEMO_PIN)
    plan = {n.number: (n.from_key, n.to_key) for n in nights.compute_nights("juz")}
    mosque.name = "Something Else"
    mosque.preset = "finish27"
    mosque.timezone = "Asia/Karachi"
    mosque.show_occasions = False
    mosque.fixed_night = 3
    session.add(Override(mosque_id=mosque.id, night=2, end_key="2:200"))
    # A past night recorded with another end, and a night beyond the demo's tonight.
    session.add(NightSnapshot(mosque_id=mosque.id, night=2, from_key="2:142", to_key="2:200"))
    session.add(NightSnapshot(mosque_id=mosque.id, night=1, from_key=plan[1][0], to_key=plan[1][1]))
    session.add(NightSnapshot(mosque_id=mosque.id, night=9, from_key=plan[9][0], to_key=plan[9][1]))
    session.commit()

    demo.ensure_demo(session, DEMO_PIN)
    (stored,) = demos(session)
    assert (stored.name, stored.preset, stored.timezone) == ("Demo Masjid", "juz", "America/Edmonton")
    assert stored.show_occasions is True and stored.fixed_night == 8
    assert session.scalar(select(func.count()).select_from(Override)) == 0
    kept = {row.night for row in session.scalars(select(NightSnapshot))}
    assert kept == {1}  # the one that already matched the plain plan
    now = schedule.get_schedule(session, stored)
    assert now.tonight == 8
    assert [(now.night(n).from_key, now.night(n).to_key) for n in (2, 8)] == [plan[2], plan[8]]


def test_a_start_set_on_the_demos_tonight_is_taken_away_at_the_next_start(session):
    """The demo never saves a range; if a row with a start got in anyway, a start-up removes it."""
    mosque = demo.ensure_demo(session, DEMO_PIN)
    plan = {n.number: (n.from_key, n.to_key) for n in nights.compute_nights("juz")}
    start, end = plan[20][0], plan[20][1]  # a range far from night 8's own
    session.add(Override(mosque_id=mosque.id, night=8, end_key=end, start_key=start))
    session.commit()
    moved = schedule.get_schedule(session, mosque)
    assert (moved.night(8).from_key, moved.night(8).to_key) == (start, end)

    demo.ensure_demo(session, DEMO_PIN)
    (stored,) = demos(session)
    assert session.scalar(select(func.count()).select_from(Override)) == 0
    now = schedule.get_schedule(session, stored)
    assert now.tonight == 8 and (now.night(8).from_key, now.night(8).to_key) == plan[8]
    assert (now.night(9).from_key, now.night(9).to_key) == plan[9]


def test_the_demo_previews_a_start_and_keeps_nothing(session):
    mosque = demo.ensure_demo(session, DEMO_PIN)
    plan = {n.number: (n.from_key, n.to_key) for n in nights.compute_nights("juz")}
    start = plan[20][0]
    shown = schedule.set_tonight_range(session, mosque, start)
    assert shown.night(8).from_key == start and shown.night(8).source == "override"
    assert session.scalar(select(func.count()).select_from(Override)) == 0
    now = schedule.get_schedule(session, mosque)
    assert (now.night(8).from_key, now.night(8).to_key) == plan[8]


def test_two_processes_making_it_at_the_same_moment_end_with_one_demo(session, monkeypatch):
    # The other process's row is already there, but this one looked a moment too early.
    demo.ensure_demo(session, DEMO_PIN)
    real_find = demo.find_demo
    looks = []

    def looked_too_early(s):
        looks.append(1)
        return None if len(looks) == 1 else real_find(s)

    monkeypatch.setattr(demo, "find_demo", looked_too_early)
    mosque = demo.ensure_demo(session, DEMO_PIN)
    assert mosque is not None and len(looks) == 2
    assert len(demos(session)) == 1


# -- what a visitor sees ------------------------------------------------------------


def test_home_links_to_the_demo_and_its_tonight_is_night_eight(client, session):
    demo.ensure_demo(session, DEMO_PIN)
    assert 'href="/m/demo/tonight"' in client.get("/").get_data(as_text=True)
    page = client.get("/m/demo/tonight").get_data(as_text=True)
    assert "Demo Masjid" in page and "Night 8" in page
    # No primer is stored for night 8 in this test: the page says so and is not "Preparing".
    assert 'data-state="preparing"' not in page
    assert "data-refresh" not in page
