"""The Ramadan plan (Qasim, 12 Dec 2026): the Quran across the taraweeh nights.

Two pages, both built here and drawn by ``templates/reader/plan.html``:

- **A mosque's month** (``/m/<slug>/plan``): every night of the mosque's
  schedule as ``schedule.py`` has it (past nights frozen, tonight, the nights
  still to come), each with its range, its size and its state. A night the
  lead changed is marked. Nothing is worked out twice: the nights come from
  the schedule, which takes them from ``nights.compute_nights``.
- **A plan of one's own** (``/plan``): no mosque, no login, nothing stored on
  the server. The reader picks a pace (a preset of ``nights.py``) and, if
  they want dates, the date of the first night. On any night they can say
  where the recitation really stopped; that is a lead's end override
  (``compute_nights``' ``overrides``), held to the same 12-quarter cap. The
  whole plan lives in the page's address::

      /plan?pace=finish27&start=2027-02-17&stop=3:2:252&stop=7:5:50

  A ``stop`` is ``night:surah:ayah``. ``own_plan`` reads the address, checks
  each stop in night order against the night as the stops before it leave
  it, and says why when one is refused.

Neither page shows Quran text: a range is named by its surahs and verse keys.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from urllib.parse import urlencode

from sqlalchemy.orm import Session

from . import nights as night_rules
from . import recite, viewmodel
from . import schedule as schedule_rules
from .i18n import pick_language, t, text_dir
from .models import Mosque
from .nights import Night
from .quran_meta import QUARTERS_PER_JUZ, QuranMeta, get_meta

#: A night's state on the mosque's page.
PAST = "past"  # recited
TONIGHT = "tonight"
PLANNED = "planned"

#: The paces a reader may pick for a plan of their own, in the order offered:
#: finish on the 27th, on the 29th, or on the 30th (one juz a night).
PACES = ("finish27", "finish29", "juz")

#: The most stops one address may carry; more are left out, and the page says so.
MAX_STOPS = 60
#: A stop longer than this cannot be a night, a surah and an ayah.
_STOP_CHARS = 24
#: First nights outside these years are taken for a mistake (and a year near
#: the end of the calendar would leave no room for thirty more days).
FIRST_YEAR, LAST_YEAR = 2000, 2100

#: A share of a juz in eighths (a quarter of a hizb is an eighth of a juz).
_EIGHTHS = {1: "1/8", 2: "1/4", 3: "3/8", 4: "1/2", 5: "5/8", 6: "3/4", 7: "7/8"}


# -- The shapes the template receives ------------------------------------------


@dataclass(frozen=True)
class PlanNight:
    """One night of a plan, ready to draw as one row."""

    number: int
    label: str  # "Night 3", or its Urdu or Arabic ordinal
    range: viewmodel.RangeView
    size: str  # "9 quarters (1 1/8 juz)"
    state: str  # PAST, TONIGHT or PLANNED (a plan of one's own: always PLANNED)
    changed: bool  # the lead (or, on one's own plan, the reader) moved this night
    is_last: bool  # the khatm
    date_text: str = ""  # "Friday 17 February", when the plan has dates
    iso_date: str = ""  # "2027-02-17", for plan.js
    words: str = ""  # the night's Words page
    listen: str = ""  # the night's Listen page
    primer: str = ""  # the night's primer: past nights and tonight on a mosque's page
    # A plan of one's own only:
    stop: str = ""  # where the reader said this night stopped ("5:50"), or ""
    planned_end: str = ""  # where the plan would have ended it, when that differs
    undo: str = ""  # the plan's address without this night's stop
    problem: str = ""  # why a stop asked for this night was not used
    surah: str = ""  # what the stop form holds (the night's end, or what was asked)
    ayah: str = ""
    hidden: tuple[tuple[str, str], ...] = ()  # the stop form's other fields


@dataclass(frozen=True)
class PaceChoice:
    key: str
    label: str
    nights: str  # "27 nights"
    checked: bool


@dataclass
class MosquePlan:
    """A mosque's month (``/m/<slug>/plan``)."""

    mosque: viewmodel.MosqueView
    language: str
    direction: str
    state: str  # the schedule's: before, active or complete
    pace: str  # the preset's key
    pace_label: str
    last_night: int
    khatm_label: str  # "Night 27"
    khatm_date: str  # "Friday 26 March 2027", or "" (the demo has no dates)
    first_night_date: str  # for "Taraweeh starts on ..."
    tonight: PlanNight | None
    nights: tuple[PlanNight, ...]


