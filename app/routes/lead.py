"""Home, creating a mosque, and the lead's pages behind the edit PIN.

Routes (build brief, "Screens and design"):

- ``/``                    what the app is, and a button to set up a mosque
- ``/new``                 create a mosque, after entering the setup code; the answer
                           to the form is the one page that shows the new PIN
- ``/m/<slug>/created``    the new mosque's links again, without the PIN
- ``/m/<slug>/pin``        the PIN form in front of every lead page
- ``/m/<slug>/edit``       tonight's range (from and to), preset, first night, the occasions switch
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
from ..i18n import SECOND_LANGUAGE, has_text, t, text_dir
from ..models import Chapter, EventLog, Mosque, Primer
from ..quran_meta import QUARTER_COUNT, QUARTERS_PER_JUZ, get_meta
from ..versions import LANGUAGES
from .language import language_choices, other_language, page_language, remember_language

log = logging.getLogger(__name__)

bp = Blueprint("lead", __name__)

LANG = "en"  # the lead's pages are in English; the home page and the poster add a second language's lines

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
    edit pin poster prep retry created signout tonight nights night print lang progress picture
    css js img fonts vendor
    recite verse questions
    plan words listen find credits
    day zones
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


def second_language() -> str:
    """The language of the second lines on the home page and the door poster.

    Arabic, the second language, once its words for those lines are written;
    until then Urdu, whose words are.
    """
    keys = ("tagline", "lead_poster_scan", "lead_poster_free")
    return SECOND_LANGUAGE if all(has_text(SECOND_LANGUAGE, key) for key in keys) else "ur"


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


def _parse_first_night(
    raw: str | None, moment: datetime | None = None
) -> tuple[date | None, str | None]:
    """The first night's date from a form, or the message that says what is wrong.

    ``moment`` is the request's own reading of the clock, when it has one.
    """
    try:
        day = date.fromisoformat((raw or "").strip())
    except ValueError:
        return None, t(LANG, "lead_err_date")
    today = (moment or datetime.now(timezone.utc)).date()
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


def home_menu(slug: str | None) -> list[dict[str, str]]:
    """The home page's menu: the app's key features, each a name, a line and an icon.

    Qasim, 13 Dec 2026: "create an intuitive menu on the home page to access all
    the different key features and make the taraweeh tracker a part of that menu".
    With the demo mosque, every feature opens on its pages; the Taraweeh tracker
    is its progress page (how far through the Quran it has come). Without it,
    what someone on their own can use. Prayer times open the panel at the top of
    the page (``href`` is empty: the template makes it a button, shown by day.js).
    """
    def item(key: str, icon: str, href: str) -> dict[str, str]:
        return {"key": key, "icon": icon, "href": href}

    if not slug:
        return [item("own_plan", "calendar", url_for("plan.own_plan")), item("times", "mosque", "")]
    return [
        item("tonight", "moon", tonight_path(slug)),
        item("tracker", "tracker", url_for("progress.progress", slug=slug)),
        item("plan", "calendar", url_for("plan.mosque_plan", slug=slug)),
        item("words", "words", url_for("words.tonight", slug=slug)),
        item("listen", "headphones", url_for("listen.tonight", slug=slug)),
        item("recite", "mic", url_for("recite.tonight", slug=slug)),
        item("times", "mosque", ""),
        item("nights", "history", url_for("reader.nights", slug=slug)),
    ]


@bp.get("/")
def home():
    demo = security.find_mosque("demo")
    base = public_base()
    # The picture's address changes when the kept file does, so a chat app
    # that keeps pictures by address fetches one that was drawn again.
    picture = url_for("static", filename=og.HOME_IMAGE, v=og.home_image_tag() or None)
    return render_template(
        "lead/home.html",
        lang=LANG,
        dir="ltr",
        second_lang=second_language(),
        report_email=get_settings().report_email,
        demo_path=tonight_path(demo.slug) if demo else None,
        menu=home_menu(demo.slug if demo else None),
        art=og.cover_art(night=8),
        # What a chat app shows when the app's own address is pasted.
        preview={
            "url": base + "/",
            "image": base + picture,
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
        code_required=security.setup_code_required(),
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

    Open to everyone (Qasim, 14 Dec 2026). When SETUP_CODE is set, the form asks
    for it and nothing is read from the form until the setup code is right.

    The answer to a form that creates a mosque is the confirmation page
    itself, with the PIN on it. Nothing redirects there, so the PIN travels
    in that one page and never in a cookie. The same form sent a second time
    (a refresh of that page, or Back and "send again") makes nothing and is
    sent to the confirmation page without the PIN.
    """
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

    if security.setup_code_required():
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


