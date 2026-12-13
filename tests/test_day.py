"""Light mode and prayer times (Qasim, 13 Dec 2026), read from the files and the pages.

A sunny light look switched on with the sun button, which turns to the night
look by itself at Maghrib, and the day's prayer times behind a button of their
own (Qasim, later that day: "why is the prayer time tucked into the light and
dark mode? give it different tabs"). The times and the
switch are worked out in the reader's browser (static/js/day.js with the adhan
library); what the server adds is the panel's words and, on a mosque's page,
where the mosque is. There is no browser here: the look, the switch at Maghrib
and the times were checked in Chromium by hand (see the PR). These tests keep
the rules from being lost one line at a time.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest

import helpers_reader as h
from app import day
from app.strings import day as day_strings
from helpers_lead import make_mosque as make_lead_mosque
from helpers_lead import sign_in

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"
CSS = APP / "static" / "css" / "day.css"
JS = APP / "static" / "js" / "day.js"
BASE = APP / "templates" / "base.html"
VENDOR = APP / "static" / "vendor" / "adhan"
NO_PREFERENCE = "@media screen and (prefers-reduced-motion: no-preference)"


def without_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)


def block_after(css: str, opener: str) -> tuple[str, str]:
    start = css.index(opener) + len(opener)
    start = css.index("{", start) + 1
    depth, at = 1, start
    while depth:
        depth += {"{": 1, "}": -1}.get(css[at], 0)
        at += 1
    return css[start : at - 1], css[at:]


# -- Where a mosque's times are for ------------------------------------------------


def test_a_mosque_s_city_is_found_in_its_own_time_zone():
    place = day.place_for("Mississauga, ON", "America/Toronto")
    assert place is not None and place.source == "city" and place.name == "Mississauga"
    assert 43 < place.latitude < 44 and -80 < place.longitude < -79
    # The same name in another zone is not taken: Edmonton, Alberta, not Edmonton, London.
    assert day.place_for("Edmonton", "America/Edmonton").longitude < -100
    assert day.place_for("edmonton", "Europe/London").longitude > -1
    # A city typed in Arabic script is found by GeoNames' own other names.
    assert day.place_for("لاہور", "Asia/Karachi").name == "Lahore"


def test_without_a_known_city_the_time_zone_s_own_point_is_used():
    place = day.place_for("Somewhere Small", "America/Edmonton")
    assert place is not None and place.source == "zone" and place.name == "Edmonton"
    assert round(place.latitude, 1) == 53.5 and round(place.longitude, 1) == -113.5
    assert place.country == "CA"
    assert day.place_for("", "") is None
    assert day.place_for("", "UTC") is None


def test_the_zone_list_comes_from_the_time_zone_database():
    zones = day.zones()
    assert len(zones) > 300
    assert zones["Asia/Karachi"][2] == "PK"


def test_the_zone_list_is_served_for_pages_without_a_mosque(client):
    response = client.get("/day/zones.json")
    assert response.status_code == 200
    zones = response.get_json()
    assert zones["America/Edmonton"][2] == "CA"
    assert response.cache_control.max_age == 86400


def test_the_places_file_is_built_not_written(client):
    built = (ROOT / "data" / "places" / "cities.json").read_text(encoding="utf-8")
    assert '"America/Edmonton":[["Calgary",' in built and '["Edmonton",53.55,-113.469,' in built
    assert (ROOT / "scripts" / "build_places.py").is_file()


# -- The panel on the pages ---------------------------------------------------------


def test_every_reader_page_offers_the_panel_with_the_mosque_s_place(client, session):
    h.make_mosque(session, city="Calgary", timezone="America/Edmonton")
    h.seed_night_one(session, extras=True)
    page = client.get("/m/test/tonight").get_data(as_text=True)
    assert page.count("data-day-menu") == 1
    assert 'data-source="city"' in page and 'data-place="Calgary"' in page and 'data-country="CA"' in page
    # Hidden until the script shows it: without scripts the page keeps the night look.
    assert re.search(r'<div class="day-tools" data-day-menu hidden', page)
    # The look is chosen before anything is drawn, and the files load after the page's own.
    head = page.split("</head>")[0]
    assert "tp-look" in head and head.index("css/motion.css") < head.index("css/day.css")
    assert page.index("vendor/adhan/adhan.umd.min.js") < page.index("js/day.js")
    for name in ("fajr", "sunrise", "dhuhr", "asr", "maghrib", "isha"):
        assert f'data-prayer="{name}"' in page


def test_the_sun_is_the_switch_and_the_prayer_times_have_a_button_of_their_own(client, session):
    """Qasim, 13 Dec 2026: "why is the prayer time tucked into the light and dark mode? give it
    different tabs." Two buttons side by side: the sun, which is light mode's switch, and the
    prayer times, which open their panel. The switch is not inside the panel."""
    h.make_mosque(session)
    h.seed_night_one(session, extras=True)
    page = client.get("/m/test/tonight").get_data(as_text=True)
    tools = page.split('<div class="day-tools" data-day-menu', 1)[1]
    switch = re.search(r'<button type="button" class="day-button day-toggle" role="switch" aria-checked="false" '
                       r'data-day-switch aria-describedby="day-state">', tools)
    assert switch is not None
    times = tools.split('<details class="day-menu" id="day-times" data-prayer-menu>', 1)
    assert len(times) == 2 and switch.start() < len(times[0])
    panel = times[1].split("</details>\n</div>", 1)[0]
    assert "data-day-switch" not in panel and "day-switch" not in panel
    assert '<summary class="day-button day-button--times" title="Prayer times">' in panel
    assert '<span class="visually-hidden">Prayer times</span>' in panel
    assert panel.count("data-prayer=") == 6
    # What light mode will do next is said to a screen reader beside the sun, not in the panel,
    # and never shown (Qasim: "when i swap between the dark and light mode there should be no
    # text that shows"): no tooltip on the switch, and no script shows the line.
    assert '<p class="day-tip" id="day-state" data-day-state aria-live="polite">' in times[0]
    assert "Light mode</span>" in times[0]
    script = (ROOT / "app/static/js/day.js").read_text(encoding="utf-8")
    assert "is-telling" not in script
    assert h.a11y_problems(page) == []


def test_the_script_opens_the_times_from_elsewhere_on_the_page():
    js = JS.read_text(encoding="utf-8")
    assert "querySelectorAll('[data-open-times]')" in js and "times.open = true" in js
    # A tap on such a button is not taken for a tap outside the panel, which would close it.
    assert "closest('[data-open-times]')" in js
    # Light mode still works out Maghrib and sunrise when the panel is never opened.
    assert "menus.forEach(wire);\n  wireOpeners();\n  decide(false);" in js


@pytest.mark.parametrize("language", ["en", "ar", "ur"])
def test_the_panel_speaks_the_page_s_language(client, session, language):
    h.make_mosque(session)
    h.seed_night_one(session, extras=True)
    page = client.get(f"/m/test/tonight?lang={language}").get_data(as_text=True)
    strings = day_strings.STRINGS[language]
    assert strings["day_light"] in page and strings["day_times_label"] in page
    assert strings["day_maghrib"] in page
    assert f'data-s-until="{strings["day_state_until"]}"' in page


def test_the_home_page_offers_it_without_a_place(client):
    page = client.get("/").get_data(as_text=True)
    assert page.count("data-day-menu") == 1
    assert "data-lat=" not in page
    assert 'data-zones="/day/zones.json"' in page


def test_print_poster_and_prep_keep_their_own_colours(client, session):
    mosque = make_lead_mosque(session, night=3)
    sign_in(client, mosque.slug)
    for path in (f"/m/{mosque.slug}/poster", f"/m/{mosque.slug}/prep"):
        response = client.get(path)
        assert response.status_code == 200, path
        page = response.get_data(as_text=True)
        assert "css/day.css" not in page and "tp-look" not in page and "data-day-menu" not in page, path


# -- The rules the stylesheet keeps -------------------------------------------------


def test_everything_that_moves_is_for_readers_who_have_not_asked_for_less():
    css = without_comments(CSS.read_text(encoding="utf-8"))
    assert css.count(NO_PREFERENCE) == 1
    before = css[: css.index(NO_PREFERENCE)]
    block, after = block_after(css, NO_PREFERENCE)
    assert "animation" not in before and "transition" not in before and "@keyframes" not in before
    assert "animation" in block
    frames = after.split("@media print")[0]
    assert "animation" not in frames and "transition" not in frames
    moved = set(re.findall(r"([a-z-]+)\s*:", re.sub(r"@keyframes\s+[a-z-]+", "", frames)))
    assert moved <= {"opacity", "transform"}, moved
    named = set(re.findall(r"animation(?:-name)?:\s*([a-z][a-z-]*)", block))
    defined = set(re.findall(r"@keyframes\s+([a-z-]+)", frames))
    assert named <= defined, named - defined


def test_the_calm_rule_is_never_overruled():
    css = without_comments(CSS.read_text(encoding="utf-8"))
    for declared in re.findall(r"([a-z-]+)\s*:[^;{}]*!important", css):
        assert declared == "display", declared


def test_the_day_palette_is_for_the_screen_only():
    css = without_comments(CSS.read_text(encoding="utf-8"))
    palette = css.index('html[data-look="day"] {')
    assert css.rfind("@media screen {", 0, palette) > css.rfind("}", 0, css.rfind("@media screen {", 0, palette))


def test_the_art_s_own_files_are_untouched():
    # The Shamsa is painted over by colour in day.css, never edited.
    assert "art-shamsa" in CSS.read_text(encoding="utf-8")
    assert not (APP / "static" / "img" / "art" / "day").exists()


# -- The script and the library ------------------------------------------------------


def test_the_library_is_the_published_file():
    digest = hashlib.sha256((VENDOR / "adhan.umd.min.js").read_bytes()).hexdigest()
    assert digest == "dbfd096b64c96f67e6276b97eeda3d970bd27e60621b1fd4efb7ffb6f71006e4"
    assert "MIT" in (VENDOR / "LICENSE").read_text(encoding="utf-8")
    assert digest in (VENDOR / "README.md").read_text(encoding="utf-8")


def test_the_script_sends_nothing_about_the_reader_s_place():
    js = JS.read_text(encoding="utf-8")
    # One request only: the list of time zones, asked for without the reader's place.
    assert js.count("fetch(") == 1 and "data-zones" in js
    assert "XMLHttpRequest" not in js and "sendBeacon" not in js
    # The phone's location is rounded before it is kept.
    assert "Math.round(x * 100) / 100" in js


def test_the_first_script_and_day_js_agree_on_what_they_keep():
    base = BASE.read_text(encoding="utf-8")
    js = JS.read_text(encoding="utf-8")
    for key in ("tp-look", "tp-look-since", "tp-look-nights"):
        assert f"'{key}'" in base and f"'{key}'" in js


def test_the_panel_carries_no_credit_line():
    # Credits live on /credits only (the final-build thread credits adhan and GeoNames there).
    assert "geonames" not in (APP / "templates" / "_day.html").read_text(encoding="utf-8").lower()
    readme = " ".join((ROOT / "data" / "places" / "README.md").read_text(encoding="utf-8").split())
    assert "Creative Commons Attribution 4.0 License" in readme
