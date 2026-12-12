"""The hide list reaches the word of the night's one line (``why-...`` ids, ``app/hidden.py``).

1. ``why-<surah>-<ayah>-<word position>-<8 hex>`` is built from the word's
   verse, its place and the line's own words, so the English line and its
   Urdu translation have ids of their own and a line hides in one language.
2. A listed line is not shown; the word itself, its meaning and its verse
   still are (they come from the stored word data, not from the model).
3. A line no id names is exactly what is stored.
4. ``scripts/check_bundles.py --parts`` prints the id beside the line, and a
   listed id counts as matching something.

Every string here is a placeholder in square brackets; nothing is scripture
typed from memory.
"""

from __future__ import annotations

import html

import pytest

from app import hidden
from app.viewmodel import build_night
from tests import helpers_reader as h

LANGUAGES = ("en", "ur")
TAG = {"en": "[en", "ur": "[ur"}


def hide(monkeypatch, *ids: str) -> None:
    """Pretend these ids are in data/hidden.txt."""
    monkeypatch.setattr(hidden, "hidden_ids", lambda: frozenset(ids))


@pytest.fixture(autouse=True)
def nothing_hidden(monkeypatch):
    hide(monkeypatch)


def line(language: str) -> str:
    """The word's line as the reader helpers store it for night 1."""
    return h.full_content(language)["word"]["why"]


def why(language: str) -> str:
    return hidden.why_id("2:2", 2, line(language))


def night_one(session, mosque, language="en"):
    return build_night(session, mosque, h.make_schedule(mosque), None, language)


def page(client, path: str) -> str:
    response = client.get(path)
    assert response.status_code == 200, path
    return html.unescape(response.get_data(as_text=True))


# -- the id -------------------------------------------------------------------------------------


def test_the_id_names_the_verse_the_place_and_the_words_of_one_language():
    own = hidden.why_id("7:56", 9, "[a line]")
    assert own.startswith("why-7-56-9-") and len(own.rsplit("-", 1)[1]) == 8
    # Spacing and letter case aside, the same words give the same id.
    assert hidden.why_id(" 7:56 ", 9, "  [A   line] ") == own
    # Another word, another verse or other words give another id.
    assert len({own, hidden.why_id("7:56", 8, "[a line]"), hidden.why_id("7:57", 9, "[a line]"),
                hidden.why_id("7:56", 9, "[another line]")}) == 4
    # The two languages of one night have different ids.
    assert why("en") != why("ur")


def test_a_line_is_hidden_by_its_own_id_only(monkeypatch):
    assert hidden.shown_why("[a line]", "7:56", 9) == "[a line]"
    hide(monkeypatch, hidden.why_id("7:56", 8, "[a line]"), hidden.why_id("7:56", 9, "[other]"))
    assert hidden.shown_why("[a line]", "7:56", 9) == "[a line]"
    hide(monkeypatch, hidden.why_id("7:56", 9, "[a line]"))
    assert hidden.shown_why("[a line]", "7:56", 9) == ""
    for nothing in ("", "  ", None, 5):
        assert hidden.shown_why(nothing, "7:56", 9) == ""


# -- the view and the page ------------------------------------------------------------------------


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_hidden_line_leaves_the_word_and_its_meaning_in_its_own_language_only(session, monkeypatch, language):
    other = "ur" if language == "en" else "en"
    mosque = h.make_mosque(session)
    h.seed_night_one(session)
    before = {lang: night_one(session, mosque, lang) for lang in LANGUAGES}
    assert before[language].word is not None and before[language].word.why == line(language)

    hide(monkeypatch, why(language))
    view = night_one(session, mosque, language)
    assert view.word is not None and view.word.why == ""
    kept = before[language].word
    assert (view.word.text, view.word.meaning, view.word.ref, view.word.verse_parts) == (
        kept.text, kept.meaning, kept.ref, kept.verse_parts,
    )
    assert view.cards == before[language].cards
    # The other language has its own id and keeps its line.
    assert night_one(session, mosque, other).word.why == line(other)


@pytest.mark.parametrize("language", LANGUAGES)
def test_no_reader_page_carries_a_hidden_line(client, session, monkeypatch, language):
    h.make_mosque(session)
    h.seed_night_one(session)
    path = f"/m/test/tonight?lang={language}"
    text = page(client, path)
    assert line(language) in text and 'class="word-why"' in text
    words_on_card = text.count('class="word-arabic"')
    assert words_on_card == 1

    hide(monkeypatch, why(language))
    text = page(client, path)
    assert line(language) not in text and 'class="word-why"' not in text
    assert text.count('class="word-arabic"') == words_on_card  # the word is still there
    assert h.a11y_problems(text) == []


# -- scripts/check_bundles.py ---------------------------------------------------------------------


def _checked(language: str, word: dict | None):
    from scripts import check_bundles

    result = check_bundles.Checked(name=f"x.{language}.json", from_key="1:1", to_key="2:141", language=language)
    content = {"word": word} if word is not None else {}
    result.bundle = {"primer": {"content": content}}
    return check_bundles, result


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_bundle_check_lists_the_line_with_its_id_and_marks_it_when_hidden(monkeypatch, language):
    check_bundles, result = _checked(language, h.full_content(language)["word"])
    assert check_bundles.why_part(result) == ("2:2", 2, why(language), line(language))
    lines = check_bundles.overview_part_lines(result)
    assert lines == [f"why      word of the night, 2:2 word 2 [{why(language)}]: {line(language)}"]

    hide(monkeypatch, why(language))
    assert check_bundles.overview_part_lines(result)[0].endswith(
        f"[{why(language)}]  (HIDDEN by data/hidden.txt): {line(language)}"
    )


def test_a_bundle_without_a_word_or_a_line_lists_none():
    for word in (None, "not a word", {"verse_key": "2:2", "position": 2}, {"why": "[a line]"}):
        check_bundles, result = _checked("en", word)
        assert check_bundles.why_part(result) is None
        assert check_bundles.overview_part_lines(result) == []
