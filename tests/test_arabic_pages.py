"""Arabic on the reader's pages, and the language menu (English, العربية, اردو).

Arabic is the second language: the quick switch on an English page offers
Arabic, and on an Arabic or Urdu page it offers English. The menu beside it
lists all three. An Arabic page shows each verse alone on its paper panel
(data/sources.json names no translation beside it, id 0) and each book quote
as the passage's own sentences, cut by sentence number.

Every model string and every passage here is a placeholder in square brackets
(see ``helpers_reader``); the only Arabic typed here is interface wording.
"""

from __future__ import annotations

import html as html_lib
import re
from datetime import date, datetime, timezone
from html.parser import HTMLParser

import pytest

import helpers_reader as h
from app import i18n, viewmodel
from app.i18n import LANGUAGES, t
from app.models import Primer
from app.routes import lead as lead_routes
from app.routes.language import other_language
from app.sources import get_sources
from helpers_lead import make_mosque as make_lead_mosque
from helpers_lead import sign_in

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


@pytest.fixture(autouse=True)
def _simple_find(monkeypatch):
    """These tests are about pages, not about how the generation queue finds a primer."""
    h.use_simple_find(monkeypatch)


# -- small tools ---------------------------------------------------------------


def get(client, path: str, **kwargs):
    response = client.get(path, **kwargs)
    return response, html_lib.unescape(response.get_data(as_text=True))


class _Elements(HTMLParser):
    """Every element with its attributes and the text inside it."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack: list[dict] = []
        self.done: list[dict] = []
        self.root: dict = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "html":
            self.root = attrs
        el = {"tag": tag, "attrs": attrs, "text": "", "inside": [e["attrs"].get("class", "") for e in self.stack]}
        if tag in VOID:
            self.done.append(el)
        else:
            self.stack.append(el)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i]["tag"] == tag:
                self.done.extend(self.stack[i:])
                del self.stack[i:]
                break

    def handle_data(self, data):
        for el in self.stack:
            el["text"] += data


def elements(text: str) -> _Elements:
    parser = _Elements()
    parser.feed(text)
    return parser


def with_class(page: _Elements, name: str) -> list[dict]:
    return [el for el in page.done if name in (el["attrs"].get("class") or "").split()]


def quick_switch(text: str) -> dict:
    links = with_class(elements(text), "tool--lang")
    assert len(links) == 1
    return links[0]["attrs"]


def menu_links(text: str) -> list[dict]:
    """Each menu link's attributes, with the language and direction its name is marked with."""
    page = elements(text)
    names = with_class(page, "lang-menu-name")
    links = with_class(page, "lang-menu-link")
    assert len(names) == len(links)
    return [
        {**link["attrs"], **{k: name["attrs"][k] for k in ("lang", "dir", "translate")}}
        for link, name in zip(links, names)
    ]


def without_translations(value):
    """An Arabic primer's shape: the same as an English one, with no quote_translation anywhere."""
    if isinstance(value, dict):
        return {k: without_translations(v) for k, v in value.items() if k != "quote_translation"}
    if isinstance(value, list):
        return [without_translations(v) for v in value]
    return value


def arabic_content(*, extras: bool = False) -> dict:
    content = h.full_content("ar")
    if extras:
        content = h.with_extras(content, "ar")
    return without_translations(content)


def seed(session, languages=("en", "ar", "ur"), *, extras: bool = False) -> None:
    """Night 1 with English and Urdu as the pipeline makes them and an Arabic primer of the agreed shape."""
    h.seed_night_one(session, languages=[x for x in languages if x != "ar"], extras=extras)
    if "ar" in languages:
        h.add_primer(session, arabic_content(extras=extras), language="ar")


# -- the languages themselves --------------------------------------------------


def test_three_languages_in_order_each_named_in_its_own_words():
    assert list(LANGUAGES) == ["en", "ar", "ur"]
    assert LANGUAGES == {"en": "English", "ar": "العربية", "ur": "اردو"}
    assert i18n.text_dir("ar") == "rtl" and i18n.text_dir("ur") == "rtl" and i18n.text_dir("en") == "ltr"
    assert i18n.pick_language("ar") == "ar"


