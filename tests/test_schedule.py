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
from app.nights import (
    DEFAULT_PRESET,
    PRESETS,
    Night,
    compute_nights,
    default_end,
    max_end,
    preset_end,
)
from app.quran_meta import get_meta
from app.schedule import (
    ACTIVE,
    BEFORE,
    COMPLETE,
    RangeError,
    clear_tonight_override,
    get_schedule,
    local_now,
    planned_tonight,
    preview_schedule,
    set_tonight_end,
    set_tonight_range,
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


def override_rows(session, mosque) -> dict[int, tuple[str | None, str]]:
    """Each stored override as (start, end); the start is None when the night starts as planned."""
    rows = session.execute(
        select(Override.night, Override.start_key, Override.end_key).where(
            Override.mosque_id == mosque.id
        )
    )
    return {night: (start_key, end_key) for night, start_key, end_key in rows}


def assert_follows_on(night_list, first: int) -> None:
    """From night ``first`` on, each night starts one ayah after the night before, to the last verse."""
    for earlier, later in zip(night_list[first - 1 :], night_list[first:]):
        assert later.from_key == META.next_key(earlier.to_key), (earlier, later)
    for night in night_list:
        assert META.index(night.from_key) <= META.index(night.to_key), night
    assert night_list[-1].to_key == META.last_key
    assert all(n.to_key != META.last_key for n in night_list[:-1])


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
    # A second save replaces the start as well as the end.
    assert "start_key" in override.split("DO UPDATE SET", 1)[1]


def test_a_second_save_of_the_same_override_wins_instead_of_failing(session):
    mosque = make_mosque(session)
    dialect = session.get_bind().dialect.name
    for end in ("3:50", "3:60"):  # the same INSERT twice, as two saves at one moment would send
        session.execute(schedule_module._override_insert(dialect, mosque.id, 3, end))
    session.commit()
    assert overrides(session, mosque) == {3: "3:60"}
    # The same with a start: the later save's start and end both win, as a pair.
    for start, end in (("3:1", "3:70"), (None, "3:80"), ("2:255", "3:90")):
        session.execute(schedule_module._override_insert(dialect, mosque.id, 3, end, start))
        session.commit()
        assert override_rows(session, mosque) == {3: (start, end)}


# -- the lead sets where tonight starts as well (10 Dec 2026: masjids differ) -------------------
#
# Night 3 of one juz a night is 2:253 to 3:92 by the plan.


def test_set_tonight_range_saves_a_start_and_an_end(session):
    mosque = make_mosque(session)
    now = night_at(mosque, 3)
    before = get_schedule(session, mosque, now)
    assert before.tonight_night == Night(3, "2:253", "3:92", "preset")

    after = set_tonight_range(session, mosque, "3:10", "3:120", now)
    assert after.tonight_night == Night(3, "3:10", "3:120", "override")
    # Tomorrow starts one ayah after tonight's end and keeps its own 8 quarters.
    assert after.tomorrow_night == Night(4, "3:121", default_end("juz", 4, "3:121"), "preset")
    assert after.nights[:2] == before.nights[:2]
    assert_follows_on(after.nights, 3)

    assert override_rows(session, mosque) == {3: ("3:10", "3:120")}
    assert snapshots(session, mosque)[3] == ("3:10", "3:120")
    assert mosque.range_set_at == now
    session.rollback()  # it was committed, so this changes nothing
    assert get_schedule(session, mosque, now) == after


def test_an_end_left_alone_is_the_presets_end_for_a_night_starting_there(session):
    for preset in sorted(PRESETS):
        mosque = make_mosque(session, slug=f"masjid-{preset}", preset=preset)
        now = night_at(mosque, 4)
        start = "5:20"
        after = set_tonight_range(session, mosque, start, None, now)
        end = default_end(preset, 4, start)
        assert end == preset_end(start, PRESETS[preset]["counts"][3])
        assert after.tonight_night == Night(4, start, end, "override")
        assert override_rows(session, mosque) == {4: (start, end)}
        assert preview_schedule(session, mosque, tonight_start=start, now_utc=now) == after


@pytest.mark.parametrize("preset", sorted(PRESETS))
@pytest.mark.parametrize("night", [2, 9, 21])
@pytest.mark.parametrize("shift", [-700, -60, 60, 700])
def test_a_start_moved_forward_or_back_shifts_the_nights_after_tonight(session, preset, night, shift):
    mosque = make_mosque(session, preset=preset)
    now = night_at(mosque, night)
    before = get_schedule(session, mosque, now)
    planned = before.tonight_night
    start = META.key(max(1, META.index(planned.from_key) + shift))

    after = set_tonight_range(session, mosque, start, None, now)
    assert after.tonight_night == Night(night, start, default_end(preset, night, start), "override")
    # Nights already recited are exactly as they were; everything after follows tonight.
    assert after.nights[: night - 1] == before.nights[: night - 1]
    assert all(n.source == "frozen" for n in after.nights[: night - 1])
    assert_follows_on(after.nights, night)
    for later in after.nights[night:]:
        assert later.source == "preset"
        assert later.to_key == default_end(preset, later.number, later.from_key)
    # Back makes the month longer and forward makes it shorter (or leaves it, for a small move).
    if shift < 0:
        assert after.last_night >= before.last_night
    else:
        assert after.last_night <= before.last_night
    if abs(shift) == 700:
        assert after.last_night != before.last_night
    assert snapshots(session, mosque)[night] == (start, after.tonight_night.to_key)
    assert snapshots(session, mosque)[night - 1] == ranges(before.nights)[night - 2]


def test_a_start_that_is_the_planned_one_is_stored_as_no_start(session):
    mosque = make_mosque(session)
    now = night_at(mosque, 3)
    plain = get_schedule(session, mosque, now)

    # The planned start with another end: an override of the end only, as it always was.
    after = set_tonight_range(session, mosque, " 2:0253 ", "3:50", now)
    assert after.tonight_night == Night(3, "2:253", "3:50", "override")
    assert override_rows(session, mosque) == {3: (None, "3:50")}

    # The plan's own range: nothing is left on record at all.
    back = set_tonight_range(session, mosque, "2:253", "3:92", now)
    assert back == plain
    assert override_rows(session, mosque) == {}
    assert set_tonight_range(session, mosque, "2:253", None, now) == plain
    assert override_rows(session, mosque) == {}
    assert mosque.range_set_at == now  # the lead did set it, so the time is stamped


@pytest.mark.parametrize(
    "start, end, reason",
    [
        ("3:201", "3:10", "invalid_start"),
        ("115:1", None, "invalid_start"),
        ("", "3:10", "invalid_start"),
        ("tonight", None, "invalid_start"),
        ("3:10", "3:9", "before_start"),
        ("3:10", "1:1", "before_start"),
        ("3:10", "3:201", "invalid"),
        ("3:10", "114:7", "invalid"),
        ("1:1", "3:92", "too_long"),
        ("3:10", "114:6", "too_long"),
    ],
)
def test_a_range_that_cannot_be_is_refused_and_nothing_is_written(
    session, statements, start, end, reason
):
    mosque = make_mosque(session)
    now = night_at(mosque, 3)
    get_schedule(session, mosque, now)
    statements.clear()

    with pytest.raises(RangeError) as refused:
        preview_schedule(session, mosque, tonight_start=start, tonight_end=end, now_utc=now)
    assert refused.value.reason == reason
    with pytest.raises(RangeError) as refused:
        set_tonight_range(session, mosque, start, end, now)
    assert refused.value.reason == reason
    assert not {"INSERT", "UPDATE", "DELETE", "COMMIT"} & set(statements)

    assert override_rows(session, mosque) == {}
    assert mosque.range_set_at is None
    assert snapshots(session, mosque)[3] == ("2:253", "3:92")


def test_the_longest_and_shortest_range_from_a_start_of_the_leads(session):
    mosque = make_mosque(session)
    now = night_at(mosque, 3)
    start = "4:1"
    longest = max_end(start)
    assert set_tonight_range(session, mosque, start, longest, now).tonight_night == Night(
        3, start, longest, "override"
    )
    with pytest.raises(RangeError) as refused:
        set_tonight_range(session, mosque, start, META.next_key(longest), now)
    assert refused.value.reason == "too_long"
    assert override_rows(session, mosque) == {3: (start, longest)}

    one_verse = set_tonight_range(session, mosque, start, start, now)
    assert one_verse.tonight_night == Night(3, start, start, "override")
    assert one_verse.tomorrow_night.from_key == META.next_key(start)

    # The two ends of the Quran.
    first = set_tonight_range(session, mosque, "1:1", "1:1", now)
    assert first.tonight_night == Night(3, "1:1", "1:1", "override")
    assert first.tomorrow_night.from_key == "1:2"
    last = set_tonight_range(session, mosque, META.last_key, None, now)
    assert last.tonight_night == Night(3, META.last_key, META.last_key, "override")
    assert last.tomorrow_night is None and last.last_night == 3


def test_an_old_override_row_without_a_start_starts_as_planned(session):
    """A row written before the start column existed holds an end only."""
    mosque = make_mosque(session)
    now = night_at(mosque, 3)
    session.execute(insert(Override), [{"mosque_id": mosque.id, "night": 3, "end_key": "3:50"}])
    session.commit()
    assert override_rows(session, mosque) == {3: (None, "3:50")}

    schedule = get_schedule(session, mosque, now)
    assert schedule.tonight_night == Night(3, "2:253", "3:50", "override")
    assert_tiles_the_quran(schedule.nights)
    assert planned_tonight(session, mosque, now) == Night(3, "2:253", "3:92", "preset")

    # An unsaved mosque's own rows are read the same way.
    loose = unsaved_mosque()
    loose.overrides.append(Override(night=3, end_key="3:50"))
    loose.overrides.append(Override(night=5, end_key="5:30", start_key="5:10"))
    worked_out = get_schedule(session, loose, now)
    assert worked_out.night(3) == Night(3, "2:253", "3:50", "override")
    assert worked_out.night(5) == Night(5, "5:10", "5:30", "override")


def test_moving_only_the_end_keeps_a_start_the_lead_set(session):
    mosque = make_mosque(session)
    now = night_at(mosque, 3)
    set_tonight_range(session, mosque, "3:10", "3:120", now)

    after = set_tonight_end(session, mosque, "3:60", now)
    assert after.tonight_night == Night(3, "3:10", "3:60", "override")
    assert override_rows(session, mosque) == {3: ("3:10", "3:60")}
    assert preview_schedule(session, mosque, tonight_end="3:70", now_utc=now).tonight_night == Night(
        3, "3:10", "3:70", "override"
    )
    # The end is checked against the start tonight really has.
    for end, reason in (("3:9", "before_start"), ("2:253", "before_start")):
        with pytest.raises(RangeError) as refused:
            set_tonight_end(session, mosque, end, now)
        assert refused.value.reason == reason
    assert override_rows(session, mosque) == {3: ("3:10", "3:60")}


def test_reset_puts_the_start_and_the_end_back_on_the_plan(session):
    mosque = make_mosque(session)
    now = night_at(mosque, 3)
    plain = get_schedule(session, mosque, now)
    set_tonight_range(session, mosque, "6:1", "6:90", now)
    assert planned_tonight(session, mosque, now) == plain.tonight_night
    assert preview_schedule(session, mosque, tonight_as_planned=True, now_utc=now) == plain
    assert override_rows(session, mosque) == {3: ("6:1", "6:90")}  # looking changed nothing

    later = now + timedelta(minutes=5)
    cleared = clear_tonight_override(session, mosque, later)
    assert cleared == plain
    assert override_rows(session, mosque) == {}
    assert snapshots(session, mosque)[3] == ("2:253", "3:92")
    assert mosque.range_set_at == later


def test_planned_tonight_is_the_plan_whatever_the_lead_set(session, statements):
    mosque = make_mosque(session)
    assert planned_tonight(session, mosque, night_at(mosque, 1, 11, 59)) is None  # before night 1
    assert planned_tonight(session, mosque, night_at(mosque, 31, 12, 1)) is None  # after the khatm

    set_tonight_range(session, mosque, "3:1", "3:50", night_at(mosque, 2))
    now = night_at(mosque, 3)
    get_schedule(session, mosque, now)
    statements.clear()
    # Night 2 was recited from 3:1 to 3:50, so the plan for night 3 follows that.
    assert planned_tonight(session, mosque, now) == Night(3, "3:51", default_end("juz", 3, "3:51"), "preset")
    set_tonight_range(session, mosque, "2:142", None, now)
    assert planned_tonight(session, mosque, now) == Night(3, "3:51", default_end("juz", 3, "3:51"), "preset")
    statements.clear()
    planned_tonight(session, mosque, now)
    assert not {"INSERT", "UPDATE", "DELETE", "COMMIT"} & set(statements)


def test_a_night_keeps_the_range_it_was_shown_with_whatever_is_edited_later(session):
    """Snapshots: a night recited from a start of its own never changes afterwards."""
    mosque = make_mosque(session)
    set_tonight_range(session, mosque, "3:10", "3:120", night_at(mosque, 3))
    now = night_at(mosque, 4)
    get_schedule(session, mosque, now)
    kept = snapshot_rows(session, mosque)
    assert kept[3][1:3] == ("3:10", "3:120")

    def past_is_untouched(schedule) -> None:
        assert ranges(schedule.nights[:3]) == [("1:1", "2:141"), ("2:142", "2:252"), ("3:10", "3:120")]
        assert all(n.source == "frozen" for n in schedule.nights[:3])
        rows = snapshot_rows(session, mosque)
        assert {n: rows[n] for n in (1, 2, 3)} == {n: kept[n] for n in (1, 2, 3)}

    # Tonight (night 4) follows night 3 as it was recited.
    tonight = get_schedule(session, mosque, now)
    assert tonight.tonight_night.from_key == "3:121"
    past_is_untouched(tonight)

    # A start for tonight that goes back over night 3, then forward past it, then reset.
    for start, end in (("3:1", "3:30"), ("9:1", None), ("1:1", "1:7")):
        changed = set_tonight_range(session, mosque, start, end, now)
        assert changed.tonight_night.from_key == start
        past_is_untouched(changed)
    past_is_untouched(clear_tonight_override(session, mosque, now))

    # A new preset and a new end for tonight.
    mosque.preset = "finish27"
    session.commit()
    past_is_untouched(set_tonight_end(session, mosque, "3:150", now))

    # The override for night 3 is still on record and no longer matters: the snapshot stands.
    session.execute(update(Override).where(Override.night == 3).values(start_key="2:1", end_key="2:5"))
    session.commit()
    past_is_untouched(get_schedule(session, mosque, now))
    past_is_untouched(get_schedule(session, mosque, night_at(mosque, 6)))


def test_tonights_record_follows_a_changed_start_until_noon_then_freezes(session):
    mosque = make_mosque(session)
    now = night_at(mosque, 3)
    get_schedule(session, mosque, now)
    assert snapshots(session, mosque)[3] == ("2:253", "3:92")
    set_tonight_range(session, mosque, "3:10", None, now)
    assert snapshots(session, mosque)[3] == ("3:10", default_end("juz", 3, "3:10"))
    set_tonight_range(session, mosque, "2:200", "2:286", night_at(mosque, 4, 11, 59))  # still night 3
    assert snapshots(session, mosque)[3] == ("2:200", "2:286")

    after_noon = set_tonight_range(session, mosque, "4:1", "4:50", night_at(mosque, 4, 12, 1))
    assert after_noon.night(3) == Night(3, "2:200", "2:286", "frozen")
    assert after_noon.tonight_night == Night(4, "4:1", "4:50", "override")
    assert snapshots(session, mosque)[3] == ("2:200", "2:286")
    assert override_rows(session, mosque) == {3: ("2:200", "2:286"), 4: ("4:1", "4:50")}


def test_preview_of_a_range_saves_nothing_and_matches_what_saving_gives(session, statements):
    mosque = make_mosque(session, preset="finish29")
    now = night_at(mosque, 6)
    current = get_schedule(session, mosque, now)
    statements.clear()
    preview = preview_schedule(
        session, mosque, tonight_start="8:1", tonight_end="9:40", now_utc=now
    )
    assert not {"INSERT", "UPDATE", "DELETE", "COMMIT"} & set(statements)
    assert preview.tonight_night == Night(6, "8:1", "9:40", "override")
    assert preview.nights[:5] == current.nights[:5]
    assert get_schedule(session, mosque, now) == current
    assert override_rows(session, mosque) == {}

    assert set_tonight_range(session, mosque, "8:1", "9:40", now) == preview
    # The plan's own range previews as the plan, with no override shown.
    plan = planned_tonight(session, mosque, now)
    back = preview_schedule(
        session, mosque, tonight_start=plan.from_key, tonight_end=plan.to_key, now_utc=now
    )
    assert back == current


def test_the_demo_mosque_saves_no_start(session):
    mosque = make_mosque(session, slug="demo", fixed_night=8)
    plain = get_schedule(session, mosque)
    assert mosque.is_demo and plain.tonight == 8

    shown = set_tonight_range(session, mosque, "20:1", "20:135")
    assert shown.tonight_night == Night(8, "20:1", "20:135", "override")
    assert shown.nights[:7] == plain.nights[:7]
    assert shown == preview_schedule(session, mosque, tonight_start="20:1", tonight_end="20:135")
    with pytest.raises(RangeError):
        set_tonight_range(session, mosque, "20:1", "1:1")

    assert override_rows(session, mosque) == {}
    assert mosque.range_set_at is None
    assert get_schedule(session, mosque) == plain
    assert snapshots(session, mosque)[8] == ranges(PLAIN["juz"])[7]


def test_a_start_that_jumps_to_the_end_makes_tonight_the_last_night(session):
    """The khatm is the night that ends on the last verse, whatever the nights before it covered."""
    mosque = make_mosque(session)
    now = night_at(mosque, 5)
    start = META.quarter_start(237)
    after = set_tonight_range(session, mosque, start, None, now)
    assert after.tonight_night == Night(5, start, META.last_key, "override")
    assert (after.state, after.last_night, after.tomorrow_night) == (ACTIVE, 5, None)

    # The same night it can still be put back on the plan.
    assert clear_tonight_override(session, mosque, now).last_night == 30
    set_tonight_range(session, mosque, start, None, now)

    done = get_schedule(session, mosque, night_at(mosque, 6))
    assert (done.state, done.tonight, done.last_night) == (COMPLETE, 6, 5)
    assert done.tonight_night is None and done.tomorrow_night is None
    assert ranges(done.past_nights)[-1] == (start, META.last_key)
    assert sorted(snapshots(session, mosque)) == [1, 2, 3, 4, 5]
    # After the khatm there is no tonight, so there is no range to set or preview.
    for change in (
        lambda: set_tonight_range(session, mosque, "1:1", None, night_at(mosque, 6)),
        lambda: preview_schedule(session, mosque, tonight_start="1:1", now_utc=night_at(mosque, 6)),
        lambda: clear_tonight_override(session, mosque, night_at(mosque, 6)),
    ):
        with pytest.raises(RangeError) as refused:
            change()
        assert refused.value.reason == "not_active"
    assert override_rows(session, mosque) == {5: (start, META.last_key)}


def test_a_start_that_jumps_back_makes_the_month_longer_and_it_still_ends(session):
    mosque = make_mosque(session, preset="finish27")
    now = night_at(mosque, 27)
    before = get_schedule(session, mosque, now)
    assert before.last_night == 27 and before.tonight_night.to_key == META.last_key

    after = set_tonight_range(session, mosque, "36:1", None, now)  # back to the middle of the Quran
    assert after.tonight_night.from_key == "36:1"
    assert after.last_night > 27
    assert_follows_on(after.nights, 27)
    # Nights past the preset's own list keep its last count (8 quarters), to the last verse.
    for later in after.nights[27:]:
        assert later.to_key == default_end("finish27", later.number, later.from_key)

    # Every evening up to the new last night is a night of recitation, then the khatm.
    last = after.last_night
    for number in range(28, last + 1):
        tonight = get_schedule(session, mosque, night_at(mosque, number))
        assert (tonight.state, tonight.tonight) == (ACTIVE, number)
        assert tonight.tonight_night == Night(number, *ranges(after.nights)[number - 1], "preset")
    done = get_schedule(session, mosque, night_at(mosque, last + 1))
    assert (done.state, done.last_night) == (COMPLETE, last)
    assert done.nights[-1].to_key == META.last_key


def test_a_start_stays_with_its_night_number_when_the_dates_shift(session):
    """Like an end the lead set, a start belongs to its night number."""
    mosque = make_mosque(session)
    set_tonight_range(session, mosque, "7:1", "7:100", night_at(mosque, 5))
    assert override_rows(session, mosque) == {5: ("7:1", "7:100")}

    # The first night moves three days later: tonight is night 2 and night 5 is ahead again.
    mosque.first_night = FIRST_NIGHT + timedelta(days=3)
    session.commit()
    now = night_at(mosque, 2)
    shifted = get_schedule(session, mosque, now)
    assert shifted.tonight == 2
    assert shifted.night(5) == Night(5, "7:1", "7:100", "override")
    assert shifted.night(6).from_key == "7:101"
    assert sorted(snapshots(session, mosque)) == [1, 2]
    # A start for a night the month no longer reaches is simply never used.
    session.execute(insert(Override), [{"mosque_id": mosque.id, "night": 90, "end_key": "2:5", "start_key": "2:1"}])
    session.commit()
    assert get_schedule(session, mosque, now) == shifted


def test_a_stored_start_that_is_not_a_verse_is_left_out(session):
    mosque = make_mosque(session)
    now = night_at(mosque, 3)
    session.execute(
        insert(Override),
        [
            {"mosque_id": mosque.id, "night": 3, "end_key": "3:50", "start_key": "3:999"},
            {"mosque_id": mosque.id, "night": 4, "end_key": "nonsense", "start_key": ""},
        ],
    )
    session.commit()
    schedule = get_schedule(session, mosque, now)
    assert schedule.tonight_night == Night(3, "2:253", "3:50", "override")
    assert schedule.night(4) == Night(4, "3:51", default_end("juz", 4, "3:51"), "preset")
    assert_tiles_the_quran(schedule.nights)
