"""Light mode and prayer times (Qasim, 13 Dec 2026).

``GET /day/zones.json``: every time zone's reference point, for a page with no
mosque (the home page, a plan of one's own): the browser names its own time
zone and ``day.js`` starts from that zone's point until the reader gives the
phone's location.

Templates get ``day_place()``: on a mosque's page, where its prayer times are
worked out for (``app/day.py``); ``None`` elsewhere.
"""

from __future__ import annotations

from flask import Blueprint, g, jsonify, request
from sqlalchemy import select

from .. import day as day_places
from .. import db
from ..models import Mosque

bp = Blueprint("day", __name__)


@bp.get("/day/zones.json")
def zones():
    response = jsonify({name: list(point) for name, point in day_places.zones().items()})
    response.cache_control.public = True
    response.cache_control.max_age = 86400
    return response


@bp.app_template_global("day_place")
def day_place() -> dict | None:
    """On a mosque's page, where its prayer times are for; else None. Never fails a page.

    A template global rather than a context value, so the tools macro sees it
    from inside an imported macro file. Worked out once per request.
    """
    if "day_place" in g:
        return g.day_place
    place = None
    slug = (request.view_args or {}).get("slug")
    if isinstance(slug, str) and slug:
        try:
            mosque = db.session.scalar(select(Mosque).where(Mosque.slug == slug.strip().lower()))
        except Exception:  # noqa: BLE001 - a missing place must never break a page
            mosque = None
        if mosque is not None:
            found = day_places.place_for(mosque.city, mosque.timezone)
            if found is not None:
                place = {
                    "lat": found.latitude,
                    "lon": found.longitude,
                    "tz": found.timezone,
                    "name": found.name,
                    "source": found.source,
                    "country": found.country,
                }
    g.day_place = place
    return place
