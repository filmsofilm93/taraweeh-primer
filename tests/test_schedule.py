"""Tonight, time zones and the frozen record of past nights (app/schedule.py).

Every test passes its own "now", so nothing here depends on today's date.
No verse text appears: only verse keys, checked against data/quarters.json.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import delete, event, func, insert, select, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.exc import OperationalError

from app import db
from app import schedule as schedule_module
from app.models import Mosque, NightSnapshot, Override
from app.nights import DEFAULT_PRESET, PRESETS, Night, compute_nights, max_end, preset_end
from app.quran_meta import get_meta
from app.schedule import (
    ACTIVE,
    BEFORE,
    COMPLETE,
    RangeError,
    clear_tonight_override,
    get_schedule,
    local_now,
    preview_schedule,
    set_tonight_end,
    taraweeh_date,
    tonight_number,
)

META = get_meta()
UTC = timezone.utc
FIRST_NIGHT = date(2027, 2, 8)
NIGHT_COUNTS = {"juz": 30, "finish27": 27, "finish29": 29}
PLAIN = {name: compute_nights(name) for name in PRESETS}
EDMONTON = "America/Edmonton"
#: West of UTC, east of UTC, a half-hour zone, and both ends of the date line.
ZONES = [
    EDMONTON,
    "Asia/Karachi",
    "Asia/Kolkata",
    "Europe/London",
    "Pacific/Auckland",
    "Pacific/Kiritimati",
    "Pacific/Pago_Pago",
    "UTC",
]


# -- helpers ------------------------------------------------------------------


def unsaved_mosque(**fields) -> Mosque:
    values = dict(
        slug="masjid",
        name="Test Masjid",
        city="",
        timezone=EDMONTON,
        pin_hash="not-a-real-hash",
        preset="juz",
        first_night=FIRST_NIGHT,
        fixed_night=None,
    )
    values.update(fields)
    return Mosque(**values)


def make_mosque(session, **fields) -> Mosque:
    mosque = unsaved_mosque(**fields)
    session.add(mosque)
    session.commit()
    return mosque


def local(zone: str, year: int, month: int, day: int, hour: int, minute: int = 0) -> datetime:
    """A time on the clock in ``zone``, as the UTC instant the app is given."""
    return datetime(year, month, day, hour, minute, tzinfo=ZoneInfo(zone)).astimezone(UTC)


def night_at(mosque: Mosque, night: int, hour: int = 21, minute: int = 0) -> datetime:
    """``hour:minute`` by the mosque's clock on the calendar date of a night's evening."""
    day = mosque.first_night + timedelta(days=night - 1)
    return local(mosque.timezone, day.year, day.month, day.day, hour, minute)


def ranges(night_list) -> list[tuple[str, str]]:
    return [(n.from_key, n.to_key) for n in night_list]


def snapshots(session, mosque) -> dict[int, tuple[str, str]]:
    rows = session.execute(
        select(NightSnapshot.night, NightSnapshot.from_key, NightSnapshot.to_key).where(
            NightSnapshot.mosque_id == mosque.id
        )
    )
    return {night: (from_key, to_key) for night, from_key, to_key in rows}


def snapshot_rows(session, mosque) -> dict[int, tuple]:
    """Each stored night with its row id and time of writing, to prove a row was left alone."""
    rows = session.execute(
        select(
            NightSnapshot.night,
            NightSnapshot.id,
            NightSnapshot.from_key,
            NightSnapshot.to_key,
            NightSnapshot.created_at,
        ).where(NightSnapshot.mosque_id == mosque.id)
    )
    return {row[0]: tuple(row[1:]) for row in rows}


def overrides(session, mosque) -> dict[int, str]:
    rows = session.execute(
        select(Override.night, Override.end_key).where(Override.mosque_id == mosque.id)
    )
    return dict(rows.all())


def assert_tiles_the_quran(night_list) -> None:
    assert night_list[0].from_key == "1:1"
    assert night_list[-1].to_key == "114:6"
    for earlier, later in zip(night_list, night_list[1:]):
        assert later.from_key == META.next_key(earlier.to_key), (earlier, later)


def clock_change_day(zone: str, year: int) -> date | None:
    """A day in ``year`` on which the zone's clocks changed before noon, if there is one."""
    tz = ZoneInfo(zone)
    day = date(year, 1, 2)
    while day.year == year:
        noon = datetime(day.year, day.month, day.day, 12, tzinfo=tz)
        yesterday = day - timedelta(days=1)
        noon_before = datetime(yesterday.year, yesterday.month, yesterday.day, 12, tzinfo=tz)
        if noon.utcoffset() != noon_before.utcoffset():
            return day
        day += timedelta(days=1)
    return None


@pytest.fixture()
def statements(app):
    """The first word of every SQL statement sent to the database, plus COMMIT."""
    seen: list[str] = []
    engine = db.get_engine()

    def on_execute(conn, cursor, statement, parameters, context, executemany):
        seen.append(statement.split(None, 1)[0].upper())

    def on_commit(conn):
        seen.append("COMMIT")

    event.listen(engine, "before_cursor_execute", on_execute)
    event.listen(engine, "commit", on_commit)
    yield seen
    event.remove(engine, "before_cursor_execute", on_execute)
    event.remove(engine, "commit", on_commit)


# -- the clock ------------------------------------------------------------------


@pytest.mark.parametrize("zone", ZONES)
def test_the_night_rolls_over_at_noon_in_the_mosques_time_zone(zone):
    mosque = unsaved_mosque(timezone=zone)
    assert taraweeh_date(mosque, local(zone, 2027, 2, 8, 11, 59)) == date(2027, 2, 7)
    assert taraweeh_date(mosque, local(zone, 2027, 2, 8, 12, 0)) == date(2027, 2, 8)
    assert taraweeh_date(mosque, local(zone, 2027, 2, 8, 12, 1)) == date(2027, 2, 8)

    assert tonight_number(mosque, local(zone, 2027, 2, 8, 11, 59)) == 0
    assert tonight_number(mosque, local(zone, 2027, 2, 8, 12, 0)) == 1
    assert tonight_number(mosque, local(zone, 2027, 2, 8, 12, 1)) == 1
    assert tonight_number(mosque, local(zone, 2027, 2, 8, 23, 59)) == 1
    # After midnight it is still the same night, until noon.
    assert tonight_number(mosque, local(zone, 2027, 2, 9, 0, 1)) == 1
    assert tonight_number(mosque, local(zone, 2027, 2, 9, 11, 59)) == 1
    assert tonight_number(mosque, local(zone, 2027, 2, 9, 12, 1)) == 2


def test_noon_is_exact_to_the_second():
    mosque = unsaved_mosque()
    noon = local(EDMONTON, 2027, 2, 8, 12, 0)
    assert tonight_number(mosque, noon - timedelta(microseconds=1)) == 0
    assert tonight_number(mosque, noon) == 1