#: How many juz the quarters file holds (30).
JUZ_COUNT = QUARTER_COUNT // QUARTERS_PER_JUZ

#: The quick choices for tonight's end: how many quarters of a hizb from the
#: start, the part-quarter the start sits in counting as the first.
QUICK_ENDS = {"quarter": 1, "juz": QUARTERS_PER_JUZ, "most": nights.MAX_QUARTERS_PER_NIGHT}

#: A share of a juz in eighths (one quarter of a hizb is an eighth of a juz).
_EIGHTHS = {1: "1/8", 2: "1/4", 3: "3/8", 4: "1/2", 5: "5/8", 6: "3/4", 7: "7/8"}

Picked = tuple[int | None, int | None]  # a surah and an ayah as a picker shows them


@dataclass(frozen=True)
class SurahChoice:
    """One surah in a picker, with the ayahs of it that may be chosen."""

    number: int
    name: str
    min_ayah: int
    max_ayah: int


def surah_choices(chapters: dict[int, Chapter]) -> list[SurahChoice]:
    """Every surah, for the From and To pickers. Ayah counts come from the quarters file."""
    return [
        SurahChoice(number=number, name=_surah_name(number, chapters), min_ayah=1, max_ayah=count)
        for number, count in enumerate(get_meta().verse_counts, start=1)
    ]


def size_words(from_key: str, to_key: str) -> str:
    """A range's length the way mosques count it: "about 9 quarters of a hizb (1 1/8 juz)"."""
    quarters = round(nights.quarters_covered(from_key, to_key))
    if quarters < 1:
        return t(LANG, "lead_size_small")
    whole, eighths = divmod(quarters, QUARTERS_PER_JUZ)
    juz = " ".join(part for part in (str(whole) if whole else "", _EIGHTHS.get(eighths, "")) if part)
    return t(LANG, "lead_size_one" if quarters == 1 else "lead_size", quarters=quarters, juz=juz)


def _no_such_verse(surah: int | None, otherwise: str) -> str:
    """The sentence for a surah and ayah that are not a verse."""
    meta = get_meta()
    if surah is not None and 1 <= surah <= len(meta.verse_counts):
        return t(LANG, "lead_err_end_no_ayah", surah=surah, count=meta.verse_counts[surah - 1])
    return t(LANG, otherwise)


def _range_problem(reason: str, start_key: str, surah: int | None) -> str:
    """The sentence shown when a start or an end is refused (see ``nights.range_problem``).

    ``surah`` is the surah chosen in the picker the problem is about.
    """
    meta = get_meta()
    if reason == schedule.NOT_ACTIVE:
        return t(LANG, "lead_err_no_tonight")
    if reason == "invalid_start":
        return _no_such_verse(surah, "lead_err_start_invalid")
    if reason == "before_start":
        return t(LANG, "lead_err_end_before", start=start_key)
    if reason == "too_long":
        return t(LANG, "lead_err_end_too_long", max=nights.max_end(start_key, meta))
    return _no_such_verse(surah, "lead_err_end_invalid")


def _int(raw: str | None) -> int | None:
    try:
        return int((raw or "").strip())
    except ValueError:
        return None


def _same_verse(a: str | None, b: str | None) -> bool:
    """True when both are real verses and the same one, however they are spelled."""
    meta = get_meta()
    return bool(a and b) and meta.is_valid(a) and meta.is_valid(b) and meta.normalize(a) == meta.normalize(b)


def _picked(key: str) -> Picked:
    return get_meta().parse(key)


@dataclass(frozen=True)
class RangeChoice:
    """What the range form asks for, read from its pickers and quick choices."""

    action: str  # "preview", "save" or "reset"
    start_key: str  # as chosen; it may not be a real verse
    end_key: str | None  # None: the usual end for a night starting at ``start_key``
    from_picked: Picked  # what the pickers held when the form was sent
    end_picked: Picked


