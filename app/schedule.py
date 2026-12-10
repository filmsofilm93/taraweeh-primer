"""Tonight, tomorrow and past nights for one mosque.

``nights.py`` is pure calculation. This module adds the clock, the mosque's
time zone and the frozen record of nights already recited.

Rules from the build brief:

- Tonight: take the mosque's local time, subtract 12 hours, take the date.
  The night number is that date minus the first night's date, plus one.
- A mosque with ``fixed_night`` set (the demo) always shows that night.
- Before night 1 the state is "before"; once the Quran is complete it is
  "complete".
- Past nights never change: a night's range is written to ``night_snapshot``
  the first time it becomes tonight. Later edits to the preset, the first
  night's date or an override change tonight and future nights only.

How the frozen record is kept (``get_schedule`` does this on every page view):

- Every night up to and including tonight has a snapshot. A night nobody
  opened is recorded, from the rules as they stand, the first time a later
  page view needs it.
- Snapshots of nights before tonight are passed to ``compute_nights`` as
  ``frozen`` and are never rewritten.
- Tonight's snapshot follows tonight's range for as long as it is tonight.
- A snapshot of a night after tonight (the first night's date moved later)
  is removed: that night has not been recited, so it is planned again.
- Nothing is written when the record is already right.

An override belongs to its night number. For a past night it is already
baked into that night's snapshot and has no further effect. For a night that
is in the future again after the dates shift, it still sets that night's end,
unless it no longer fits (``compute_nights`` ignores one that ends before the
night starts and cuts back one that runs too long).

Since 10 Dec 2026 the lead can set where tonight starts as well as where it
ends (``set_tonight_range``), because masjids differ. An override row then
also holds a start; a row without one starts as planned. What the app says
when a start jumps:

- Tonight is exactly the range the lead saved. Every later night starts one
  ayah after the night before and keeps its own quarter count, so a start
  moved back makes the month longer and a start moved forward makes it
  shorter. Past nights stay as they were shown.
- The last night is always the night that ends on the last verse of the
  Quran. From the evening after it the state is COMPLETE ("Khatm
  complete"), whether or not the nights on record cover every verse: the
  app records what the mosque said it recited, and does not judge it.
- After the khatm there is no tonight, so there is no range to set.
- Progress on a night's page is where that night's own range sits in the
  Quran, not a count of nights, so it stays true after a jump either way.

The functions that write (``get_schedule`` when the record changed,
``set_tonight_range``, ``set_tonight_end``, ``clear_tonight_override``)
commit their own work, so a reader's page view keeps the record without the
route having to commit. ``preview_schedule`` and ``planned_tonight`` never
write.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone, tzinfo
from functools import lru_cache
from zoneinfo import ZoneInfo

from sqlalchemy import delete, insert, select, update
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from . import nights as night_rules
from .models import Mosque, NightSnapshot, Override
from .nights import Night
from .quran_meta import get_meta

log = logging.getLogger(__name__)

BEFORE = "before"  # taraweeh has not started at this mosque
ACTIVE = "active"  # tonight is a night of recitation
COMPLETE = "complete"  # the khatm is done

#: RangeError's reason when there is no tonight to change (before night 1 or
#: after the khatm). The other reasons are nights.range_problem's.
NOT_ACTIVE = "not_active"

UTC = timezone.utc

#: INSERT statements that can skip or update a row that already exists, so two
#: page views at the same moment cannot trip over each other.
_UPSERTS = {"sqlite": sqlite.insert, "postgresql": postgresql.insert}

Range = tuple[str, str]  # (from_key, to_key)

#: How often one call may bring the record up to date. Once is the rule; a
#: second pass is needed only when another request wrote in the same moment.
_PASSES = 3


@dataclass(frozen=True)
class Schedule:
    mosque_id: int
    tonight: int  # tonight's night number; may be below 1 or past the last night
    state: str  # BEFORE, ACTIVE or COMPLETE
    nights: tuple[Night, ...]  # every night from 1 to the khatm

    def night(self, number: int) -> Night | None:
        return self.nights[number - 1] if 1 <= number <= len(self.nights) else None

    @property
    def tonight_night(self) -> Night | None:
        return self.night(self.tonight) if self.state == ACTIVE else None

    @property
    def tomorrow_night(self) -> Night | None:
        return self.night(self.tonight + 1) if self.state in (BEFORE, ACTIVE) else None

    @property
    def last_night(self) -> int:
        return len(self.nights)

    @property
    def past_nights(self) -> tuple[Night, ...]:
        """Nights before tonight, oldest first (all of them once the khatm is complete)."""
        return tuple(n for n in self.nights if n.number < self.tonight)


# -- the clock ---------------------------------------------------------------


@lru_cache(maxsize=512)
def _zone(name: str) -> tzinfo:
    """The time zone with this IANA name, or UTC when there is no such zone."""
    try:
        return ZoneInfo(name.strip())
    except (KeyError, ValueError, TypeError, OSError):
        # A bad name must not take a page down. Logged once per name.
        log.warning("unknown time zone %r: using UTC instead", name)
        return UTC


def _instant(now_utc: datetime | None) -> datetime:
    """``now_utc`` as an aware UTC time; the clock when it is None.

    A time without a zone is taken to be UTC (SQLite hands stored times back
    that way).
    """
    if now_utc is None:
        return datetime.now(UTC)
    if now_utc.tzinfo is None:
        return now_utc.replace(tzinfo=UTC)
    return now_utc.astimezone(UTC)


def local_now(mosque: Mosque, now_utc: datetime | None = None) -> datetime:
    """The current time in the mosque's time zone.

    Give ``now_utc`` to turn any instant into the mosque's local time. An
    unknown zone name counts as UTC.
    """
    name = mosque.timezone
    zone = _zone(name) if isinstance(name, str) else UTC
    return _instant(now_utc).astimezone(zone)


def taraweeh_date(mosque: Mosque, now_utc: datetime | None = None) -> date:
    """Local time minus 12 hours, as a date (the night rolls over at noon)."""
    # Taken off the wall clock, so the night turns at 12:00 by the mosque's
    # clock even on a day when the clocks change.
    wall_clock = local_now(mosque, now_utc).replace(tzinfo=None)
    return (wall_clock - timedelta(hours=12)).date()


def _night_number(mosque: Mosque, first_night: date, now: datetime) -> int:
    if mosque.fixed_night is not None:
        return mosque.fixed_night
    if isinstance(first_night, datetime):
        first_night = first_night.date()
    return (taraweeh_date(mosque, now) - first_night).days + 1


def tonight_number(mosque: Mosque, now_utc: datetime | None = None) -> int:
    """Tonight's night number: ``fixed_night`` if set, else from the date."""
    return _night_number(mosque, mosque.first_night, _instant(now_utc))