def test_one_instant_is_a_different_night_in_different_places():
    instant = datetime(2027, 2, 9, 8, 0, tzinfo=UTC)
    # Still the small hours of the 9th in Alberta, already afternoon in Pakistan.
    assert local_now(unsaved_mosque(timezone=EDMONTON), instant).hour < 12
    assert local_now(unsaved_mosque(timezone="Asia/Karachi"), instant).hour >= 12
    assert tonight_number(unsaved_mosque(timezone=EDMONTON), instant) == 1
    assert tonight_number(unsaved_mosque(timezone="Pacific/Pago_Pago"), instant) == 1
    assert tonight_number(unsaved_mosque(timezone="Asia/Karachi"), instant) == 2
    assert tonight_number(unsaved_mosque(timezone="Pacific/Kiritimati"), instant) == 2


@pytest.mark.parametrize("zone", ["Europe/London", "Pacific/Auckland", "America/New_York"])
def test_noon_is_noon_on_a_day_the_clocks_change(zone):
    for year in (2027, 2028):
        day = clock_change_day(zone, year)
        if day is None:
            continue
        mosque = unsaved_mosque(timezone=zone, first_night=day)
        before_noon = local(zone, day.year, day.month, day.day, 11, 59)
        at_noon = local(zone, day.year, day.month, day.day, 12, 0)
        assert taraweeh_date(mosque, before_noon) == day - timedelta(days=1)
        assert taraweeh_date(mosque, at_noon) == day
        assert tonight_number(mosque, before_noon) == 0
        assert tonight_number(mosque, at_noon) == 1
        return
    pytest.skip(f"{zone} has no clock change in the time zone data")


def test_local_now_is_the_same_instant_on_the_mosques_clock():
    mosque = unsaved_mosque(timezone="Asia/Karachi")
    instant = local("Asia/Karachi", 2027, 2, 8, 12, 1)
    shown = local_now(mosque, instant)
    assert shown == instant
    assert (shown.year, shown.month, shown.day, shown.hour, shown.minute) == (2027, 2, 8, 12, 1)
    assert shown.utcoffset() == ZoneInfo("Asia/Karachi").utcoffset(shown.replace(tzinfo=None))
    # A time with no zone is taken as UTC; a time in another zone is converted.
    assert local_now(mosque, instant.replace(tzinfo=None)) == shown
    assert local_now(mosque, instant.astimezone(ZoneInfo(EDMONTON))) == shown


def test_local_now_reads_the_clock_when_no_time_is_given():
    shown = local_now(unsaved_mosque())
    assert shown.tzinfo is not None
    assert abs(shown - datetime.now(UTC)) < timedelta(seconds=10)
    assert isinstance(tonight_number(unsaved_mosque()), int)


@pytest.mark.parametrize(
    "name",
    ["Mars/Olympus_Mons", "", "   ", "not a zone", "America", "UTC+25", "../../etc/passwd",
     "/etc/localtime", None],
)
def test_an_unknown_time_zone_counts_as_utc(name):
    mosque = unsaved_mosque(timezone=name)
    assert local_now(mosque, datetime(2027, 2, 8, 12, 1, tzinfo=UTC)).utcoffset() == timedelta(0)
    assert tonight_number(mosque, datetime(2027, 2, 8, 11, 59, tzinfo=UTC)) == 0
    assert tonight_number(mosque, datetime(2027, 2, 8, 12, 1, tzinfo=UTC)) == 1


def test_spaces_around_a_zone_name_are_forgiven():
    instant = datetime(2027, 2, 8, 12, 1, tzinfo=UTC)
    padded = local_now(unsaved_mosque(timezone=f"  {EDMONTON} "), instant)
    assert padded.utcoffset() == local_now(unsaved_mosque(), instant).utcoffset() != timedelta(0)


def test_the_first_nights_date_sets_night_1():
    mosque = unsaved_mosque()
    evening = local(EDMONTON, 2027, 2, 12, 21)
    assert tonight_number(mosque, evening) == 5
    mosque.first_night = date(2027, 2, 12)
    assert tonight_number(mosque, evening) == 1
    mosque.first_night = date(2027, 2, 13)
    assert tonight_number(mosque, evening) == 0
    mosque.first_night = date(2027, 3, 1)
    assert tonight_number(mosque, evening) == -16
    mosque.first_night = date(2027, 1, 1)  # across a month's end
    assert tonight_number(mosque, evening) == 43


def test_a_fixed_night_wins_whatever_the_date():
    mosque = unsaved_mosque(fixed_night=8)
    for instant in (
        local(EDMONTON, 2020, 1, 1, 9),
        local(EDMONTON, 2027, 2, 8, 11, 59),
        local(EDMONTON, 2027, 2, 8, 12, 1),
        local(EDMONTON, 2027, 3, 30, 23),
        local(EDMONTON, 2031, 7, 4, 3),
    ):
        assert tonight_number(mosque, instant) == 8
    assert tonight_number(mosque) == 8


# -- before, during and after ---------------------------------------------------


def test_before_the_first_night(session, statements):
    mosque = make_mosque(session)
    statements.clear()
    schedule = get_schedule(session, mosque, night_at(mosque, 1, 11, 59))
    assert (schedule.tonight, schedule.state) == (0, BEFORE)
    assert schedule.tonight_night is None
    assert schedule.tomorrow_night == Night(1, "1:1", "2:141", "preset")
    assert schedule.past_nights == ()
    assert schedule.nights == tuple(PLAIN["juz"])
    assert schedule.last_night == 30

    a_week_early = get_schedule(session, mosque, night_at(mosque, -6))
    assert (a_week_early.tonight, a_week_early.state) == (-6, BEFORE)
    assert a_week_early.tonight_night is None
    assert a_week_early.tomorrow_night is None
    assert a_week_early.past_nights == ()

    assert snapshots(session, mosque) == {}
    assert set(statements) == {"SELECT"}


def test_night_1_begins_at_noon_on_the_first_nights_date(session):
    mosque = make_mosque(session)
    schedule = get_schedule(session, mosque, night_at(mosque, 1, 12, 0))
    assert (schedule.tonight, schedule.state) == (1, ACTIVE)
    assert schedule.tonight_night == Night(1, "1:1", "2:141", "preset")
    assert schedule.tomorrow_night == Night(2, "2:142", "2:252", "preset")
    assert schedule.past_nights == ()
    assert schedule.mosque_id == mosque.id
    assert snapshots(session, mosque) == {1: ("1:1", "2:141")}


