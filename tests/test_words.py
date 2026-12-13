"""The Words page and its data (app/words.py, scripts/build_words.py).

No scripture is typed here. The pages are tested on placeholder verses cut
into as many "words" as the stored word data counts (``test_listen.store_verses``);
the data itself (lemmas, roots, meanings, phrases, sounds) is read from the
stored files at test time and checked for shape and consistency, never
written out here.
"""

from __future__ import annotations

import html as html_lib
import json
import re
from collections import Counter

import pytest

import helpers_reader as h
from app import viewmodel, words
from app.i18n import t
from app.quran_meta import get_meta
from test_listen import store_verses

#: A range on placeholder verses: surah 2's first 43 verses (two quarters).
RANGE = ("2:1", "2:43")


def page_text(response) -> str:
    return html_lib.unescape(response.get_data(as_text=True))


def setup(session, **fields):
    mosque = h.make_mosque(session, **fields)
    h.add_chapters(session)
    store_verses(session, get_meta().keys("1:1", "2:141"), short={"2:3"}, no_indopak={"2:4"})
    return mosque


def build(session, language="en", rng=RANGE):
    builder = viewmodel._Builder(session, language, get_meta())
    return words.build(session, rng[0], rng[1], language, builder)


# -- the data files --------------------------------------------------------------------


def test_every_verse_has_its_words_numbered_as_the_word_data_numbers_them():
    lex = words.lexicon()
    data = words.word_data()["verses"]
    assert len(lex["verses"]) == 6236
    assert lex["total_words"] == sum(len(v) for v in lex["verses"].values()) == 77429
    for key, ranks in lex["verses"].items():
        assert len(ranks) == len(data[key]["translit"]) == len(lex["pieces"][key]), key


def test_lemmas_are_ranked_by_the_words_they_account_for():
    lex = words.lexicon()
    counts = Counter(r for ranks in lex["verses"].values() for r in ranks if r >= 0)
    lemmas = lex["lemmas"]
    for rank, row in enumerate(lemmas):
        assert counts[rank] == row[3], rank
    assert [row[3] for row in lemmas] == sorted((row[3] for row in lemmas), reverse=True)
    # Each lemma's meaning and sound are those of one real word of it.
    english = words.english()
    for row in lemmas[:200]:
        loc = row[7]
        key, p = loc.rsplit(":", 1)
        assert lex["verses"][key][int(p) - 1] == lemmas.index(row)
        assert english.get(loc, "") == row[4]
        assert words.sound(loc) == row[6]


def test_the_hundred_common_words_are_more_than_half_the_quran():
    lex = words.lexicon()
    share = sum(row[3] for row in lex["lemmas"][: words.COMMON_COUNT]) / lex["total_words"]
    assert 0.5 < share < 0.6


def test_every_phrase_is_the_same_letters_at_every_place():
    """A phrase's words are spelled the same at each of its places, and it is at least three words."""
    hafs = json.loads((words.ROOT / "data" / "qul" / "qpc-hafs.json").read_text(encoding="utf-8"))

    def letters(text: str) -> str:
        return "".join(c for c in text if "ء" <= c <= "ي")

    checked = 0
    for n, places in words.phrases()[:300]:
        assert n >= 3 and len(places) >= 2
        seen = set()
        for place in places:
            key, p = place.rsplit(":", 1)
            cut = words.units(hafs[key]["text"], words.word_count(key))
            if cut is None:
                continue
            seen.add(tuple(letters(w) for w in cut[int(p) - 1 : int(p) - 1 + n]))
            checked += 1
        # The QPC Hafs spelling may differ from the corpus's at a place or two (an extra
        # small letter), so a phrase may read two ways, never many.
        assert len(seen) <= 2, places
    assert checked > 1000


def test_the_find_index_counts_every_word_once():
    entries = words.find_index()
    assert sum(e[5] for e in entries) == words.lexicon()["total_words"]
    assert len({e[0] for e in entries}) == len(entries)


def test_a_word_recording_and_a_cut():
    assert words.word_audio("2:255:1") == "https://audio.qurancdn.com/wbw/002_255_001.mp3"
    assert words.units("[a] [b] [c] ٣", 3) == ("[a]", "[b]", "[c]")
    assert words.units("[a] [b] ٣", 3) is None
    # A sign with no letter stays with the word next to it; the IndoPak number goes.
    assert words.units("۞ [a] [b] ۝٢", 2) == ("۞ [a]", "[b]")
    assert words.strip_stop("۞ [a]ۖ") == "[a]"
    assert words.root_letters("رحم") == "ر ح م"


def test_a_page_without_a_mosque_takes_only_a_range_a_night_could_hold():
    assert words.parse_range("2:142", "2:252") == ("2:142", "2:252")
    for bad in (("2:1", "5:1"), ("2:10", "2:1"), ("x", "2:1"), (None, "2:1"), ("2:300", "2:301")):
        assert words.parse_range(*bad) is None


# -- a range's view --------------------------------------------------------------------