def test_a_key_arabic_lacks_is_shown_in_english_and_never_raises():
    assert t("ar", "no-such-key") == "no-such-key"
    english_only = [key for key in i18n.STRINGS["en"] if key not in i18n.STRINGS["ar"]]
    for key in english_only[:20]:
        assert t("ar", key) == t("en", key)
    assert t("ar", "reader_night", n=8)  # placeholders are filled in either way


def test_the_menus_own_words_are_in_all_three_languages():
    from app.strings import language

    keys = set(language.STRINGS["en"])
    for code in ("ar", "ur"):
        assert set(language.STRINGS[code]) == keys
        for key in keys:
            assert set(re.findall(r"{(\w+)}", language.STRINGS[code][key])) == set(
                re.findall(r"{(\w+)}", language.STRINGS["en"][key])
            )


def test_the_quick_switch_offers_arabic_on_english_and_english_on_the_others():
    assert other_language("en") == "ar"
    assert other_language("ar") == "en"
    assert other_language("ur") == "en"


@pytest.mark.parametrize("path", ["/m/test/tonight", "/m/test/night/1", "/m/test/nights", "/nowhere"])
@pytest.mark.parametrize("language, offered", [("en", "ar"), ("ar", "en"), ("ur", "en")])
def test_every_reader_page_has_the_quick_switch_and_the_menu(client, session, path, language, offered):
    h.make_mosque(session)
    seed(session)
    response, text = get(client, f"{path}?lang={language}")
    assert response.status_code in (200, 404)
    switch = quick_switch(text)
    assert switch["href"].endswith(f"?lang={offered}") and switch["hreflang"] == offered
    assert switch["lang"] == offered and switch["dir"] == i18n.text_dir(offered)
    assert switch["translate"] == "no"

    links = menu_links(text)
    assert [link["hreflang"] for link in links] == ["en", "ar", "ur"]
    assert [link["lang"] for link in links] == ["en", "ar", "ur"]
    assert [link["dir"] for link in links] == ["ltr", "rtl", "rtl"]
    assert all(link["translate"] == "no" for link in links)
    assert [link.get("aria-current") for link in links] == [
        "true" if code == language else None for code in ("en", "ar", "ur")
    ]
    here = switch["href"].split("?")[0]
    assert all(link["href"] == f"{here}?lang={link['hreflang']}" for link in links)
    # The menu is a plain <details>: it opens without scripts, and its button has a name.
    page = elements(text)
    menus = with_class(page, "lang-menu")
    assert len(menus) == 1 and menus[0]["tag"] == "details"
    summary = with_class(page, "tool--menu")[0]
    assert summary["tag"] == "summary" and summary["text"].strip() == t(language, "language_menu_label")


def test_arabic_is_chosen_remembered_and_taken_from_the_browser(client, session):
    h.make_mosque(session)
    seed(session)
    first = client.get("/m/test/tonight?lang=ar")
    assert "lang=ar" in first.headers.get("Set-Cookie", "")
    assert elements(client.get("/m/test/tonight").get_data(as_text=True)).root == {"lang": "ar", "dir": "rtl"}
    assert elements(client.get("/m/test/nights").get_data(as_text=True)).root.get("lang") == "ar"
    client.get("/m/test/tonight?lang=ur")
    assert elements(client.get("/m/test/tonight").get_data(as_text=True)).root.get("lang") == "ur"

    other = client.application.test_client()
    browser = other.get("/m/test/tonight", headers={"Accept-Language": "ar-SA,ar;q=0.9,en;q=0.5"})
    assert elements(browser.get_data(as_text=True)).root.get("lang") == "ar"
    assert "Set-Cookie" not in browser.headers