@pytest.mark.parametrize("preset", sorted(PRESETS))
def test_the_last_night_and_the_khatm(session, statements, preset):
    mosque = make_mosque(session, preset=preset)
    last = NIGHT_COUNTS[preset]

    on_the_last_night = get_schedule(session, mosque, night_at(mosque, last))
    assert (on_the_last_night.tonight, on_the_last_night.state) == (last, ACTIVE)
    assert on_the_last_night.last_night == last
    assert on_the_last_night.tonight_night.to_key == "114:6"
    assert on_the_last_night.tomorrow_night is None
    assert len(on_the_last_night.past_nights) == last - 1

    the_morning_after = get_schedule(session, mosque, night_at(mosque, last + 1, 11, 59))
    assert the_morning_after.state == ACTIVE

    after = get_schedule(session, mosque, night_at(mosque, last + 1, 12, 1))
    assert (after.tonight, after.state) == (last + 1, COMPLETE)
    assert after.tonight_night is None
    assert after.tomorrow_night is None
    assert ranges(after.past_nights) == ranges(PLAIN[preset])
    assert all(night.source == "frozen" for night in after.nights)
    assert snapshots(session, mosque) == dict(enumerate(ranges(PLAIN[preset]), start=1))

    statements.clear()
    much_later = get_schedule(session, mosque, night_at(mosque, last + 200))
    assert much_later.state == COMPLETE
    assert much_later.nights == after.nights
    assert set(statements) == {"SELECT"}


# -- the frozen record ------------------------------------------------------------


def test_a_page_view_records_every_night_up_to_tonight(session):
    mosque = make_mosque(session)
    schedule = get_schedule(session, mosque, night_at(mosque, 3))
    assert (schedule.tonight, schedule.state) == (3, ACTIVE)
    assert snapshots(session, mosque) == {
        1: ("1:1", "2:141"),
        2: ("2:142", "2:252"),
        3: ("2:253", "3:92"),
    }
    assert ranges(schedule.nights) == ranges(PLAIN["juz"])
    assert [n.source for n in schedule.nights[:4]] == ["frozen", "frozen", "preset", "preset"]
    assert [n.number for n in schedule.past_nights] == [1, 2]
    assert schedule.tonight_night.number == 3
    assert schedule.tomorrow_night.number == 4


def test_a_second_page_view_writes_nothing(session, statements):
    mosque = make_mosque(session)
    statements.clear()
    first = get_schedule(session, mosque, night_at(mosque, 3))
    assert "INSERT" in statements and "COMMIT" in statements

    statements.clear()
    for moment in (night_at(mosque, 3), night_at(mosque, 3, 23, 59), night_at(mosque, 4, 11, 59)):
        assert get_schedule(session, mosque, moment) == first
    # Three page views: two small reads each, no write and no commit.
    assert set(statements) == {"SELECT"}
    assert len(statements) <= 6


def test_the_page_view_commits_the_record_itself(session):
    mosque = make_mosque(session)
    get_schedule(session, mosque, night_at(mosque, 2))
    session.rollback()  # a reader's route never commits; the record must survive that
    assert snapshots(session, mosque) == {1: ("1:1", "2:141"), 2: ("2:142", "2:252")}


def test_a_page_view_that_changes_nothing_does_not_commit(session):
    mosque = make_mosque(session)
    now = night_at(mosque, 2)
    get_schedule(session, mosque, now)
    mosque.name = "A name nobody saved"
    get_schedule(session, mosque, now)
    session.rollback()
    assert session.scalar(select(Mosque.name).where(Mosque.id == mosque.id)) == "Test Masjid"


def test_the_next_noon_freezes_tonight_and_opens_the_next_night(session):
    mosque = make_mosque(session)
    get_schedule(session, mosque, night_at(mosque, 3))
    kept = snapshot_rows(session, mosque)

    still_night_3 = get_schedule(session, mosque, night_at(mosque, 4, 11, 59))
    assert still_night_3.tonight == 3
    assert snapshot_rows(session, mosque) == kept

    night_4 = get_schedule(session, mosque, night_at(mosque, 4, 12, 1))
    assert night_4.tonight == 4
    assert night_4.night(3) == Night(3, "2:253", "3:92", "frozen")
    now_kept = snapshot_rows(session, mosque)
    assert sorted(now_kept) == [1, 2, 3, 4]
    assert {n: now_kept[n] for n in (1, 2, 3)} == kept  # same rows, never rewritten
    assert now_kept[4][1:3] == ("3:93", "4:23")


def test_past_nights_never_change(session):
    """View night 3, then change the preset, tonight's end and the first night's date."""
    mosque = make_mosque(session)
    now = night_at(mosque, 3)
    viewed = get_schedule(session, mosque, now)
    kept = snapshot_rows(session, mosque)
    nights_1_and_2 = [("1:1", "2:141"), ("2:142", "2:252")]
    assert ranges(viewed.nights[:2]) == nights_1_and_2

    # The preset: tonight and later nights follow it, nights 1 and 2 do not.
    mosque.preset = "finish27"
    session.commit()
    new_preset = get_schedule(session, mosque, now)
    assert ranges(new_preset.nights[:2]) == nights_1_and_2
    assert new_preset.night(3) == Night(3, "2:253", preset_end("2:253", 9), "preset")
    assert new_preset.night(3).to_key != viewed.night(3).to_key
    assert ranges(new_preset.nights[:2]) != ranges(PLAIN["finish27"][:2])
    assert_tiles_the_quran(new_preset.nights)

    # Tonight's end.
    new_end = set_tonight_end(session, mosque, "3:50", now)
    assert ranges(new_end.nights[:2]) == nights_1_and_2
    assert new_end.night(3) == Night(3, "2:253", "3:50", "override")

    # The first night's date, a day earlier: tonight is night 4, and night 3
    # joins the past as it was last shown.
    mosque.first_night = FIRST_NIGHT - timedelta(days=1)
    session.commit()
    new_date = get_schedule(session, mosque, now)
    assert new_date.tonight == 4
    assert ranges(new_date.nights[:3]) == nights_1_and_2 + [("2:253", "3:50")]
    assert [n.source for n in new_date.nights[:4]] == ["frozen", "frozen", "frozen", "preset"]
    assert new_date.night(4).from_key == "3:51"

    # And once more, with everything changed again.
    mosque.preset = "finish29"
    session.commit()
    set_tonight_end(session, mosque, "3:120", now)
    final = get_schedule(session, mosque, now)
    assert ranges(final.nights[:3]) == nights_1_and_2 + [("2:253", "3:50")]
    assert final.night(4) == Night(4, "3:51", "3:120", "override")
    assert_tiles_the_quran(final.nights)

    # The stored rows of nights 1 and 2 are the very rows written at the first view.
    rows = snapshot_rows(session, mosque)
    assert {n: rows[n] for n in (1, 2)} == {n: kept[n] for n in (1, 2)}
    assert snapshots(session, mosque) == {
        1: ("1:1", "2:141"),
        2: ("2:142", "2:252"),
        3: ("2:253", "3:50"),
        4: ("3:51", "3:120"),
    }


