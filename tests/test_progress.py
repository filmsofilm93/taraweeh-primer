"""The progress page (``/m/<slug>/progress``): how far a mosque's khatm has come.

No scripture here: the page shows no verse text, and the surah names come
from the saved API responses in tests/fixtures (``helpers_reader.add_chapters``).
Every count is checked against ``quran_meta``, never against a typed number.
"""

from __future__ import annotations

import html as html_lib
import re
from datetime import timedelta
from pathlib import Path

import pytest

import helpers_reader as h
from app import db, progress, schedule
from app.i18n import t
from app.models import Mosque, Primer
from app.quran_meta import QUARTER_COUNT, get_meta
from app.routes.lead import RESERVED_SLUGS
from app.strings import progress as progress_strings
from app.viewmodel import format_date
from helpers_lead import make_mosque as make_lead_mosque
from helpers_lead import sign_in

META = get_meta()
STATIC = Path(__file__).resolve().parent.parent / "app" / "static"


@pytest.fixture(autouse=True)
def _simple_find(monkeypatch):
    h.use_simple_find(monkeypatch)


def get(client, path: str, **kwargs):
    response = client.get(path, **kwargs)
    return response, html_lib.unescape(response.get_data(as_text=True))


def real_mosque(session, slug: str = "real", *, night: int, **fields) -> Mosque:
    """A real (not demo) mosque for which tonight is night ``night`` by its own clock.

    A night of 0 or less is before the first night; one past the plan is after the khatm.
    """
    mosque = h.make_mosque(session, slug, fixed_night=None, **fields)
    mosque.first_night = schedule.taraweeh_date(mosque) - timedelta(days=night - 1)
    session.commit()
    return mosque


def demo_mosque(session) -> Mosque:
    return h.make_mosque(session, "demo", name="Demo Masjid", fixed_night=8)


def tonight_of(mosque: Mosque) -> schedule.Schedule:
    now = schedule.get_schedule(db.session, mosque)
    db.session.commit()
    return now


def main_of(text: str) -> str:
    """The page's <main>: what the screen shows, without the header and footer."""
    return re.search(r"<main\b.*?</main>", text, flags=re.DOTALL).group(0)


def number(value: int, language: str = "en") -> str:
    return f"{value:,}" if language == "en" else str(value)


# -- who can open it ---------------------------------------------------------------


def test_a_real_mosque_the_demo_and_an_unknown_mosque(client, session):
    real_mosque(session, night=4)
    demo_mosque(session)
    assert client.get("/m/real/progress").status_code == 200
    assert client.get("/m/demo/progress").status_code == 200
    assert client.get("/m/REAL/progress").status_code == 200  # the slug is found as the reader's pages find it
    response, text = get(client, "/m/nowhere/progress")
    assert response.status_code == 404
    assert t("en", "reader_not_found_heading") in text  # the app's own page for an unknown mosque


def test_opening_the_page_starts_no_writing_and_is_never_cached(client, session):
    real_mosque(session, night=4)
    demo_mosque(session)
    for path in ("/m/real/progress", "/m/demo/progress"):
        response = client.get(path)
        assert response.status_code == 200
        assert response.headers["Cache-Control"] == "no-cache"
    session.expire_all()
    assert session.query(Primer).count() == 0


def test_progress_and_picture_are_never_a_mosques_address():
    assert {"progress", "picture"} <= RESERVED_SLUGS


# -- the three states --------------------------------------------------------------


def test_before_the_first_night_it_says_when_taraweeh_starts_and_shows_no_range(client, session):
    mosque = real_mosque(session, "soon", night=-8)
    h.add_chapters(session)
    response, text = get(client, "/m/soon/progress")
    assert response.status_code == 200
    screen = main_of(text)
    assert 'data-state="before"' in screen
    assert t("en", "progress_before_heading", date=format_date(mosque.first_night, "en")) in screen
    last = mosque.first_night + timedelta(days=29)
    assert t("en", "progress_khatm_due_date", n=30, date=format_date(last, "en")) in screen
    # Night 1 has not been reached: its range is not on the page.
    first = h.NIGHT_1
    assert first[1] not in text and "1:1" not in screen
    assert t("en", "progress_tonight") not in screen
    assert "progress-percent" not in screen  # nothing is recited yet: no percentage


