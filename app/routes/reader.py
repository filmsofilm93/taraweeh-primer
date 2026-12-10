"""Reader pages: tonight's story cards, past nights, the large-print sheet.

Routes (build brief, "Screens and design"), all open to anyone with the link:

- ``/m/<slug>/tonight``        tonight's six story cards
- ``/m/<slug>/nights``         past nights, each opening its cards
- ``/m/<slug>/night/<n>``      one night's cards
- ``/m/<slug>/tonight/print``  the large-print sheet

A reader never starts a generation and never changes anything: these pages
only read. Everything a page shows is prepared by ``app.viewmodel``.

Language: ``?lang=en`` or ``?lang=ur`` chooses and is remembered in a cookie;
otherwise the cookie, then the browser's own preference, then English.
"""

from __future__ import annotations

from urllib.parse import quote

from flask import Blueprint, Response, abort, current_app, make_response, render_template, request
from sqlalchemy import select

from .. import db, schedule, security, viewmodel
from ..config import get_settings
from ..i18n import DEFAULT_LANGUAGE, LANGUAGES, pick_language, t, text_dir
from ..models import Mosque, Primer

bp = Blueprint("reader", __name__)

LANGUAGE_COOKIE = "lang"
ONE_YEAR = 365 * 24 * 60 * 60

#: Card names, in the order of the brief's table. A card with nothing to show is left out.
CARD_TITLES = {
    "cover": "reader_card_cover",
    "summary": "reader_card_summary",
    "themes": "reader_card_themes",
    "listen": "reader_card_listen",
    "lesson": "reader_card_lesson",
    "share": "reader_card_share",
}


# -- small helpers -------------------------------------------------------------


def _language() -> tuple[str, bool]:
    """The page's language, and whether the reader just chose it."""
    asked = request.args.get("lang")
    if asked in LANGUAGES:
        return asked, True
    remembered = request.cookies.get(LANGUAGE_COOKIE)
    if remembered in LANGUAGES:
        return remembered, False
    preferred = request.accept_languages.best_match(list(LANGUAGES))
    return pick_language(preferred or DEFAULT_LANGUAGE), False


def _mosque_or_404(slug: str) -> Mosque:
    mosque = db.session.scalar(select(Mosque).where(Mosque.slug == slug.strip().lower()))
    if mosque is None:
        abort(404)
    return mosque


def _schedule(mosque: Mosque) -> schedule.Schedule:
    """The mosque's nights as they stand now (this also keeps the frozen record current)."""
    now = schedule.get_schedule(db.session, mosque)
    db.session.commit()
    return now


def _public_base() -> str:
    """The app's public address: BASE_URL in production, else the address the page was opened with."""
    settings = get_settings()
    if settings.is_production:
        return settings.base_url
    return request.url_root.rstrip("/")


def _paths(slug: str) -> dict[str, str]:
    """This mosque's pages, as plain paths."""
    base = f"/m/{slug}"
    return {
        "tonight": f"{base}/tonight",
        "nights": f"{base}/nights",
        "print": f"{base}/tonight/print",
        "night": f"{base}/night/",  # add the night number
        "home": "/",
    }


def _is_lead(slug: str) -> bool:
    """True when this browser holds the mosque's lead session. Never fails a reader's page."""
    try:
        return bool(security.is_lead(slug))
    except Exception:  # noqa: BLE001  (a reader's page must not break on the lead's session)
        return False


def _report_link(mosque_name: str, night_label: str) -> str:
    """A mailto link for "Report a problem", or "" when no address is set."""
    address = get_settings().report_email
    if not address:
        return ""
    subject = t("en", "reader_report_subject", mosque=mosque_name, night=night_label or "-")
    return f"mailto:{address}?subject={quote(subject)}"


def _page(template: str, language: str, chosen: bool, status: int = 200, **context) -> Response:
    """Render a reader page in ``language`` and remember a language the reader just chose."""
    other = next(code for code in LANGUAGES if code != language)
    html = render_template(
        template,
        lang=language,
        dir=text_dir(language),
        other_lang=other,
        other_lang_name=LANGUAGES[other],
        other_lang_dir=text_dir(other),
        language_names=LANGUAGES,
        **context,
    )
    response = make_response(html, status)
    # Tonight changes at noon and when the lead moves the range: always ask again.
    response.headers["Cache-Control"] = "no-cache"
    response.headers["Vary"] = "Cookie, Accept-Language"
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    if chosen:
        response.set_cookie(
            LANGUAGE_COOKIE,
            language,
            max_age=ONE_YEAR,
            samesite="Lax",
            secure=get_settings().is_production,
            httponly=True,
        )
    return response