def read_range_form(form, tonight: nights.Night, planned: nights.Night) -> RangeChoice:
    """Read the range form.

    The end is "left alone" (None) when the start was moved and the To
    pickers still hold what the page last put in them: tonight then gets the
    usual length from its new start. A quick choice fills a picker in from
    the quarters file and only ever previews.

    A quick button pressed with nothing chosen in its list (or with a choice
    that is none) is an ordinary preview of what the pickers hold: the end
    still follows a moved start. Without the page's script a browser may send
    exactly that when the Enter key is pressed in an ayah box, because Enter
    presses the form's first button.
    """
    meta = get_meta()
    action = form.get("action", "preview")
    quick = form.get("quick", "")
    if action not in ("save", "reset") or quick:
        action = "preview"
    if action == "reset":
        return RangeChoice(
            action, planned.from_key, planned.to_key, _picked(planned.from_key), _picked(planned.to_key)
        )

    if "from_surah" in form or "from_ayah" in form:
        from_picked = (_int(form.get("from_surah")), _int(form.get("from_ayah")))
    else:  # a form with no From pickers moves the end only
        from_picked = _picked(tonight.from_key)
    end_picked = (_int(form.get("end_surah")), _int(form.get("end_ayah")))
    start_key = "{}:{}".format(*from_picked)
    end_key: str | None = "{}:{}".format(*end_picked)

    juz = _int(form.get("juz"))
    if quick == "from_juz" and juz is not None and 1 <= juz <= JUZ_COUNT:
        start_key, end_key = nights.juz_start(juz, meta), None
    elif quick == "end" and form.get("end_quick") in QUICK_ENDS and meta.is_valid(start_key):
        end_key = nights.preset_end(start_key, QUICK_ENDS[form["end_quick"]], meta)
    else:  # no quick choice, or a quick button with nothing chosen in its list
        start_moved = meta.is_valid(start_key) and not _same_verse(
            start_key, form.get("was_from") or tonight.from_key
        )
        if start_moved and _same_verse(end_key, form.get("was_end")):
            end_key = None
    return RangeChoice(action, start_key, end_key, from_picked, end_picked)


@dataclass(frozen=True)
class PreviewRow:
    number: int
    now: nights.Night | None
    then: nights.Night | None
    changed: bool
    tonight: bool


@dataclass(frozen=True)
class RangeFacts:
    """Tonight's would-be range beside the plan, for the preview to put into words."""

    size: str  # "about 9 quarters of a hizb (1 1/8 juz)"
    plan: nights.Night  # tonight with nothing set by the lead
    plan_count: int
    on_plan: bool
    #: Verses between the plan's start and a later start: tonight would pass over them.
    skipped: tuple[str, str] | None
    skipped_count: int
    #: Verses from an earlier start up to the plan's start: recited once more.
    again: tuple[str, str] | None
    again_count: int
    #: Tonight would end on the last verse although more nights are planned now.
    ends_early: bool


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
    facts: RangeFacts | None = None  # only for a preview of tonight's range


def range_facts(
    now: schedule.Schedule, then: schedule.Schedule, planned: nights.Night
) -> RangeFacts | None:
    """How tonight's would-be range compares with the plan. None when there is no tonight."""
    meta = get_meta()
    tonight = then.tonight_night
    if tonight is None:
        return None
    start, plan_start = meta.index(tonight.from_key), meta.index(planned.from_key)
    skipped = again = None
    if start > plan_start:
        skipped = (planned.from_key, meta.key(start - 1))
    elif start < plan_start:
        again = (tonight.from_key, meta.key(plan_start - 1))
    return RangeFacts(
        size=size_words(tonight.from_key, tonight.to_key),
        plan=planned,
        plan_count=meta.count(planned.from_key, planned.to_key),
        on_plan=(tonight.from_key, tonight.to_key) == (planned.from_key, planned.to_key),
        skipped=skipped,
        skipped_count=max(start - plan_start, 0),
        again=again,
        again_count=max(plan_start - start, 0),
        ends_early=tonight.to_key == meta.last_key and now.last_night > now.tonight,
    )


def build_preview(
    now: schedule.Schedule,
    then: schedule.Schedule,
    first_night: date,
    planned: nights.Night | None = None,
) -> Preview:
    """Set ``now`` beside ``then``. ``planned`` (tonight by the plan) adds the range's own facts."""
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
        facts=range_facts(now, then, planned) if planned is not None else None,
    )