def test_each_night_shows_tonight_its_juz_and_the_honest_percentage(client, session):
    mosque = real_mosque(session, night=2)
    h.add_chapters(session)
    now = tonight_of(mosque)
    assert now.state == schedule.ACTIVE and now.tonight == 2
    assert progress.build_progress(db.session, mosque, now, "en").counts  # the view, built as the route builds it
    night = now.night(2)
    response, text = get(client, "/m/real/progress")
    screen = main_of(text)
    assert 'data-state="active"' in screen
    assert t("en", "progress_night_of", n=2, total=30) in screen
    assert t("en", "reader_juz_one", n=2, total=30) in screen
    after = round(100 * META.quarters_done(night.to_key) / QUARTER_COUNT)
    before = round(100 * META.quarters_done(META.prev_key(night.from_key)) / QUARTER_COUNT)
    assert f"{after}%" in screen
    # During the day tonight is not recited yet: the large number says "once tonight is recited".
    assert t("en", "progress_percent_after") in screen
    assert t("en", "progress_percent_before", percent=f"<bdi>{before}%</bdi>") in screen
    assert night.from_key in screen and night.to_key in screen
    # By surah name (from the saved API response) and verse number, never by verse text.
    names = {c["id"]: c["name_simple"] for c in h.fixture_json("qf/chapters_en.json")["chapters"]}
    assert names[META.parse(night.from_key)[0]] in screen
    assert names[META.parse(night.to_key)[0]] in screen


@pytest.mark.parametrize("language", ["en", "ar", "ur"])
def test_after_the_last_night_it_says_khatm_complete(client, session, language):
    real_mosque(session, "done", night=46)
    response, text = get(client, f"/m/done/progress?lang={language}")
    assert response.status_code == 200
    screen = main_of(text)
    assert 'data-state="complete"' in screen
    assert t(language, "reader_complete_heading") in screen
    assert t(language, "progress_complete_note") in screen
    assert "100%" in screen
    assert number(META.total_verses, language) in screen
    assert t(language, "progress_surahs_of", total=len(META.verse_counts)) in screen
    assert 'href="/m/done/nights"' in text


def test_the_last_night_says_the_khatm_is_tonight(client, session):
    real_mosque(session, "last", night=30)
    _, text = get(client, "/m/last/progress")
    screen = main_of(text)
    assert t("en", "progress_night_of", n=30, total=30) in screen
    assert t("en", "progress_khatm_tonight") in screen


# -- the counts --------------------------------------------------------------------


def test_the_counts_for_the_demos_night_eight_come_from_quran_meta(client, session):
    mosque = demo_mosque(session)
    now = tonight_of(mosque)
    assert now.tonight == 8
    night = now.night(8)
    chapter, verse = META.parse(night.to_key)
    surahs = chapter if verse == META.verse_counts[chapter - 1] else chapter - 1
    juz = META.juz_of(night.to_key) if META.quarter_end(META.quarter_of(night.to_key)) == night.to_key else None
    assert juz == 8  # the one-juz plan: night 8 ends juz 8

    view = progress.build_progress(db.session, mosque, now, "en")
    counts = {count.name: (count.value, count.total) for count in view.counts}
    assert counts == {
        "juz": (8, 30),
        "surahs": (surahs, len(META.verse_counts)),
        "verses": (META.index(night.to_key), META.total_verses),
    }
    assert view.khatm_date == ""  # the demo's night is fixed: it has no dates

    _, text = get(client, "/m/demo/progress")
    screen = main_of(text)
    assert number(META.index(night.to_key)) in screen
    assert t("en", "progress_verses_of", total=number(META.total_verses)) in screen
    assert t("en", "progress_surahs_of", total=len(META.verse_counts)) in screen
    assert t("en", "progress_juz_of", total=30) in screen
    assert t("en", "progress_khatm_due", n=30) in screen


def test_a_surah_is_counted_only_once_its_last_verse_is_recited():
    last_of_two = f"2:{META.verse_counts[1]}"
    assert progress.surahs_completed(META, "1:1") == 0
    assert progress.surahs_completed(META, f"1:{META.verse_counts[0]}") == 1
    assert progress.surahs_completed(META, META.prev_key(last_of_two)) == 1
    assert progress.surahs_completed(META, last_of_two) == 2
    assert progress.surahs_completed(META, META.last_key) == len(META.verse_counts)


