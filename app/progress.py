"""The progress page's view: how far one mosque's khatm has come, ready to render.

The page (``/m/<slug>/progress``) is for a screen in the prayer hall. It
counts only nights the mosque has reached, so it never shows a later night's
range: before the first night it says when taraweeh starts, during the month
it shows tonight, and after the last night it says "Khatm complete".

Every count comes from ``quran_meta`` (surah lengths, the verse total, the
quarters), never from a number typed here. Like the cover's moon, tonight's
numbers count tonight as recited ("once tonight is recited"); the share
recited before tonight is given beside them, because during the day
tonight's part has not been recited yet.

Nothing here writes, and nothing calls the model or Qaf.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy.orm import Session

from . import moon
from . import schedule as schedule_rules
from .i18n import pick_language, t, text_dir
from .models import Mosque
from .quran_meta import QUARTER_COUNT, QUARTERS_PER_JUZ, QuranMeta, get_meta
from .schedule import Schedule
from .viewmodel import (
    JUZ_COUNT,
    MosqueView,
    Progress,
    RangeView,
    _Builder,
    _mosque_view,
    _progress,
    _shows_dots,
    format_date,
)

BEFORE = "before"
ACTIVE = "active"
COMPLETE = "complete"

#: How often a screen left on the page asks for it again, in seconds.
REFRESH_SECONDS = 600


@dataclass(frozen=True)
class Count:
    """One plain count on the screen: "8" over "of 30 juz"."""

    name: str  # "juz", "surahs", "verses" or "nights"
    value: int
    total: int | None  # None for a count with no total (nights)


@dataclass(frozen=True)
class ProgressView:
    state: str  # BEFORE, ACTIVE or COMPLETE
    language: str
    direction: str
    mosque: MosqueView
    last_night: int  # the plan's own count of nights
    moon: moon.MoonRing
    night: int | None = None  # tonight, while the month is on
    range: RangeView | None = None  # tonight's range
    progress: Progress | None = None  # tonight's place in the khatm
    percent: int = 0  # of the Quran, once tonight is recited
    percent_before: int = 0  # of the Quran, before tonight
    counts: tuple[Count, ...] = ()
    is_last_night: bool = False
    khatm_date: str = ""  # the last night's date ("" on the demo, whose night is fixed)
    first_night_date: str = ""  # before the first night


def surahs_completed(meta: QuranMeta, to_key: str) -> int:
    """How many surahs are recited to their last verse once everything up to ``to_key`` is."""
    reached = meta.index(to_key)
    return sum(
        1
        for chapter, length in enumerate(meta.verse_counts, start=1)
        if meta.index(f"{chapter}:{length}") <= reached
    )


def juz_completed(quarters_done: float) -> int:
    """Whole juz recited, from the quarters done (a juz is eight quarters)."""
    return int(quarters_done + 1e-9) // QUARTERS_PER_JUZ


def counts_to(meta: QuranMeta, to_key: str) -> tuple[Count, ...]:
    """The screen's plain counts once everything up to ``to_key`` is recited."""
    return (
        Count("juz", juz_completed(meta.quarters_done(to_key)), JUZ_COUNT),
        Count("surahs", surahs_completed(meta, to_key), len(meta.verse_counts)),
        Count("verses", meta.index(to_key), meta.total_verses),
    )


def night_date(mosque: Mosque, number: int) -> date | None:
    """The date of night ``number`` at a real mosque; None on the demo (its night is fixed)."""
    if mosque.is_demo or mosque.first_night is None:
        return None
    return mosque.first_night + timedelta(days=number - 1)


def build_progress(session: Session, mosque: Mosque, schedule: Schedule, language: str = "en") -> ProgressView:
    """The progress page for one mosque as its schedule stands now."""
    language = pick_language(language)
    meta = get_meta()
    common = dict(
        language=language,
        direction=text_dir(language),
        mosque=_mosque_view(mosque),
        last_night=schedule.last_night,
    )
    khatm_day = night_date(mosque, schedule.last_night)
    khatm_date = format_date(khatm_day, language) if khatm_day else ""

    if schedule.state == schedule_rules.COMPLETE:
        counts = counts_to(meta, meta.last_key) + (Count("nights", schedule.last_night, None),)
        return ProgressView(
            state=COMPLETE,
            moon=moon.moon_ring(schedule.last_night, QUARTER_COUNT, QUARTER_COUNT, show_dots=False),
            percent=100,
            percent_before=100,
            counts=counts,
            **common,
        )

    tonight = schedule.tonight_night
    if schedule.state == schedule_rules.BEFORE or tonight is None:
        return ProgressView(
            state=BEFORE,
            moon=moon.moon_ring(1, 0.0, 0.0),  # a new moon in an empty ring, as the cover has it
            khatm_date=khatm_date,
            first_night_date=format_date(mosque.first_night, language),
            **common,
        )

    builder = _Builder(session, language, meta)
    progress = _progress(meta, tonight.from_key, tonight.to_key, language)
    return ProgressView(
        state=ACTIVE,
        moon=moon.moon_ring(
            tonight.number,
            progress.quarters_before,
            progress.quarters_after,
            show_dots=_shows_dots(mosque),
        ),
        night=tonight.number,
        range=builder.range(tonight.from_key, tonight.to_key),
        progress=progress,
        percent=progress.percent,
        percent_before=round(100 * progress.quarters_before / QUARTER_COUNT),
        counts=counts_to(meta, tonight.to_key),
        is_last_night=tonight.number == schedule.last_night,
        khatm_date=khatm_date,
        **common,
    )


def count_label(count: Count, language: str) -> str:
    """The words under a count's number."""
    if count.total is None:
        return t(language, f"progress_{count.name}")
    return t(language, f"progress_{count.name}_of", total=format_number(count.total, language))


def format_number(value: int, language: str) -> str:
    """Western digits everywhere; grouped with commas in English only ("6,236").

    An Arabic or Urdu line keeps the number whole ("6236"), so a comma in it
    is never read as the Arabic comma.
    """
    return f"{value:,}" if language == "en" else str(value)