def test_the_ten_words_are_the_ranges_commonest_content_words(session):
    setup(session)
    view = build(session)
    lex = words.lexicon()
    counts = Counter(
        r for key in get_meta().keys(*RANGE) for r in lex["verses"][key] if r >= 0
    )
    content = sorted(
        (r for r in counts if lex["lemmas"][r][2] in words.CONTENT),
        key=lambda r: (-counts[r], lex["lemmas"][r][3], r),
    )
    assert len(view.keys) == words.KEY_COUNT
    assert [k.rank - 1 for k in view.keys] == content[: words.KEY_COUNT]
    assert view.total == sum(len(lex["verses"][k]) for k in get_meta().keys(*RANGE))
    for k in view.keys:
        assert k.count == counts[k.rank - 1]
        assert k.written.hafs.startswith("[h")  # cut from the stored verse
        assert k.audio == words.word_audio(k.loc)
        assert k.places and all(p.ref is not None for p in k.places)


def test_the_common_words_say_what_the_range_holds_of_each(session):
    setup(session)
    view = build(session)
    assert len(view.common) == words.COMMON_COUNT
    assert [c.rank for c in view.common] == list(range(1, 101))
    assert view.common_count == sum(c.count for c in view.common)
    assert view.common_known == sum(1 for c in view.common if c.count)
    for c in view.common:
        if c.count:
            marked = [text for text, mark in c.example if mark]
            assert len(marked) == 1 and marked[0].startswith("[h")
        else:
            assert c.example == ()


def test_an_example_is_cut_to_the_words_round_it(session):
    setup(session)
    rng = words._Range(session, "2:1", "2:43", get_meta())
    count = words.word_count("2:6")
    parts = rng.marked("2:6:1", around=2)
    assert parts[0] == ("[h1-2:6]", True)
    assert parts[1][1] is False and parts[1][0].endswith("…") == (count > 3)
    assert rng.marked("2:3:1") == ()  # a verse cut into the wrong number of words


def test_pieces_and_phrases(session):
    setup(session)
    view = build(session)
    assert view.pieces and all(p.code in words.PIECES and p.count > 0 for p in view.pieces)
    assert [p.count for p in view.pieces] == sorted((p.count for p in view.pieces), reverse=True)
    # Every phrase listed has a place in the range, and its count is its places.
    inside = set(get_meta().keys(*RANGE))
    for ph in view.phrases:
        assert ph.count >= 1 and ph.total >= 2 and len(ph.words) >= 3
        assert all(p.key in inside for p in ph.here)
        assert all(p.key not in inside for p in ph.elsewhere)


def test_meanings_come_in_the_pages_language_or_say_they_are_english(session):
    setup(session)
    for language in ("en", "ur", "ar"):
        view = build(session, language)
        langs = {k.meaning_lang for k in view.keys if k.meaning}
        assert langs <= ({"en", "ur"} if language == "ur" else {"en"}), language


# -- the pages -------------------------------------------------------------------------


@pytest.mark.parametrize("language", ["en", "ar", "ur"])
def test_the_page_in_every_language(client, session, language):
    setup(session)
    response = client.get(f"/m/test/night/1/words?lang={language}")
    assert response.status_code == 200
    text = page_text(response)
    assert t(language, "words_key_heading") in text
    assert t(language, "words_common_heading") in text
    # The corpus is named with its link on the Credits page, which the language menu
    # reaches (Qasim, 13 Dec 2026), not at the foot of this page.
    assert "corpus.quran.com" not in text and 'href="/credits?from=' in text
    assert t(language, "words_credit_counted") in text
    assert h.a11y_problems(response.get_data(as_text=True)) == []


def test_every_quran_word_on_the_page_is_marked_as_arabic_on_paper(client, session):
    setup(session)
    html = client.get("/m/test/night/1/words").get_data(as_text=True)
    # The words for Find travel as data for the script, not as page text.
    html = re.sub(r'<script type="application/json" id="words-find">.*?</script>', "", html, flags=re.S)
    for match in re.finditer(r"\[h\d+-\d+:\d+\]", html):
        start = html.rfind("<", 0, match.start())
        before = html[max(0, start - 600) : match.start()]
        assert 'lang="ar"' in before and 'translate="no"' in before, match.group(0)


def test_routes(client, session):
    setup(session)
    for path in ("/m/test/words", "/m/test/night/1/words", "/words?from=2:1&to=2:43"):
        assert client.get(path).status_code == 200, path
    for path in ("/words", "/words?from=2:1&to=5:1", "/m/test/night/99/words", "/m/nowhere/words"):
        assert client.get(path).status_code == 404, path


def test_the_language_links_keep_the_range(client, session):
    setup(session)
    html = client.get("/words?from=2:1&to=2:43").get_data(as_text=True)
    assert 'href="/words?from=2%3A1&amp;to=2%3A43&amp;lang=ar"' in html


def test_the_find_index_answers_in_the_pages_language(client, session):
    for language in ("en", "ur"):
        response = client.get(f"/words/find.json?lang={language}")
        assert response.status_code == 200
        data = response.get_json()
        assert len(data) == len(words.find_index())
        assert {e[4] for e in data} <= {"en", "ur"}


def test_the_page_calls_nothing_outside(client, session, monkeypatch):
    setup(session)

    def refuse(*args, **kwargs):
        raise AssertionError("a Words page called an outside service")

    from app import providers

    monkeypatch.setattr(providers, "get_quran_provider", refuse)
    monkeypatch.setattr(providers, "get_qaf", refuse)
    assert client.get("/m/test/night/1/words").status_code == 200