@dataclass
class OwnPlan:
    """A plan of one's own (``/plan``)."""

    language: str
    direction: str
    pace: str | None  # None until a known pace is chosen; then the list is drawn
    pace_label: str = ""
    start: date | None = None
    start_value: str = ""  # what the date field holds
    choices: tuple[PaceChoice, ...] = ()
    nights: tuple[PlanNight, ...] = ()
    problems: tuple[str, ...] = ()  # said at the top of the page
    stops: dict[int, str] = field(default_factory=dict)  # the stops in use: night -> "surah:ayah"
    address: str = "/plan"  # the plan's own address, with every stop in use
    khatm_label: str = ""
    khatm_date: str = ""
    asked: int | None = None  # the night the stop form was sent for
    asked_ok: bool = False  # True when that stop was taken: the route sends the reader to the plan's address
    blank: bool = True  # nothing was asked for: plan.js may offer the last plan instead
    keep: tuple[tuple[str, str], ...] = ()  # the stops the pace form carries along
    surah_max: int = 0  # the stop form's bounds, from quran_meta
    ayah_max: int = 0
    limit: int = night_rules.MAX_QUARTERS_PER_NIGHT
    date_min: str = f"{FIRST_YEAR}-01-01"
    date_max: str = f"{LAST_YEAR}-12-31"


# -- Small pieces ----------------------------------------------------------------


def size_text(from_key: str, to_key: str, language: str, meta: QuranMeta | None = None) -> str:
    """A range's size as mosques count it: quarters of a hizb, with the share of a juz."""
    quarters = round(night_rules.quarters_covered(from_key, to_key, meta or get_meta()))
    if quarters < 1:
        return t(language, "plan_size_small")
    whole, eighths = divmod(quarters, QUARTERS_PER_JUZ)
    juz = " ".join(part for part in (str(whole) if whole else "", _EIGHTHS.get(eighths, "")) if part)
    if text_dir(language) == "rtl" and " " in juz:
        # "1 1/8" stays one left-to-right number in a right-to-left line, with a
        # wider space: Nastaliq's own is so narrow that it read as "11/8".
        juz = "\u2066" + juz.replace(" ", "\u2002") + "\u2069"
    key = {1: "plan_size_one", 2: "plan_size_two"}.get(quarters, "plan_size_many")
    return t(language, key, n=quarters, juz=juz)


def short_date(day: date, language: str) -> str:
    """A night's date in a row: ``viewmodel.format_date`` without the year."""
    return viewmodel.format_date(day, language).removesuffix(f" {day.year}")


def range_path(page: str, night: Night) -> str:
    """A mosque-free page for a night's verses: ``/words?from=2:142&to=2:252``."""
    return f"/{page}?" + urlencode((("from", night.from_key), ("to", night.to_key)), safe=":")


def pace_label(preset: str, language: str) -> str:
    """The preset's name in the page's language."""
    return t(language, f"plan_pace_{preset}")


def _stored_preset(mosque: Mosque) -> str:
    return mosque.preset if mosque.preset in night_rules.PRESETS else night_rules.DEFAULT_PRESET