def test_tonights_record_follows_tonights_range_while_it_is_tonight(session):
    mosque = make_mosque(session)
    now = night_at(mosque, 3)
    get_schedule(session, mosque, now)
    kept = snapshot_rows(session, mosque)
    assert kept[3][1:3] == ("2:253", "3:92")

    mosque.preset = "finish27"
    session.commit()
    schedule = get_schedule(session, mosque, now)
    rows = snapshot_rows(session, mosque)
    assert rows[3][1:3] == (schedule.night(3).from_key, schedule.night(3).to_key)
    assert rows[3][1:3] == ("2:253", preset_end("2:253", 9)) != kept[3][1:3]
    assert rows[3][0] == kept[3][0]  # the same row, brought up to date
    assert {n: rows[n] for n in (1, 2)} == {n: kept[n] for n in (1, 2)}


def test_moving_the_first_night_later_plans_the_unrecited_nights_again(session):
    mosque = make_mosque(session)
    now = night_at(mosque, 5)
    get_schedule(session, mosque, now)
    kept = snapshot_rows(session, mosque)
    assert sorted(kept) == [1, 2, 3, 4, 5]

    # Two days later, and a new preset: tonight is night 3.
    mosque.first_night = FIRST_NIGHT + timedelta(days=2)
    mosque.preset = "finish27"
    session.commit()
    schedule = get_schedule(session, mosque, now)
    assert (schedule.tonight, schedule.state) == (3, ACTIVE)
    assert ranges(schedule.nights[:2]) == ranges(PLAIN["juz"][:2])
    assert schedule.night(3) == Night(3, "2:253", preset_end("2:253", 9), "preset")
    assert schedule.night(4).source == "preset"
    assert schedule.night(4).to_key == preset_end(schedule.night(4).from_key, 9)
    assert_tiles_the_quran(schedule.nights)

    rows = snapshot_rows(session, mosque)
    assert sorted(rows) == [1, 2, 3]  # nights 4 and 5 are not past or tonight any more
    assert {n: rows[n] for n in (1, 2)} == {n: kept[n] for n in (1, 2)}
    assert rows[3][1:3] == ("2:253", preset_end("2:253", 9))

    # Later still, past today: taraweeh has not started, nothing is frozen.
    mosque.first_night = FIRST_NIGHT + timedelta(days=30)
    session.commit()
    not_started = get_schedule(session, mosque, now)
    assert not_started.state == BEFORE
    assert not_started.nights == tuple(PLAIN["finish27"])
    assert snapshots(session, mosque) == {}


def test_moving_the_first_night_earlier_keeps_what_was_shown(session):
    mosque = make_mosque(session)
    now = night_at(mosque, 3)
    set_tonight_end(session, mosque, "3:50", now)

    # Two days earlier, and a new preset: tonight is night 5.
    mosque.first_night = FIRST_NIGHT - timedelta(days=2)
    mosque.preset = "finish27"
    session.commit()
    schedule = get_schedule(session, mosque, now)
    assert schedule.tonight == 5
    # Nights 1 to 3 as they were shown; night 4, which nobody saw, under the
    # rules as they stand now; all four are past nights from here on.
    night_4 = ("3:51", preset_end("3:51", 9))
    assert ranges(schedule.nights[:4]) == ranges(PLAIN["juz"][:2]) + [("2:253", "3:50"), night_4]
    assert [n.source for n in schedule.nights[:5]] == ["frozen"] * 4 + ["preset"]
    assert snapshots(session, mosque) == dict(enumerate(ranges(schedule.nights[:5]), start=1))
    assert_tiles_the_quran(schedule.nights)

    mosque.preset = "juz"
    session.commit()
    again = get_schedule(session, mosque, now)
    assert again.nights[:4] == schedule.nights[:4]


def test_nights_nobody_opened_are_recorded_when_next_needed(session):
    mosque = make_mosque(session)
    get_schedule(session, mosque, night_at(mosque, 1))
    assert sorted(snapshots(session, mosque)) == [1]

    now = night_at(mosque, 6)
    schedule = get_schedule(session, mosque, now)
    assert snapshots(session, mosque) == dict(enumerate(ranges(PLAIN["juz"][:6]), start=1))
    assert [n.source for n in schedule.past_nights] == ["frozen"] * 5

    mosque.preset = "finish29"
    session.commit()
    changed = get_schedule(session, mosque, now)
    assert ranges(changed.nights[:5]) == ranges(PLAIN["juz"][:5])
    assert changed.night(6).to_key == preset_end(changed.night(6).from_key, 9)


def test_two_page_views_at_the_same_moment_record_a_night_once(session, monkeypatch):
    mosque = make_mosque(session)
    now = night_at(mosque, 3)
    write_record = schedule_module._write_record

    def another_view_gets_there_first(sess, mosque_id, plan):
        # Between this view's read and its write, another request records the same nights.
        sess.execute(
            insert(NightSnapshot),
            [
                {"mosque_id": mosque_id, "night": number, "from_key": start, "to_key": end}
                for number, (start, end) in plan.add.items()
            ],
        )
        write_record(sess, mosque_id, plan)

    monkeypatch.setattr(schedule_module, "_write_record", another_view_gets_there_first)
    schedule = get_schedule(session, mosque, now)
    assert schedule.tonight == 3
    assert ranges(schedule.nights) == ranges(PLAIN["juz"])
    assert snapshots(session, mosque) == dict(enumerate(ranges(PLAIN["juz"][:3]), start=1))
    count = session.scalar(select(func.count()).select_from(NightSnapshot))
    assert count == 3


def test_a_save_and_a_page_view_at_the_same_moment_leave_the_right_record(session, monkeypatch):
    mosque = make_mosque(session)
    now = night_at(mosque, 3)
    write_record = schedule_module._write_record
    passes = []

    def a_page_view_gets_there_first(sess, mosque_id, plan):
        if not passes:
            # A page view that had not yet seen the new end records the preset's nights.
            sess.execute(
                insert(NightSnapshot),
                [
                    {"mosque_id": mosque_id, "night": number, "from_key": start, "to_key": end}
                    for number, (start, end) in enumerate(ranges(PLAIN["juz"][:3]), start=1)
                ],
            )
        passes.append(plan)
        write_record(sess, mosque_id, plan)

    monkeypatch.setattr(schedule_module, "_write_record", a_page_view_gets_there_first)
    schedule = set_tonight_end(session, mosque, "3:50", now)
    assert schedule.tonight_night == Night(3, "2:253", "3:50", "override")
    # Tonight's record was brought up to date in a second pass; nothing was duplicated.
    assert len(passes) == 2
    assert snapshots(session, mosque) == {
        1: ("1:1", "2:141"),
        2: ("2:142", "2:252"),
        3: ("2:253", "3:50"),
    }
    assert session.scalar(select(func.count()).select_from(NightSnapshot)) == 3


