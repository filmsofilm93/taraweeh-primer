"""The lanterns: the plan's nights as a row that lights up on the reader's own device.

The row is drawn by the server (one lantern per night of the mosque's plan, a
link for each night the reader can open) and hidden until ``lanterns.js``
shows it; which nights are lit lives only in the reader's browser. There is no
browser here: the script and the stylesheet are read as text, the pages as the
server sends them. Every verse and model string is a placeholder.
"""

from __future__ import annotations

import html as html_lib
import re
from datetime import date, timedelta
from html.parser import HTMLParser
from pathlib import Path

import pytest

import helpers_reader as h
from app import db, schedule, viewmodel
from app.i18n import t
from app.nights import compute_nights
from app.strings import lanterns as lantern_strings

APP = Path(__file__).resolve().parent.parent / "app"
SCRIPT = (APP / "static" / "js" / "lanterns.js").read_text(encoding="utf-8")
STYLES = (APP / "static" / "css" / "lanterns.css").read_text(encoding="utf-8")
LANGUAGES = ("en", "ar", "ur")


@pytest.fixture(autouse=True)
def _simple_find(monkeypatch):
    """These tests are about pages, not about how the generation queue finds a primer."""
    h.use_simple_find(monkeypatch)


# -- small tools ---------------------------------------------------------------


#: The elements of the row that always have a closing tag (its drawing's own shapes close themselves).
_CLOSED = {"div", "svg", "defs", "radialgradient", "symbol", "p", "ol", "li", "a", "span"}


