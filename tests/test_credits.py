"""The Credits page (app/routes/credits.py) and its ways in.

Qasim, 13 Dec 2026: "put all the licenses and credits into one separate tab that
people can click somewhere in a menu, i don't want it to continuously show up
again and again". Every source and licence is on /credits, reached from the
language menu on every reader page and from the foot of the lead's pages, and
the pages themselves no longer repeat them.

No Quran text, hadith or tafsir is written here: the pages are seeded with the
placeholders of tests/helpers_reader.py.
"""

from __future__ import annotations

import html as html_lib
import re

import pytest

import helpers_reader as h
from app.i18n import t
from app.routes import credits
from app.sources import get_sources
from app.strings import credits as credit_strings

LANGUAGES = ("en", "ar", "ur")


@pytest.fixture(autouse=True)
def _simple_find(monkeypatch):
    h.use_simple_find(monkeypatch)


def page(client, path: str) -> tuple[str, str]:
    """The page's HTML as sent, and its text with entities decoded."""
    response = client.get(path)
    assert response.status_code == 200, path
    raw = response.get_data(as_text=True)
    return raw, html_lib.unescape(raw)


def plain(text: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", text).split())


def back_link(text: str) -> str:
    """Where the page's back button goes; the home menu when it has none (Home alone)."""
    found = re.search(r'<a class="tool nav-button nav-button--back" href="([^"]*)"', text)
    return found[1] if found else "/"


# -- the page ------------------------------------------------------------------------------


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_page_names_every_source_in_each_language(client, session, language):
    raw, text = page(client, f"/credits?lang={language}")
    assert f'<html lang="{language}" dir="{"ltr" if language == "en" else "rtl"}"' in text
    assert h.a11y_problems(raw) == []
    words = plain(text)
    assert t(language, "credits_title") in words
    for key in credit_strings.STRINGS["en"]:
        if key.endswith("_heading"):
            assert t(language, key) in words, key

    sources = get_sources()
    assert sources.translations["en"].name in words and sources.translations["ur"].name in words
    assert sources.reciter.name in words
    for author in (*sources.tafsir_authors, sources.dictionary_author, sources.occasions_author):
        assert author.book_name in words and author.name in words
    # The corpus by name, with its link, and its notice and Tanzil's, word for word.
    assert "Quranic Arabic Corpus" in words and 'href="https://corpus.quran.com"' in text
    assert "Copyright (C) 2011 Kais Dukes" in text and "License: GNU General Public License" in text
    assert "Copyright (C) 2008-2009 Tanzil.info" in text and 'href="http://tanzil.info"' in text
    # Tilawa: the site, the engine's licence and the models' licence.
    assert 'href="https://tilawa.dev"' in text and "CC BY 4.0" in words and "MIT" in words
    assert "Copyright (c) 2026 yazinsai" in text
    # Light mode's prayer times: the adhan library (MIT, its own licence file) and GeoNames' places.
    assert 'href="https://github.com/batoulapps/adhan-js"' in text and 'href="/static/vendor/adhan/LICENSE"' in text
    assert "Copyright (c) 2016 Batoul Apps" in text
    assert 'href="https://www.geonames.org/"' in text
    for font in credits.FONTS:
        assert font.name in words


@pytest.mark.parametrize("language", ("ar", "ur"))
def test_names_stay_in_latin_letters_marked_as_english(client, session, language):
    _, text = page(client, f"/credits?lang={language}")
    for name in (get_sources().reciter.name, "Quranic Arabic Corpus", "Tilawa"):
        assert f'<span lang="en" dir="ltr" translate="no">{name}</span>' in text
    # A book or a font is a line of Latin of its own.
    for name in ("KFGQPC HAFS Uthmanic Script", get_sources().tafsir_authors[0].book_name):
        assert f'<p class="cr-latin" lang="en" dir="ltr" translate="no"><span class="cr-name">{name}</span>' in text
    # QUL and the scripts are named as the reader's pages name them.
    assert t(language, "reader_source_qul") in text and t(language, "script_indopak") in text


def test_a_licence_is_stated_only_where_its_file_says_it(client, session):
    _, text = page(client, "/credits?lang=en")
    words = plain(text)
    # The QUL files' licences are not confirmed: their names link to their QUL pages, no more.
    assert "Not confirmed" not in words
    assert 'href="https://qul.tarteel.ai/resources/translation/193"' in text
    assert 'href="https://qul.tarteel.ai/resources/translation/183"' in text
    assert 'href="https://qul.tarteel.ai/resources/quran-script/86"' in text
    # Every font links to its own licence file, which the app serves.
    for font in credits.FONTS:
        assert f'href="/static/fonts/licences/{font.licence_file}"' in text
    assert "allows no change, so this font is served exactly as received" in words  # the Quran's font


def test_every_licence_file_the_page_links_to_is_served(client, session):
    _, text = page(client, "/credits")
    local = sorted(set(re.findall(r'href="(/static/[^"]+)"', text)))
    assert local
    for path in local:
        assert client.get(path).status_code == 200, path


def test_the_notices_are_read_from_the_corpus_file_word_for_word():
    corpus, tanzil = credits.corpus_notices()
    assert corpus.heading == (
        "Quranic Arabic Corpus (morphology, version 0.4)",
        "Copyright (C) 2011 Kais Dukes",
        "License: GNU General Public License",
    )
    assert tanzil.heading == (
        "Tanzil Quran Text (Uthmani, version 1.0.2)",
        "Copyright (C) 2008-2009 Tanzil.info",
        "License: Creative Commons BY-ND 3.0 Unported",
    )
    header = credits.CORPUS_FILE.read_text(encoding="utf-8").split("LOCATION", 1)[0]
    for notice in (corpus, tanzil):
        for line in notice.text.splitlines():
            if line.strip():
                assert line.strip() in header


# -- the back link ---------------------------------------------------------------------------


def test_the_back_link_returns_to_the_page_the_reader_came_from(client, session):
    _, text = page(client, "/credits?from=%2Fm%2Ftest%2Fwords%3Ffrom%3D2%3A142%26to%3D2%3A252")
    assert back_link(text) == "/m/test/words?from=2:142&to=2:252"
    # The language links keep it.
    assert 'href="/credits?from=/m/test/words%3Ffrom%3D2%3A142%26to%3D2%3A252&lang=ar"' in text


@pytest.mark.parametrize(
    "asked",
    ["", "//evil.example/x", "https://evil.example/", "javascript:alert(1)", "/\t/evil.example", "/\\evil.example", "m/test"],
)
def test_a_back_link_to_anywhere_else_goes_home(client, session, asked):
    _, text = page(client, "/credits?from=" + asked.replace("\t", "%09"))
    assert back_link(text) == "/"


# -- the ways in -----------------------------------------------------------------------------


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_language_menu_on_a_night_page_leads_to_the_credits(client, session, language):
    h.make_mosque(session)
    h.seed_night_one(session, languages=("en", "ur", "ar"))
    _, text = page(client, f"/m/test/tonight?lang={language}")
    menu = text.split('<details class="lang-menu"', 1)[1].split("</details>", 1)[0]
    assert '<a class="lang-menu-credits" href="/credits?from=/m/test/tonight">' in menu
    assert t(language, "credits_title") in plain(menu)


@pytest.mark.parametrize(
    "path",
    ["/m/test/tonight", "/m/test/words", "/m/test/listen", "/m/test/recite", "/m/test/plan", "/plan", "/m/test/nights"],
)
def test_every_reader_page_has_the_way_in(client, session, path):
    h.make_mosque(session)
    h.seed_night_one(session)
    _, text = page(client, path)
    assert 'href="/credits?from=' in text


def test_on_the_credits_page_the_menu_marks_it_as_the_page_you_are_on(client, session):
    _, text = page(client, "/credits?from=/m/test/tonight")
    assert '<a class="lang-menu-credits" href="/credits?from=/m/test/tonight" aria-current="page">' in text


def test_a_page_that_is_not_found_has_the_way_in_too(client, session):
    response = client.get("/m/nowhere/tonight")
    assert response.status_code == 404
    assert 'href="/credits?from=' in response.get_data(as_text=True)


def test_the_lead_pages_link_to_the_credits_at_their_foot(client, session):
    _, text = page(client, "/")
    foot = text.split('<footer class="lead-foot">', 1)[1].split("</footer>", 1)[0]
    assert '<a class="alone" href="/credits?from=/">Credits</a>' in foot


# -- nothing repeated ------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["/m/test/tonight", "/m/test/words", "/m/test/listen", "/m/test/recite"])
def test_no_reader_page_repeats_the_credits(client, session, path):
    h.make_mosque(session)
    h.seed_night_one(session)
    _, text = page(client, path)
    words = plain(text)
    assert get_sources().reciter.name not in words
    assert "corpus.quran.com" not in text and "tilawa.dev" not in words
    assert "CC BY 4.0" not in words
    assert "geonames.org" not in text and "Batoul Apps" not in words  # light mode's panel credits nothing
