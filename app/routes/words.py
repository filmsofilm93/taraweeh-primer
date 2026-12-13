"""The Words page (``app/words.py``): the Quran's words, taught in a night's verses.

Routes, open to anyone, like the reader's pages:

- ``/m/<slug>/words``                   tonight's verses
- ``/m/<slug>/night/<n>/words``         a night already reached (the demo: any)
- ``/words?from=2:142&to=2:252``        any range a night could hold, for a plan
                                        of one's own (``/plan``)
- ``/words/find.json?lang=en``          every distinct sound in the Quran, for
                                        "Find a word you heard" beyond the page

Nothing here calls the model, Qaf or the Quran Foundation API: every word,
count and phrase comes from files (see ``app/words.py``).
"""

from __future__ import annotations

import json
from urllib.parse import urlencode

from flask import Blueprint, abort, g, make_response, request

from .. import db, recite, viewmodel, words
from ..i18n import pick_language
from ..quran_meta import get_meta
from ..schedule import ACTIVE
from ..sources import get_sources
from . import reader
from .language import page_language

bp = Blueprint("words", __name__)


def _context(language: str, from_key: str, to_key: str) -> dict:
    meta = get_meta()
    builder = viewmodel._Builder(db.session, language, meta)
    view = words.build(db.session, from_key, to_key, language, builder)
    named = get_sources().translations.get("en")
    return {
        "w": view,
        "range": builder.range(from_key, to_key),
        "find_json": json.dumps(view.find, ensure_ascii=False, separators=(",", ":")),
        "find_url": f"/words/find.json?lang={language}",
        "corpus_name": words.CORPUS_NAME,
        "corpus_url": words.CORPUS_URL,
        "translation_name": named.name if named else "",
        "listen_query": urlencode({"from": from_key, "to": to_key}),
    }


def _night_page(slug: str, number: int | None):
    mosque = reader._mosque_or_404(slug)
    now = reader._schedule(mosque)
    if number is not None and now.night(number) is None:
        g.missing_night = (reader.NO_SUCH_NIGHT, now.last_night)
        abort(404)
    language, chosen = page_language()
    night = recite.night_of(mosque, now, number)
    if number is not None and night is None:
        g.missing_night = (reader.NIGHT_NOT_OPEN, now.last_night)
        abort(404)
    paths = reader._paths(mosque.slug)
    here = f"/m/{mosque.slug}/words" if number is None else f"{paths['night']}{number}/words"
    is_tonight = night is not None and now.state == ACTIVE and night.number == now.tonight
    back = paths["tonight"] if (number is None or is_tonight) else f"{paths['night']}{number}"
    context: dict = {"w": None}
    if night is not None:
        context = _context(language, night.from_key, night.to_key)
        listen = f"/m/{mosque.slug}/listen" if number is None else f"{paths['night']}{number}/listen"
        context["listen_path"] = listen
    return reader._page(
        "reader/words.html",
        language,
        chosen,
        mosque=viewmodel.MosqueView(mosque.slug, mosque.name, mosque.city or "", mosque.is_demo),
        here=here,
        back=back,
        back_label=mosque.name,
        night_label=viewmodel.night_label(night.number, language) if night else "",
        is_tonight=is_tonight,
        og=None,
        **context,
    )


@bp.get("/m/<slug>/words")
def tonight(slug: str):
    return _night_page(slug, None)


@bp.get("/m/<slug>/night/<int:number>/words")
def night(slug: str, number: int):
    return _night_page(slug, number)


@bp.get("/words")
def any_range():
    found = words.parse_range(request.args.get("from"), request.args.get("to"))
    if found is None:
        abort(404)
    from_key, to_key = found
    language, chosen = page_language()
    query = urlencode({"from": from_key, "to": to_key})
    context = _context(language, from_key, to_key)
    context["listen_path"] = f"/listen?{query}"
    return reader._page(
        "reader/words.html",
        language,
        chosen,
        mosque=None,
        here=f"/words?{query}",
        back="/plan",
        back_label=None,
        night_label="",
        is_tonight=False,
        og=None,
        **context,
    )


@bp.get("/words/find.json")
def find_index():
    """Every distinct sound of a word in the Quran, with its meaning in the page's language."""
    language = pick_language(request.args.get("lang") or "en")
    body = json.dumps(words.find_entries(language), ensure_ascii=False, separators=(",", ":"))
    response = make_response(body)
    response.headers["Content-Type"] = "application/json; charset=utf-8"
    # The files change only with a new release of the app.
    response.headers["Cache-Control"] = "public, max-age=86400"
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    return response