# -- the calculation (no writes) ---------------------------------------------


@dataclass(frozen=True)
class _Plan:
    """A schedule, and what the frozen record should hold to match it."""

    schedule: Schedule
    add: dict[int, Range]  # nights up to tonight that have no snapshot yet
    rewrite: dict[int, Range]  # tonight, when its range moved since it was recorded
    remove: tuple[int, ...]  # recorded nights that are not past or tonight any more

    @property
    def changes(self) -> bool:
        return bool(self.add or self.rewrite or self.remove)


def _stored_preset(mosque: Mosque) -> str:
    if mosque.preset in night_rules.PRESETS:
        return mosque.preset
    log.warning("mosque %r has unknown preset %r: using the default", mosque.slug, mosque.preset)
    return night_rules.DEFAULT_PRESET


@dataclass
class _Changes:
    """What the lead set, by night number: end ayahs, and starts where one was set."""

    ends: dict[int, str]
    starts: dict[int, str]

    def without(self, night: int) -> "_Changes":
        """The same with nothing set for one night."""
        return _Changes(
            {n: key for n, key in self.ends.items() if n != night},
            {n: key for n, key in self.starts.items() if n != night},
        )

    def with_range(self, night: int, start_key: str | None, end_key: str) -> "_Changes":
        """The same with one night set to this end, and to this start when one is given."""
        changed = self.without(night)
        changed.ends[night] = end_key
        if start_key is not None:
            changed.starts[night] = start_key
        return changed


