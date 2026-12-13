"""The Recite page: Tilawa listens while a reader recites (``app/recite.py``).

Routes, open to anyone with the mosque's link, like the reader's pages:

- ``/m/<slug>/recite``                   tonight's verses
- ``/m/<slug>/night/<n>/recite``         a night already reached (the demo: any)
- ``/m/<slug>/recite/verse?key=2:255``   one verse, for "Find a verse" (a piece of a page)
- ``POST /m/<slug>/recite/questions``    ask for questions on recited verses
- ``/m/<slug>/recite/questions/<id>``    how the questions are going, and the questions

The listening itself happens in the reader's browser; nothing here receives
audio. The POST carries the page's CSRF token in a header, like every POST.
"""

from __future__ import annotations

from flask import Blueprint, abort, g, jsonify, render_template, request, url_for

from .. import db, recite, viewmodel
from ..i18n import pick_language, t, text_dir
from ..models import RecitalQuiz
from ..sources import get_sources
from . import reader
from .language import page_language

bp = Blueprint("recite", __name__)

#: The Tilawa bundle the page loads when the reader taps Begin or Listen.
TILAWA_FILE = "vendor/tilawa/tilawa-2.4.0.min.js"
#: Tilawa's site and its models' licence, credited on the Credits page (``routes/credits.py``).
TILAWA_SITE = "tilawa.dev"
TILAWA_LICENCE = "CC BY 4.0"


def _strings(language: str) -> dict[str, str]:
    """Every recite_ line in the page's language, for the script."""
    from ..i18n import STRINGS

    keys = [key for key in STRINGS["en"] if key.startswith("recite_")]
    return {key: t(language, key) for key in keys}


def _recite_page(slug: str, number: int | None):
    mosque = reader._mosque_or_404(slug)
    now = reader._schedule(mosque)
    if number is not None and now.night(number) is None:
        g.missing_night = (reader.NO_SUCH_NIGHT, now.last_night)
        abort(404)
    language, chosen = page_language()
    page = recite.build_page(db.session, mosque, now, number, language)
    if number is not None and page.night is None:
        g.missing_night = (reader.NIGHT_NOT_OPEN, now.last_night)
        abort(404)
    paths = reader._paths(mosque.slug)
    here = f"/m/{mosque.slug}/recite" if number is None else f"{paths['night']}{number}/recite"
    back = paths["tonight"] if (number is None or page.is_tonight) else f"{paths['night']}{number}"
    sources = get_sources()
    named = sources.translations.get("en")
    return reader._page(
        "reader/recite.html",
        language,
        chosen,
        page=page,
        mosque=page.mosque,
        paths=paths,
        here=here,
        back=back,
        og=None,
        tilawa_url=url_for("static", filename=TILAWA_FILE),
        strings=_strings(language),
        translation_name=named.name if named else "",
        api={
            "verse": f"/m/{mosque.slug}/recite/verse",
            "questions": f"/m/{mosque.slug}/recite/questions",
            "night": paths["night"],
        },
    )


@bp.get("/m/<slug>/recite")
def tonight(slug: str):
    return _recite_page(slug, None)


@bp.get("/m/<slug>/night/<int:number>/recite")
def night(slug: str, number: int):
    return _recite_page(slug, number)


@bp.get("/m/<slug>/recite/verse")
def verse(slug: str):
    """One verse on its paper panel, with a link to the open night that holds it: a piece of a page."""
    mosque = reader._mosque_or_404(slug)
    now = reader._schedule(mosque)
    language, _ = page_language()
    key = (request.args.get("key") or "").strip()
    found = recite.verse_view(db.session, key, language)
    if found is None:
        abort(404)
    number = recite.night_holding(mosque, now, found.ref.key)
    html = render_template(
        "reader/_recite_verse.html",
        lang=language,
        dir=text_dir(language),
        verse=found,
        night_number=number,
        night_label=viewmodel.night_label(number, language) if number else "",
        night_path=f"{reader._paths(mosque.slug)['night']}{number}" if number else "",
    )
    response = jsonify({"key": found.ref.key, "night": number, "html": html})
    response.headers["Cache-Control"] = "no-store"
    return response


def _answer(row: RecitalQuiz | None, language: str, slug: str, status: int = 200):
    """The state of a set of questions as the page reads it, with the questions once they are ready."""
    body: dict = {"status": row.status if row else "missing"}
    if row is not None:
        body["id"] = row.id
        body["poll"] = f"/m/{slug}/recite/questions/{row.id}?lang={language}"
        if row.status == RecitalQuiz.READY:
            view = recite.quiz_view(db.session, row, language)
            if view is None:
                body["status"] = RecitalQuiz.NONE
            else:
                content = row.content or {}
                shown_in = content.get("language") or "en"
                sources = get_sources()
                named = sources.translations.get("en")
                body["html"] = render_template(
                    "reader/_recital_quiz.html",
                    lang=language,
                    dir=text_dir(language),
                    quiz=view,
                    quiz_lang=shown_in,
                    quiz_dir=text_dir(shown_in),
                    in_english=shown_in != language,
                    widened=bool(content.get("asked")) and content.get("asked") != content.get("recited"),
                    sources=content.get("sources") or [],
                    translation_name=named.name if named else "",
                )
    response = jsonify(body)
    response.status_code = status
    response.headers["Cache-Control"] = "no-store"
    return response


@bp.post("/m/<slug>/recite/questions")
def ask(slug: str):
    mosque = reader._mosque_or_404(slug)
    now = reader._schedule(mosque)
    language = pick_language(request.form.get("lang") or page_language()[0])
    from_key = (request.form.get("from") or "").strip()
    to_key = (request.form.get("to") or "").strip()
    try:
        row = recite.ask_questions(db.session, mosque, now, from_key, to_key, language)
    except recite.Refused as refused:
        code = {"verses": 400, "not_set_up": 503, "cap": 429}.get(refused.reason, 400)
        response = jsonify({"status": "refused", "reason": refused.reason})
        response.status_code = code
        response.headers["Cache-Control"] = "no-store"
        return response
    db.session.refresh(row)  # a set already written, or written very quickly, is answered at once
    return _answer(row, language, mosque.slug, 202 if row.status != RecitalQuiz.READY else 200)


@bp.get("/m/<slug>/recite/questions/<int:number>")
def questions(slug: str, number: int):
    mosque = reader._mosque_or_404(slug)
    language, _ = page_language()
    row = db.session.get(RecitalQuiz, number)
    if row is None:  # a set is not secret: any mosque's page may read one by its number
        abort(404)
    if row.language != language:
        # The page's language changed since it asked: answer with that language's set if there is one.
        row = recite.find_set(db.session, row.from_key, row.to_key, language) or row
    return _answer(row, language, mosque.slug)
