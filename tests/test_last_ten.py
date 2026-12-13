"""The last ten nights glow (Qasim, 13 Dec 2026: "the last 10 days should be
glowing and have extra emphasis on them").

Nights 21 to 30 carry ``is-last-ten`` wherever a night is shown (its page, the
Ramadan plan, the lanterns, the past nights, the tracker); the odd ones also
``is-last-ten-odd`` or ``is-odd``. The light itself is plain CSS (reader.css,
plan.css, lanterns.css) plus warmer colours for the Shamsa in motion.css. As the
brief asks, no night is ever named Laylat al-Qadr.
"""

from __future__ import annotations

import html as html_lib
import re

import pytest

import helpers_reader as h
from app import moon
from app.i18n import t
from app.models import Mosque
from app.strings import plan as plan_strings
from app.strings import reader as reader_strings


@pytest.fixture(autouse=True)
def _simple_find(monkeypatch):
    h.use_simple_find(monkeypatch)


def read(client, path: str) -> str:
    response = client.get(path)
    assert response.status_code == 200, path
    return html_lib.unescape(response.get_data(as_text=True))


def body_class(text: str) -> set[str]:
    return set(re.search(r'<body class="([^"]*)"', text)[1].split())


def tonight_with_primer(session, slug: str, night: int) -> None:
    h.make_mosque(session, slug, fixed_night=night)
    nights = h.make_schedule(session.query(Mosque).filter_by(slug=slug).one(), night).nights
    this = nights[night - 1]
    h.add_primer(
        session,
        {"range": {"from": this.from_key, "to": this.to_key}, "summary": f"[night {night}]"},
        span=(this.from_key, this.to_key),
    )


def test_the_last_ten_are_nights_21_to_30():
    assert [n for n in range(0, 33) if moon.is_last_ten(n)] == list(range(21, 31))
    assert not moon.is_last_ten(None)
    assert [n for n in range(21, 31) if moon.is_last_ten_odd(n)] == [21, 23, 25, 27, 29]


def test_a_night_in_the_last_ten_glows_and_says_so_and_an_odd_one_more(client, session):
    h.add_chapters(session)
    for slug, night in (("early", 20), ("even", 24), ("odd", 27)):
        tonight_with_primer(session, slug, night)
    early, even, odd = (read(client, f"/m/{slug}/tonight") for slug in ("early", "even", "odd"))
    assert "is-last-ten" not in body_class(early)
    assert t("en", "reader_last_ten_nights") not in early and t("en", "reader_last_ten") not in early
    assert {"is-last-ten"} <= body_class(even) and "is-last-ten-odd" not in body_class(even)
    assert 'class="pill pill--gold pill--last-ten"' in even and t("en", "reader_last_ten_nights") in even
    assert {"is-last-ten", "is-last-ten-odd"} <= body_class(odd)
    assert t("en", "reader_last_ten") in odd and t("en", "reader_last_ten_nights") not in odd
    for text in (early, even, odd):
        assert "Qadr" not in text


def test_a_night_still_being_written_glows_too(client, session):
    h.make_mosque(session, "wait", fixed_night=25)
    h.add_chapters(session)
    text = read(client, "/m/wait/tonight")
    assert {"is-last-ten", "is-last-ten-odd"} <= body_class(text)


def test_the_plan_the_lanterns_and_the_tracker_mark_the_last_ten(client, session):
    h.make_mosque(session, "late", fixed_night=23)
    h.add_chapters(session)
    plan = read(client, "/m/late/plan")
    row = lambda n: re.search(rf'<li class="([^"]*)" id="night-{n}"', plan)[1].split()  # noqa: E731
    assert "is-last-ten" not in row(20)
    assert {"is-last-ten", "is-odd"} <= set(row(21)) and {"is-last-ten"} <= set(row(22)) and "is-odd" not in row(22)
    assert plan.count('class="plan-tag plan-tag--last-ten"') == 1  # night 21 says where they begin
    assert plan.count('class="plan-tag plan-tag--odd"') == 5
    nights = read(client, "/m/late/nights")
    lantern = lambda n: re.search(rf'<li class="([^"]*)" data-lantern="{n}"', nights)[1].split()  # noqa: E731
    assert "is-last-ten" not in lantern(20) and {"is-last-ten", "is-odd"} <= set(lantern(21))
    assert '<li class="is-last-ten is-odd">' in nights and '<li class="is-last-ten">' in nights  # past nights 21, 22
    tracker = read(client, "/m/late/progress")
    assert {"is-last-ten", "is-last-ten-odd"} <= body_class(tracker)
    assert t("en", "reader_last_ten") in tracker


def test_every_language_names_the_last_ten_and_none_names_laylat_al_qadr():
    for language in ("en", "ar", "ur"):
        assert reader_strings.STRINGS[language]["reader_last_ten_nights"]
        assert plan_strings.STRINGS[language]["plan_odd_night_tag"]
    for module in (reader_strings, plan_strings):
        for strings in module.STRINGS.values():
            for value in strings.values():
                assert "Qadr" not in value and "القدر" not in value


def test_the_glow_never_moves_and_stays_off_the_day_sky():
    css = open("app/static/css/reader.css", encoding="utf-8").read()
    section = css[css.index("/* -- The last ten nights"):css.index("/* -- Urdu")]
    assert "animation" not in section and "transition" not in section
    assert 'html[data-look="day"] .is-last-ten .sky::after { content: none; }' in section
    motion = open("app/static/css/motion.css", encoding="utf-8").read()
    block = motion[motion.index(".is-last-ten .shamsa-glow"):motion.index("@keyframes")]
    assert "animation" not in block.split("}")[0]