def _read(session: Session, mosque: Mosque) -> tuple[_Changes, dict[int, Range]]:
    """The mosque's overrides and snapshots as the database has them now."""
    if mosque.id is None:  # not saved yet: only what hangs on the object itself
        return (
            _Changes(
                {o.night: o.end_key for o in mosque.overrides},
                {o.night: o.start_key for o in mosque.overrides if o.start_key},
            ),
            {s.night: (s.from_key, s.to_key) for s in mosque.snapshots},
        )
    # Plain columns, not the relationships: always fresh, whatever the session
    # loaded earlier.
    overrides = _Changes({}, {})
    for night, end_key, start_key in session.execute(
        select(Override.night, Override.end_key, Override.start_key).where(
            Override.mosque_id == mosque.id
        )
    ):
        overrides.ends[night] = end_key
        if start_key:  # a row from before the column existed starts as planned
            overrides.starts[night] = start_key
    snapshots = {
        night: (from_key, to_key)
        for night, from_key, to_key in session.execute(
            select(NightSnapshot.night, NightSnapshot.from_key, NightSnapshot.to_key).where(
                NightSnapshot.mosque_id == mosque.id
            )
        )
    }
    return overrides, snapshots


def _plan(
    mosque_id: int | None,
    preset: str,
    tonight: int,
    overrides: _Changes,
    snapshots: dict[int, Range],
) -> _Plan:
    """Work out the nights, the state and the changes the frozen record needs."""
    frozen = {number: kept for number, kept in snapshots.items() if number < tonight}
    computed = night_rules.compute_nights(
        preset, overrides.ends, frozen, starts=overrides.starts
    )
    # Every night before tonight is a past night, recorded or about to be.
    nights = tuple(
        Night(n.number, n.from_key, n.to_key, "frozen") if n.number < tonight else n
        for n in computed
    )
    if tonight < 1:
        state = BEFORE
    elif tonight > len(nights):
        state = COMPLETE
    else:
        state = ACTIVE

    wanted = {n.number: (n.from_key, n.to_key) for n in nights if n.number <= tonight}
    add = {number: kept for number, kept in wanted.items() if number not in snapshots}
    rewrite = (
        {tonight: wanted[tonight]}
        if tonight in wanted and tonight in snapshots and snapshots[tonight] != wanted[tonight]
        else {}
    )
    remove = tuple(sorted(number for number in snapshots if number not in wanted))
    return _Plan(Schedule(mosque_id, tonight, state, nights), add, rewrite, remove)


def _current_plan(session: Session, mosque: Mosque, now: datetime) -> _Plan:
    overrides, snapshots = _read(session, mosque)
    tonight = _night_number(mosque, mosque.first_night, now)
    return _plan(mosque.id, _stored_preset(mosque), tonight, overrides, snapshots)


# -- keeping the frozen record -----------------------------------------------


def _snapshot_insert(dialect: str, rows: list[dict]):
    """INSERT the snapshot rows, leaving alone any night that is already recorded."""
    upsert = _UPSERTS.get(dialect)
    if upsert is None:
        return insert(NightSnapshot).values(rows)
    # Another page view may have recorded the same night a moment ago: the
    # first record stands.
    return (
        upsert(NightSnapshot)
        .values(rows)
        .on_conflict_do_nothing(index_elements=[NightSnapshot.mosque_id, NightSnapshot.night])
    )


def _write_record(session: Session, mosque_id: int, plan: _Plan) -> None:
    """Bring the stored snapshots in line with the plan."""
    mine = NightSnapshot.mosque_id == mosque_id
    if plan.remove:
        session.execute(delete(NightSnapshot).where(mine, NightSnapshot.night.in_(plan.remove)))
    for number, (from_key, to_key) in plan.rewrite.items():
        session.execute(
            update(NightSnapshot)
            .where(mine, NightSnapshot.night == number)
            .values(from_key=from_key, to_key=to_key)
        )
    if plan.add:
        recorded_at = datetime.now(UTC)
        rows = [
            {
                "mosque_id": mosque_id,
                "night": number,
                "from_key": from_key,
                "to_key": to_key,
                "created_at": recorded_at,
            }
            for number, (from_key, to_key) in sorted(plan.add.items())
        ]
        session.execute(_snapshot_insert(session.get_bind().dialect.name, rows))


def _forget_loaded(session: Session, mosque: Mosque, *names: str) -> None:
    """Make the mosque's loaded lists read from the database again when next used."""
    state = sa_inspect(mosque)
    # "in session" also works for the app's scoped session, which is a proxy.
    if state.persistent and mosque in session:
        stale = [name for name in names if name not in state.unloaded]
        if stale:
            session.expire(mosque, stale)