def changed_nights(nights: tuple[Night, ...] | list[Night], preset: str, meta: QuranMeta) -> set[int]:
    """The nights the lead changed: an override, or a frozen night unlike the preset.

    A frozen night is compared with what the preset makes of that night where
    it stands: starting one ayah after the night before (night 1 at 1:1) and
    ending where the preset ends a night starting there. So the nights that
    only follow a changed night are not marked; the changed night is. (A
    mosque that changed its pace part-way shows its earlier nights as changed:
    they do differ from the pace it names now.)
    """
    changed: set[int] = set()
    follows: str | None = "1:1"
    for night in nights:
        if night.source == "override":
            changed.add(night.number)
        elif night.source == "frozen":
            usual_end = night_rules.default_end(preset, night.number, night.from_key, meta)
            if night.from_key != follows or night.to_key != usual_end:
                changed.add(night.number)
        follows = meta.next_key(night.to_key)
    return changed


# -- A mosque's month ------------------------------------------------------------


def _state(now: schedule_rules.Schedule, number: int) -> str:
    if now.state == schedule_rules.BEFORE:
        return PLANNED
    if number < now.tonight:
        return PAST
    if number == now.tonight and now.state == schedule_rules.ACTIVE:
        return TONIGHT
    return PLANNED


def mosque_plan(
    session: Session, mosque: Mosque, now: schedule_rules.Schedule, language: str
) -> MosquePlan:
    """Every night of the mosque's schedule, in order, ready to draw."""
    language = pick_language(language)
    meta = get_meta()
    builder = viewmodel._Builder(session, language, meta)
    preset = _stored_preset(mosque)
    changed = changed_nights(now.nights, preset, meta)
    base = f"/m/{mosque.slug}"
    rows: list[PlanNight] = []
    for night in now.nights:
        span = builder.range(night.from_key, night.to_key)
        if span is None:  # never for a schedule's own nights; a guard all the same
            continue
        state = _state(now, night.number)
        # A night a reader may open (the demo: any) has pages of its own; any other
        # night's verses can still be read on the mosque-free pages.
        opens = recite.night_of(mosque, now, night.number) is not None
        day = viewmodel.night_date(mosque, night.number)
        primer = {TONIGHT: f"{base}/tonight", PAST: f"{base}/night/{night.number}"}.get(state, "")
        rows.append(
            PlanNight(
                number=night.number,
                label=viewmodel.night_label(night.number, language),
                range=span,
                size=size_text(night.from_key, night.to_key, language, meta),
                state=state,
                changed=night.number in changed,
                is_last=night.number == now.last_night,
                date_text=short_date(day, language) if day else "",
                iso_date=day.isoformat() if day else "",
                words=f"{base}/night/{night.number}/words" if opens else range_path("words", night),
                listen=f"{base}/night/{night.number}/listen" if opens else range_path("listen", night),
                primer=primer,
            )
        )
    last_day = viewmodel.night_date(mosque, now.last_night) if now.last_night else None
    first_day = viewmodel.night_date(mosque, 1)
    return MosquePlan(
        mosque=viewmodel.MosqueView(mosque.slug, mosque.name, mosque.city or "", mosque.is_demo),
        language=language,
        direction=text_dir(language),
        state=now.state,
        pace=preset,
        pace_label=pace_label(preset, language),
        last_night=now.last_night,
        khatm_label=viewmodel.night_label(now.last_night, language) if now.last_night else "",
        khatm_date=viewmodel.format_date(last_day, language) if last_day else "",
        first_night_date=viewmodel.format_date(first_day, language) if first_day else "",
        tonight=next((row for row in rows if row.state == TONIGHT), None),
        nights=tuple(rows),
    )


# -- A plan of one's own -----------------------------------------------------------


def read_pace(raw: str | None) -> str | None:
    """A pace the page offers, or None."""
    value = (raw or "").strip().lower()
    return value if value in PACES else None


def read_start(raw: str | None) -> date | None:
    """The first night's date from ``YYYY-MM-DD``, or None when it is not one."""
    try:
        day = date.fromisoformat((raw or "").strip())
    except ValueError:
        return None
    return day if FIRST_YEAR <= day.year <= LAST_YEAR else None