def test_a_failed_record_write_does_not_break_the_page_view(session, monkeypatch):
    mosque = make_mosque(session)
    now = night_at(mosque, 2)
    mosque.name = "Work in progress"  # the caller's own unsaved change

    def broken(sess, mosque_id, plan):
        raise OperationalError("INSERT INTO night_snapshot", {}, Exception("database is locked"))

    monkeypatch.setattr(schedule_module, "_write_record", broken)
    schedule = get_schedule(session, mosque, now)
    assert (schedule.tonight, schedule.state) == (2, ACTIVE)
    assert ranges(schedule.nights) == ranges(PLAIN["juz"])
    assert snapshots(session, mosque) == {}
    # The caller's change is still waiting in its session, neither lost nor committed.
    assert session.scalar(select(Mosque.name).where(Mosque.id == mosque.id)) == "Work in progress"
    session.rollback()
    assert session.scalar(select(Mosque.name).where(Mosque.id == mosque.id)) == "Test Masjid"

    monkeypatch.undo()  # the next page view tries again
    get_schedule(session, mosque, now)
    assert sorted(snapshots(session, mosque)) == [1, 2]


def test_a_failed_save_is_reported_to_the_lead(session, monkeypatch):
    mosque = make_mosque(session)
    now = night_at(mosque, 2)
    get_schedule(session, mosque, now)

    def broken(sess, mosque_id, plan):
        raise OperationalError("UPDATE night_snapshot", {}, Exception("database is locked"))

    monkeypatch.setattr(schedule_module, "_write_record", broken)
    with pytest.raises(OperationalError):
        set_tonight_end(session, mosque, "2:200", now)
    session.rollback()
    assert overrides(session, mosque) == {}
    assert snapshots(session, mosque)[2] == ("2:142", "2:252")


def test_the_schedule_sees_rows_added_behind_a_loaded_mosque(session):
    """Overrides and snapshots are read fresh, not from lists the session loaded earlier."""
    mosque = make_mosque(session)
    now = night_at(mosque, 2)
    assert mosque.overrides == [] and mosque.snapshots == []  # both lists are loaded now
    session.add(Override(mosque_id=mosque.id, night=2, end_key="2:200"))
    session.commit()
    schedule = get_schedule(session, mosque, now)
    assert schedule.tonight_night == Night(2, "2:142", "2:200", "override")
    # And the mosque's own lists are read again after the record changed.
    assert sorted(s.night for s in mosque.snapshots) == [1, 2]


def test_a_mosque_added_a_moment_ago_gets_its_record(session):
    mosque = unsaved_mosque()
    session.add(mosque)  # not flushed: no id yet
    schedule = get_schedule(session, mosque, night_at(mosque, 2))
    assert mosque.id is not None
    assert schedule.mosque_id == mosque.id
    assert sorted(snapshots(session, mosque)) == [1, 2]


def test_a_mosque_that_is_not_in_the_database_is_only_calculated(session, statements):
    mosque = unsaved_mosque(preset="finish29")
    statements.clear()
    schedule = get_schedule(session, mosque, night_at(mosque, 4))
    assert (schedule.tonight, schedule.state) == (4, ACTIVE)
    assert ranges(schedule.nights) == ranges(PLAIN["finish29"])
    assert preview_schedule(session, mosque, now_utc=night_at(mosque, 4)) == schedule
    assert statements == []
    with pytest.raises(ValueError):
        set_tonight_end(session, mosque, "3:50", night_at(mosque, 4))


# -- overrides and shifting dates ---------------------------------------------------


def test_an_override_for_a_past_night_is_already_in_its_record(session):
    mosque = make_mosque(session)
    set_tonight_end(session, mosque, "3:50", night_at(mosque, 3))
    now = night_at(mosque, 4)
    schedule = get_schedule(session, mosque, now)
    assert schedule.night(3) == Night(3, "2:253", "3:50", "frozen")
    assert schedule.night(4).from_key == "3:51"
    assert overrides(session, mosque) == {3: "3:50"}

    # The override row itself no longer matters: change it or remove it, night 3 stays.
    session.execute(update(Override).where(Override.mosque_id == mosque.id).values(end_key="3:10"))
    session.commit()
    assert get_schedule(session, mosque, now) == schedule
    session.execute(delete(Override).where(Override.mosque_id == mosque.id))
    session.commit()
    assert get_schedule(session, mosque, now) == schedule
    assert snapshots(session, mosque)[3] == ("2:253", "3:50")


def test_an_override_stays_with_its_night_number_when_the_dates_shift(session):
    mosque = make_mosque(session)
    now = night_at(mosque, 5)
    night_5 = get_schedule(session, mosque, now).tonight_night
    end = META.key(META.index(night_5.from_key) + 50)
    set_tonight_end(session, mosque, end, now)
    night_4_as_recited = snapshots(session, mosque)[4]

    # The first night was really a day later: tonight is night 4.
    mosque.first_night = FIRST_NIGHT + timedelta(days=1)
    session.commit()
    schedule = get_schedule(session, mosque, now)
    assert schedule.tonight == 4
    assert (schedule.night(4).from_key, schedule.night(4).to_key) == night_4_as_recited
    # Night 5 is tomorrow again, and still ends where the lead put it.
    assert schedule.tomorrow_night == Night(5, night_5.from_key, end, "override")
    assert sorted(snapshots(session, mosque)) == [1, 2, 3, 4]

    # Tonight now runs past that point, so the old override no longer fits
    # night 5 and night 5 goes back to the preset's count.
    longer = META.key(META.index(end) + 10)
    schedule = set_tonight_end(session, mosque, longer, now)
    assert schedule.tonight_night.to_key == longer
    tomorrow = schedule.tomorrow_night
    assert tomorrow.from_key == META.next_key(longer)
    assert tomorrow.source == "preset"
    assert tomorrow.to_key == preset_end(tomorrow.from_key, 8)
    assert_tiles_the_quran(schedule.nights)


# -- the demo mosque (a fixed night) --------------------------------------------------


def test_a_fixed_night_is_always_tonight_and_earlier_nights_are_past(session, statements):
    mosque = make_mosque(session, slug="demo", fixed_night=8)
    assert mosque.is_demo
    moments = [
        local(EDMONTON, 2026, 12, 12, 21),  # long before the first night's date
        night_at(mosque, 1, 11, 59),
        night_at(mosque, 8),
        night_at(mosque, 20),
        local(EDMONTON, 2030, 6, 1, 3),
    ]
    for moment in moments:
        schedule = get_schedule(session, mosque, moment)
        assert (schedule.tonight, schedule.state) == (8, ACTIVE)
        assert schedule.tonight_night == PLAIN["juz"][7]
        assert schedule.tomorrow_night == PLAIN["juz"][8]
        assert [n.number for n in schedule.past_nights] == [1, 2, 3, 4, 5, 6, 7]
        assert all(n.source == "frozen" for n in schedule.past_nights)
        assert ranges(schedule.nights) == ranges(PLAIN["juz"])
    assert snapshots(session, mosque) == dict(enumerate(ranges(PLAIN["juz"][:8]), start=1))

    statements.clear()
    get_schedule(session, mosque, moments[-1])
    assert set(statements) == {"SELECT"}