def _commit_record(session: Session, mosque: Mosque, plan: _Plan, *, saving: bool) -> bool:
    """Write the plan's changes and commit. False when a page view could not write."""
    if saving:
        _write_record(session, mosque.id, plan)
        session.commit()
        return True
    try:
        # A savepoint, so a failure here leaves the caller's own unsaved work alone.
        with session.begin_nested():
            _write_record(session, mosque.id, plan)
    except SQLAlchemyError:
        log.exception("could not update the frozen nights of mosque %r", mosque.slug)
        return False
    try:
        session.commit()
    except SQLAlchemyError:
        log.exception("could not save the frozen nights of mosque %r", mosque.slug)
        session.rollback()
        return False
    return True


def _sync(session: Session, mosque: Mosque, now: datetime, *, saving: bool) -> Schedule:
    """Compute the schedule and keep the frozen record current.

    ``saving`` is True when a lead's change is waiting in the session: it is
    committed with the record, and a database error is raised. On a plain
    page view (False) a failed write is logged and the page still gets its
    schedule; the next view tries again.
    """
    if mosque.id is None and mosque in session:
        session.flush()  # a mosque added a moment ago gets its id here
    plan = _current_plan(session, mosque, now)
    if mosque.id is None:
        return plan.schedule  # not in the database: nothing to keep a record for

    committed = False
    for _ in range(_PASSES):
        if not plan.changes:
            break  # the usual page view: no write at all
        if not _commit_record(session, mosque, plan, saving=saving):
            return plan.schedule
        committed = True
        _forget_loaded(session, mosque, "snapshots", "overrides")
        # Read back. If another request wrote at the same moment, its record
        # of a past night stands, and tonight's is brought up to date on the
        # next pass.
        plan = _current_plan(session, mosque, now)
    if saving and not committed:
        session.commit()  # the lead's change, when the record itself is already right
        _forget_loaded(session, mosque, "overrides")
    return plan.schedule


def get_schedule(session: Session, mosque: Mosque, now_utc: datetime | None = None) -> Schedule:
    """The mosque's nights as they stand now, and keep the frozen record current.

    Reads overrides and snapshots; writes a snapshot for every night up to and
    including tonight that lacks one (tonight's is rewritten while it is still
    tonight and its range changes); removes snapshots of nights that are no
    longer in the past. Safe to call on every request: it writes, and then
    commits, only when the record has to change.
    """
    return _sync(session, mosque, _instant(now_utc), saving=False)


def preview_schedule(
    session: Session,
    mosque: Mosque,
    *,
    preset: str | None = None,
    first_night: date | None = None,
    tonight_start: str | None = None,
    tonight_end: str | None = None,
    tonight_as_planned: bool = False,
    now_utc: datetime | None = None,
) -> Schedule:
    """What the nights would be after a change. Saves nothing (edit preview and demo).

    Anything left as None stays as the mosque has it. An unknown ``preset``
    raises ValueError.

    - ``tonight_end`` alone moves tonight's end and keeps its start. It is
      checked like ``set_tonight_end`` checks it.
    - ``tonight_start`` sets where tonight starts, with ``tonight_end`` or,
      without one, the preset's end for a night starting there. The pair is
      checked like ``set_tonight_range`` checks it.
    - ``tonight_as_planned`` shows tonight with nothing set by the lead, as
      ``clear_tonight_override`` would leave it. Not to be combined with the
      two above.

    A start or end that cannot be raises RangeError.
    """
    now = _instant(now_utc)
    with session.no_autoflush:  # not even unsaved work in the session is sent
        overrides, snapshots = _read(session, mosque)
    chosen_preset = _stored_preset(mosque) if preset is None else preset
    chosen_first = mosque.first_night if first_night is None else first_night
    tonight = _night_number(mosque, chosen_first, now)
    if tonight_as_planned:
        overrides = overrides.without(tonight)
    elif tonight_start is not None:
        overrides = _checked_range(
            chosen_preset, tonight, overrides, snapshots, tonight_start, tonight_end
        ).changes
    elif tonight_end is not None:
        current = _plan(mosque.id, chosen_preset, tonight, overrides, snapshots).schedule
        overrides = overrides.with_range(
            tonight, overrides.starts.get(tonight), _checked_end(current, tonight_end)
        )
    return _plan(mosque.id, chosen_preset, tonight, overrides, snapshots).schedule