@pytest.mark.parametrize("path", ["/m/test/tonight", "/m/test/night/1", "/m/test/nights", "/m/test/tonight/print", "/m/x/tonight"])
@pytest.mark.parametrize("language", ["en", "ar", "ur"])
def test_no_page_links_to_a_language_that_does_not_answer(client, session, path, language):
    h.make_mosque(session)
    seed(session)
    _, text = get(client, f"{path}?lang={language}")
    targets = set(re.findall(r'href="([^"]*\?lang=([^"#&]*))', text))
    assert targets, "every page offers the other languages"
    codes = {code for _, code in targets}
    assert codes <= set(LANGUAGES)
    assert codes == set(LANGUAGES) - ({language} if path.endswith("/print") else set())
    for href, code in targets:
        response = client.get(href)
        assert response.status_code in (200, 404) and (response.status_code == 404) == path.startswith("/m/x/")
        assert elements(response.get_data(as_text=True)).root.get("lang") == code


@pytest.mark.parametrize(
    "path", ["/m/test/tonight", "/m/test/night/1", "/m/test/nights", "/m/test/tonight/print", "/m/x/tonight", "/nowhere"]
)
@pytest.mark.parametrize("language", ["en", "ar", "ur"])
def test_every_page_in_every_language_passes_the_checks_that_need_no_browser(client, session, path, language):
    h.make_mosque(session)
    seed(session, extras=True)
    response = client.get(f"{path}?lang={language}")
    html = response.get_data(as_text=True)
    assert f'<html lang="{language}" dir="{i18n.text_dir(language)}"' in html
    assert h.a11y_problems(html) == []


# -- an Arabic night ---------------------------------------------------------------


def test_arabic_verses_stand_alone_on_their_panels(client, session):
    assert get_sources().translations["ar"].id == 0  # what data/sources.json says today
    h.make_mosque(session)
    seed(session)
    response, text = get(client, "/m/test/tonight?lang=ar")
    assert response.status_code == 200
    page = elements(text)
    verses = [el for el in page.done if "quran" in (el["attrs"].get("class") or "").split()]
    assert verses, "the verses are on the page"
    for el in verses:
        assert el["attrs"].get("lang") == "ar" and el["attrs"].get("translate") == "no"
        assert any("paper" in classes.split() for classes in el["inside"])
    # No translation, no name for one, no footnotes: the verse stands alone.
    assert not with_class(page, "translation")
    assert not with_class(page, "translation-name")
    assert not with_class(page, "notes")
    assert "[en translation of" not in text and "[ur translation of" not in text
    assert "translator's note" not in text
    # Everything else about a verse is as in the other languages: Play and the reference.
    assert with_class(page, "play")
    assert "1:5" in text and "2:21" in text


def test_arabic_book_quotes_are_the_passages_own_sentences(client, session):
    h.make_mosque(session)
    seed(session)
    _, text = get(client, "/m/test/tonight?lang=ar")
    page = elements(text)
    lesson = [el for el in page.done if el["tag"] == "figure" and "card--lesson" in " ".join(el["inside"])]
    assert len(lesson) == 1
    lesson_text = lesson[0]["text"]
    # Sentences 2 and 3 of the stored passage, with an ellipsis where it goes on.
    assert "[sentence 2 of the placeholder passage" in lesson_text
    assert "[sentence 3 of the placeholder passage" in lesson_text
    assert "[sentence 1 of" not in lesson_text and "[sentence 4 of" not in lesson_text
    assert "…" in lesson_text
    quotes = [el for el in page.done if "book-arabic" in (el["attrs"].get("class") or "").split()]
    assert quotes and all(
        el["attrs"].get("lang") == "ar" and el["attrs"].get("dir") == "rtl" and el["attrs"].get("translate") == "no"
        for el in quotes
    )
    # No translation of a quote, and no label for one.
    assert not with_class(page, "app-translation")
    assert t("ar", "reader_app_translation") not in text
    # "Read on" still opens for more of the passage.
    assert 'id="sheet-readon-' in text
    assert "[passage 1 before]" in text and "[passage 1 after]" in text


def test_a_translation_an_arabic_primer_carries_is_never_shown(client, session):
    h.make_mosque(session)
    h.seed_night_one(session, languages=("en",))
    h.add_primer(session, h.full_content("ar"), language="ar")  # quote_translation left in
    _, text = get(client, "/m/test/tonight?lang=ar")
    assert "[ar translation of quote" not in text
    assert "[sentence 2 of the placeholder passage" in text