def test_the_demo_mosque_saves_no_range_change(session):
    mosque = make_mosque(session, slug="demo", fixed_night=8)
    now = night_at(mosque, 3)
    before = get_schedule(session, mosque, now)
    kept = snapshot_rows(session, mosque)
    tonight = before.tonight_night
    end = META.key(META.index(tonight.from_key) + 20)

    shown = set_tonight_end(session, mosque, end, now)
    assert shown.tonight_night == Night(8, tonight.from_key, end, "override")
    assert shown.tomorrow_night.from_key == META.next_key(end)
    assert shown.nights[:7] == before.nights[:7]
    assert shown == preview_schedule(session, mosque, tonight_end=end, now_utc=now)
    with pytest.raises(RangeError) as refused:
        set_tonight_end(session, mosque, "1:1", now)
    assert refused.value.reason == "before_start"
    assert clear_tonight_override(session, mosque, now) == before

    assert overrides(session, mosque) == {}
    assert mosque.range_set_at is None
    assert snapshot_rows(session, mosque) == kept
    assert get_schedule(session, mosque, now) == before


def test_a_fixed_night_outside_the_nights(session):
    done = make_mosque(session, slug="done", fixed_night=31)
    schedule = get_schedule(session, done, night_at(done, 1))
    assert (schedule.tonight, schedule.state) == (31, COMPLETE)
    assert len(schedule.past_nights) == 30
    assert len(snapshots(session, done)) == 30

    not_yet = make_mosque(session, slug="not-yet", fixed_night=0)
    schedule = get_schedule(session, not_yet, night_at(not_yet, 10))
    assert (schedule.tonight, schedule.state) == (0, BEFORE)
    assert schedule.tomorrow_night.number == 1
    assert snapshots(session, not_yet) == {}


# -- bad data must not take a page down ------------------------------------------------


def test_an_unknown_time_zone_does_not_break_the_schedule(session):
    mosque = make_mosque(session, timezone="Mars/Olympus_Mons")
    before_noon = get_schedule(session, mosque, datetime(2027, 2, 8, 11, 59, tzinfo=UTC))
    assert before_noon.state == BEFORE
    after_noon = get_schedule(session, mosque, datetime(2027, 2, 8, 12, 1, tzinfo=UTC))
    assert (after_noon.tonight, after_noon.state) == (1, ACTIVE)


def test_an_unknown_stored_preset_falls_back_to_the_default(session):
    mosque = make_mosque(session, preset="mystery")
    now = night_at(mosque, 2)
    schedule = get_schedule(session, mosque, now)
    assert ranges(schedule.nights) == ranges(PLAIN[DEFAULT_PRESET])
    assert preview_schedule(session, mosque, now_utc=now).nights == schedule.nights


def test_a_stale_override_that_fits_nothing_is_left_out(session):
    mosque = make_mosque(session)
    session.add_all(
        [
            Override(mosque_id=mosque.id, night=2, end_key="1:1"),  # before night 2 starts
            Override(mosque_id=mosque.id, night=3, end_key="no:key"),
            Override(mosque_id=mosque.id, night=4, end_key="50:1"),  # far too long
        ]
    )
    session.commit()
    schedule = get_schedule(session, mosque, night_at(mosque, 1))
    assert schedule.night(2) == PLAIN["juz"][1]
    assert schedule.night(3) == PLAIN["juz"][2]
    assert schedule.night(4) == Night(4, "3:93", max_end("3:93"), "override")
    assert_tiles_the_quran(schedule.nights)


# -- preview --------------------------------------------------------------------------


def test_preview_saves_nothing(session, statements):
    mosque = make_mosque(session)
    now = night_at(mosque, 3)
    statements.clear()
    preview_schedule(session, mosque, now_utc=now)
    preview_schedule(session, mosque, preset="finish27", now_utc=now)
    preview_schedule(session, mosque, first_night=FIRST_NIGHT - timedelta(days=1), now_utc=now)
    preview_schedule(session, mosque, tonight_end="3:50", now_utc=now)
    preview_schedule(
        session,
        mosque,
        preset="finish29",
        first_night=FIRST_NIGHT + timedelta(days=1),
        tonight_end="2:200",
        now_utc=now,
    )
    assert set(statements) == {"SELECT"}
    assert snapshots(session, mosque) == {}
    assert overrides(session, mosque) == {}
    assert (mosque.preset, mosque.first_night, mosque.range_set_at) == ("juz", FIRST_NIGHT, None)
    assert not session.dirty and not session.new and not session.deleted


def test_preview_does_not_send_the_callers_unsaved_work(session, statements):
    mosque = make_mosque(session)
    mosque.name = "Half-typed name"
    statements.clear()
    preview_schedule(session, mosque, preset="finish27", now_utc=night_at(mosque, 3))
    assert set(statements) == {"SELECT"}
    assert mosque in session.dirty


def test_preview_of_a_new_preset_leaves_past_nights_alone(session):
    mosque = make_mosque(session)
    now = night_at(mosque, 3)
    current = get_schedule(session, mosque, now)
    preview = preview_schedule(session, mosque, preset="finish27", now_utc=now)
    assert preview.tonight == 3
    assert preview.nights[:2] == current.nights[:2]
    assert preview.night(3) == Night(3, "2:253", preset_end("2:253", 9), "preset")
    assert_tiles_the_quran(preview.nights)
    assert get_schedule(session, mosque, now) == current
    assert snapshots(session, mosque)[3] == ("2:253", "3:92")

    with pytest.raises(ValueError):
        preview_schedule(session, mosque, preset="weekly", now_utc=now)


def test_preview_of_a_new_first_night(session):
    mosque = make_mosque(session)
    now = night_at(mosque, 3)
    current = get_schedule(session, mosque, now)

    a_day_later = preview_schedule(
        session, mosque, first_night=FIRST_NIGHT + timedelta(days=1), now_utc=now
    )
    assert (a_day_later.tonight, a_day_later.state) == (2, ACTIVE)
    assert [n.source for n in a_day_later.nights[:3]] == ["frozen", "preset", "preset"]
    assert ranges(a_day_later.nights) == ranges(current.nights)

    a_day_earlier = preview_schedule(
        session, mosque, first_night=FIRST_NIGHT - timedelta(days=1), now_utc=now
    )
    assert a_day_earlier.tonight == 4
    assert [n.source for n in a_day_earlier.nights[:4]] == ["frozen"] * 3 + ["preset"]

    # Night 4 was never shown, but two days earlier it would be a past night too.
    two_days_earlier = preview_schedule(
        session, mosque, first_night=FIRST_NIGHT - timedelta(days=2), now_utc=now
    )
    assert two_days_earlier.tonight == 5
    assert [n.source for n in two_days_earlier.nights[:5]] == ["frozen"] * 4 + ["preset"]
    assert [n.number for n in two_days_earlier.past_nights] == [1, 2, 3, 4]

    not_started = preview_schedule(
        session, mosque, first_night=FIRST_NIGHT + timedelta(days=10), now_utc=now
    )
    assert not_started.state == BEFORE
    long_done = preview_schedule(
        session, mosque, first_night=FIRST_NIGHT - timedelta(days=40), now_utc=now
    )
    assert long_done.state == COMPLETE

    assert sorted(snapshots(session, mosque)) == [1, 2, 3]
    assert mosque.first_night == FIRST_NIGHT