def planned_tonight(
    session: Session, mosque: Mosque, now_utc: datetime | None = None
) -> Night | None:
    """Tonight as the plan has it, with nothing set by the lead. Saves nothing.

    It starts one ayah after last night's end (night 1 at 1:1) and ends where
    the preset ends a night starting there. None when there is no tonight.
    """
    return preview_schedule(
        session, mosque, tonight_as_planned=True, now_utc=now_utc
    ).tonight_night


# -- the lead's changes ------------------------------------------------------


class RangeError(ValueError):
    """A start or an end ayah that tonight cannot have.

    ``reason`` is one of nights.range_problem's ("invalid_start" for a start
    that is not a real verse; "invalid", "before_start" or "too_long" for the
    end), or "not_active" when there is no tonight to change: before night 1
    and after the khatm.
    """

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _tonight_or_refuse(schedule: Schedule) -> Night:
    night = schedule.tonight_night
    if night is None:
        raise RangeError(NOT_ACTIVE)
    return night


def _checked_end(schedule: Schedule, end_key: str) -> str:
    """``end_key`` in its plain form, or RangeError when it cannot end tonight."""
    night = _tonight_or_refuse(schedule)
    problem = night_rules.override_problem(night.from_key, end_key)
    if problem is not None:
        raise RangeError(problem)
    return get_meta().normalize(end_key)


@dataclass(frozen=True)
class _CheckedRange:
    """A range tonight may have, and what saving it would leave on record."""

    start_key: str | None  # the start to store: None when tonight starts as planned
    end_key: str
    as_planned: bool  # the range is the plan's own, so nothing needs storing
    night: int
    changes: _Changes  # the overrides as they would stand after the save


def _checked_range(
    preset: str,
    tonight: int,
    overrides: _Changes,
    snapshots: dict[int, Range],
    start_key: str,
    end_key: str | None,
) -> _CheckedRange:
    """Check a start and an end for tonight, or raise RangeError.

    ``end_key`` None means the preset's end for a night starting at
    ``start_key``. A start equal to the planned one (one ayah after last
    night's end) is stored as "no start", and a range equal to the plan's
    needs no override at all.
    """
    planned = _tonight_or_refuse(
        _plan(None, preset, tonight, overrides.without(tonight), snapshots).schedule
    )
    meta = get_meta()
    if night_rules.start_problem(start_key, meta) is not None:
        raise RangeError("invalid_start")
    start = meta.normalize(start_key)
    if end_key is None:
        end = night_rules.default_end(preset, tonight, start, meta)
    else:
        problem = night_rules.override_problem(start, end_key, meta)
        if problem is not None:
            raise RangeError(problem)
        end = meta.normalize(end_key)
    stored_start = None if start == planned.from_key else start
    as_planned = stored_start is None and end == planned.to_key
    changes = (
        overrides.without(tonight) if as_planned else overrides.with_range(tonight, stored_start, end)
    )
    return _CheckedRange(stored_start, end, as_planned, tonight, changes)


def _override_insert(
    dialect: str, mosque_id: int, night: int, end_key: str, start_key: str | None = None
):
    """INSERT an override, or change its end and start if the night has one already."""
    row = {"mosque_id": mosque_id, "night": night, "end_key": end_key, "start_key": start_key}
    upsert = _UPSERTS.get(dialect)
    if upsert is None:
        return insert(Override).values(row)
    # Two saves at the same moment (a double-click) must both succeed.
    return (
        upsert(Override)
        .values(row)
        .on_conflict_do_update(
            index_elements=[Override.mosque_id, Override.night],
            set_={"end_key": end_key, "start_key": start_key},
        )
    )


def _save_override(
    session: Session, mosque_id: int, night: int, end_key: str, start_key: str | None = None
) -> None:
    """Store tonight's end, and its start (None: it starts as planned)."""
    mine = (Override.mosque_id == mosque_id, Override.night == night)
    changed = update(Override).where(*mine).values(end_key=end_key, start_key=start_key)
    if session.execute(changed).rowcount:
        return
    dialect = session.get_bind().dialect.name
    session.execute(_override_insert(dialect, mosque_id, night, end_key, start_key))