@bp.errorhandler(404)
def _not_found(error):
    language, chosen = _language()
    slug = (request.view_args or {}).get("slug")
    known = db.session.scalar(select(Mosque).where(Mosque.slug == slug)) if slug else None
    return _page(
        "reader/not_found.html",
        language,
        chosen,
        404,
        mosque=known,
        paths=_paths(known.slug) if known else {"home": "/"},
    )


# -- the night's cards ---------------------------------------------------------


def _night_page(mosque: Mosque, now: schedule.Schedule, number: int | None) -> Response:
    language, chosen = _language()
    view = viewmodel.build_night(db.session, mosque, now, number, language)
    paths = _paths(mosque.slug)
    base = _public_base()
    here = paths["tonight"] if (number is None or view.is_tonight) else f"{paths['night']}{number}"
    context = dict(
        view=view,
        mosque=view.mosque,
        paths=paths,
        here=here,
        share_url=base + here,
        report_link=_report_link(mosque.name, view.night_label),
        og=_link_preview(view, base, here),
    )
    if not view.is_ready:
        failed = view.primer_status == Primer.FAILED
        can_retry = (
            failed
            and not mosque.is_demo
            and "lead.retry_primer" in current_app.view_functions
            and "csrf_token" in current_app.jinja_env.globals
            and _is_lead(mosque.slug)
        )
        return _page("reader/waiting.html", language, chosen, can_retry=can_retry, **context)
    cards = [{"name": name, "title": t(language, CARD_TITLES[name])} for name in view.cards]
    return _page("reader/night.html", language, chosen, cards=cards, **context)


def _link_preview(view: viewmodel.NightView, base: str, here: str) -> dict[str, str]:
    """The tags a chat app reads when the link is pasted: title, description, image."""
    language = view.language
    if view.night is not None and view.range is not None:
        description = t(
            language,
            "reader_og_description",
            night=view.night_label,
            mosque=view.mosque.name,
            start=view.range.start.label,
            end=view.range.end.label,
        )
        image = f"{base}/og/{view.mosque.slug}/{view.night}.png"
    else:
        description = t(language, "reader_og_description_plain", mosque=view.mosque.name)
        image = ""
    return {
        "title": t(language, "reader_title"),
        "description": description,
        "image": image,
        "url": base + here,
    }


@bp.get("/m/<slug>/tonight")
def tonight(slug: str):
    mosque = _mosque_or_404(slug)
    now = _schedule(mosque)
    if now.state == schedule.COMPLETE:
        return _nights_page(mosque, now)
    return _night_page(mosque, now, None)


@bp.get("/m/<slug>/night/<int:number>")
def night(slug: str, number: int):
    """One night's cards: a past night or tonight. The demo opens any night up to the khatm."""
    mosque = _mosque_or_404(slug)
    now = _schedule(mosque)
    if now.night(number) is None:
        abort(404)
    reached = now.state != schedule.BEFORE and number <= now.tonight
    if not (reached or mosque.is_demo):
        abort(404)
    return _night_page(mosque, now, number)


# -- past nights ---------------------------------------------------------------


def _nights_page(mosque: Mosque, now: schedule.Schedule) -> Response:
    language, chosen = _language()
    view = viewmodel.build_nights(db.session, mosque, now, language)
    paths = _paths(mosque.slug)
    base = _public_base()
    return _page(
        "reader/nights.html",
        language,
        chosen,
        view=view,
        mosque=view.mosque,
        paths=paths,
        here=paths["nights"],
        og={
            "title": t(language, "reader_title"),
            "description": t(language, "reader_og_description_plain", mosque=mosque.name),
            "image": "",
            "url": base + paths["nights"],
        },
    )


@bp.get("/m/<slug>/nights")
def nights(slug: str):
    mosque = _mosque_or_404(slug)
    return _nights_page(mosque, _schedule(mosque))


# -- the large-print sheet -----------------------------------------------------


@bp.get("/m/<slug>/tonight/print")
def tonight_print(slug: str):
    """One sheet, two sides at most, black on white. It follows the page's language.

    When the whole night is too long for two sides at large-print sizes, the
    view model's print plan leaves out the translator's footnotes, then the
    lesson quote, and the sheet says so.
    """
    mosque = _mosque_or_404(slug)
    now = _schedule(mosque)
    language, chosen = _language()
    view = viewmodel.build_night(db.session, mosque, now, None, language)
    paths = _paths(mosque.slug)
    return _page(
        "reader/print.html",
        language,
        chosen,
        view=view,
        mosque=view.mosque,
        paths=paths,
        here=paths["print"],
        link=_public_base() + paths["tonight"],
        plan=viewmodel.plan_print(view) if view.is_ready else None,
    )
