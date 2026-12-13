"""Listen with meanings (``app/listen.py``): the recitation, each word lit as it is recited.

Routes, open to anyone with the link, like the reader's pages:

- ``/m/<slug>/listen``                 tonight's verses
- ``/m/<slug>/night/<n>/listen``       a night a reader may open (``recite.night_of``)
- ``/listen?from=2:142&to=2:252``      a range without a mosque, for a reader following
                                       a plan on their own (``words.parse_range``)

Each takes ``?part=N``: a night is cut into parts at every surah and quarter,
and a page shows one part (part 1 when absent). A range, night or part that
does not exist is not found. Nothing here calls an outside service: the verse
text, meanings, recordings and timings are all stored.
"""

from __future__ import annotations

from urllib.parse import urlencode

from flask import Blueprint, abort, g, request

from .. import db, listen, recite, schedule, viewmodel, words
from ..i18n import t
from . import reader
from .language import page_language

bp = Blueprint("listen", __name__)

#: Where the page without a mosque leads back to: the reader's own plan.
PLAN_PATH = "/plan"


def _with_part(base: str, number: int) -> str:
    """The address of part ``number`` of a page (part 1 needs no ``part``)."""
    if number <= 1:
        return base
    return f"{base}{'&' if '?' in base else '?'}part={number}"


def _strings(language: str) -> dict[str, str]:
    """The lines listen.js shows."""
    return {
        "play": t(language, "listen_play"),
        "pause": t(language, "listen_pause"),
        "resume": t(language, "listen_resume"),
        "error": t(language, "reader_audio_error"),
        "end": t(language, "listen_end"),
        "end_last": t(language, "listen_end_last"),
    }


def _render(language: str, chosen: bool, page: listen.ListenPage, base: str, **context):
    part_urls = {part.number: _with_part(base, part.number) for part in page.parts}
    here = part_urls[page.part.number]
    return reader._page(
        "reader/listen.html",
        language,
        chosen,
        page=page,
        here=here,
        part_urls=part_urls,
        sources=listen.SOURCES,
        og=None,
        player={
            "verses": listen.player_data(page),
            "next": part_urls[page.next.number] if page.next else "",
            "strings": _strings(language),
        },
        **context,
    )


def _mosque_page(slug: str, number: int | None):
    mosque = reader._mosque_or_404(slug)
    now = reader._schedule(mosque)
    if number is not None and now.night(number) is None:
        g.missing_night = (reader.NO_SUCH_NIGHT, now.last_night)
        abort(404)
    night = recite.night_of(mosque, now, number)
    if number is not None and night is None:
        g.missing_night = (reader.NIGHT_NOT_OPEN, now.last_night)
        abort(404)
    part = listen.part_number(request.args.get("part"))
    if part is None:
        abort(404)
    language, chosen = page_language()
    paths = reader._paths(mosque.slug)
    base = f"/m/{mosque.slug}/listen" if number is None else f"{paths['night']}{number}/listen"
    shown = viewmodel.MosqueView(mosque.slug, mosque.name, mosque.city or "", mosque.is_demo)
    if night is None:
        # Tonight has no range yet (before the first night, or after the last).
        if part != 1:
            abort(404)
        return reader._page(
            "reader/listen.html",
            language,
            chosen,
            page=None,
            here=base,
            mosque=shown,
            paths=paths,
            back=paths["tonight"],
            back_label=mosque.name,
            og=None,
        )
    page = listen.build_page(db.session, night.from_key, night.to_key, part, language)
    if page is None:
        abort(404)
    is_tonight = now.state == schedule.ACTIVE and night.number == now.tonight
    return _render(
        language,
        chosen,
        page,
        base,
        mosque=shown,
        paths=paths,
        back=paths["tonight"] if (number is None or is_tonight) else f"{paths['night']}{number}",
        back_label=mosque.name,
        night_label=viewmodel.night_label(night.number, language),
    )


@bp.get("/m/<slug>/listen")
def tonight(slug: str):
    return _mosque_page(slug, None)


@bp.get("/m/<slug>/night/<int:number>/listen")
def night(slug: str, number: int):
    return _mosque_page(slug, number)


@bp.get("/listen")
def own():
    """A range without a mosque: for a reader following a plan on their own."""
    found = words.parse_range(request.args.get("from"), request.args.get("to"))
    part = listen.part_number(request.args.get("part"))
    if found is None or part is None:
        abort(404)
    language, chosen = page_language()
    page = listen.build_page(db.session, found[0], found[1], part, language)
    if page is None:
        abort(404)
    base = "/listen?" + urlencode({"from": found[0], "to": found[1]}, safe=":")
    return _render(
        language,
        chosen,
        page,
        base,
        mosque=None,
        paths={"home": "/"},
        back=PLAN_PATH,
        back_label=t(language, "listen_back_plan"),
        night_label="",
    )