def test_no_later_night_is_on_the_page(client, session):
    mosque = real_mosque(session, night=4)
    h.add_chapters(session)
    now = tonight_of(mosque)
    _, text = get(client, "/m/real/progress")
    for later in now.nights[now.tonight :]:
        assert later.from_key not in text, later.number
        assert later.to_key not in text, later.number


# -- languages, direction and the links -------------------------------------------


@pytest.mark.parametrize(("language", "direction"), [("en", "ltr"), ("ar", "rtl"), ("ur", "rtl")])
def test_every_language_and_its_direction(client, session, language, direction):
    mosque = real_mosque(session, night=2)
    h.add_chapters(session)
    response, text = get(client, f"/m/real/progress?lang={language}")
    assert response.status_code == 200
    assert f'<html lang="{language}" dir="{direction}">' in text
    screen = main_of(text)
    assert t(language, "progress_night_of", n=2, total=30) in screen
    assert t(language, "progress_percent_after") in screen
    assert t(language, "progress_counts_heading") in screen
    if language != "en":
        # The surah's name is Arabic on these pages, and marked as Arabic.
        assert re.search(r'<span class="progress-ref-name" lang="ar" dir="rtl" translate="no">', screen)
    # The language menu keeps the reader on this page.
    assert 'href="/m/real/progress?lang=en"' in text
    assert response.headers.get("Set-Cookie", "").startswith("lang=")
    assert mosque.name in text


def test_every_key_is_in_all_three_languages():
    keys = set(progress_strings.STRINGS["en"])
    assert keys
    for language in ("ar", "ur"):
        assert set(progress_strings.STRINGS[language]) == keys


def test_the_nights_page_links_to_the_progress_page(client, session):
    real_mosque(session, night=4)
    for language in ("en", "ar", "ur"):
        _, text = get(client, f"/m/real/nights?lang={language}")
        assert 'href="/m/real/progress"' in text
        assert t(language, "progress_link") in text


def test_the_lead_edit_page_links_to_the_progress_page(client, session):
    make_lead_mosque(session, night=3)
    sign_in(client, "test-masjid")
    _, text = get(client, "/m/test-masjid/edit")
    assert 'href="/m/test-masjid/progress"' in text
    assert t("en", "progress_link") in text


# -- a screen left on --------------------------------------------------------------


def test_a_screen_left_on_asks_again_every_ten_minutes(client, session):
    demo_mosque(session)
    _, text = get(client, "/m/demo/progress")
    head = text.split("</head>")[0]
    assert '<noscript><meta http-equiv="refresh" content="600"></noscript>' in head
    assert 'data-refresh="600"' in text and "data-version=" in text
    assert "js/progress.js" in text and "css/progress.css" in text


def test_the_full_screen_button_waits_for_the_script_and_every_call_is_caught():
    script = (STATIC / "js" / "progress.js").read_text(encoding="utf-8")
    for needed in ("requestFullscreen", "wakeLock", ".catch(", "button.hidden = false", "data-version"):
        assert needed in script, needed


def test_the_full_screen_button_is_hidden_without_scripts(client, session):
    demo_mosque(session)
    _, text = get(client, "/m/demo/progress")
    button = re.search(r"<button[^>]*data-fullscreen[^>]*>", text, flags=re.DOTALL).group(0)
    assert " hidden" in button


def test_the_stylesheet_moves_nothing():
    css = re.sub(r"/\*.*?\*/", "", (STATIC / "css" / "progress.css").read_text(encoding="utf-8"), flags=re.DOTALL)
    assert "animation" not in css and "transition" not in css
    assert "@media print" in css and "forced-colors" in css


@pytest.mark.parametrize("night", [-8, 2, 46])
@pytest.mark.parametrize("language", ["en", "ar", "ur"])
def test_every_state_in_every_language_passes_the_checks_that_need_no_browser(client, session, night, language):
    real_mosque(session, night=night)
    h.add_chapters(session)
    response = client.get(f"/m/real/progress?lang={language}")
    assert response.status_code == 200
    assert h.a11y_problems(response.get_data(as_text=True)) == []
