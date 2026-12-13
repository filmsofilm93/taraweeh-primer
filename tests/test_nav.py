"""Back and home on every page (Qasim, 13 Dec 2026: "add back buttons and a home
button to return to the menu").

Every reader page starts its top row with a Home button to the home menu, and
with a back button to the page it belongs to wherever that is not the menu
itself (``_macros.top_nav``). The lead's pages put a round home button beside
the app's name, everywhere but on the home page.
"""

from __future__ import annotations

import html as html_lib
import re
from datetime import date, timedelta

import pytest

import helpers_reader as h
from app.i18n import t
from app.strings import common

BACK = re.compile(r'<a class="tool nav-button nav-button--back" href="([^"]*)" aria-label="([^"]*)"')
HOME = '<a class="tool nav-button nav-button--home" href="/"'


@pytest.fixture(autouse=True)
def _simple_find(monkeypatch):
    h.use_simple_find(monkeypatch)


def read(client, path: str) -> str:
    response = client.get(path)
    assert response.status_code == 200, path
    return html_lib.unescape(response.get_data(as_text=True))


def back_of(text: str) -> tuple[str, str] | None:
    found = BACK.search(text)
    return (found[1], found[2]) if found else None


def nav_of(text: str) -> str:
    """The top row's <nav>: Home is in it, and it comes before the tools."""
    start = text.index('<nav class="top-nav"')
    nav = text[start:text.index("</nav>", start)]
    assert HOME in nav
    assert start < text.index('<div class="tools">')
    return nav


def test_tonight_has_home_and_no_back_because_it_belongs_to_the_menu(client, session):
    h.make_mosque(session)
    h.seed_night_one(session)
    text = read(client, "/m/test/tonight")
    nav_of(text)
    assert back_of(text) is None


def test_a_past_night_goes_back_to_the_past_nights(client, session):
    h.make_mosque(session, "real", fixed_night=None, first_night=date.today() - timedelta(days=3))
    h.seed_night_one(session)
    for language in ("en", "ar", "ur"):
        text = read(client, f"/m/real/night/1?lang={language}")
        nav_of(text)
        place = t(language, "reader_nights_heading")
        assert back_of(text) == ("/m/real/nights", t(language, "nav_back_to", place=place))
    nights = read(client, "/m/real/nights")
    nav_of(nights)
    assert back_of(nights)[0] == "/m/real/tonight"


def test_after_the_khatm_the_past_nights_are_tonight_and_have_home_alone(client, session):
    h.make_mosque(session, "done", fixed_night=None, first_night=date.today() - timedelta(days=45))
    h.add_chapters(session)
    text = read(client, "/m/done/tonight")
    nav_of(text)
    assert back_of(text) is None


@pytest.mark.parametrize("path", ["/m/test/plan", "/m/test/words", "/m/test/listen", "/m/test/recite", "/m/test/progress"])
def test_the_mosques_other_pages_go_back_to_its_tonight(client, session, path):
    h.make_mosque(session)
    h.seed_night_one(session)
    text = read(client, path)
    nav_of(text)
    assert back_of(text) == ("/m/test/tonight", t("en", "nav_back_to", place="Test Masjid"))


def test_pages_with_no_mosque_go_back_where_they_came_from_or_have_home_alone(client, session):
    h.seed_night_one(session)
    own_plan = read(client, "/plan")
    nav_of(own_plan)
    assert back_of(own_plan) is None  # the plan of one's own belongs to the menu
    own_words = read(client, "/words?from=2:1&to=2:20")
    assert back_of(own_words)[0] == "/plan"
    credits = read(client, "/credits?from=/m/test/words")
    nav_of(credits)
    assert back_of(credits) == ("/m/test/words", t("en", "nav_back"))
    assert back_of(read(client, "/credits")) is None


def test_a_missing_page_still_has_home(client, session):
    response = client.get("/m/nowhere/tonight")
    assert response.status_code == 404
    nav_of(html_lib.unescape(response.get_data(as_text=True)))


def test_the_buttons_are_named_in_every_language_and_the_name_holds_the_place():
    for language in ("en", "ar", "ur"):
        strings = common.STRINGS[language]
        assert strings["nav_home"] and strings["nav_back"] and strings["nav_label"]
        assert "{place}" in strings["nav_back_to"]


def test_the_back_arrow_turns_round_on_right_to_left_pages(client, session):
    h.make_mosque(session)
    h.seed_night_one(session)
    text = read(client, "/m/test/words?lang=ar")
    nav = nav_of(text)
    assert 'class="icon icon--flip"' in nav


def test_the_leads_pages_have_a_home_button_but_the_home_page_does_not(client, session):
    home = read(client, "/")
    assert "lead-brand--home" not in home and "lead-brand__moon" in home
    for path in ("/new", "/m/test/pin?next=/m/test/edit"):
        if path.startswith("/m/test"):
            h.make_mosque(session)
        text = read(client, path)
        assert '<a class="lead-brand lead-brand--home" href="/"' in text
        assert 'class="lead-brand__home"' in text


def test_on_a_phone_the_row_keeps_room_for_back_home_and_the_tools():
    css = open("app/static/css/reader.css", encoding="utf-8").read()
    # The back button's words show only on a wide screen; a phone keeps the arrow.
    assert ".nav-back-label { display: none; }" in css
    assert "@media (min-width: 40rem)" in css
    # With back shown, the quick language switch keeps its short mark on any phone.
    assert ".top-row:has(.nav-button--back) .tool--lang .tool-lang-name { display: none; }" in css