def test_on_an_arabic_page_a_quote_waiting_for_approval_stays_hidden(client, session, monkeypatch):
    mosque = h.make_mosque(session, show_occasions=True)
    assert mosque.show_occasions
    seed(session)
    _, text = get(client, "/m/test/tonight?lang=ar")
    assert t("ar", "reader_word_sense_plain") not in text
    assert 'class="occasion' not in text
    h.approve(monkeypatch, "word-1", "occasion-1")
    _, text = get(client, "/m/test/tonight?lang=ar")
    word = [el for el in elements(text).done if el["tag"] == "section" and "word" in (el["attrs"].get("class") or "").split()]
    assert word and "[sentence 1 of the placeholder passage" in word[0]["text"]


def test_an_arabic_page_names_surahs_and_books_in_arabic(client, session):
    h.make_mosque(session)
    seed(session)
    _, text = get(client, "/m/test/tonight?lang=ar")
    page = elements(text)
    names = [el for el in with_class(page, "ref-name")]
    assert names and all(el["attrs"].get("lang") == "ar" and el["attrs"].get("translate") == "no" for el in names)
    assert "[كتاب]" in text and "[مؤلف]" in text
    assert "[Book]" not in text


def test_the_word_of_the_night_on_an_arabic_page_says_its_meaning_is_english(client, session):
    h.make_mosque(session)
    seed(session)
    _, text = get(client, "/m/test/tonight?lang=ar")
    page = elements(text)
    meaning = with_class(page, "word-meaning")
    assert meaning and meaning[0]["attrs"] == {"class": "word-meaning", "lang": "en", "dir": "ltr"}
    assert t("ar", "reader_word_meaning_in_en") in text


def test_the_arabic_quiz_is_checked_against_the_verses_own_arabic(client, session):
    h.make_mosque(session)
    seed(session, extras=True)
    _, text = get(client, "/m/test/tonight?lang=ar")
    page = elements(text)
    assert 'id="sheet-quiz"' in text
    assert "[ar question 1]" in text and "[ar question 3]" in text
    assert not with_class(page, "translation")
    view_night = elements(get(client, "/m/test/tonight?lang=en")[1])
    assert with_class(view_night, "translation")  # the English page keeps its translation


def test_how_it_was_made_says_the_verses_stand_alone(client, session):
    h.make_mosque(session)
    seed(session)
    _, text = get(client, "/m/test/tonight?lang=ar")
    assert t("ar", "reader_how_2_body_alone") in text
    assert t("ar", "reader_how_2_body_from", translation="", source=t("ar", "reader_source_qul")) not in text
    _, english = get(client, "/m/test/tonight?lang=en")
    assert t("en", "reader_how_2_body_alone") not in english
    assert "Saheeh International" in english


def test_an_arabic_page_counts_its_nights_in_words_and_dates_in_arabic():
    assert viewmodel.night_label(8, "ar") == "الليلة الثامنة"
    assert viewmodel.night_label(21, "ar") == "الليلة الحادية والعشرون"
    assert viewmodel.night_label(30, "ar") == "الليلة الثلاثون"
    assert viewmodel.night_label(31, "ar") == t("ar", "reader_night", n=31)
    assert viewmodel.format_date(date(2026, 12, 11), "ar") == "الجمعة، 11 ديسمبر 2026"
    assert viewmodel.format_time(datetime(2026, 12, 11, 18, 42, tzinfo=timezone.utc), "ar") == "6:42 م"


def test_a_night_with_no_arabic_primer_offers_the_english_one_as_urdu_does(client, session):
    h.make_mosque(session)
    seed(session, languages=("en",))
    for language in ("ar", "ur"):
        response, text = get(client, f"/m/test/tonight?lang={language}")
        assert response.status_code == 200
        assert t(language, "reader_offer_heading") in text
        assert 'href="/m/test/tonight?lang=en"' in text
        assert "data-refresh" not in text
        assert 'class="card ' not in text


