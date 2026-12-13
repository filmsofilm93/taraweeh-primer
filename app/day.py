"""Light mode and prayer times: where a page's prayer times are for.

The light look and the times themselves are worked out in the reader's browser
(``static/js/day.js``, with the adhan library), so nothing about a reader's
place reaches the server. What the server adds is a starting place for a page
that belongs to a mosque: the mosque's city, looked up among the places in
the mosque's own time zone (``data/places/cities.json``, built from GeoNames by
``scripts/build_places.py``), else the time zone's own reference point from
the IANA time-zone database (``zone.tab`` in the ``tzdata`` package). A reader
may replace it with the phone's own location, which stays on the phone.
"""

from __future__ import annotations

import json
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from pathlib import Path

CITIES = Path(__file__).resolve().parent.parent / "data" / "places" / "cities.json"


@dataclass(frozen=True)
class Place:
    """A point prayer times are worked out for, and where it came from."""

    latitude: float
    longitude: float
    timezone: str
    name: str
    source: str  # "city" (the mosque's city) or "zone" (its time zone's reference point)
    country: str = ""


def fold(name: str) -> str:
    """A name as it is compared: no accents, lower case, single spaces (as build_places.py)."""
    text = unicodedata.normalize("NFKD", name or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(text.casefold().replace("-", " ").split())


@lru_cache(maxsize=1)
def _cities() -> dict[str, list]:
    try:
        return json.loads(CITIES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _coordinate(text: str, degree_digits: int) -> float:
    """``+5333`` or ``-1132812`` (zone.tab's ISO 6709 form) as decimal degrees."""
    sign = -1 if text[0] == "-" else 1
    digits = text[1:]
    degrees = int(digits[:degree_digits])
    minutes = int(digits[degree_digits:degree_digits + 2])
    seconds = int(digits[degree_digits + 2:] or 0)
    return sign * (degrees + minutes / 60 + seconds / 3600)


@lru_cache(maxsize=1)
def zones() -> dict[str, tuple[float, float, str]]:
    """Every time zone in zone.tab: its reference point and country code."""
    found: dict[str, tuple[float, float, str]] = {}
    try:
        text = resources.files("tzdata").joinpath("zoneinfo", "zone.tab").read_text(encoding="utf-8")
    except (ModuleNotFoundError, OSError):
        return found
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        country, point, name = parts[0], parts[1], parts[2]
        cut = max(point.rfind("+"), point.rfind("-"))
        if cut <= 0:
            continue
        latitude = _coordinate(point[:cut], 2)
        longitude = _coordinate(point[cut:], 3)
        found[name] = (round(latitude, 3), round(longitude, 3), country)
    return found


def _city_name(city: str) -> str:
    """The town in a city line: "Mississauga, ON" is looked up as "mississauga"."""
    for mark in (",", "،", "(", "/"):
        city = city.split(mark)[0]
    return fold(city)


def zone_place(timezone: str) -> Place | None:
    """The time zone's reference point (America/Edmonton: Edmonton), if zone.tab has it."""
    point = zones().get(timezone or "")
    if not point:
        return None
    name = timezone.rsplit("/", 1)[-1].replace("_", " ")
    return Place(point[0], point[1], timezone, name, "zone", point[2])


def place_for(city: str, timezone: str) -> Place | None:
    """Where a mosque's prayer times are for: its city in its time zone, else the zone's point."""
    country = (zones().get(timezone or "") or (0, 0, ""))[2]
    wanted = _city_name(city or "")
    if wanted:
        for entry in _cities().get(timezone or "", []):
            name, latitude, longitude = entry[0], entry[1], entry[2]
            if fold(name) == wanted or wanted in entry[4:]:
                return Place(latitude, longitude, timezone, name, "city", country)
    return zone_place(timezone)
