"""The progress page: how far a mosque's khatm has come, for the imam's screen.

``GET /m/<slug>/progress`` (12 Dec 2026). Open to anyone with the mosque's
link, like the reader's pages, and read-only: it never starts a writing (no
model call, no Qaf search) and changes nothing but the frozen record of
nights, which every reader's page keeps current.

It counts only nights the mosque has reached, so it never shows a later
night's range (``app.progress``). Language: ``?lang=``, then the cookie, then
the browser, then English, as on every reader's page (``language.py``).

A screen left on the page asks for it again every ten minutes: without
scripts a ``<meta http-equiv="refresh">`` reloads it; with scripts
``progress.js`` fetches the page and puts the new view in place, so a screen
in full-screen mode stays there.
"""

from __future__ import annotations

from flask import Blueprint

from .. import db
from .. import progress as progress_view
from ..i18n import t
from .language import page_language
from .reader import _mosque_or_404, _page, _public_base, _schedule

bp = Blueprint("progress", __name__)


def progress_path(slug: str) -> str:
    """The progress page's address, as a plain path."""
    return f"/m/{slug}/progress"


@bp.get("/m/<slug>/progress")
def progress(slug: str):
    mosque = _mosque_or_404(slug)
    now = _schedule(mosque)
    language, chosen = page_language()
    view = progress_view.build_progress(db.session, mosque, now, language)
    here = progress_path(mosque.slug)
    base = f"/m/{mosque.slug}"
    return _page(
        "reader/progress.html",
        language,
        chosen,
        view=view,
        mosque=view.mosque,
        here=here,
        paths={"tonight": f"{base}/tonight", "nights": f"{base}/nights", "home": "/"},
        back=f"{base}/tonight",
        refresh_seconds=progress_view.REFRESH_SECONDS,
        count_label=progress_view.count_label,
        format_number=progress_view.format_number,
        og={
            "title": t(language, "progress_title"),
            "description": t(language, "progress_description", mosque=mosque.name),
            "image": "",
            "url": _public_base() + here,
        },
    )