def test_the_past_nights_list_and_print_sheet_work_in_arabic(client, session):
    h.make_mosque(session)
    seed(session)
    response, text = get(client, "/m/test/nights?lang=ar")
    assert response.status_code == 200 and '<html lang="ar" dir="rtl"' in text
    response, text = get(client, "/m/test/tonight/print?lang=ar")
    assert response.status_code == 200 and '<html lang="ar" dir="rtl"' in text
    page = elements(text)
    assert with_class(page, "p-quran") and not with_class(page, "p-translation")
    assert t("ar", "reader_print_made_alone", source=get_sources().translations["en"].name) in text
    assert "[sentence 2 of the placeholder passage" in text


def test_the_print_plan_counts_no_translation_for_an_arabic_night(client, session):
    h.make_mosque(session)
    seed(session)
    mosque = session.query(viewmodel.Mosque).one()
    view = viewmodel.build_night(session, mosque, h.make_schedule(mosque), None, "ar")
    assert view.is_ready and view.lesson is not None
    assert view.lesson.quote.translation == "" and view.lesson.quote.translation_parts == ()
    assert all(v.translation is None for v in view.listen_for)
    assert not view.shows_translation and not view.translates_quotes and view.translation_name == ""
    assert viewmodel.plan_print(view).fits


def test_the_prep_sheet_works_in_arabic(client, session):
    make_lead_mosque(session, "test-masjid", night=1)
    seed(session)
    assert sign_in(client, "test-masjid").status_code == 303
    response, text = get(client, "/m/test-masjid/prep?lang=ar")
    assert response.status_code == 200 and '<html lang="ar" dir="rtl"' in text
    page = elements(text)
    assert with_class(page, "prep-arabic") and not with_class(page, "prep-translation")
    assert t("ar", "lead_prep_made_alone") in text
    assert h.a11y_problems(response.get_data(as_text=True)) == []
    langs = {el["attrs"]["hreflang"] for el in with_class(page, "prep-bar__lang")}
    assert langs == {"en", "ur"}


def test_the_prep_sheet_offers_the_ready_language_when_arabic_is_missing(client, session):
    make_lead_mosque(session, "test-masjid", night=1)
    seed(session, languages=("en",))
    assert sign_in(client, "test-masjid").status_code == 303
    _, text = get(client, "/m/test-masjid/prep?lang=ar")
    assert t("ar", "lead_prep_open_language", language="English") in text
    assert 'href="/m/test-masjid/prep?lang=en"' in text


def test_the_demo_works_in_arabic(client, session):
    h.make_mosque(session, "demo", fixed_night=1)
    seed(session)
    response, text = get(client, "/m/demo/tonight?lang=ar")
    assert response.status_code == 200 and '<html lang="ar" dir="rtl"' in text
    assert 'class="card ' in text


def test_the_home_page_carries_the_second_languages_tagline(client, session):
    _, text = get(client, "/")
    second = lead_routes.second_language()
    assert second == ("ar" if i18n.has_text("ar", "tagline") else "ur")
    assert f'<p class="home-second" lang="{second}" dir="rtl" translate="no">{t(second, "tagline")}</p>' in text
    assert h.a11y_problems(client.get("/").get_data(as_text=True)) == []


def test_the_stylesheets_give_arabic_its_own_face():
    from pathlib import Path

    css = Path("app/static/css/reader.css").read_text(encoding="utf-8")
    assert 'html[lang="ar"] body.reader { font-family: var(--font-arabic-text);' in css
    assert "--font-arabic-text: 'Noto Sans Arabic', 'Instrument Sans'" in Path("app/static/css/tokens.css").read_text(encoding="utf-8")
    assert 'html[lang="ar"] .quran { font-family: var(--font-quran);' in css
    assert ".lang-menu-link {\n  min-height: 44px;" in css
    for name in ("extras.css", "print.css", "prep.css"):
        assert 'html[lang="ar"]' in Path("app/static/css", name).read_text(encoding="utf-8")