def read_stop(raw: str | None) -> tuple[int, str] | None:
    """A stop ``night:surah:ayah`` as (night, "surah:ayah"), or None when it cannot be read.

    Only its shape is read here: whether the verse is real, and whether the
    night may end there, is ``own_plan``'s question.
    """
    text = (raw or "").strip()
    if not text or len(text) > _STOP_CHARS:
        return None
    parts = text.split(":")
    if len(parts) != 3 or not all(part.strip().isdecimal() for part in parts):
        return None
    night, surah, ayah = (int(part) for part in parts)
    if night < 1:
        return None
    return night, f"{surah}:{ayah}"


def own_address(pace: str, start: date | None, stops: dict[int, str]) -> str:
    """The plan's own address: its pace, its first night and every stop in use, in night order."""
    pairs = [("pace", pace)]
    if start is not None:
        pairs.append(("start", start.isoformat()))
    pairs += [("stop", f"{night}:{key}") for night, key in sorted(stops.items())]
    return "/plan?" + urlencode(pairs, safe=":")


def _refusal(language: str, night: int, key: str, reason: str, start: str, meta: QuranMeta) -> str:
    """Why a night cannot end at ``key`` (``nights.override_problem``'s reasons), in words."""
    if reason == "before_start":
        return t(language, "plan_err_stop_before", n=night, verse=key, start=start)
    if reason == "too_long":
        return t(
            language,
            "plan_err_stop_too_long",
            n=night,
            verse=key,
            start=start,
            most=night_rules.max_end(start, meta),
            limit=night_rules.MAX_QUARTERS_PER_NIGHT,
        )
    return t(language, "plan_err_stop_invalid", n=night, verse=key)


