"""Home, creating a mosque, and the lead's pages behind the edit PIN.

Routes (build brief, "Screens and design"):

- ``/``                    what the app is, and a button to set up a mosque
- ``/new``                 create a mosque, after entering the setup code; the answer
                           to the form is the one page that shows the new PIN
- ``/m/<slug>/created``    the new mosque's links again, without the PIN
- ``/m/<slug>/pin``        the PIN form in front of every lead page
- ``/m/<slug>/edit``       preset, tonight's end ayah, first night, the occasions switch
- ``/m/<slug>/retry``      the lead's retry button for a failed primer (POST)
- ``/m/<slug>/prep``       the imam's prep sheet: tonight's cited passages, to print
- ``/m/<slug>/poster``     the door poster with its QR code
- ``/og/<slug>/<n>.png``   the link preview image
- ``/favicon.ico``, ``/robots.txt``   the two files browsers and crawlers ask for by name

Readers' pages live in ``reader.py``; links to them are written as plain
paths so nothing here depends on that blueprint.
"""

from __future__ import annotations

import logging
import math
import re
import secrets
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from zoneinfo import available_timezones

from flask import (
    Blueprint,
    Response,
    abort,
    current_app,
    flash,
    make_response,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import db, generation, nights, og, poster, schedule, security, viewmodel
from ..config import get_settings
from ..i18n import LANGUAGES as LANGUAGE_NAMES
from ..i18n import t, text_dir
from ..models import Chapter, EventLog, Mosque, Primer
from ..quran_meta import get_meta
from ..versions import LANGUAGES
from .language import other_language, page_language, remember_language

log = logging.getLogger(__name__)

bp = Blueprint("lead", __name__)

LANG = "en"  # the lead's pages are in English; the poster adds Urdu lines

#: Words a mosque's slug may never be:
#: - the demo's own slug;
#: - every word the app's addresses use (each route, and the folders under /static);
#: - the two names ``generation.py`` counts runs under that are not mosques
#:   ("script" and "app"): a mosque called "script" would be left out of the
#:   app-wide daily cap;
#: - a few words kept free for later.
RESERVED_SLUGS = frozenset(
    """
    demo
    new m og static healthz favicon robots
    edit pin poster prep retry created signout tonight nights night print lang
    css js img fonts
    script app
    admin api about help login logout account settings test null none
    """.split()
)
MAX_SLUG = 40
MAX_NAME = 80

#: A simple flood guard on "create a mosque", on top of the setup code.
MAX_NEW_MOSQUES_PER_DAY = 100

#: Session key: which "create a mosque" forms this browser has already sent,
#: as {form id: the slug it made}. It lets a form that is sent twice (a
#: refresh, the Back button) be answered without making a second mosque. The
#: PIN is never put in the session: the cookie is signed, not secret.
_MADE_KEY = "made"
_KEEP_MADE = 3


# -- small helpers ----------------------------------------------------------


def _page(template: str, status: int = 200, **context):
    """Render a lead page. These pages hold forms and tokens, so they are never cached."""
    settings = get_settings()
    html = render_template(
        template, lang=LANG, dir="ltr", report_email=settings.report_email, **context
    )
    return html, status, {"Cache-Control": "no-store"}


@bp.after_request
def _headers(response: Response) -> Response:
    """Lead pages may not be framed by another site, and send no address onward."""
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    return response


def public_base() -> str:
    """The app's public address, for links that leave the page (the poster, the share link).

    In production this is BASE_URL, never the request's own Host header. On a
    developer's machine it is the address the page was opened with, so a
    phone on the same network gets a link that works.
    """
    settings = get_settings()
    if settings.is_production:
        return settings.base_url
    return request.url_root.rstrip("/")


def tonight_path(slug: str) -> str:
    return f"/m/{slug}/tonight"


def night_path(slug: str, number: int) -> str:
    return f"/m/{slug}/night/{number}"


def long_date(day: date) -> str:
    return f"{day:%A} {day.day} {day:%B} {day.year}"


def _mosque_or_404(slug: str) -> Mosque:
    mosque = security.find_mosque(slug)
    if mosque is None:
        abort(404)
    return mosque


def _chapters(numbers: list[int]) -> dict[int, Chapter]:
    """Stored surah details by number. Surahs not loaded yet are simply missing."""
    if not numbers:
        return {}
    rows = db.session.scalars(select(Chapter).where(Chapter.number.in_(numbers))).all()
    return {row.number: row for row in rows}


def _surah_name(number: int, chapters: dict[int, Chapter]) -> str:
    chapter = chapters.get(number)
    return chapter.name_simple if chapter and chapter.name_simple else ""


def verse_label(key: str, chapters: dict[int, Chapter]) -> str:
    """ "Al-Baqarah 2:142" when the surah's name is stored, else "2:142"."""
    name = _surah_name(int(key.split(":")[0]), chapters)
    return f"{name} {key}" if name else key


# -- slugs and creating a mosque ------------------------------------------------


def slugify(text: str) -> str:
    """Lower-case letters, digits and hyphens made from a name ("Masjid An-Noor" -> "masjid-an-noor")."""
    plain = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")
    return slug[:MAX_SLUG].strip("-")


def make_slug(s: Session, name: str, city: str = "") -> str:
    """A slug made from the name: unique, and never a reserved word.

    A name already taken gets the city added, then a number.
    """
    base = slugify(name) or "masjid"  # a name written in another script
    candidates = [base]
    city_part = slugify(city)
    if city_part and city_part not in base:
        candidates.append(f"{base[: MAX_SLUG - len(city_part) - 1]}-{city_part}".strip("-"))
    candidates += [f"{base[: MAX_SLUG - 4]}-{n}" for n in range(2, 200)]
    for candidate in candidates:
        if candidate in RESERVED_SLUGS:
            continue
        if s.scalar(select(Mosque.id).where(Mosque.slug == candidate)) is None:
            return candidate
    raise RuntimeError("no free slug")  # 200 mosques with one name: not a real case


def create_mosque(
    s: Session,
    *,
    name: str,
    city: str,
    timezone_name: str,
    preset: str,
    first_night: date,
    pin: str,
    show_occasions: bool = False,
    slug: str | None = None,
    fixed_night: int | None = None,
) -> Mosque:
    """Save a new mosque. Only the hash of the PIN is stored.

    ``slug`` and ``fixed_night`` are for the demo mosque (slug "demo", fixed
    night 8), which a script creates; the form never sets them.
    """
    for _ in range(3):  # two leads saving the same name at the same moment
        mosque = Mosque(
            slug=slug or make_slug(s, name, city),
            name=name,
            city=city,
            timezone=timezone_name,
            pin_hash=security.hash_pin(pin),
            preset=preset,
            first_night=first_night,
            show_occasions=show_occasions,
            fixed_night=fixed_night,
            range_set_at=datetime.now(timezone.utc),
        )
        s.add(mosque)
        try:
            s.commit()
            return mosque
        except IntegrityError:
            s.rollback()
            if slug:
                raise
    raise RuntimeError("could not save the mosque")


@lru_cache(maxsize=1)
def _all_zones() -> frozenset[str]:
    return frozenset(available_timezones())


@lru_cache(maxsize=1)
def timezone_names() -> tuple[str, ...]:
    """The IANA zones offered in the list: the "Region/City" names, and UTC."""
    regions = (
        "Africa/",
        "America/",
        "Antarctica/",
        "Asia/",
        "Atlantic/",
        "Australia/",
        "Europe/",
        "Indian/",
        "Pacific/",
    )
    return tuple(sorted(name for name in _all_zones() if name.startswith(regions))) + ("UTC",)


def _clean(text: str | None, limit: int) -> str:
    """One line of typed text: trimmed, single spaces, no control characters."""
    text = "".join(ch for ch in (text or "") if ch.isprintable())
    return re.sub(r"\s+", " ", text).strip()[: limit + 1]


def _parse_first_night(raw: str | None) -> tuple[date | None, str | None]:
    """The first night's date from a form, or the message that says what is wrong."""
    try:
        day = date.fromisoformat((raw or "").strip())
    except ValueError:
        return None, t(LANG, "lead_err_date")
    today = datetime.now(timezone.utc).date()
    if not today - timedelta(days=400) <= day <= today + timedelta(days=800):
        return None, t(LANG, "lead_err_date_far")
    return day, None


def _queue_primers(mosque: Mosque) -> str | None:
    """Queue tonight's primer and tomorrow's. Returns a message when that did not happen."""
    if mosque.is_demo:
        return None
    try:
        generation.enqueue_for_mosque(db.session, mosque)
        db.session.commit()
    except generation.NotSetUp:
        # No service keys on this copy of the app: nothing was queued or counted.
        db.session.rollback()
        return t(LANG, "lead_not_set_up")
    except generation.CapReached as stop:
        db.session.rollback()
        return t(
            LANG,
            f"lead_cap_{stop.reason}",
            mosque_cap=generation.MAX_RUNS_PER_MOSQUE_PER_DAY,
        )
    except Exception:
        # The lead's change is already saved; a queue problem must not lose it.
        db.session.rollback()
        log.exception("could not queue primers for %s", mosque.slug)
        return t(LANG, "lead_queue_failed")
    return None


# -- home -------------------------------------------------------------------------


@bp.get("/")
def home():
    demo = security.find_mosque("demo")
    base = public_base()
    return render_template(
        "lead/home.html",
        lang=LANG,
        dir="ltr",
        report_email=get_settings().report_email,
        demo_path=tonight_path(demo.slug) if demo else None,
        art=og.cover_art(night=8),
        # What a chat app shows when the app's own address is pasted.
        preview={
            "url": base + "/",
            "image": base + url_for("static", filename=og.HOME_IMAGE),
            "width": og.WIDTH,
            "height": og.HEIGHT,
        },
    )


# -- the two files asked for by name --------------------------------------------------


@bp.get("/favicon.ico")
def favicon():
    """The app's icon, for browsers and crawlers that ask for this address unprompted.

    It is the same SVG the pages link to, sent as what it is.
    """
    response = current_app.send_static_file("img/icon.svg")
    response.headers["Cache-Control"] = "public, max-age=86400"
    return response


#: Crawlers may read the home page and what a pasted share link needs (a
#: mosque's reading pages and its preview image: chat apps fetch those to draw
#: the link preview, and some of them obey this file). The lead's pages are
#: closed to them. Keeping mosque pages out of search results is done with
#: the ``X-Robots-Tag`` header (``app/__init__.py``), which does not stop a
#: link preview.
ROBOTS_TXT = """\
User-agent: *
Allow: /$
Disallow: /new
Disallow: /m/*/edit
Disallow: /m/*/pin
Disallow: /m/*/prep
Disallow: /m/*/poster
Disallow: /m/*/created
Disallow: /m/*/retry
Disallow: /m/*/signout
"""


@bp.get("/robots.txt")
def robots():
    response = Response(ROBOTS_TXT, mimetype="text/plain")
    response.headers["Cache-Control"] = "public, max-age=86400"
    return response


# -- create a mosque -----------------------------------------------------------------


def _form_id(raw: str | None = None) -> str:
    """The form's own id, kept if it is one of ours, else a fresh one."""
    if raw and re.fullmatch(r"[A-Za-z0-9_-]{16,40}", raw):
        return raw
    return secrets.token_urlsafe(16)


def _made_by(form_id: str) -> str | None:
    """The slug of the mosque this browser already made with this form, if any."""
    made = session.get(_MADE_KEY)
    slug = made.get(form_id) if isinstance(made, dict) else None
    return slug if isinstance(slug, str) else None


def _remember_made(form_id: str, slug: str) -> None:
    made = session.get(_MADE_KEY)
    made = dict(made) if isinstance(made, dict) else {}
    made[form_id] = slug
    session[_MADE_KEY] = dict(list(made.items())[-_KEEP_MADE:])


def _new_form(
    values: dict | None = None,
    errors: dict | None = None,
    status: int = 200,
    form_id: str | None = None,
):
    return _page(
        "lead/new.html",
        status,
        closed=False,
        form_id=_form_id(form_id),
        values=values or {"preset": nights.DEFAULT_PRESET},
        errors=errors or {},
        zones=timezone_names(),
        presets=nights.PRESETS,
        min_pin=security.MIN_PIN_DIGITS,
        max_pin=security.MAX_PIN_DIGITS,
        max_name=MAX_NAME,
    )


def _minutes_left(until: datetime) -> int:
    seconds = (until - datetime.now(timezone.utc)).total_seconds()
    return max(1, math.ceil(seconds / 60))


def _wait_message(key: str, until: datetime, **values) -> str:
    """The "wait N minutes" sentence for a lockout, with its own wording for one minute."""
    minutes = _minutes_left(until)
    return t(LANG, f"{key}_one" if minutes == 1 else key, minutes=minutes, **values)


@bp.route("/new", methods=["GET", "POST"])
def new_mosque():
    """Create a mosque: name, city, time zone, preset, first night's date and PIN.

    Closed unless SETUP_CODE is set, and nothing is read from the form until
    the setup code is right.

    The answer to a form that creates a mosque is the confirmation page
    itself, with the PIN on it. Nothing redirects there, so the PIN travels
    in that one page and never in a cookie. The same form sent a second time
    (a refresh of that page, or Back and "send again") makes nothing and is
    sent to the confirmation page without the PIN.
    """
    if not security.creation_open():
        status = 200 if request.method == "GET" else 403
        return _page("lead/new.html", status, closed=True)
    if request.method == "GET":
        return _new_form()

    form = request.form
    form_id = _form_id(form.get("form_id"))
    already = _made_by(form_id)
    if already is not None:
        return redirect(url_for("lead.created", slug=already), 303)
    values = {
        "name": _clean(form.get("name"), MAX_NAME),
        "city": _clean(form.get("city"), MAX_NAME),
        "timezone": _clean(form.get("timezone"), 64),
        "preset": form.get("preset", ""),
        "first_night": _clean(form.get("first_night"), 10),
    }

    tried = security.try_setup_code(
        db.session, form.get("setup_code", ""), security.client_address()
    )
    if not tried.ok and tried.tries_left is None:  # locked: the code was not looked at
        message = _wait_message("lead_err_setup_locked", tried.locked_until)
        return _new_form(values, {"setup_code": message}, 429, form_id)
    if not tried.ok:
        return _new_form(values, {"setup_code": t(LANG, "lead_err_setup_code")}, 403, form_id)

    errors: dict[str, str] = {}
    if len(values["name"]) < 2:
        errors["name"] = t(LANG, "lead_err_name")
    elif len(values["name"]) > MAX_NAME:
        errors["name"] = t(LANG, "lead_err_name_long", max=MAX_NAME)
    if len(values["city"]) > MAX_NAME:
        errors["city"] = t(LANG, "lead_err_name_long", max=MAX_NAME)
    if values["timezone"] not in _all_zones():
        errors["timezone"] = t(LANG, "lead_err_timezone")
    if values["preset"] not in nights.PRESETS:
        errors["preset"] = t(LANG, "lead_err_preset")
    first_night, date_error = _parse_first_night(values["first_night"])
    if date_error:
        errors["first_night"] = date_error
    pin = form.get("pin", "")
    problem = security.pin_problem(pin)
    if problem:
        errors["pin"] = t(
            LANG,
            f"lead_err_pin_{problem}",
            min=security.MIN_PIN_DIGITS,
            max=security.MAX_PIN_DIGITS,
        )
    if errors:
        # The setup code and the PIN are never written back into the page.
        errors.setdefault("setup_code", t(LANG, "lead_err_retype"))
        return _new_form(values, errors, 400, form_id)

    day_ago = datetime.now(timezone.utc) - timedelta(days=1)
    made_today = db.session.scalar(
        select(func.count()).select_from(Mosque).where(Mosque.created_at >= day_ago)
    )
    if (made_today or 0) >= MAX_NEW_MOSQUES_PER_DAY:
        return _new_form(values, {"form": t(LANG, "lead_err_new_cap")}, 429, form_id)

    mosque = create_mosque(
        db.session,
        name=values["name"],
        city=values["city"],
        timezone_name=values["timezone"],
        preset=values["preset"],
        first_night=first_night,
        pin=pin,
    )
    notice = _queue_primers(mosque)
    if notice:
        flash(notice, "warn")
    security.sign_in(mosque)
    _remember_made(form_id, mosque.slug)
    return _created_page(mosque, pin)


def _created_page(mosque: Mosque, pin: str | None):
    """The confirmation page: the share link, the edit link and, once, the PIN.

    ``pin`` is given only in the answer to the form that created the mosque.
    Like every lead page it is sent with ``Cache-Control: no-store``.
    """
    base = public_base()
    return _page(
        "lead/created.html",
        mosque=mosque,
        pin=pin,
        created_path=url_for("lead.created", slug=mosque.slug),
        share_link=base + tonight_path(mosque.slug),
        edit_link=base + url_for("lead.edit", slug=mosque.slug),
        edit_path=url_for("lead.edit", slug=mosque.slug),
        poster_path=url_for("lead.poster", slug=mosque.slug),
    )


@bp.get("/m/<slug>/created")
@security.require_lead
def created(slug: str):
    """The confirmation page opened again: everything except the PIN, which was shown once."""
    return _created_page(_mosque_or_404(slug), None)


# -- the PIN --------------------------------------------------------------------------


@bp.route("/m/<slug>/pin", methods=["GET", "POST"])
def pin(slug: str):
    """The PIN form. A correct PIN opens a lead session for this mosque only."""
    mosque = _mosque_or_404(slug)
    security.note_forwarded_chain()
    wanted = security.safe_next(slug, request.values.get("next"))
    target = wanted or url_for("lead.edit", slug=slug)
    if security.is_lead(slug):
        return redirect(target, 303)

    error, status = None, 200
    address = security.client_address()
    if request.method == "POST":
        result = security.try_pin(db.session, mosque, request.form.get("pin", ""), address)
        if result.ok:
            security.sign_in(mosque)
            return redirect(target, 303)
        if result.locked_until is not None:
            status = 429
            error = _wait_message(
                "lead_err_pin_locked", result.locked_until, tries=security.MAX_PIN_FAILS
            )
        else:
            status = 403
            key = "lead_err_pin_wrong_one" if result.tries_left == 1 else "lead_err_pin_wrong"
            error = t(LANG, key, left=result.tries_left, minutes=security.LOCKOUT_MINUTES)
    else:
        # Opening the page during a lockout says so before anyone types a PIN.
        until = security.locked_until(
            db.session, EventLog.PIN_FAIL, security.pin_scope(mosque.slug, address)
        )
        if until is not None:
            error = _wait_message("lead_err_pin_locked", until, tries=security.MAX_PIN_FAILS)
    return _page(
        "lead/pin.html",
        status,
        mosque=mosque,
        next=wanted,
        error=error,
        signed_out=request.args.get("out") == "1",
        tonight_path=tonight_path(slug),
        max_pin=security.MAX_PIN_DIGITS,
    )


@bp.post("/m/<slug>/signout")
def signout(slug: str):
    _mosque_or_404(slug)
    security.sign_out(slug)
    return redirect(url_for("lead.pin", slug=slug, out=1), 303)


# -- the edit page ----------------------------------------------------------------------


@dataclass(frozen=True)
class SurahChoice:
    """One surah tonight may end in, with the ayahs of it that are allowed."""

    number: int
    name: str
    min_ayah: int
    max_ayah: int


def end_choices(start_key: str, chapters: dict[int, Chapter]) -> list[SurahChoice]:
    """Where tonight may end: from its first ayah to ``nights.max_end`` (12 quarters)."""
    meta = get_meta()
    (first_surah, first_ayah) = meta.parse(start_key)
    (last_surah, last_ayah) = meta.parse(nights.max_end(start_key, meta))
    choices = []
    for number in range(first_surah, last_surah + 1):
        choices.append(
            SurahChoice(
                number=number,
                name=_surah_name(number, chapters),
                min_ayah=first_ayah if number == first_surah else 1,
                max_ayah=last_ayah if number == last_surah else meta.verse_counts[number - 1],
            )
        )
    return choices


def _range_problem(reason: str, start_key: str, surah: int | None) -> str:
    """The sentence shown when an end ayah is refused (see ``nights.override_problem``)."""
    meta = get_meta()
    if reason == schedule.NOT_ACTIVE:
        return t(LANG, "lead_err_no_tonight")
    if reason == "before_start":
        return t(LANG, "lead_err_end_before", start=start_key)
    if reason == "too_long":
        return t(LANG, "lead_err_end_too_long", max=nights.max_end(start_key, meta))
    if surah is not None and 1 <= surah <= len(meta.verse_counts):
        return t(LANG, "lead_err_end_no_ayah", surah=surah, count=meta.verse_counts[surah - 1])
    return t(LANG, "lead_err_end_invalid")


def _int(raw: str | None) -> int | None:
    try:
        return int((raw or "").strip())
    except ValueError:
        return None


@dataclass(frozen=True)
class PreviewRow:
    number: int
    now: nights.Night | None
    then: nights.Night | None
    changed: bool
    tonight: bool


@dataclass(frozen=True)
class Preview:
    """What a change would do: tonight's new range and how the nights after it shift."""

    then: schedule.Schedule
    first_night_then: str  # the first night's date after the change, written out
    tonight_then: nights.Night | None
    tonight_count: int
    tonight_count_now: int | None
    night_number_changes: bool
    rows: list[PreviewRow]
    changed: bool
    last_now: int
    last_then: int
    first_rows: int = 5  # the rest sit behind "Show all nights"


def build_preview(now: schedule.Schedule, then: schedule.Schedule, first_night: date) -> Preview:
    meta = get_meta()
    first = max(1, min(now.tonight, then.tonight))
    rows = []
    for number in range(first, max(now.last_night, then.last_night) + 1):
        a, b = now.night(number), then.night(number)
        same = (
            a is not None
            and b is not None
            and (a.from_key, a.to_key) == (b.from_key, b.to_key)
        )
        tonight = then.state == schedule.ACTIVE and number == then.tonight
        rows.append(PreviewRow(number, a, b, not same, tonight))
    tonight_now, tonight_then = now.tonight_night, then.tonight_night
    return Preview(
        then=then,
        first_night_then=long_date(first_night),
        tonight_then=tonight_then,
        tonight_count=meta.count(tonight_then.from_key, tonight_then.to_key) if tonight_then else 0,
        tonight_count_now=meta.count(tonight_now.from_key, tonight_now.to_key)
        if tonight_now
        else None,
        night_number_changes=now.tonight != then.tonight or now.state != then.state,
        rows=rows,
        changed=any(row.changed for row in rows) or now.tonight != then.tonight,
        last_now=now.last_night,
        last_then=then.last_night,
    )


def _edit_page(
    mosque: Mosque,
    now: schedule.Schedule,
    *,
    status: int = 200,
    preview: Preview | None = None,
    preview_for: str = "",
    errors: dict[str, str] | None = None,
    end_value: tuple[int | None, int | None] | None = None,
    settings_values: dict | None = None,
):
    meta = get_meta()
    tonight = now.tonight_night
    first = now.night(1)
    shown = [n for n in (tonight, first) if n is not None]
    choices: list[SurahChoice] = []
    usual_end = max_key = None
    if tonight is not None:
        max_key = nights.max_end(tonight.from_key, meta)
        usual_end = nights.preset_end(
            tonight.from_key, nights.quarters_for_night(mosque.preset, tonight.number), meta
        )
    surahs = {int(key.split(":")[0]) for n in shown for key in (n.from_key, n.to_key)}
    if tonight is not None:
        surahs |= set(range(meta.parse(tonight.from_key)[0], meta.parse(max_key)[0] + 1))
    chapters = _chapters(sorted(surahs))
    if tonight is not None:
        choices = end_choices(tonight.from_key, chapters)
        if end_value is None:
            end_value = meta.parse(tonight.to_key)

    context = dict(
        mosque=mosque,
        now=now,
        state=now.state,
        tonight=tonight,
        tonight_count=meta.count(tonight.from_key, tonight.to_key) if tonight else 0,
        first=first,
        first_night_long=long_date(mosque.first_night),
        label=lambda key: verse_label(key, chapters),
        choices=choices,
        end_value=end_value or (None, None),
        usual_end=usual_end,
        max_key=max_key,
        is_usual=tonight is not None and tonight.source != "override",
        preview=preview,
        preview_for=preview_for,
        errors=errors or {},
        presets=nights.PRESETS,
        settings_values=settings_values
        or {
            "preset": mosque.preset,
            "first_night": mosque.first_night.isoformat(),
            "show_occasions": mosque.show_occasions,
        },
        share_link=public_base() + tonight_path(mosque.slug),
        tonight_path=tonight_path(mosque.slug),
        poster_path=url_for("lead.poster", slug=mosque.slug),
        prep_path=url_for("lead.prep", slug=mosque.slug),
        demo_nights=[(n.number, night_path(mosque.slug, n.number)) for n in now.nights]
        if mosque.is_demo
        else [],
        mosque_cap=generation.MAX_RUNS_PER_MOSQUE_PER_DAY,
    )
    if request.headers.get("X-Requested-With") == "fetch" and preview_for:
        # lead.js asks for the preview alone and puts it into the open page.
        html, status, headers = _page("lead/_preview.html", status, **context)
        return html, status, {**headers, "X-Fragment": "preview"}
    return _page("lead/edit.html", status, **context)


@bp.route("/m/<slug>/edit", methods=["GET", "POST"])
@security.require_lead
def edit(slug: str):
    """The lead's page: tonight's end ayah, the preset, the first night, the occasions switch.

    Every change can be previewed before it is saved. Past nights never
    change (``schedule`` keeps them frozen). The demo mosque previews only:
    nothing it sends is saved and no generation starts.
    """
    mosque = _mosque_or_404(slug)
    now = schedule.get_schedule(db.session, mosque)
    db.session.commit()  # get_schedule may have frozen a night
    if request.method == "GET":
        return _edit_page(mosque, now)
    if request.form.get("form") == "settings":
        return _edit_settings(mosque, now)
    return _edit_range(mosque, now)


def _edit_range(mosque: Mosque, now: schedule.Schedule):
    """Tonight's end ayah: preview it, save it, or go back to the preset's end."""
    form = request.form
    action = form.get("action", "preview")
    tonight = now.tonight_night
    if tonight is None:  # before the first night, or after the khatm
        return _edit_page(mosque, now, status=400, errors={"form": t(LANG, "lead_err_no_tonight")})
    meta = get_meta()
    usual_end = nights.preset_end(
        tonight.from_key, nights.quarters_for_night(mosque.preset, tonight.number), meta
    )

    surah, ayah = _int(form.get("end_surah")), _int(form.get("end_ayah"))
    if action == "reset":
        end_key = usual_end
        surah, ayah = meta.parse(end_key)
    else:
        end_key = f"{surah}:{ayah}"
    reason = nights.override_problem(tonight.from_key, end_key, meta)
    if reason is None:
        try:
            then = schedule.preview_schedule(db.session, mosque, tonight_end=end_key)
        except schedule.RangeError as refused:
            reason = refused.reason
    if reason is not None:
        return _edit_page(
            mosque,
            now,
            status=400,
            preview_for="range",
            errors={"end": _range_problem(reason, tonight.from_key, surah)},
            end_value=(surah, ayah),
        )

    if action not in ("save", "reset") or mosque.is_demo:
        return _edit_page(
            mosque,
            now,
            preview=build_preview(now, then, mosque.first_night),
            preview_for="range",
            end_value=(surah, ayah),
        )

    try:
        if meta.normalize(end_key) == usual_end:
            schedule.clear_tonight_override(db.session, mosque)
        else:
            schedule.set_tonight_end(db.session, mosque, end_key)
        db.session.commit()
    except schedule.RangeError as refused:
        db.session.rollback()
        return _edit_page(
            mosque,
            now,
            status=400,
            preview_for="range",
            errors={"end": _range_problem(refused.reason, tonight.from_key, surah)},
            end_value=(surah, ayah),
        )
    notice = _queue_primers(mosque)
    # "Its primer takes a few minutes to write" is said only when that is so.
    saved = "lead_saved_range" if notice is None else "lead_saved_range_only"
    flash(t(LANG, saved, end=meta.normalize(end_key)), "ok")
    if notice:
        flash(notice, "warn")
    return redirect(url_for("lead.edit", slug=mosque.slug), 303)


def _edit_settings(mosque: Mosque, now: schedule.Schedule):
    """The preset, the first night's date and the "Why it was revealed" switch."""
    form = request.form
    action = form.get("action", "preview")
    values = {
        "preset": form.get("preset", ""),
        "first_night": _clean(form.get("first_night"), 10),
        "show_occasions": form.get("show_occasions") == "on",
    }
    errors: dict[str, str] = {}
    if values["preset"] not in nights.PRESETS:
        errors["preset"] = t(LANG, "lead_err_preset")
    first_night, date_error = _parse_first_night(values["first_night"])
    if date_error:
        errors["first_night"] = date_error
    if errors:
        return _edit_page(
            mosque, now, status=400, preview_for="settings", errors=errors, settings_values=values
        )

    if action != "save" or mosque.is_demo:
        then = schedule.preview_schedule(
            db.session, mosque, preset=values["preset"], first_night=first_night
        )
        return _edit_page(
            mosque,
            now,
            preview=build_preview(now, then, first_night),
            preview_for="settings",
            settings_values=values,
        )

    range_changes = (mosque.preset, mosque.first_night) != (values["preset"], first_night)
    mosque.preset = values["preset"]
    mosque.first_night = first_night
    mosque.show_occasions = values["show_occasions"]
    if range_changes:
        mosque.range_set_at = datetime.now(timezone.utc)
    db.session.commit()
    schedule.get_schedule(db.session, mosque)  # bring tonight's frozen range up to date
    db.session.commit()
    flash(t(LANG, "lead_saved_settings"), "ok")
    notice = _queue_primers(mosque)
    if notice:
        flash(notice, "warn")
    return redirect(url_for("lead.edit", slug=mosque.slug), 303)


# -- retry ---------------------------------------------------------------------------------


@bp.post("/m/<slug>/retry")
def retry_primer(slug: str):
    """The lead's retry button on a night whose primer failed. Returns to that night's page.

    On a copy of the app with no service keys nothing is queued and no run is
    counted: the lead is sent to the edit page, which says so. (The night's
    own page is a reader's page and shows no notices.)
    """
    mosque = _mosque_or_404(slug)
    number = _int(request.form.get("night"))
    if number is None:
        abort(400)
    now = schedule.get_schedule(db.session, mosque)
    db.session.commit()
    night = now.night(number)
    if night is None:
        abort(404)
    on_tonight = now.state == schedule.ACTIVE and number == now.tonight
    back = tonight_path(slug) if on_tonight else night_path(slug, number)
    if not security.is_lead(slug):
        return redirect(url_for("lead.pin", slug=slug, next=back), 303)
    if mosque.is_demo:  # the demo starts no generation
        return redirect(back, 303)
    try:
        for language in LANGUAGES:
            primer = generation.find_primer(db.session, night.from_key, night.to_key, language)
            if primer is not None and primer.status == Primer.FAILED:
                generation.retry_failed(db.session, primer, mosque=mosque)
        db.session.commit()
    except generation.NotSetUp:
        db.session.rollback()
        flash(t(LANG, "lead_not_set_up_retry"), "warn")
        return redirect(url_for("lead.edit", slug=slug), 303)
    except generation.CapReached as stop:
        db.session.rollback()
        message = t(
            LANG, f"lead_cap_{stop.reason}", mosque_cap=generation.MAX_RUNS_PER_MOSQUE_PER_DAY
        )
        return _page("lead/problem.html", 429, problem="cap", message=message, back=back)
    return redirect(back, 303)


# -- the imam's prep sheet ----------------------------------------------------------------------


@bp.get("/m/<slug>/prep", endpoint="prep")
@security.require_lead
def prep_sheet(slug: str):
    """One printable page of tonight's cited passages for the short talk (feature 5).

    The range; each theme with its quotes in full (Arabic, the app's
    translation, citation); the listen-for verses; the du'as; the lesson.
    It makes no search and calls no model: everything is read from the stored
    primer and passages through the view model. It follows the page's
    language. On the demo mosque, ``?night=N`` opens any night's sheet, as
    "Preview a night" does for the cards.
    """
    mosque = _mosque_or_404(slug)
    now = schedule.get_schedule(db.session, mosque)
    db.session.commit()
    language, chosen = page_language()

    number = None
    if mosque.is_demo and request.args.get("night"):
        number = _int(request.args.get("night"))
        if number is None or now.night(number) is None:
            abort(404)
    view = viewmodel.build_night(db.session, mosque, now, number, language, max_duas=None)

    def here(**query) -> str:
        return url_for("lead.prep", slug=slug, night=number, **query)

    other = other_language(language)
    html = render_template(
        "lead/prep.html",
        lang=language,
        dir=text_dir(language),
        view=view,
        mosque=view.mosque,
        other_lang=other,
        other_lang_name=LANGUAGE_NAMES[other],
        other_lang_dir=text_dir(other),
        switch_path=here(lang=other),
        edit_path=url_for("lead.edit", slug=slug),
        ready_path=url_for("lead.prep", slug=slug, night=view.ready_night)
        if view.ready_night
        else None,
    )
    response = make_response(html)
    response.headers["Cache-Control"] = "no-store"
    if chosen:
        remember_language(response, language)
    return response


# -- the door poster ---------------------------------------------------------------------------


@bp.get("/m/<slug>/poster", endpoint="poster")  # named lead.poster; "poster" is the module
@security.require_lead
def poster_page(slug: str):
    """A black-on-white poster for Letter and A4 with a QR code to tonight's page."""
    mosque = _mosque_or_404(slug)
    link = public_base() + tonight_path(slug)
    return _page(
        "lead/poster.html",
        mosque=mosque,
        link=link,
        link_text=poster.display_link(link),
        qr=poster.qr_svg(link, t(LANG, "lead_poster_qr_title", name=mosque.name)),
        edit_path=url_for("lead.edit", slug=slug),
    )


# -- the link preview image ------------------------------------------------------------------------


@bp.get("/og/<slug>/<int:number>.png")
def og_image(slug: str, number: int):
    """The 1200 by 630 picture chat apps show beside the link. No verse text is ever in it.

    It answers for exactly the nights the reader's page answers for
    (``reader.night``): tonight and the nights before it, and any night of
    the demo. A night that is not open yet has no picture, so the address
    cannot be used to read a mosque's plan ahead of time.
    """
    mosque = _mosque_or_404(slug)
    now = schedule.get_schedule(db.session, mosque)
    db.session.commit()
    night = now.night(number)
    if night is None:
        abort(404)
    reached = now.state != schedule.BEFORE and number <= now.tonight
    if not (reached or mosque.is_demo):
        abort(404)
    first, last = (int(key.split(":")[0]) for key in (night.from_key, night.to_key))
    chapters = _chapters([first, last])
    names = (_surah_name(first, chapters), _surah_name(last, chapters))
    png, etag = og.image_for(mosque.slug, mosque.name, night, names)
    response = Response(png, mimetype="image/png")
    response.set_etag(etag)
    # Chat apps fetch once and keep their own copy; a short life here lets a
    # changed range or name show up soon after.
    response.headers["Cache-Control"] = "public, max-age=600"
    return response.make_conditional(request)