def _delete_override(session: Session, mosque_id: int, night: int) -> None:
    session.execute(
        delete(Override).where(Override.mosque_id == mosque_id, Override.night == night)
    )


def _saved_mosque_id(session: Session, mosque: Mosque) -> int:
    if mosque.id is None and mosque in session:
        session.flush()
    if mosque.id is None:
        raise ValueError("the mosque must be saved before its range can be set")
    return mosque.id


def _stamp(session: Session, mosque: Mosque, now: datetime) -> None:
    """Note when the mosque last set its range ("Range set by the mosque today, ...")."""
    mosque.range_set_at = now
    if mosque not in session:  # loaded elsewhere: the session would not save it by itself
        session.execute(update(Mosque).where(Mosque.id == mosque.id).values(range_set_at=now))


def set_tonight_end(
    session: Session, mosque: Mosque, end_key: str, now_utc: datetime | None = None
) -> Schedule:
    """Set tonight's end ayah (an override), stamp ``range_set_at`` and return the new schedule.

    Tonight's start stays where it is, whether planned or set by the lead.
    Raises RangeError when the ayah cannot end tonight, before anything is
    written. Never touches a past night. Commits. For the demo mosque nothing
    is saved: the result is what the nights would be.
    """
    now = _instant(now_utc)  # one reading of the clock for the whole change
    mosque_id = _saved_mosque_id(session, mosque)
    overrides, snapshots = _read(session, mosque)
    tonight = _night_number(mosque, mosque.first_night, now)
    current = _plan(mosque_id, _stored_preset(mosque), tonight, overrides, snapshots).schedule
    end = _checked_end(current, end_key)
    if mosque.is_demo:
        return preview_schedule(session, mosque, tonight_end=end, now_utc=now)
    _save_override(session, mosque_id, tonight, end, overrides.starts.get(tonight))
    _stamp(session, mosque, now)
    return _sync(session, mosque, now, saving=True)


def set_tonight_range(
    session: Session,
    mosque: Mosque,
    start_key: str,
    end_key: str | None = None,
    now_utc: datetime | None = None,
) -> Schedule:
    """Set where tonight starts and ends, stamp ``range_set_at`` and return the new schedule.

    ``start_key`` may be any verse of the Quran. ``end_key`` may be any verse
    from the start up to the end of the 12th quarter counted from it; None
    means the preset's end for a night starting there. The nights after
    tonight follow from its end, each with its own quarter count.

    A range that is exactly the plan's (it starts one ayah after last night's
    end and ends where the preset ends) is saved as no override at all, as
    ``clear_tonight_override`` leaves it.

    Raises RangeError before anything is written when the start is not a real
    verse ("invalid_start"), the end cannot end a night starting there
    ("invalid", "before_start", "too_long") or there is no tonight
    ("not_active"). Never touches a past night. Commits. For the demo mosque
    nothing is saved: the result is what the nights would be.
    """
    now = _instant(now_utc)  # one reading of the clock for the whole change
    mosque_id = _saved_mosque_id(session, mosque)
    overrides, snapshots = _read(session, mosque)
    preset = _stored_preset(mosque)
    tonight = _night_number(mosque, mosque.first_night, now)
    checked = _checked_range(preset, tonight, overrides, snapshots, start_key, end_key)
    if mosque.is_demo:
        return _plan(mosque_id, preset, tonight, checked.changes, snapshots).schedule
    if checked.as_planned:
        _delete_override(session, mosque_id, tonight)
    else:
        _save_override(session, mosque_id, tonight, checked.end_key, checked.start_key)
    _stamp(session, mosque, now)
    return _sync(session, mosque, now, saving=True)


def clear_tonight_override(
    session: Session, mosque: Mosque, now_utc: datetime | None = None
) -> Schedule:
    """Put tonight back on the plan: the planned start and the preset's end.

    Stamps ``range_set_at`` and commits. Raises RangeError("not_active") when
    there is no tonight. Never touches a past night. For the demo mosque
    nothing is saved.
    """
    now = _instant(now_utc)
    mosque_id = _saved_mosque_id(session, mosque)
    tonight = _tonight_or_refuse(_current_plan(session, mosque, now).schedule)
    if mosque.is_demo:
        return preview_schedule(session, mosque, now_utc=now)
    _delete_override(session, mosque_id, tonight.number)
    _stamp(session, mosque, now)
    return _sync(session, mosque, now, saving=True)