def test_preview_of_tonights_end_shows_how_later_nights_shift(session):
    mosque = make_mosque(session)
    now = night_at(mosque, 3)
    current = get_schedule(session, mosque, now)
    preview = preview_schedule(session, mosque, tonight_end="3:50", now_utc=now)
    assert preview.nights[:2] == current.nights[:2]
    assert preview.tonight_night == Night(3, "2:253", "3:50", "override")
    assert preview.tomorrow_night == Night(4, "3:51", preset_end("3:51", 8), "preset")
    assert preview.last_night == 31  # ending early tonight costs one more night
    assert_tiles_the_quran(preview.nights)
    assert get_schedule(session, mosque, now) == current


def test_preview_matches_what_saving_gives(session):
    mosque = make_mosque(session)
    now = night_at(mosque, 3)
    get_schedule(session, mosque, now)
    # Two days earlier under another preset: night 3 was shown, night 4 never
    # was, and tonight becomes night 5.
    new_first = FIRST_NIGHT - timedelta(days=2)
    planned = preview_schedule(
        session, mosque, preset="finish27", first_night=new_first, now_utc=now
    )
    assert planned.tonight == 5
    end = META.key(META.index(planned.tonight_night.from_key) + 30)
    preview = preview_schedule(
        session, mosque, preset="finish27", first_night=new_first, tonight_end=end, now_utc=now
    )

    mosque.preset = "finish27"
    mosque.first_night = new_first
    session.commit()
    saved = set_tonight_end(session, mosque, end, now)
    assert preview == saved
    assert saved.night(3) == Night(3, "2:253", "3:92", "frozen")
    assert saved.night(4) == Night(4, "3:93", preset_end("3:93", 9), "frozen")
    assert saved.tonight_night == Night(5, planned.tonight_night.from_key, end, "override")


@pytest.mark.parametrize(
    "end, reason",
    [
        ("2:252", "before_start"),
        ("1:1", "before_start"),
        ("9:1", "too_long"),
        ("3:201", "invalid"),
        ("115:1", "invalid"),
        ("", "invalid"),
        ("the end", "invalid"),
    ],
)
def test_an_end_that_cannot_end_tonight_is_refused(session, end, reason):
    mosque = make_mosque(session)
    now = night_at(mosque, 3)
    get_schedule(session, mosque, now)
    assert reason == "invalid" or META.is_valid(end)

    with pytest.raises(RangeError) as refused:
        preview_schedule(session, mosque, tonight_end=end, now_utc=now)
    assert refused.value.reason == reason
    with pytest.raises(RangeError) as refused:
        set_tonight_end(session, mosque, end, now)
    assert refused.value.reason == reason
    assert str(refused.value) == reason
    assert isinstance(refused.value, ValueError)

    assert overrides(session, mosque) == {}
    assert mosque.range_set_at is None
    assert snapshots(session, mosque)[3] == ("2:253", "3:92")


# -- the lead sets tonight's end ---------------------------------------------------------


def test_set_tonight_end_moves_tomorrows_start(session):
    mosque = make_mosque(session)
    now = night_at(mosque, 3)
    before = get_schedule(session, mosque, now)
    assert before.tomorrow_night.from_key == "3:93"

    after = set_tonight_end(session, mosque, "3:50", now)
    assert after.tonight_night == Night(3, "2:253", "3:50", "override")
    assert after.tomorrow_night.from_key == "3:51"
    # Tomorrow keeps its own 8 quarters, the rest of this quarter counting as the first.
    assert after.tomorrow_night.to_key == preset_end("3:51", 8)
    assert after.tomorrow_night.to_key == META.quarter_end(META.quarter_of("3:51") + 7)
    assert after.nights[:2] == before.nights[:2]
    assert_tiles_the_quran(after.nights)

    assert overrides(session, mosque) == {3: "3:50"}
    assert snapshots(session, mosque)[3] == ("2:253", "3:50")
    session.rollback()  # it was committed, so this changes nothing
    assert get_schedule(session, mosque, now) == after


def test_set_tonight_end_stamps_the_time_in_utc(session):
    mosque = make_mosque(session)
    assert mosque.range_set_at is None
    now = night_at(mosque, 3)
    set_tonight_end(session, mosque, "3:50", now.astimezone(ZoneInfo("Asia/Karachi")))
    assert mosque.range_set_at == now
    assert mosque.range_set_at.utcoffset() == timedelta(0)
    stored = session.scalar(select(Mosque.range_set_at).where(Mosque.id == mosque.id))
    if stored.tzinfo is None:  # SQLite hands a stored time back without its zone
        stored = stored.replace(tzinfo=UTC)
    assert stored == now

    later = now + timedelta(hours=2)
    clear_tonight_override(session, mosque, later)
    assert mosque.range_set_at == later


def test_the_change_is_saved_for_a_mosque_the_session_did_not_load(session):
    mosque = make_mosque(session)
    now = night_at(mosque, 3)
    session.expunge(mosque)  # as if another session had loaded it
    schedule = set_tonight_end(session, mosque, "3:50", now)
    assert schedule.tonight_night.to_key == "3:50"
    assert mosque.range_set_at == now
    session.rollback()
    stored = session.scalar(select(Mosque.range_set_at).where(Mosque.id == mosque.id))
    assert stored is not None
    assert overrides(session, mosque) == {3: "3:50"}
    assert snapshots(session, mosque)[3] == ("2:253", "3:50")


def test_setting_the_end_again_replaces_it(session):
    mosque = make_mosque(session)
    now = night_at(mosque, 3)
    set_tonight_end(session, mosque, "3:50", now)
    schedule = set_tonight_end(session, mosque, " 3:060 ", now)  # any spelling of the key
    assert schedule.tonight_night == Night(3, "2:253", "3:60", "override")
    assert overrides(session, mosque) == {3: "3:60"}
    assert session.scalar(select(func.count()).select_from(Override)) == 1
    assert snapshots(session, mosque)[3] == ("2:253", "3:60")