def own_plan(
    session: Session,
    language: str,
    *,
    pace: str | None,
    start: str | None = None,
    stops: list[str] | tuple[str, ...] = (),
    asked: tuple[str | None, str | None, str | None] | None = None,
) -> OwnPlan:
    """A plan of one's own, from what the address holds.

    ``pace``, ``start`` and ``stops`` are the address's ``pace``, ``start`` and
    every ``stop``. ``asked`` is what the stop form sent for one night (its
    ``night``, ``surah`` and ``ayah``): it takes the place of any stop that
    night already had. Nothing raises: what cannot be used is left out, and
    the page says why.
    """
    language = pick_language(language)
    meta = get_meta()
    plan = OwnPlan(
        language=language,
        direction=text_dir(language),
        pace=None,
        surah_max=len(meta.verse_counts),
        ayah_max=max(meta.verse_counts),
    )
    problems: list[str] = []
    pace_raw = (pace or "").strip()
    chosen = read_pace(pace_raw)
    plan.blank = not (pace_raw or (start or "").strip() or stops or asked)
    if pace_raw and chosen is None:
        problems.append(t(language, "plan_err_pace"))

    start_raw = (start or "").strip()
    plan.start = read_start(start_raw)
    plan.start_value = plan.start.isoformat() if plan.start else ""
    if start_raw and plan.start is None:
        problems.append(t(language, "plan_err_date"))

    # The stops asked for, by night; a later stop for the same night takes the earlier one's place.
    wanted: dict[int, str] = {}
    for raw in list(stops)[:MAX_STOPS]:
        read = read_stop(raw)
        if read is None:
            problems.append(t(language, "plan_err_stop_unread", stop=(raw or "").strip()[:_STOP_CHARS]))
            continue
        wanted[read[0]] = read[1]
    if len(stops) > MAX_STOPS:
        problems.append(t(language, "plan_err_too_many", n=MAX_STOPS))
    asked_values: tuple[str, str] | None = None
    if asked is not None:
        night_raw, surah_raw, ayah_raw = ((part or "").strip()[:_STOP_CHARS] for part in asked)
        read = read_stop(f"{night_raw}:{surah_raw}:{ayah_raw}")
        if read is None:
            problems.append(t(language, "plan_err_stop_unread", stop=f"{night_raw}:{surah_raw}:{ayah_raw}"))
        else:
            plan.asked = read[0]
            asked_values = (surah_raw, ayah_raw)
            wanted.pop(read[0], None)
            wanted[read[0]] = read[1]

    plan.choices = tuple(
        PaceChoice(
            key=key,
            label=t(language, "plan_own_pace_juz") if key == "juz" else pace_label(key, language),
            nights=t(language, "plan_pace_nights", n=len(night_rules.compute_nights(key, meta=meta))),
            checked=key == chosen,
        )
        for key in PACES
    )
    if chosen is None:
        # No plan to check the stops against: the pace form carries the readable ones along.
        plan.keep = tuple(("stop", f"{night}:{key}") for night, key in sorted(wanted.items()))
        plan.problems = tuple(problems)
        return plan

    # Each stop in night order, against the night as the stops before it leave it.
    accepted: dict[int, str] = {}
    refused: dict[int, str] = {}
    for number in sorted(wanted):
        key = wanted[number]
        nights = night_rules.compute_nights(chosen, accepted, meta=meta)
        if number > len(nights):
            refused[number] = t(language, "plan_err_stop_no_night", n=number)
            continue
        begins = nights[number - 1].from_key
        reason = night_rules.override_problem(begins, key, meta)
        if reason is not None:
            refused[number] = _refusal(language, number, key, reason, begins, meta)
            continue
        accepted[number] = meta.normalize(key)

    nights = night_rules.compute_nights(chosen, accepted, meta=meta)
    builder = viewmodel._Builder(session, language, meta)
    plan.pace = chosen
    plan.pace_label = pace_label(chosen, language)
    plan.stops = accepted
    plan.address = own_address(chosen, plan.start, accepted)
    plan.asked_ok = plan.asked is not None and plan.asked in accepted
    plan.keep = tuple(("stop", f"{night}:{key}") for night, key in sorted(accepted.items()))
    in_plan = {night.number for night in nights}
    problems += [message for number, message in sorted(refused.items()) if number not in in_plan]
    if any(number in in_plan for number in refused):
        problems.append(t(language, "plan_err_stops_marked"))

    rows: list[PlanNight] = []
    for night in nights:
        span = builder.range(night.from_key, night.to_key)
        if span is None:
            continue
        number = night.number
        day = plan.start + timedelta(days=number - 1) if plan.start else None
        stop = accepted.get(number, "")
        usual_end = night_rules.default_end(chosen, number, night.from_key, meta) if stop else ""
        others = {n: key for n, key in accepted.items() if n != number}
        hidden = [("pace", chosen)]
        if plan.start:
            hidden.append(("start", plan.start.isoformat()))
        hidden += [("stop", f"{n}:{key}") for n, key in sorted(others.items())]
        hidden.append(("night", str(number)))
        surah, ayah = meta.parse(night.to_key)
        form_values = (str(surah), str(ayah))
        if number == plan.asked and number in refused and asked_values is not None:
            form_values = asked_values  # what the reader typed, to put right
        rows.append(
            PlanNight(
                number=number,
                label=viewmodel.night_label(number, language),
                range=span,
                size=size_text(night.from_key, night.to_key, language, meta),
                state=PLANNED,
                changed=bool(stop) and stop != usual_end,
                is_last=number == len(nights),
                date_text=short_date(day, language) if day else "",
                iso_date=day.isoformat() if day else "",
                words=range_path("words", night),
                listen=range_path("listen", night),
                stop=stop,
                planned_end=usual_end if stop and stop != usual_end else "",
                undo=own_address(chosen, plan.start, others) + f"#night-{number}" if stop else "",
                problem=refused.get(number, ""),
                surah=form_values[0],
                ayah=form_values[1],
                hidden=tuple(hidden),
            )
        )
    plan.nights = tuple(rows)
    if rows:
        plan.khatm_label = rows[-1].label
        last_day = plan.start + timedelta(days=rows[-1].number - 1) if plan.start else None
        plan.khatm_date = viewmodel.format_date(last_day, language) if last_day else ""
    plan.problems = tuple(problems)
    return plan
