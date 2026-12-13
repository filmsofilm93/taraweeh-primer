"""Build ``data/places/cities.json``: where a mosque's city is, for prayer times.

The source is GeoNames' list of places with 15,000 people or more, as the
``geonamescache`` package ships it (pip install geonamescache==3.0.2; it is a
build tool only, never a requirement of the app). GeoNames' data is
CC BY 4.0: the prayer-times panel names GeoNames and links to geonames.org.

The file groups places by time zone, because a mosque already names its time
zone: ``app/day.py`` looks for the mosque's city among the places in that zone
only. Each place is ``[name, latitude, longitude, population, *other names]``.
The other names are the place's own name without accents and, for places of
100,000 people or more, its names in Arabic script (a lead may type the city
in Arabic or Urdu). Coordinates are rounded to three places (about 100 m).

    python scripts/build_places.py
"""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "places" / "cities.json"
ARABIC = re.compile(r"[؀-ۿ]")


def fold(name: str) -> str:
    """A name as it is compared: no accents, lower case, single spaces."""
    text = unicodedata.normalize("NFKD", name)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(text.casefold().replace("-", " ").split())


def main() -> None:
    import geonamescache  # noqa: PLC0415 - a build tool only

    cities = geonamescache.GeonamesCache(min_city_population=15000).get_cities()
    zones: dict[str, list] = {}
    for city in cities.values():
        names = [fold(city["name"])]
        if city["population"] >= 100_000:
            for other in city.get("alternatenames") or []:
                if ARABIC.search(other):
                    names.append(fold(other))
        unique = list(dict.fromkeys(n for n in names if n))
        zones.setdefault(city["timezone"], []).append(
            [city["name"], round(city["latitude"], 3), round(city["longitude"], 3), city["population"], *unique[1:]]
        )
    for places in zones.values():
        places.sort(key=lambda p: -p[3])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(dict(sorted(zones.items())), ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"{sum(len(p) for p in zones.values())} places in {len(zones)} time zones -> {OUT.relative_to(ROOT)} ({OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
