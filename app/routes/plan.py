"""The Ramadan plan pages (``app/plan.py``), open to anyone, like the reader's pages.

- ``/m/<slug>/plan``  the mosque's month: every night of its schedule, in order
- ``/plan``           a plan of one's own: no mosque, no login, nothing stored.
                      The whole plan is in the address
                      (``?pace=finish27&start=2027-02-17&stop=7:5:50``), so the
                      page works with plain GET forms and can be bookmarked.

The stop form ("I stopped somewhere else") sends one night's ``night``,
``surah`` and ``ayah``. When that stop is taken the reader is sent on to the
plan's own address, which carries it as a ``stop``; when it is refused the
page is drawn at once and says why, beside that night.
"""

from __future__ import annotations

from flask import Blueprint, redirect, request

from .. import db
from .. import plan as plan_pages
from . import reader
from .language import page_language

bp = Blueprint("plan", __name__)


@bp.get("/m/<slug>/plan")
def mosque_plan(slug: str):
    mosque = reader._mosque_or_404(slug)
    now = reader._schedule(mosque)
    language, chosen = page_language()
    view = plan_pages.mosque_plan(db.session, mosque, now, language)
    paths = reader._paths(mosque.slug)
    return reader._page(
        "reader/plan.html",
        language,
        chosen,
        own=False,
        view=view,
        mosque=view.mosque,
        paths=paths,
        here=f"/m/{mosque.slug}/plan",
        back=paths["tonight"],
        edit_path=f"/m/{mosque.slug}/edit" if reader._is_lead(mosque.slug) else "",
        og=None,
    )


@bp.get("/plan")
def own_plan():
    language, chosen = page_language()
    args = request.args
    asked = (args.get("night"), args.get("surah"), args.get("ayah")) if "night" in args else None
    view = plan_pages.own_plan(
        db.session,
        language,
        pace=args.get("pace"),
        start=args.get("start"),
        stops=args.getlist("stop"),
        asked=asked,
    )
    if view.asked_ok:
        # The stop was taken: on to the plan's own address, which now carries it.
        return redirect(f"{view.address}#night-{view.asked}", 303)
    return reader._page(
        "reader/plan.html",
        language,
        chosen,
        own=True,
        view=view,
        mosque=None,
        paths={"home": "/"},
        here="/plan",
        back="/",
        edit_path="",
        og=None,
    )