def test_the_shortest_and_longest_night_the_lead_may_set(session):
    mosque = make_mosque(session)
    now = night_at(mosque, 3)
    start = get_schedule(session, mosque, now).tonight_night.from_key

    one_verse = set_tonight_end(session, mosque, start, now)
    assert one_verse.tonight_night == Night(3, start, start, "override")
    assert one_verse.tomorrow_night.from_key == META.next_key(start)

    longest = max_end(start)
    assert longest == META.quarter_end(META.quarter_of(start) + 11)
    assert set_tonight_end(session, mosque, longest, now).tonight_night.to_key == longest
    with pytest.raises(RangeError) as refused:
        set_tonight_end(session, mosque, META.next_key(longest), now)
    assert refused.value.reason == "too_long"
    assert overrides(session, mosque) == {3: longest}


def test_a_refused_end_commits_nothing_of_the_callers(session, statements):
    mosque = make_mosque(session)
    now = night_at(mosque, 3)
    get_schedule(session, mosque, now)
    mosque.preset = "finish27"  # the lead's form changed this too, not yet saved
    statements.clear()
    with pytest.raises(RangeError):
        set_tonight_end(session, mosque, "9:1", now)
    assert "COMMIT" not in statements
    assert "INSERT" not in statements and "DELETE" not in statements
    session.rollback()
    assert session.scalar(select(Mosque.preset).where(Mosque.id == mosque.id)) == "juz"
    assert snapshots(session, mosque)[3] == ("2:253", "3:92")


def test_there_is_no_end_to_set_before_night_1_or_after_the_khatm(session):
    mosque = make_mosque(session)
    for moment in (night_at(mosque, 1, 11, 59), night_at(mosque, -3), night_at(mosque, 31, 12, 1)):
        for change in (
            lambda: set_tonight_end(session, mosque, "1:5", moment),
            lambda: clear_tonight_override(session, mosque, moment),
            lambda: preview_schedule(session, mosque, tonight_end="1:5", now_utc=moment),
        ):
            with pytest.raises(RangeError) as refused:
                change()
            assert refused.value.reason == "not_active"
    assert overrides(session, mosque) == {}
    assert mosque.range_set_at is None


def test_set_tonight_end_never_touches_a_past_night(session):
    mosque = make_mosque(session)
    set_tonight_end(session, mosque, "2:200", night_at(mosque, 2))
    now = night_at(mosque, 3)
    get_schedule(session, mosque, now)
    kept = snapshot_rows(session, mosque)
    assert kept[2][1:3] == ("2:142", "2:200")

    schedule = set_tonight_end(session, mosque, "3:10", now)
    assert ranges(schedule.nights[:3]) == [("1:1", "2:141"), ("2:142", "2:200"), ("2:201", "3:10")]
    rows = snapshot_rows(session, mosque)
    assert {n: rows[n] for n in (1, 2)} == {n: kept[n] for n in (1, 2)}
    assert overrides(session, mosque) == {2: "2:200", 3: "3:10"}

    clear_tonight_override(session, mosque, now)
    rows = snapshot_rows(session, mosque)
    assert {n: rows[n] for n in (1, 2)} == {n: kept[n] for n in (1, 2)}
    assert overrides(session, mosque) == {2: "2:200"}


def test_the_morning_after_is_still_tonight_until_noon(session):
    mosque = make_mosque(session)
    get_schedule(session, mosque, night_at(mosque, 3))

    in_the_morning = set_tonight_end(session, mosque, "3:50", night_at(mosque, 4, 11, 59))
    assert in_the_morning.tonight == 3
    assert in_the_morning.tonight_night.to_key == "3:50"
    assert overrides(session, mosque) == {3: "3:50"}

    after_noon = set_tonight_end(session, mosque, "3:120", night_at(mosque, 4, 12, 1))
    assert after_noon.tonight == 4
    assert after_noon.night(3) == Night(3, "2:253", "3:50", "frozen")
    assert after_noon.tonight_night == Night(4, "3:51", "3:120", "override")
    assert overrides(session, mosque) == {3: "3:50", 4: "3:120"}
    assert snapshots(session, mosque)[3] == ("2:253", "3:50")


def test_clear_tonight_override_goes_back_to_the_presets_end(session):
    mosque = make_mosque(session)
    now = night_at(mosque, 3)
    plain = get_schedule(session, mosque, now)
    set_tonight_end(session, mosque, "3:50", now)

    cleared = clear_tonight_override(session, mosque, now)
    assert cleared == plain
    assert cleared.tonight_night == Night(3, "2:253", "3:92", "preset")
    assert overrides(session, mosque) == {}
    assert snapshots(session, mosque)[3] == ("2:253", "3:92")
    session.rollback()
    assert get_schedule(session, mosque, now) == plain

    # With nothing to clear it changes nothing.
    assert clear_tonight_override(session, mosque, now) == plain
    assert overrides(session, mosque) == {}


def test_ending_the_last_night_early_adds_a_night(session):
    mosque = make_mosque(session)
    on_night_30 = night_at(mosque, 30)
    schedule = set_tonight_end(session, mosque, "100:1", on_night_30)
    assert schedule.last_night == 31
    assert schedule.tomorrow_night == Night(31, "100:2", "114:6", "preset")

    night_31 = get_schedule(session, mosque, night_at(mosque, 31))
    assert (night_31.tonight, night_31.state) == (31, ACTIVE)
    assert night_31.tonight_night == Night(31, "100:2", "114:6", "preset")
    assert night_31.tomorrow_night is None
    done = get_schedule(session, mosque, night_at(mosque, 32, 12, 1))
    assert done.state == COMPLETE
    assert len(done.past_nights) == 31
    assert_tiles_the_quran(done.nights)


# -- the statements for production (Postgres) -----------------------------------------------


@pytest.mark.parametrize(
    "name, dialect", [("sqlite", sqlite.dialect()), ("postgresql", postgresql.dialect())]
)
def test_the_inserts_cope_with_a_row_that_is_already_there(name, dialect):
    rows = [{"mosque_id": 1, "night": 1, "from_key": "1:1", "to_key": "2:141"}]
    record = str(schedule_module._snapshot_insert(name, rows).compile(dialect=dialect))
    assert "ON CONFLICT (mosque_id, night) DO NOTHING" in record
    override = str(schedule_module._override_insert(name, 1, 3, "3:50").compile(dialect=dialect))
    assert "ON CONFLICT (mosque_id, night) DO UPDATE SET end_key" in override


def test_a_second_save_of_the_same_override_wins_instead_of_failing(session):
    mosque = make_mosque(session)
    dialect = session.get_bind().dialect.name
    for end in ("3:50", "3:60"):  # the same INSERT twice, as two saves at one moment would send
        session.execute(schedule_module._override_insert(dialect, mosque.id, 3, end))
    session.commit()
    assert overrides(session, mosque) == {3: "3:60"}
