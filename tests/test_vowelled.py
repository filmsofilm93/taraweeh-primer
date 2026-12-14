"""Every verse vowelled (Qasim, 13 Dec 2026, on the published app: "for some of the
verses there's no harakat? it's also hard to read. standardize the text and make sure
all the harakat is present").

No scripture is typed here: every Arabic word the tests use is read from the stored
QUL files in data/qul/, or is a placeholder.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app import quran_inline, quran_store, recite, words

OPEN, CLOSE = quran_inline.OPEN, quran_inline.CLOSE


@pytest.fixture(scope="module")
def scripts():
    return quran_store.read_local(kinds={"script"}).scripts


def aligned_key(scripts, at_least: int = 6) -> str:
    """A verse whose Imlaei words and QPC Hafs words count the same, long enough to cut from."""
    for key, text in scripts["text_simple"].items():
        count = words.word_count(key)
        if count >= at_least and len(text.split()) == count and words.units(scripts["text_hafs"].get(key), count):
            return key
    raise AssertionError("no verse to test with")


def has_marks(text: str) -> bool:
    return any("ً" <= c <= "ْ" for c in text)


# -- the Quran a book quotes -------------------------------------------------------------


def test_a_stretch_of_quoted_quran_is_shown_as_the_stored_vowelled_words(scripts):
    key = aligned_key(scripts)
    plain = scripts["text_simple"][key].split()
    hafs = words.units(scripts["text_hafs"][key], words.word_count(key))
    # The book's words, without a single vowel mark, as some printings set them.
    book = " ".join(quran_inline.bare(w) for w in plain[1:5])
    assert not has_marks(book)
    shown = quran_inline.vowelled(book)
    if shown is None:  # the same letters stand elsewhere, voiced otherwise: then nothing changes
        pytest.skip("this run of words is voiced differently elsewhere in the Quran")
    assert shown == " ".join(hafs[1:5]) and has_marks(shown)


def test_the_text_around_a_stretch_is_untouched_and_the_brackets_stay(scripts):
    key = aligned_key(scripts)
    plain = scripts["text_simple"][key].split()
    stretch = " ".join(plain[0:4])
    if quran_inline.vowelled(stretch) is None:
        pytest.skip("this run of words is voiced differently elsewhere in the Quran")
    before, after = "[the book's words before] ", " [and after]."
    pieces = quran_inline.split(before + OPEN + stretch + CLOSE + after)
    assert pieces[0] == (before, False) and pieces[-1] == (after, False)
    text, kind = pieces[1]
    assert kind == quran_inline.QURAN and text.startswith(OPEN) and text.endswith(CLOSE)
    assert "".join(p for p, _ in pieces) != before + OPEN + stretch + CLOSE + after


def test_one_word_a_part_of_a_word_or_a_number_is_left_as_the_book_has_it(scripts):
    key = aligned_key(scripts)
    plain = scripts["text_simple"][key].split()
    for stretch in (plain[0], plain[0] + " " + plain[1][:-1] + "x", "١٢ - ١٤", plain[0] + " … " + plain[1]):
        assert quran_inline.vowelled(stretch) is None, stretch
    text = "[before] " + OPEN + plain[0] + CLOSE + " [after]"
    assert quran_inline.split(text) == [(text, False)]


def test_a_heading_and_the_switch_leave_the_text_alone(scripts, monkeypatch):
    key = aligned_key(scripts)
    stretch = OPEN + " ".join(scripts["text_simple"][key].split()[0:4]) + CLOSE
    assert quran_inline.split(stretch, True) == [(stretch, True)]
    monkeypatch.setattr(quran_inline, "VOWEL_QURAN_IN_BOOKS", False)
    assert quran_inline.split(stretch) == [(stretch, False)]


def test_an_arabic_island_in_a_translation_is_vowelled_and_stays_arabic(scripts):
    key = aligned_key(scripts)
    stretch = OPEN + " ".join(scripts["text_simple"][key].split()[0:4]) + CLOSE
    if quran_inline.vowelled(stretch[1:-1]) is None:
        pytest.skip("this run of words is voiced differently elsewhere in the Quran")
    parts = quran_inline.islands((("[English] ", False), (stretch, True), (" [more English]", False)))
    assert parts[0] == ("[English] ", False) and parts[-1] == (" [more English]", False)
    assert parts[1][1] == quran_inline.QURAN and has_marks(parts[1][0])


def test_the_page_macros_draw_the_quran_in_its_own_font():
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    macros = (root / "app/templates/reader/_macros.html").read_text(encoding="utf-8")
    assert "{%- if heading == 'quran' -%}<span class=\"q-inline\">" in macros
    assert '<span class="in-arabic q-inline" lang="ar" dir="rtl" translate="no">' in macros
    tokens = (root / "app/static/css/tokens.css").read_text(encoding="utf-8")
    assert ".q-inline { font-family: var(--font-quran-hafs);" in tokens


# -- Recite --------------------------------------------------------------------------------


def verse_row(scripts, key, *, hafs=True, uthmani="", stored_words=None):
    return SimpleNamespace(
        verse_key=key,
        text_hafs=scripts["text_hafs"][key] if hafs else None,
        text_indopak=scripts["text_indopak"].get(key),
        indopak_words=None,
        text_simple=scripts["text_simple"][key],
        text_uthmani=uthmani,
        words=stored_words,
        display_text=uthmani or scripts["text_simple"][key],
    )


def test_recite_shows_the_qpc_hafs_words_numbered_as_tilawa_numbers_them(scripts):
    key = aligned_key(scripts)
    surah, ayah = (int(x) for x in key.split(":"))
    shown = recite.shown_verse(verse_row(scripts, key), key, surah, ayah)
    assert shown.hafs and shown.words == words.units(scripts["text_hafs"][key], words.word_count(key))
    assert len(shown.words) == words.word_count(key)
    assert all(has_marks(w) or not quran_inline.bare(w) for w in shown.words[:3])
    assert shown.end  # the verse's number, in the Quran's own font
    if scripts["text_indopak"].get(key):
        assert len(shown.indopak) == len(shown.words)


def test_recite_never_falls_back_to_the_plain_imlaei_text(scripts):
    key = aligned_key(scripts)
    surah, ayah = (int(x) for x in key.split(":"))
    # No QPC Hafs text and no Quran Foundation words: the Uthmani text, never the plain one.
    shown = recite.shown_verse(verse_row(scripts, key, hafs=False, uthmani="[uthmani one] [two]"), key, surah, ayah)
    assert shown.words == ("[uthmani", "one]", "[two]") and not shown.hafs
    # With the QPC Hafs text stored but no Quran Foundation words, the plain text is still not used.
    row = verse_row(scripts, key)
    row.text_hafs = row.text_hafs + " [extra]"  # a different count of words: not cut by units
    words_shown, _ = recite.verse_words(row)
    assert words_shown == tuple(row.text_hafs.split())


def test_the_recite_page_draws_the_hafs_and_indopak_words():
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    page = (root / "app/templates/reader/recite.html").read_text(encoding="utf-8")
    assert '<span class="rw-hafs">{{ w }}</span>' in page
    assert '<span class="rw-indopak" hidden>{{ v.indopak[loop.index0] }}</span>' in page
    css = (root / "app/static/css/recite.css").read_text(encoding="utf-8")
    assert ".rw-hafs { font-family: var(--font-quran-hafs); }" in css
    assert 'html[data-script="indopak"] .rv-swap .rw-indopak[hidden] { display: inline; }' in css



def test_the_real_passage_changes_only_inside_the_ornate_brackets(session, monkeypatch):
    """The saved Qaf passage, vowelling on and off: the same text outside the brackets."""
    import re

    import helpers_reader as h
    from app import viewmodel

    mosque = h.make_mosque(session)
    h.seed_night_one(session, languages=())
    passage = h.add_fixture_passage(session)
    h.add_primer(session, h.full_content(passage_id=passage.passage_id))

    def lesson_quote():
        return viewmodel.build_night(session, mosque, h.make_schedule(mosque), None, "en").lesson.quote

    on = lesson_quote()
    monkeypatch.setattr(quran_inline, "VOWEL_QURAN_IN_BOOKS", False)
    off = lesson_quote()
    outside = lambda text: re.sub("\ufd3f[^\ufd3e]*\ufd3e", "", text)  # noqa: E731
    assert outside(on.arabic) == outside(off.arabic)
    assert on.arabic.count("\ufd3f") == off.arabic.count("\ufd3f")
    assert "".join(text for text, _ in on.arabic_parts) == on.arabic
    assert on.arabic_exact == off.arabic_exact  # what is stored is not touched
    for a, b in zip(on.read_on.sentences, off.read_on.sentences):
        assert outside(a.text) == outside(b.text)
