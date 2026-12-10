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
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy.orm import Session

from .models import Mosque
from .nights import Night

BEFORE = "before"  # taraweeh has not started at this mosque
ACTIVE = "active"  # tonight is a night of recitation
COMPLETE = "complete"  # the khatm is done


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


def local_now(mosque: Mosque, now_utc: datetime | None = None) -> datetime:
    """The current time in the mosque's time zone."""
    raise NotImplementedError


def taraweeh_date(mosque: Mosque, now_utc: datetime | None = None) -> date:
    """Local time minus 12 hours, as a date (the night rolls over at noon)."""
    raise NotImplementedError


def tonight_number(mosque: Mosque, now_utc: datetime | None = None) -> int:
    """Tonight's night number: ``fixed_night`` if set, else from the date."""
    raise NotImplementedError


def get_schedule(session: Session, mosque: Mosque, now_utc: datetime | None = None) -> Schedule:
    """The mosque's nights as they stand now, and keep the frozen record current.

    Reads overrides and snapshots; writes a snapshot for every night up to and
    including tonight that lacks one (tonight's is rewritten while it is still
    tonight and its range changes); removes snapshots of nights that are no
    longer in the past. Safe to call on every request.
    """
    raise NotImplementedError


def preview_schedule(
    session: Session,
    mosque: Mosque,
    *,
    preset: str | None = None,
    first_night: date | None = None,
    tonight_end: str | None = None,
    now_utc: datetime | None = None,
) -> Schedule:
    """What the nights would be after a change. Saves nothing (edit preview and demo)."""
    raise NotImplementedError


class RangeError(ValueError):
    """An end ayah that cannot end tonight. ``reason`` is one of nights.override_problem's."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def set_tonight_end(
    session: Session, mosque: Mosque, end_key: str, now_utc: datetime | None = None
) -> Schedule:
    """Set tonight's end ayah (an override), stamp ``range_set_at`` and return the new schedule.

    Raises RangeError when the ayah cannot end tonight. Never touches a past night.
    """
    raise NotImplementedError


def clear_tonight_override(
    session: Session, mosque: Mosque, now_utc: datetime | None = None
) -> Schedule:
    """Go back to the preset's end for tonight."""
    raise NotImplementedError
