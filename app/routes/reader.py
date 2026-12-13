"""Reader pages: tonight's story cards, past nights, the large-print sheet.

Routes (build brief, "Screens and design"), all open to anyone with the link:

- ``/m/<slug>/tonight``        tonight's six story cards
- ``/m/<slug>/nights``         past nights, each opening its cards
- ``/m/<slug>/night/<n>``      one night's cards
- ``/m/<slug>/tonight/print``  the large-print sheet

A reader never starts a generation and never changes anything: these pages
only read. Everything a page shows is prepared by ``app.viewmodel``.

Language: ``?lang=en``, ``?lang=ar`` or ``?lang=ur`` chooses and is
remembered in a cookie; otherwise the cookie, then the browser's own
preference, then English (``language.py``). The header's quick switch offers
Arabic on an English page and English on the others; the language menu
beside it lists all three.
"""

from __future__ import annotations

import logging
import re
from urllib.parse import quote

from flask import Blueprint, Response, abort, g, make_response, render_template, request
from sqlalchemy import select

from .. import db, og, schedule, security, viewmodel
from ..config import get_settings
from ..i18n import LANGUAGES, t, text_dir
from ..models import Chapter, Mosque, Primer
from ..nights import Night
from .language import language_choices, other_language, page_language, remember_language

bp = Blueprint("reader", __name__)
log = logging.getLogger(__name__)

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
    other = other_language(language)
    html = render_template(
        template,
        lang=language,
        dir=text_dir(language),
        other_lang=other,
        other_lang_name=LANGUAGES[other],
        other_lang_dir=text_dir(other),
        language_names=LANGUAGES,
        language_list=language_choices(language),
        **context,
    )
    response = make_response(html, status)
    # Tonight changes at noon and when the lead moves the range: always ask again.
    response.headers["Cache-Control"] = "no-cache"
    response.headers["Vary"] = "Cookie, Accept-Language"
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    if chosen:
        remember_language(response, language)
    return response


#: Why a night's address has no page: there is no such night, or its evening has not come.
NO_SUCH_NIGHT = "none"
NIGHT_NOT_OPEN = "closed"

_MOSQUE_PATH = re.compile(r"^/m/([^/]+)(?:/|$)")


@bp.app_errorhandler(404)
def _not_found(error):
    """One tidy page for every address that leads nowhere, on any page of the app.

    It says what is true: the mosque is unknown, the night does not exist,
    the night has not opened yet, or simply that there is no such page. When
    the address names a mosque we know, the page links back to its tonight.
    """
    language, chosen = page_language()
    named = _MOSQUE_PATH.match(request.path)
    slug = (request.view_args or {}).get("slug") or (named.group(1) if named else None)
    known = db.session.scalar(select(Mosque).where(Mosque.slug == slug.strip().lower())) if slug else None
    night = getattr(g, "missing_night", None)
    if slug and known is None:
        what = "mosque"
    elif known is not None and night:
        what = "night_" + night[0]
    else:
        what = "page"
    return _page(
        "reader/not_found.html",
        language,
        chosen,
        404,
        what=what,
        last_night=night[1] if night else None,
        mosque=known,
        paths=_paths(known.slug) if known else {"home": "/"},
    )


@bp.app_errorhandler(500)
def _went_wrong(error):
    """A page that breaks says so plainly, in the app's own look, and never shows why."""
    try:
        db.session.rollback()
        language, _ = page_language()
        return _page("reader/not_found.html", language, False, 500, what="error", mosque=None, paths={"home": "/"})
    except Exception:  # noqa: BLE001  (the page that reports an error must not raise one)
        log.exception("the error page could not be drawn")
        return Response("Something went wrong. Please try again in a minute.", 500, mimetype="text/plain")


# -- the night's cards ---------------------------------------------------------


def _night_page(mosque: Mosque, now: schedule.Schedule, number: int | None) -> Response:
    language, chosen = page_language()
    view = viewmodel.build_night(db.session, mosque, now, number, language)
    paths = _paths(mosque.slug)
    base = _public_base()
    here = paths["tonight"] if (number is None or view.is_tonight) else f"{paths['night']}{number}"
    # Tonight belongs to the home menu (its Home button is the way back); a
    # past night belongs to the list of past nights.
    on_tonight = here == paths["tonight"]
    context = dict(
        view=view,
        mosque=view.mosque,
        paths=paths,
        here=here,
        back=None if on_tonight else paths["nights"],
        back_label=None if on_tonight else t(language, "reader_nights_heading"),
        share_url=base + here,
        report_link=_report_link(mosque.name, view.night_label),
        og=_link_preview(view, base, here),
    )
    if not view.is_ready:
        # The lead's ways out, shown to nobody else. A failed primer can be
        # tried again. A night nothing was ever queued for is written when the
        # lead saves tonight's range, so that case gets a link to the edit page.
        lead_here = (
            view.state == viewmodel.FAILED and not mosque.is_demo and _is_lead(mosque.slug)
        )
        can_retry = lead_here and view.primer_status == Primer.FAILED
        can_set_range = lead_here and view.primer_status is None and view.is_tonight
        return _page(
            "reader/waiting.html",
            language,
            chosen,
            can_retry=can_retry,
            edit_path=f"/m/{mosque.slug}/edit" if can_set_range else None,
            **context,
        )
    cards = [{"name": name, "title": t(language, CARD_TITLES[name])} for name in view.cards]
    return _page("reader/night.html", language, chosen, cards=cards, **context)


def _picture_path(view: viewmodel.NightView) -> str:
    """The address of this night's link picture, marked with the picture's own tag.

    A chat app keeps a link's picture by its address. Without the mark the
    address never changed, so the old picture stayed after the lead moved
    tonight's range or the drawing changed. The tag is the one the picture is
    served with (``og.picture_tag``; the surah names as ``lead.og_image``
    reads them), and the picture's route takes no notice of it.
    """
    from_key, to_key = view.range.keys
    names = []
    for key in (from_key, to_key):
        chapter = db.session.get(Chapter, int(key.split(":")[0]))  # loaded with the night: no query
        names.append((chapter.name_simple or "") if chapter is not None else "")
    night = Night(view.night, from_key, to_key, "")
    tag = og.picture_tag(view.mosque.name, night, (names[0], names[1]))
    return f"/og/{view.mosque.slug}/{view.night}.png?v={tag}"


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
        image = base + _picture_path(view)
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
        g.missing_night = (NO_SUCH_NIGHT, now.last_night)
        abort(404)
    reached = now.state != schedule.BEFORE and number <= now.tonight
    if not (reached or mosque.is_demo):
        g.missing_night = (NIGHT_NOT_OPEN, now.last_night)
        abort(404)
    return _night_page(mosque, now, number)


# -- past nights ---------------------------------------------------------------


def _nights_page(mosque: Mosque, now: schedule.Schedule) -> Response:
    language, chosen = page_language()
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
        # Once the khatm is complete, tonight's address shows this list: then it
        # belongs to the home menu alone.
        back=None if now.state == schedule.COMPLETE else paths["tonight"],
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
    language, chosen = page_language()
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