def _edit_page(
    mosque: Mosque,
    now: schedule.Schedule,
    *,
    status: int = 200,
    preview: Preview | None = None,
    preview_for: str = "",
    errors: dict[str, str] | None = None,
    from_value: Picked | None = None,
    end_value: Picked | None = None,
    planned: nights.Night | None = None,
    confirm_last: bool = False,
    settings_values: dict | None = None,
    moment: datetime | None = None,
):
    meta = get_meta()
    tonight = now.tonight_night
    first = now.night(1)
    surahs: list[SurahChoice] = []
    max_key = None
    was_from = was_end = ""
    if tonight is not None:
        planned = planned or schedule.planned_tonight(db.session, mosque, moment) or tonight
        chapters = _chapters(list(range(1, len(meta.verse_counts) + 1)))
        surahs = surah_choices(chapters)
        from_value = from_value or _picked(tonight.from_key)
        end_value = end_value or _picked(tonight.to_key)
        # What the pickers hold as the page leaves: the next form says whether they were touched.
        was_from, was_end = ("{}:{}".format(*value) for value in (from_value, end_value))
        was_from = meta.normalize(was_from) if meta.is_valid(was_from) else ""
        was_end = meta.normalize(was_end) if meta.is_valid(was_end) else ""
        if was_from:
            max_key = nights.max_end(was_from, meta)
    else:
        planned = None
        shown = sorted({int(key.split(":")[0]) for key in ((first.from_key, first.to_key) if first else ())})
        chapters = _chapters(shown)

    context = dict(
        mosque=mosque,
        now=now,
        state=now.state,
        tonight=tonight,
        tonight_count=meta.count(tonight.from_key, tonight.to_key) if tonight else 0,
        tonight_size=size_words(tonight.from_key, tonight.to_key) if tonight else "",
        first=first,
        first_night_long=long_date(mosque.first_night),
        label=lambda key: verse_label(key, chapters),
        surahs=surahs,
        from_value=from_value or (None, None),
        end_value=end_value or (None, None),
        was_from=was_from,
        was_end=was_end,
        planned=planned,
        on_plan=tonight is not None
        and (tonight.from_key, tonight.to_key) == (planned.from_key, planned.to_key),
        start_moved=tonight is not None and tonight.from_key != planned.from_key,
        max_key=max_key,
        juz_starts=[(juz, nights.juz_start(juz, meta)) for juz in range(1, JUZ_COUNT + 1)],
        quick_ends=list(QUICK_ENDS),
        confirm_last=confirm_last,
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
        progress_path=url_for("progress.progress", slug=mosque.slug),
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
    """The lead's page: tonight's range, the preset, the first night, the occasions switch.

    Every change can be previewed before it is saved. Past nights never
    change (``schedule`` keeps them frozen). The demo mosque previews only:
    nothing it sends is saved and no generation starts.

    The clock is read once and every step works from that reading. The night
    turns over at noon by the mosque's clock; a request that straddled that
    moment could otherwise preview one night and save another, or find no
    tonight half-way through.
    """
    mosque = _mosque_or_404(slug)
    moment = datetime.now(timezone.utc)
    now = schedule.get_schedule(db.session, mosque, moment)
    db.session.commit()  # get_schedule may have frozen a night
    if request.method == "GET":
        return _edit_page(mosque, now, moment=moment)
    if request.form.get("form") == "settings":
        return _edit_settings(mosque, now, moment)
    return _edit_range(mosque, now, moment)


def _edit_top(mosque: Mosque) -> str:
    """The edit page, opened at its top, where the "Saved" notice is.

    The forms post to "...#range-preview" and "...#settings-preview" so that a
    preview without the page's script opens at the preview. A browser carries
    that mark over to the page it is sent to next unless the new address has
    one of its own, and the notice would be off the screen.
    """
    return url_for("lead.edit", slug=mosque.slug) + "#main"


def _edit_range(mosque: Mosque, now: schedule.Schedule, moment: datetime):
    """Tonight's range, from and to: preview it, save it, or put tonight back on the plan.

    The start may be any verse; the end any verse from the start up to the
    12th quarter after it. A lead who only moves the end leaves the start
    alone, as before. Saving a range that would make tonight the last night,
    while more nights are planned, needs a tick first: after the khatm there
    is no range to set, so that save cannot be undone the next day.

    ``moment`` is the request's one reading of the clock (see ``edit``).
    """
    form = request.form
    tonight = now.tonight_night
    if tonight is None:  # before the first night, or after the khatm
        return _edit_page(mosque, now, status=400, errors={"form": t(LANG, "lead_err_no_tonight")})
    meta = get_meta()
    planned = schedule.planned_tonight(db.session, mosque, moment) or tonight
    choice = read_range_form(form, tonight, planned)

    def refused(reason: str):
        """The page again, with the pickers as they were sent and the reason beside them."""
        if reason == "invalid_start":
            errors = {"from": _range_problem(reason, choice.start_key, choice.from_picked[0])}
        else:
            start = meta.normalize(choice.start_key) if meta.is_valid(choice.start_key) else ""
            errors = {"end": _range_problem(reason, start, choice.end_picked[0])}
        return _edit_page(
            mosque,
            now,
            status=400,
            preview_for="range",
            errors=errors,
            from_value=choice.from_picked,
            end_value=choice.end_picked,
            planned=planned,
        )

    try:
        if choice.action == "reset":
            then = schedule.preview_schedule(
                db.session, mosque, tonight_as_planned=True, now_utc=moment
            )
        else:
            then = schedule.preview_schedule(
                db.session,
                mosque,
                tonight_start=choice.start_key,
                tonight_end=choice.end_key,
                now_utc=moment,
            )
    except schedule.RangeError as problem:
        return refused(problem.reason)
    chosen = then.tonight_night
    preview = build_preview(now, then, mosque.first_night, planned)
    shown = dict(
        preview=preview,
        preview_for="range",
        from_value=_picked(chosen.from_key),
        end_value=_picked(chosen.to_key),
        planned=planned,
    )

    if choice.action == "preview" or mosque.is_demo:
        return _edit_page(mosque, now, **shown)
    confirmed = form.get("confirm_last") == "yes"
    if choice.action == "save" and preview.facts.ends_early and not confirmed:
        return _edit_page(
            mosque, now, status=400, errors={"confirm": t(LANG, "lead_err_confirm_last")}, **shown
        )

    try:
        if choice.action == "reset":
            schedule.clear_tonight_override(db.session, mosque, moment)
        else:
            schedule.set_tonight_range(db.session, mosque, chosen.from_key, chosen.to_key, moment)
        db.session.commit()
    except schedule.RangeError as problem:
        db.session.rollback()
        return refused(problem.reason)
    notice = _queue_primers(mosque)
    saved = "lead_saved_reset" if choice.action == "reset" else "lead_saved_range"
    message = t(LANG, saved, start=chosen.from_key, end=chosen.to_key)
    if notice is None:
        # "Its primer takes a few minutes to write" is said only when that is so.
        message = f"{message} {t(LANG, 'lead_saved_primer')}"
    flash(message, "ok")
    if notice:
        flash(notice, "warn")
    return redirect(_edit_top(mosque), 303)


def _edit_settings(mosque: Mosque, now: schedule.Schedule, moment: datetime):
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
    first_night, date_error = _parse_first_night(values["first_night"], moment)
    if date_error:
        errors["first_night"] = date_error
    if errors:
        return _edit_page(
            mosque,
            now,
            status=400,
            preview_for="settings",
            errors=errors,
            settings_values=values,
            moment=moment,
        )

    if action != "save" or mosque.is_demo:
        then = schedule.preview_schedule(
            db.session, mosque, preset=values["preset"], first_night=first_night, now_utc=moment
        )
        return _edit_page(
            mosque,
            now,
            preview=build_preview(now, then, first_night),
            preview_for="settings",
            settings_values=values,
            moment=moment,
        )

    range_changes = (mosque.preset, mosque.first_night) != (values["preset"], first_night)
    mosque.preset = values["preset"]
    mosque.first_night = first_night
    mosque.show_occasions = values["show_occasions"]
    if range_changes:
        mosque.range_set_at = moment
    db.session.commit()
    schedule.get_schedule(db.session, mosque, moment)  # bring tonight's frozen range up to date
    db.session.commit()
    flash(t(LANG, "lead_saved_settings"), "ok")
    notice = _queue_primers(mosque)
    if notice:
        flash(notice, "warn")
    return redirect(_edit_top(mosque), 303)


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
        # Every language, for the bar's links and for the way to a ready primer.
        language_list=language_choices(language),
        language_names=LANGUAGE_NAMES,
        switch_paths={code: here(lang=code) for code in LANGUAGE_NAMES},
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
        second_lang=second_language(),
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

    A night's page asks for it with ``?v=`` and the picture's tag
    (``reader._picture_path``). That mark only makes the address new when the
    picture is; whatever it says, the answer is the picture as it stands now.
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
