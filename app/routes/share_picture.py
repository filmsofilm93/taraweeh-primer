"""The share picture: one night as a picture to send on WhatsApp (``app/share_picture.py``).

Routes: ``/m/<slug>/night/<n>/picture/en.png`` (``ar.png``, ``ur.png``), the address
the Share card links to, and ``/m/<slug>/night/<n>/picture.png?lang=..``,
which takes the language as a reader page does (``?lang=``, then the cookie,
then the browser). Both are a 1080 by 1350 PNG.

It answers for exactly the nights the reader's night page answers for
(``reader.night``, and ``lead.og_image`` for the link preview): tonight and
the nights before it, and any night of the demo. A night that is not open yet
has no picture, so a plan cannot be read ahead. It answers only when that
night's primer in that language is ready, and it never holds a verse's own
text (Qasim, 12 Dec 2026: "Verse name, not its text"). Like every reader
address it only reads: it never asks the model or Qaf for anything.
"""

from __future__ import annotations

from flask import Blueprint, Response, abort, request

from .. import db, schedule, security, share_picture, viewmodel
from ..i18n import LANGUAGES
from ..poster import display_link
from .language import page_language
from .lead import night_path, public_base, tonight_path

bp = Blueprint("share_picture", __name__)


def picture_path(slug: str, number: int, language: str) -> str:
    """The picture's address, as the Share card links to it (the language in the path, not in ``?lang=``)."""
    return f"/m/{slug}/night/{number}/picture/{language}.png"


@bp.get("/m/<slug>/night/<int:number>/picture/<any(en, ar, ur):language>.png")
def picture_in(slug: str, number: int, language: str):
    return _picture(slug, number, language)


@bp.get("/m/<slug>/night/<int:number>/picture.png")
def picture(slug: str, number: int):
    asked = request.args.get("lang")
    response = _picture(slug, number, asked if asked in LANGUAGES else page_language()[0])
    if asked not in LANGUAGES:
        response.headers["Vary"] = "Cookie, Accept-Language"
    return response


def _picture(slug: str, number: int, language: str) -> Response:
    mosque = security.find_mosque(slug)
    if mosque is None:
        abort(404)
    now = schedule.get_schedule(db.session, mosque)
    db.session.commit()
    if now.night(number) is None:
        abort(404)
    reached = now.state != schedule.BEFORE and number <= now.tonight
    if not (reached or mosque.is_demo):
        abort(404)

    view = viewmodel.build_night(db.session, mosque, now, number, language)
    if not view.is_ready or view.range is None or view.progress is None:
        abort(404)

    base = public_base()
    drawn = share_picture.picture_for(
        view,
        address=display_link(base + tonight_path(mosque.slug)),
        qr_url=base + night_path(mosque.slug, number),
    )
    png, tag = share_picture.image_for(mosque.slug, drawn)
    response = Response(png, mimetype="image/png")
    response.set_etag(tag)
    # As the link preview: kept a short while, so a changed range or name shows soon.
    response.headers["Cache-Control"] = "public, max-age=600"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response.make_conditional(request)