class _Row(HTMLParser):
    """The lantern row of a page: its own attributes and, per lantern, its link and names."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.row: dict | None = None
        self.lanterns: list[dict] = []
        self.inside = 0  # depth inside the row
        self.text_into: str | None = None
        self.in_share_card = False
        self.row_in_share_card = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = (attrs.get("class") or "").split()
        if tag == "section" and "card--share" in classes:
            self.in_share_card = True
        if "data-lanterns" in attrs:
            self.row = attrs
            self.row_in_share_card = self.in_share_card
            self.inside = 1
            return
        if not self.inside:
            return
        if tag in _CLOSED:
            self.inside += 1
        if tag == "li" and "data-lantern" in attrs:
            self.lanterns.append(
                {"number": int(attrs["data-lantern"]), "classes": classes, "href": None, "current": None, "names": {}}
            )
        if "lantern-mark" in classes and self.lanterns:
            self.lanterns[-1]["tag"] = tag
            self.lanterns[-1]["href"] = attrs.get("href")
            self.lanterns[-1]["current"] = attrs.get("aria-current")
        if tag == "span" and self.lanterns and ("lantern-read" in classes or "lantern-unread" in classes):
            self.text_into = "read" if "lantern-read" in classes else "unread"

    def handle_endtag(self, tag):
        if self.inside and tag in _CLOSED:
            self.inside -= 1
        self.text_into = None

    def handle_data(self, data):
        if self.text_into and data.strip():
            names = self.lanterns[-1]["names"]
            names[self.text_into] = names.get(self.text_into, "") + data.strip()


def lantern_row(text: str) -> _Row:
    parser = _Row()
    parser.feed(text)
    assert parser.row is not None, "no lantern row on the page"
    return parser


def get(client, path: str) -> str:
    response = client.get(path)
    assert response.status_code == 200, path
    return response.get_data(as_text=True)


def real_mosque(session, slug: str = "real", *, days_ago: int, **fields):
    """A mosque that is not the demo, whose first night was ``days_ago`` days ago."""
    return h.make_mosque(session, slug, fixed_night=None, first_night=date.today() - timedelta(days=days_ago), **fields)


def seed_all_languages(session) -> None:
    """Night 1 in English and Urdu as the pipeline makes them, and an Arabic primer of the same shape."""
    h.seed_night_one(session, languages=("en", "ur"))
    arabic = h.full_content("ar")
    h.add_primer(session, arabic, language="ar")


# -- the row on a night's Share card ------------------------------------------------


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_share_card_carries_a_lantern_for_every_night_of_the_plan(client, session, language):
    h.make_mosque(session)  # the demo-like test mosque: a 30-night plan, fixed on night 1
    seed_all_languages(session)
    text = get(client, f"/m/test/night/1?lang={language}")
    row = lantern_row(text)
    assert row.row_in_share_card
    assert [lantern["number"] for lantern in row.lanterns] == list(range(1, 31))
    assert row.row["data-total"] == "30"
    assert row.row["data-night"] == "1"  # the night this page shows: reaching its Share card lights it
    assert row.row["data-mosque"] == "test"
    # Each lantern's two names: the stylesheet shows the true one.
    labels = [viewmodel.night_label(n, language) for n in range(1, 31)]
    first = row.lanterns[0]
    assert first["names"]["read"] == t(language, "lanterns_tonight_read", night=labels[0])
    assert first["names"]["unread"] == t(language, "lanterns_tonight_unread", night=labels[0])
    third = row.lanterns[2]
    assert third["names"]["read"] == t(language, "lanterns_read", night=labels[2])
    assert third["names"]["unread"] == t(language, "lanterns_unread", night=labels[2])
    # The page's direction is the language's: the row follows it.
    assert f'<html lang="{language}" dir="{"ltr" if language == "en" else "rtl"}"' in text
    assert h.a11y_problems(text) == []


def test_tonight_is_marked_and_the_page_night_is_known(client, session):
    h.make_mosque(session)
    seed_all_languages(session)
    row = lantern_row(get(client, "/m/test/night/1"))
    marked = [lantern for lantern in row.lanterns if lantern["current"]]
    assert [(lantern["number"], lantern["current"]) for lantern in marked] == [(1, "date")]
    assert "is-tonight" in row.lanterns[0]["classes"] and "is-here" in row.lanterns[0]["classes"]
    assert all("is-tonight" not in lantern["classes"] for lantern in row.lanterns[1:])
    # Nothing is lit by the server: only the reader's browser knows.
    assert all("is-lit" not in lantern["classes"] for lantern in row.lanterns)


def test_the_demo_opens_every_night_so_every_lantern_is_a_link(client, session):
    h.make_mosque(session)
    seed_all_languages(session)
    row = lantern_row(get(client, "/m/test/night/1"))
    assert [lantern["href"] for lantern in row.lanterns] == [f"/m/test/night/{n}#card-1" for n in range(1, 31)]


# -- the row on the nights page ----------------------------------------------------------


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("preset", ["juz", "finish27", "finish29"])
def test_the_nights_page_counts_the_plans_own_nights(client, session, language, preset):
    real_mosque(session, days_ago=3, preset=preset)
    h.add_chapters(session)
    text = get(client, f"/m/real/nights?lang={language}")
    row = lantern_row(text)
    expected = len(compute_nights(preset))
    assert expected == {"juz": 30, "finish27": 27, "finish29": 29}[preset]
    assert [lantern["number"] for lantern in row.lanterns] == list(range(1, expected + 1))
    assert row.row["data-total"] == str(expected)
    assert "data-night" not in row.row  # no night is read on this page: nothing lights here
    assert not row.row_in_share_card
    # Two strings, half the plan on each.
    assert f"--lanterns-per-row: {(expected + 1) // 2}" in row.row["style"]
    assert t(language, "lanterns_count_many", n="{n}", total=expected) == row.row["data-count-many"]
    assert h.a11y_problems(text) == []


def test_only_the_nights_a_reader_can_open_are_links(client, session):
    mosque = real_mosque(session, days_ago=4)  # tonight is night 4 or 5, by the time of day
    h.add_chapters(session)
    tonight = schedule.get_schedule(db.session, mosque).tonight
    db.session.commit()
    assert tonight in (4, 5)
    row = lantern_row(get(client, "/m/real/nights"))
    links = {lantern["number"]: lantern["href"] for lantern in row.lanterns}
    assert [links[n] for n in range(1, tonight + 1)] == [f"/m/real/night/{n}#card-1" for n in range(1, tonight + 1)]
    assert all(links[n] is None for n in range(tonight + 1, 31))
    assert {lantern["tag"] for lantern in row.lanterns if lantern["href"] is None} == {"span"}
    # Tonight is marked; the server's links are the routes' own: a later night is a 404.
    assert [lantern["number"] for lantern in row.lanterns if lantern["current"] == "date"] == [tonight]
    assert client.get(f"/m/real/night/{tonight + 1}").status_code == 404


def test_before_the_first_night_no_lantern_opens(client, session):
    real_mosque(session, days_ago=-5)
    h.add_chapters(session)
    row = lantern_row(get(client, "/m/real/nights"))
    assert len(row.lanterns) == 30
    assert all(lantern["href"] is None for lantern in row.lanterns)
    assert all(lantern["current"] is None for lantern in row.lanterns)


def test_the_view_model_names_every_night_and_what_opens():
    class Plan:
        is_demo = False

    nights = tuple(compute_nights("finish27"))
    for state, tonight, opens, marked in (
        (schedule.ACTIVE, 6, 6, 6),
        (schedule.BEFORE, 0, 0, None),
        (schedule.COMPLETE, 28, 27, None),
    ):
        plan = schedule.Schedule(mosque_id=1, tonight=tonight, state=state, nights=nights)
        view = viewmodel.lanterns_view(Plan(), plan, "ur", current=None)
        assert len(view.nights) == 27
        assert [n.number for n in view.nights if n.opens] == list(range(1, opens + 1))
        assert view.tonight == marked
        assert view.nights[0].label == viewmodel.night_label(1, "ur")


# -- without scripts, without storage ----------------------------------------------------


def test_the_row_is_hidden_until_the_script_shows_it(client, session):
    h.make_mosque(session)
    seed_all_languages(session)
    for path in ("/m/test/night/1", "/m/test/nights"):
        row = lantern_row(get(client, path))
        assert "hidden" in row.row
    assert ".lanterns[hidden] { display: none; }" in STYLES
    assert "row.hidden = false" in SCRIPT
    # Both pages load the script and the stylesheet.
    for path in ("/m/test/night/1", "/m/test/nights"):
        text = get(client, path)
        assert "/static/js/lanterns.js" in text and "/static/css/lanterns.css" in text


def test_the_script_keeps_one_key_per_mosque_from_the_row_and_wraps_every_storage_call():
    assert "getAttribute('data-mosque')" in SCRIPT
    assert "location" not in SCRIPT  # never from the page's address
    calls = re.findall(r"localStorage\.(\w+)\(", SCRIPT)
    assert calls and set(calls) <= {"getItem", "setItem", "removeItem"}
    # Every call to storage stands inside a try block.
    for found in re.finditer(r"localStorage\.\w+\(", SCRIPT):
        before = SCRIPT[: found.start()]
        assert before.rfind("try {") > before.rfind("}\n"), SCRIPT[found.start() - 80 : found.end()]
    assert "data-no-storage" in SCRIPT
    # Nothing is sent: no request of any kind.
    for word in ("fetch(", "XMLHttpRequest", "sendBeacon"):
        assert word not in SCRIPT


def test_the_share_card_is_reached_when_half_of_it_is_seen():
    assert "IntersectionObserver" in SCRIPT
    assert ".card--share" in SCRIPT
    assert "intersectionRatio >= 0.5" in SCRIPT


# -- the strings -------------------------------------------------------------------------


def test_every_key_in_all_three_languages():
    english = set(lantern_strings.STRINGS["en"])
    assert english
    for language in ("ar", "ur"):
        assert set(lantern_strings.STRINGS[language]) == english
        assert all(value.strip() for value in lantern_strings.STRINGS[language].values())
    for suffix in ("one", "two", "many"):
        assert f"lanterns_count_{suffix}" in english


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_line_for_two_is_chosen_for_two(client, session, language):
    h.make_mosque(session)
    seed_all_languages(session)
    row = lantern_row(get(client, f"/m/test/night/1?lang={language}")).row
    assert html_lib.unescape(row["data-count-two"]) == t(language, "lanterns_count_two", total=30)
    assert html_lib.unescape(row["data-count-one"]) == t(language, "lanterns_count_one", total=30)
    if language == "ar":  # Arabic puts the counted noun in the dual for 2
        assert t(language, "lanterns_count_two", total=30) != t(language, "lanterns_count_many", n=2, total=30)
    # The script picks it when the count is 2, as the templates do with 'two' if count == 2.
    picks = re.findall(r"count === (\d)\) line = row\.getAttribute\('data-count-(\w+)'\)", SCRIPT)
    assert picks == [("0", "none"), ("1", "one"), ("2", "two")]


# -- the drawing and its motion ----------------------------------------------------------


def test_one_drawing_used_by_every_lantern(client, session):
    h.make_mosque(session)
    seed_all_languages(session)
    text = get(client, "/m/test/night/1")
    assert text.count('<symbol id="lantern-body"') == 1
    assert text.count('href="#lantern-body"') == 30
    assert text.count('href="#lantern-flame"') == 30


def test_motion_only_for_readers_who_have_not_asked_for_less():
    css = re.sub(r"/\*.*?\*/", "", STYLES, flags=re.DOTALL)
    calm = css.split("@media (prefers-reduced-motion: no-preference)", 1)
    assert len(calm) == 2
    assert "animation" not in calm[0] and "@keyframes" not in calm[0]
    after = calm[1].split("@media (forced-colors: active)", 1)[0]
    for name, body in re.findall(r"@keyframes\s+([\w-]+)\s*\{(.*?\}\s*)\}", after, flags=re.DOTALL):
        for prop in re.findall(r"([a-z-]+)\s*:", body):
            assert prop in ("opacity", "transform"), (name, prop)
    assert "transition" not in css
