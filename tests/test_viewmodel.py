"""The view model: one night of one mosque, ready to render.

Verse, translation and model strings are placeholders; the one real book
passage comes from the saved Qaf response in tests/fixtures.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone

import pytest

from app import quotes, schedule, viewmodel
from app.models import Passage, Primer
from app.nights import compute_nights
from app.quran_meta import get_meta
from app.schedule import ACTIVE, BEFORE, COMPLETE
from app.viewmodel import build_night, build_nights

import helpers_reader as h

META = get_meta()


@pytest.fixture(autouse=True)
def _simple_find(monkeypatch):
    h.use_simple_find(monkeypatch)


def night_one(session, mosque, language="en", **kwargs):
    return build_night(session, mosque, h.make_schedule(mosque), None, language, **kwargs)


# -- a full primer -------------------------------------------------------------


def test_full_primer_gives_six_cards_and_every_piece(session, monkeypatch):
    mosque = h.make_mosque(session, show_occasions=True)
    h.seed_night_one(session)
    h.approve(monkeypatch, "word-1", "occasion-1")

    view = night_one(session, mosque)

    assert view.state == viewmodel.TONIGHT and view.is_tonight and view.is_ready
    assert view.cards == ("cover", "summary", "themes", "listen", "lesson", "share")
    assert view.night == 1 and view.night_label == "Night 1"
    assert view.range.keys == h.NIGHT_1 and view.range.verse_count == 148
    assert view.range.start.label == "Al-Fatihah 1:1"
    assert view.progress.label == "Juz 1 of 30" and view.progress.percent == 3
    assert view.summary == ("[en summary paragraph one]", "[en summary paragraph two]")
    assert [t.title for t in view.themes] == ["[en theme one]", "[en theme two]", "[en theme three]"]
    assert [len(t.quotes) for t in view.themes] == [2, 0, 0]
    assert [v.ref.key for v in view.listen_for] == list(h.LISTEN_KEYS)
    assert view.lesson.ref.key == "2:21"
    # Three verses are listed; 2:127 and 2:128 follow one another, so they are one du'a.
    assert view.duas.total == 2 and view.duas.more == 0
    assert [[v.ref.key for v in entry.verses] for entry in view.duas.entries] == [["1:6"], ["2:127", "2:128"]]
    assert [s.number for s in view.new_surahs] == [1, 2]
    assert view.word.text == "[w2-2:2]" and view.word.quote is not None
    assert view.listen_for[2].occasion is not None
    assert view.next_range.keys == ("2:142", "2:252")
    assert view.translation_name == "Saheeh International"
    assert view.ai_label == "Written by AI from the Saheeh International translation"
    assert view.reciter_name
    assert view.has_audio
    # Every quote shown has a sheet of its own: two deeper, the occasion, the lesson, the word.
    assert len(view.quotes) == 5
    assert len({q.dom_id for q in view.quotes}) == 5


def test_listen_for_verse_carries_arabic_translation_footnotes_and_audio(session):
    mosque = h.make_mosque(session)
    h.seed_night_one(session)
    verse = night_one(session, mosque).listen_for[1]

    assert verse.ref.key == "2:2" and verse.ref.surah_name == "Al-Baqarah"
    assert verse.arabic == "[w1-2:2] [w2-2:2] [w3-2:2]"
    assert verse.why == "[en why 2:2]"
    assert verse.audio_url == "https://audio.example/002002.mp3"
    assert verse.translation.name == "Saheeh International"
    assert verse.translation.parts == (
        ("text", "[en translation of 2:2],"),
        ("note", 1),
        ("text", " [end of 2:2]"),
    )
    assert verse.translation.footnotes == ("translator's note on 2:2",)


def test_quote_arabic_is_the_stored_sentences_character_for_character(session, monkeypatch):
    # With the edition-marks switch and the vowelled-Quran switch off, what is shown is the
    # stored text, byte for byte.
    monkeypatch.setattr(viewmodel, "HIDE_EDITION_MARKS", False)
    monkeypatch.setattr(viewmodel.quran_inline, "VOWEL_QURAN_IN_BOOKS", False)
    mosque = h.make_mosque(session)
    h.seed_night_one(session, languages=())
    passage = h.add_fixture_passage(session)
    content = h.full_content(passage_id=passage.passage_id)
    h.add_primer(session, content)

    quote = night_one(session, mosque).lesson.quote

    expected = quotes.slice_quote(passage.sentences, [2, 3])
    assert quote.arabic_exact == "".join(passage.sentences[1:3]).strip() == expected.text
    assert quote.arabic == expected.display
    assert quote.arabic.startswith("… ") and quote.arabic.endswith(" …")
    assert quote.arabic_exact in passage.text
    assert quote.translation == "[en translation of quote lesson-1]"
    assert quote.lead_in == "Ibn Kathir writes in Tafsir Ibn Kathir:"
    assert quote.citation.line == "Tafsir Ibn Kathir — Ibn Kathir, vol. 2, pp. 429–430"
    assert quote.citation.qaf_url == passage.url
    assert quote.citation.print_url == passage.turath_url
    assert [s.quoted for s in quote.read_on.sentences] == [False, True, True, False, False]
    assert "".join(s.text for s in quote.read_on.sentences) == passage.text
    assert [n.text for n in quote.read_on.before] == [n["text"] for n in passage.neighbours["before"]]
    assert not quote.read_on.has_more  # the saved passage has two neighbours each side


def test_a_quote_at_the_start_of_a_passage_has_no_opening_ellipsis(session):
    mosque = h.make_mosque(session)
    h.seed_night_one(session)
    first = night_one(session, mosque).themes[0].quotes[0]  # sentence 1
    last = night_one(session, mosque).themes[0].quotes[1]  # sentences 4 and 5
    assert not first.arabic.startswith("…") and first.arabic.endswith("…")
    assert last.arabic.startswith("…") and not last.arabic.endswith("…")


def test_read_on_shows_two_neighbours_each_side_and_more_up_to_five(session):
    mosque = h.make_mosque(session)
    h.seed_night_one(session)
    read_on = night_one(session, mosque).lesson.quote.read_on

    assert [n.text for n in read_on.before] == [f"[passage {i} before]" for i in (5, 4, 3, 2, 1)]
    assert [n.extra for n in read_on.before] == [True, True, True, False, False]
    assert [n.extra for n in read_on.after] == [False, False, True, True, True]
    assert read_on.has_more


# -- the printed edition's marks inside a passage ---------------------------------
#
# Placeholders stand in for the book's words. The shapes of the marks are the
# ones the stored passages carry: "[¬N]" for a footnote reference and "# " at
# the start of a heading line.


def shown(text: str, start: int = 0, end: int | None = None) -> str:
    return "".join(piece for piece, _ in viewmodel.edition_pieces(text, start, end))


@pytest.mark.parametrize(
    "stored, expected",
    [
        ("[one] [¬٣]: [two] [¬٤] [three]", "[one]: [two] [three]"),  # with the space before it
        ("[one] [¬٣]، [two] [¬١٢].", "[one]، [two]."),
        ("[one] [¬3] [two] ¬٤ [three] ¬15.", "[one] [two] [three]."),  # Western digits; no brackets
        ("و[¬٢] [two]", "و [two]"),  # no space before it: none is taken
        ("[¬١] [one]\n[¬٢] [two] [¬۳]", "[one]\n[two]"),  # opening a line: the space after it goes
        ("﴿[verse] [¬٥]﴾ [one]", "﴿[verse]﴾ [one]"),
    ],
)
def test_a_footnote_reference_is_left_out_with_the_space_beside_it(stored, expected):
    assert viewmodel.edition_pieces(stored) == ((expected, False),)


@pytest.mark.parametrize(
    "stored, expected",
    [
        ("alpha [¬3]beta", "alpha beta"),  # the space was all that kept the two words apart
        ("alpha [¬٣]beta", "alpha beta"),
        ("قلم [¬٣]كتاب", "قلم كتاب"),  # ("pen", "book"): Arabic letters are a word too
        ("alpha ¬3beta", "alpha beta"),  # a bare reference
        ("alpha [¬3]7 beta", "alpha 7 beta"),  # a number follows
        ("alpha [¬3](beta)", "alpha (beta)"),  # an opening bracket follows
        ("alpha [¬3]«beta»", "alpha «beta»"),
        ("alpha [¬3]﴿٧﴾", "alpha ﴿٧﴾"),  # a number in ornate brackets follows
        ("alpha [¬3][¬4]beta", "alpha beta"),  # two references in a row
        ("alpha [¬3] [¬4]beta", "alpha beta"),
        ("alpha [¬3][¬4] beta", "alpha beta"),
        ("alpha [¬3]\tbeta", "alpha\tbeta"),  # any white space after it keeps them apart
        ("[¬3]beta", "beta"),
        ("alpha[¬3]beta", "alphabeta"),  # no space in the stored text: none is ever added
    ],
)
def test_a_footnote_reference_never_runs_two_words_together(stored, expected):
    assert viewmodel.edition_pieces(stored) == ((expected, False),)


def test_words_a_stored_passage_keeps_apart_stay_apart_whatever_stands_round_a_reference():
    befores = ("alpha", "alpha ", "alpha  ", "alpha\t")
    references = ("[¬3]", "¬3", "[¬٣][¬٤]", "[¬3] [¬4]", "[¬3]  ¬4")
    afters = ("beta", " beta", "  beta", "(beta)", "«beta»", ": beta", ". beta", "» beta", "", "\nbeta")
    for before in befores:
        for reference in references:
            for after in afters:
                stored = before + reference + after
                text = shown(stored)
                letters = iter(stored)
                assert all(c in letters for c in text), stored  # only ever characters taken out
                assert "¬" not in text and _letters(text) == _letters(stored), stored
                # White space on either side of the reference in the stored
                # text means two words; they are still two.
                parted = before != before.rstrip() or after != after.lstrip() or " " in reference
                if parted and "beta" in after:
                    assert len(text.split()) >= 2, stored
                    assert not re.search(r"alpha[(«]?beta", text), stored


@pytest.mark.parametrize(
    "stored",
    [
        "[a bracket that holds words] [أن لا] []",
        "﴿٣﴾ ﴿١ - ٧﴾ [verse numbers in ornate brackets]",
        "[one] (٣) [two] (١٢). (*) [a number or a star in round brackets]",
        "[١٣٥] [an entry number] ⦗٤٠⦘ [a page number] «٣٧١» [a report number]",
        "[one] * [two] [a star between verses]",
        "[a not-sign without a number] ¬ [¬] [¬x]",
        "[one]# [a number sign inside a line] [two] # [three]",
        "#[no space after it]\n## [two of them]\n #  [a space before it]",
        "[البقرة: ٢٥٥] [a verse reference]",
    ],
)
def test_nothing_else_is_taken_for_an_edition_mark(stored):
    assert viewmodel.edition_pieces(stored) == ((stored, False),)


def test_a_heading_line_loses_its_mark_and_is_marked_as_a_heading():
    stored = "# [heading one]\n\n[body one]. [body two].\n# [heading two] [¬١]\n[body three]."
    assert viewmodel.edition_pieces(stored) == (
        ("[heading one]", True),
        ("\n\n[body one]. [body two].\n", False),
        ("[heading two]", True),
        ("\n[body three].", False),
    )


def test_a_stretch_is_judged_on_the_whole_passage():
    stored = "[before]. # [not a heading: the line began earlier]\n# [heading. In two sentences]\n[after]."
    first_line_end = stored.index("\n")
    middle = stored.index("In two")
    # A "# " that does not begin a line of the passage stays, even at the start of a stretch.
    assert viewmodel.edition_pieces(stored, stored.index("#"), first_line_end) == (
        ("# [not a heading: the line began earlier]", False),
    )
    # A stretch that begins part-way through a heading line is still that heading.
    assert viewmodel.edition_pieces(stored, middle, len(stored)) == (
        ("In two sentences]", True),
        ("\n[after].", False),
    )
    # Cut anywhere, the stretches read together as the whole does.
    for cut in range(len(stored) + 1):
        assert shown(stored, 0, cut) + shown(stored, cut) == shown(stored)
    assert viewmodel.edition_pieces(stored, 5, 5) == () and viewmodel.edition_pieces("") == ()
    assert viewmodel.edition_pieces(None) == ()


def test_the_switch_shows_every_passage_as_stored(monkeypatch):
    stored = "# [heading]\n[one] [¬٣]: [two]."
    monkeypatch.setattr(viewmodel, "HIDE_EDITION_MARKS", False)
    assert viewmodel.edition_pieces(stored) == ((stored, False),)
    assert viewmodel.edition_pieces(stored, 2, 11) == ((stored[2:11], False),)
    assert viewmodel.hide_mirrored_refs("[one] [3] [two] ¬3") == "[one] [3] [two] ¬3"


def _letters(text: str) -> str:
    """The text without the characters an edition mark is made of (and without spaces)."""
    return "".join(c for c in text if c not in "[]¬# \t" and not c.isdigit())


def test_the_real_passage_is_shown_without_its_footnote_references(session, monkeypatch):
    # The edition's marks alone: the Quran the book quotes is vowelled by quran_inline
    # (tests/test_vowelled.py), which this test leaves aside.
    monkeypatch.setattr(viewmodel.quran_inline, "VOWEL_QURAN_IN_BOOKS", False)
    mosque = h.make_mosque(session)
    h.seed_night_one(session, languages=())
    passage = h.add_fixture_passage(session)
    assert "¬" in passage.text  # the saved Qaf passage carries the edition's marks
    h.add_primer(session, h.full_content(passage_id=passage.passage_id))

    quote = night_one(session, mosque).lesson.quote

    stored = quotes.slice_quote(passage.sentences, [2, 3])
    assert quote.arabic_exact == stored.text and "¬" in stored.text  # what is stored is not touched
    assert "¬" not in quote.arabic and quote.arabic != stored.display
    assert quote.arabic.startswith("… ") and quote.arabic.endswith(" …")
    assert "".join(text for text, _ in quote.arabic_parts) == quote.arabic
    # Nothing but the marks went: every other character is there, in order.
    assert _letters(quote.arabic) == _letters(stored.display)
    assert quote.arabic.count("[") == stored.display.count("[") - stored.display.count("¬")
    assert quote.arabic.count("(") == stored.display.count("(")
    assert quote.arabic.count("\ufd3f") == stored.display.count("\ufd3f")
    assert "  " not in quote.arabic and " ]" not in quote.arabic and " ." not in quote.arabic

    read_on = quote.read_on
    assert [s.quoted for s in read_on.sentences] == [False, True, True, False, False]
    whole = "".join(s.text for s in read_on.sentences)
    assert "¬" not in whole and _letters(whole) == _letters(passage.text)
    for neighbour, before in zip(read_on.before, passage.neighbours["before"]):
        assert "¬" not in neighbour.text and _letters(neighbour.text) == _letters(before["text"])
        assert "".join(text for text, _ in neighbour.parts) == neighbour.text
    assert session.get(Passage, passage.passage_id).text == passage.text  # the row is as it was


def test_a_quote_that_opens_on_a_heading_line_keeps_its_ellipsis_on_that_line(session):
    mosque = h.make_mosque(session)
    h.seed_night_one(session, languages=())
    text = (
        "[sentence one of the placeholder passage, long enough]. \n"
        "# [a heading line of the placeholder book]\n\n"
        "[sentence three of the placeholder passage] [¬١], [long enough]. "
        "[sentence four of the placeholder passage, long enough]. "
    )
    passage = h.add_passage(session, "headed-passage", text=text)
    assert len(passage.sentences) == 4 and passage.sentences[1].startswith("# ")
    content = h.full_content()
    content["lesson"] = {"verse_key": "2:21", **h.quote("lesson-1", "headed-passage", (2, 3))}
    h.add_primer(session, content)

    quote = night_one(session, mosque).lesson.quote

    assert quote.arabic_parts == (
        ("… [a heading line of the placeholder book]", True),
        ("\n\n[sentence three of the placeholder passage], [long enough]. …", False),
    )
    assert quote.arabic_exact.startswith("# [a heading line") and "[¬١]" in quote.arabic_exact
    assert [s.parts for s in quote.read_on.sentences][1] == (
        ("[a heading line of the placeholder book]", True),
        ("\n\n", False),
    )
    assert "".join(s.text for s in quote.read_on.sentences) == text.replace("# ", "").replace(" [¬١]", "")


@pytest.mark.parametrize(
    "translation, expected",
    [
        ("[one] [¬3]: [two] ¬٤ [three].", "[one]: [two] [three]."),  # the mark itself, anywhere
        ("[one] [¬۳] [two].", "[one] [two]."),  # with Urdu digits
        ("[¬3] [one] [two] [¬4]", "[one] [two]"),  # at either end
        ("alpha [¬3]beta", "alpha beta"),  # and never two words run together
        ("", ""),
    ],
)
def test_a_reference_carried_into_the_translation_is_hidden_the_same_way(translation, expected):
    assert viewmodel.hide_mirrored_refs(translation) == expected


@pytest.mark.parametrize(
    "translation",
    [
        "He said in verse (3) that alpha.",  # a verse number
        "(1) alpha; (2) beta; (3) gamma.",  # the numbers of three points
        "[one] [3]: [two] (4) [three].",
        "[one] [۳] [two] (٣).",  # in Urdu or Arabic digits
        "alpha (12) beta [2:3] gamma (2:3).",
        "[one] [word 3] [two] [] ().",  # a bracket that holds words, or nothing
        "[one] ¬ [two] [¬] [¬x]",  # a not-sign without a number is not a reference
    ],
)
def test_a_bracketed_number_in_the_translation_is_never_hidden(translation):
    """Only a reference that carries the not-sign itself goes; a bare number may be anything."""
    assert viewmodel.hide_mirrored_refs(translation) == translation


def test_a_quote_translation_is_shown_without_a_carried_reference_and_stays_stored(session):
    mosque = h.make_mosque(session)
    h.seed_night_one(session, languages=())
    text = "[sentence one of the placeholder passage] [¬٣], [long enough]. [sentence two, long enough too]. "
    h.add_passage(session, "marked-passage", text=text)
    content = h.full_content()
    stored_translation = "[translation of sentence one] [¬3], [long enough]."
    content["lesson"] = {
        "id": "lesson-1",
        "verse_key": "2:21",
        "passage_id": "marked-passage",
        "sentences": [1],
        "quote_translation": stored_translation,
    }
    primer = h.add_primer(session, content)

    quote = night_one(session, mosque).lesson.quote

    assert quote.translation == "[translation of sentence one], [long enough]."
    assert "".join(text for text, _ in quote.translation_parts) == quote.translation
    assert quote.arabic == "[sentence one of the placeholder passage], [long enough]. …"
    assert primer.content["lesson"]["quote_translation"] == stored_translation


def test_a_bracketed_number_in_a_quote_translation_is_shown_though_the_arabic_has_that_footnote(session):
    """The quoted Arabic holds footnote 3; a "(3)" and a "[3]" in the translation still show."""
    mosque = h.make_mosque(session)
    h.seed_night_one(session, languages=())
    text = "[sentence one of the placeholder passage] [¬٣], [long enough]. [sentence two, long enough too]. "
    h.add_passage(session, "marked-passage", text=text)
    content = h.full_content()
    stored_translation = "[the placeholder says in point] (3) [and in point] [3], [long enough]."
    content["lesson"] = {
        "id": "lesson-1",
        "verse_key": "2:21",
        "passage_id": "marked-passage",
        "sentences": [1],
        "quote_translation": stored_translation,
    }
    h.add_primer(session, content)

    quote = night_one(session, mosque).lesson.quote

    assert quote.translation == stored_translation
    assert "¬" not in quote.arabic  # the Arabic's own mark is still hidden


def test_the_shipped_bundles_lose_only_their_marks():
    """Every passage and neighbour in data/primers/: the marks go and nothing else does."""
    import json
    from pathlib import Path

    bundles = sorted((Path(viewmodel.__file__).parent.parent / "data" / "primers").glob("*.json"))
    assert bundles, "no bundles to read"
    blocks: set[str] = set()
    for path in bundles:
        for passage in json.loads(path.read_text(encoding="utf-8"))["passages"]:
            blocks.add(passage["text"])
            for side in ("before", "after"):
                blocks.update(n.get("text") or "" for n in (passage.get("neighbours") or {}).get(side) or [])
    references = headings = 0
    for stored in blocks:
        pieces = viewmodel.edition_pieces(stored)
        text = "".join(piece for piece, _ in pieces)
        marks = stored.count("¬")
        heading_lines = sum(1 for line in stored.split("\n") if line.startswith("# "))
        references += marks
        headings += heading_lines
        assert "¬" not in text
        assert not any(line.startswith("# ") for line in text.split("\n"))
        assert sum(1 for _, heading in pieces if heading) == heading_lines
        assert all("\n" not in piece for piece, heading in pieces if heading)
        # Only the marks' own characters went.
        assert _letters(text) == _letters(stored)
        assert text.count("[") == stored.count("[") - marks and text.count("]") == stored.count("]") - marks
        assert text.count("#") == stored.count("#") - heading_lines
        assert text.count("\n") == stored.count("\n")
        for kept in "()\ufd3e\ufd3f\u2997\u2998*«»":
            assert text.count(kept) == stored.count(kept)
        assert sum(c.isdigit() for c in stored) - sum(c.isdigit() for c in text) <= 2 * marks
    assert references and headings  # the shipped passages do carry both kinds of mark


# -- things that are missing ---------------------------------------------------


def test_primer_without_lesson_word_or_occasions_still_builds(session):
    mosque = h.make_mosque(session, show_occasions=True)
    h.seed_night_one(session, languages=())
    content = h.full_content()
    for key in ("lesson", "word", "occasions", "duas", "new_surahs", "report"):
        content.pop(key)
    for theme in content["themes"]:
        theme.pop("deeper", None)
    h.add_primer(session, content)

    view = night_one(session, mosque)

    assert view.state == viewmodel.TONIGHT
    assert view.cards == ("cover", "summary", "themes", "listen", "share")
    assert view.lesson is None and view.word is None and view.duas is None
    assert view.quotes == ()
    assert all(v.occasion is None for v in view.listen_for)
    # With no list in the primer, the surahs that begin are worked out from the range.
    assert [s.number for s in view.new_surahs] == [1, 2]


def test_null_and_wrongly_shaped_content_is_hidden_not_fatal(session):
    mosque = h.make_mosque(session, show_occasions=True)
    h.seed_night_one(session, languages=())
    h.add_primer(
        session,
        {
            "summary": None,
            "themes": ["not a theme", {"title": "", "gist": "x"}, {"title": "[only a title]"}],
            "listen_for": [None, {"verse_key": "9:999"}, {"verse_key": 5}, {"why": "no key"}],
            "lesson": {"verse_key": "2:21", "passage_id": h.PLACEHOLDER_PASSAGE, "sentences": [9]},
            "duas": {"not": "a list"},
            "new_surahs": [],
            "word": {"verse_key": "2:2", "position": "two"},
            "occasions": "none",
            "something_new": {"ignored": True},
        },
    )

    view = night_one(session, mosque)

    assert view.state == viewmodel.TONIGHT
    assert view.cards == ("cover", "themes", "share")
    assert [t.title for t in view.themes] == ["[only a title]"]
    assert view.themes[0].start is None
    assert view.new_surahs == ()  # the primer listed none


def test_missing_rows_hide_their_items(session):
    mosque = h.make_mosque(session)
    # Only one listen-for verse is stored; no passage, no surah details, no translation.
    h.add_verses(session, ["2:2"], words=False, audio=False)
    h.add_primer(session, h.full_content())

    view = night_one(session, mosque)

    assert [v.ref.key for v in view.listen_for] == ["2:2"]
    verse = view.listen_for[0]
    assert verse.translation is None and verse.audio_url is None
    assert verse.ref.surah_name == "" and verse.ref.label == "2:2"
    assert view.lesson is None and view.word is None and view.duas is None
    assert all(not t.quotes for t in view.themes)
    assert not view.has_audio
    assert view.range.start.label == "1:1"
    assert [(s.number, s.has_details, s.verses_count) for s in view.new_surahs] == [
        (1, False, 7),
        (2, False, 286),
    ]
    assert "lesson" not in view.cards


def test_a_quote_without_its_translation_or_with_bad_sentences_is_hidden(session):
    mosque = h.make_mosque(session)
    h.seed_night_one(session, languages=())
    content = h.full_content()
    content["lesson"]["quote_translation"] = "  "
    content["themes"][0]["deeper"][0]["sentences"] = [2, 4]  # not consecutive
    content["themes"][0]["deeper"][1]["sentences"] = "4"
    h.add_primer(session, content)

    view = night_one(session, mosque)

    assert view.lesson is None
    assert view.themes[0].quotes == ()


def test_at_most_two_quotes_under_a_theme(session):
    mosque = h.make_mosque(session)
    h.seed_night_one(session, languages=())
    content = h.full_content()
    content["themes"][0]["deeper"] = [h.quote(f"d{i}", sentences=(i,)) for i in (1, 2, 3)]
    h.add_primer(session, content)
    assert [q.id for q in night_one(session, mosque).themes[0].quotes] == ["d1", "d2"]


# -- approval and the mosque's switch -------------------------------------------


@pytest.mark.parametrize(
    "switch_on, approved, shown",
    [(True, True, True), (True, False, False), (False, True, False), (False, False, False)],
)
def test_occasion_needs_the_switch_and_approval(session, monkeypatch, switch_on, approved, shown):
    mosque = h.make_mosque(session, show_occasions=switch_on)
    h.seed_night_one(session)
    h.approve(monkeypatch, *(["occasion-1"] if approved else []))

    verse = night_one(session, mosque).listen_for[2]

    assert (verse.occasion is not None) is shown
    if shown:
        assert verse.occasion.reported_by == "Reported by [Author] in [Book]"


@pytest.mark.parametrize(
    "named, reported_by",
    [
        ({}, None),  # neither an author nor a book: the report is not built at all
        ({"book_title": "[Book]"}, "Reported in [Book]"),
        ({"author_name": "[Author]"}, "Reported in [Author]"),
        ({"book_title": "[Book]", "author_name": "[Author]"}, "Reported by [Author] in [Book]"),
    ],
)
def test_an_occasion_is_never_built_without_its_attribution(session, monkeypatch, named, reported_by):
    mosque = h.make_mosque(session, show_occasions=True)
    h.seed_night_one(session, languages=())
    h.add_passage(session, "unnamed-passage")
    passage = session.get(Passage, "unnamed-passage")
    for field in ("book_title", "book_title_ar", "author_name", "author_name_ar"):
        setattr(passage, field, named.get(field, ""))
    passage.title_en = "[a ready citation line from Qaf]"  # a citation line alone is not an attribution
    session.commit()
    content = h.full_content()
    content["occasions"] = [{"verse_key": "2:21", **h.quote("occasion-1", "unnamed-passage", (3, 4, 5))}]
    h.add_primer(session, content)
    h.approve(monkeypatch, "occasion-1")

    view = night_one(session, mosque)
    occasion = view.listen_for[2].occasion

    if reported_by is None:
        assert occasion is None
        assert all(v.occasion is None for v in view.listen_for)
        assert "occasion-1" not in [q.id for q in view.quotes]  # and it gets no "Read on" sheet
    else:
        assert occasion.reported_by == reported_by
        assert "occasion-1" in [q.id for q in view.quotes]


def test_word_quote_is_hidden_until_approved(session, monkeypatch):
    mosque = h.make_mosque(session)
    h.seed_night_one(session)

    word = night_one(session, mosque).word
    assert word is not None and word.quote is None  # the word shows without its quote
    assert (word.transliteration, word.meaning, word.why) == (
        "[sound 2]",
        "[meaning 2]",
        "[en why this word]",
    )
    assert word.verse_parts == (("[w1-2:2]", False), ("[w2-2:2]", True), ("[w3-2:2]", False))

    h.approve(monkeypatch, "word-1")
    assert night_one(session, mosque).word.quote.id == "word-1"


def test_word_is_hidden_without_word_data_or_on_a_verse_end_mark(session):
    mosque = h.make_mosque(session)
    h.seed_night_one(session, languages=())
    content = h.full_content()
    content["word"]["position"] = 4  # the verse-end mark
    primer = h.add_primer(session, content)
    assert night_one(session, mosque).word is None

    primer.content = h.full_content()  # a real word again...
    session.commit()
    assert night_one(session, mosque).word is not None
    h.add_verses(session, ["2:2"], words=False)  # ...but the verse has no word data
    assert night_one(session, mosque).word is None


# -- du'as and new surahs --------------------------------------------------------


def test_duas_show_seven_then_and_n_more_and_drop_keys_outside_the_range(session):
    mosque = h.make_mosque(session)
    # Nine verses inside night 1, no two of them neighbours: nine du'as. (Verses that
    # follow one another are one du'a: tests/test_dua_entries.py.)
    keys = [f"2:{n}" for n in range(30, 48, 2)]
    h.add_verses(session, keys)
    content = h.full_content()
    content["duas"] = keys + ["3:8", "not a key", "2:30"]  # outside the range, invalid, repeated
    h.add_primer(session, content)

    duas = night_one(session, mosque).duas

    assert [v.ref.key for v in duas.verses] == keys[:7]
    assert [[v.ref.key for v in entry.verses] for entry in duas.entries] == [[key] for key in keys[:7]]
    assert duas.total == 9 and duas.more == 2


def test_the_prep_sheet_can_ask_for_every_dua_or_for_fewer(session):
    mosque = h.make_mosque(session)
    keys = [f"2:{n}" for n in range(30, 48, 2)]  # nine du'as: no two verses are neighbours
    h.add_verses(session, keys)
    content = h.full_content()
    content["duas"] = keys
    h.add_primer(session, content)

    every = night_one(session, mosque, max_duas=None).duas
    assert [v.ref.key for v in every.verses] == keys and every.total == 9 and every.more == 0

    three = night_one(session, mosque, max_duas=3).duas
    assert [v.ref.key for v in three.verses] == keys[:3] and three.total == 9 and three.more == 6

    none = night_one(session, mosque, max_duas=-2).duas  # a careless caller cannot slice from the end
    assert none is None or (not none.verses and none.more == none.total == 9)


def test_new_surahs_follow_the_primer_list_but_only_for_surahs_that_begin(session):
    mosque = h.make_mosque(session)
    h.seed_night_one(session, languages=())
    content = h.full_content()
    content["new_surahs"] = [2, 7]  # 7 does not begin on night 1
    h.add_primer(session, content)

    surahs = night_one(session, mosque).new_surahs

    assert [s.number for s in surahs] == [2]
    assert (surahs[0].name, surahs[0].place, surahs[0].verses_count) == ("Al-Baqarah", "madinah", 286)
    assert surahs[0].meaning and surahs[0].name_arabic


# -- states ----------------------------------------------------------------------


def test_before_the_first_night(session):
    mosque = h.make_mosque(session, fixed_night=None, first_night=date(2026, 12, 11))
    schedule = h.make_schedule(mosque, tonight=-2, state=BEFORE)

    view = build_night(session, mosque, schedule, None, "en")

    assert view.state == viewmodel.BEFORE and view.night is None and not view.is_ready
    assert view.first_night_date == "Friday 11 December 2026"


def test_khatm_complete(session):
    mosque = h.make_mosque(session, fixed_night=None)
    schedule = h.make_schedule(mosque, tonight=31, state=COMPLETE)

    assert build_night(session, mosque, schedule, None, "en").state == viewmodel.COMPLETE
    nights = build_nights(session, mosque, schedule, "en")
    assert nights.complete and nights.tonight is None
    assert [row.number for row in nights.rows] == list(range(30, 0, -1))
    assert nights.rows[-1].range.keys == h.NIGHT_1


@pytest.mark.parametrize(
    "status, state",
    [
        (Primer.QUEUED, viewmodel.PREPARING),
        (Primer.GENERATING, viewmodel.PREPARING),
        (Primer.FAILED, viewmodel.FAILED),
    ],
)
def test_waiting_and_failed_primers(session, status, state):
    mosque = h.make_mosque(session)
    h.add_primer(session, None, status=status)

    view = night_one(session, mosque)

    assert view.state == state and not view.is_ready
    # The cover can still say which night and range this is.
    assert view.night == 1 and view.range.keys == h.NIGHT_1 and view.moon is not None
    assert view.cards == ()


def test_no_primer_at_all_reads_as_not_ready(session):
    mosque = h.make_mosque(session)
    view = night_one(session, mosque)
    assert view.state == viewmodel.FAILED and view.offer_language is None


def test_a_ready_primer_without_content_reads_as_not_ready(session):
    mosque = h.make_mosque(session)
    h.add_primer(session, None, status=Primer.READY)
    assert night_one(session, mosque).state == viewmodel.FAILED


def test_missing_urdu_primer_offers_english(session):
    mosque = h.make_mosque(session)
    h.seed_night_one(session, languages=("en",))

    view = night_one(session, mosque, "ur")

    assert view.state == viewmodel.FAILED and view.offer_language == "en"
    assert view.direction == "rtl"
    assert night_one(session, mosque, "en").offer_language is None


def test_a_past_night_and_a_night_that_does_not_exist(session):
    mosque = h.make_mosque(session, fixed_night=8)
    h.seed_night_one(session)
    schedule = h.make_schedule(mosque, tonight=8)

    past = build_night(session, mosque, schedule, 1, "en")
    assert past.state == viewmodel.PAST and not past.is_tonight
    assert past.trust_line == "Range as the mosque set it for this night"

    nowhere = build_night(session, mosque, schedule, 99, "en")
    assert nowhere.state == viewmodel.FAILED and nowhere.night is None and nowhere.range is None


# -- the nearest night that can be read -----------------------------------------


def _ready(session, plan, numbers, language="en"):
    for number in numbers:
        night = plan.night(number)
        h.add_primer(session, h.full_content(language), language=language, span=(night.from_key, night.to_key))


def test_nearest_ready_night_is_the_closest_one_and_the_earlier_on_a_tie(session):
    mosque = h.make_mosque(session, "demo", fixed_night=8)
    plan = h.make_schedule(mosque, tonight=8)
    assert viewmodel.nearest_ready_night(session, plan, 8, "en") is None  # nothing written yet

    _ready(session, plan, (2, 6, 10))
    assert viewmodel.nearest_ready_night(session, plan, 8, "en") == 6  # 6 and 10 are equally near
    assert viewmodel.nearest_ready_night(session, plan, 9, "en") == 10
    assert viewmodel.nearest_ready_night(session, plan, 1, "en") == 2
    assert viewmodel.nearest_ready_night(session, plan, 30, "en") == 10
    assert viewmodel.nearest_ready_night(session, plan, 6, "en") == 6
    assert viewmodel.nearest_ready_night(session, plan, 8, "ur") is None  # another language's do not count


def test_nearest_ready_night_ignores_unfinished_primers_and_other_plans(session):
    mosque = h.make_mosque(session, "demo", fixed_night=8)
    plan = h.make_schedule(mosque, tonight=8)
    seventh, ninth = plan.night(7), plan.night(9)
    h.add_primer(session, None, span=(seventh.from_key, seventh.to_key), status=Primer.QUEUED)
    h.add_primer(session, None, span=(ninth.from_key, ninth.to_key), status=Primer.FAILED)
    # A ready primer whose range is no night of this plan (a mosque's own custom end).
    h.add_primer(session, h.full_content(), span=(seventh.from_key, "6:20"))
    assert viewmodel.nearest_ready_night(session, plan, 8, "en") is None


def test_only_the_demo_is_pointed_to_another_night(session):
    demo = h.make_mosque(session, "demo", fixed_night=8)
    plan = h.make_schedule(demo, tonight=8)
    _ready(session, plan, (2,))
    view = build_night(session, demo, plan, None, "en")
    assert view.state == viewmodel.FAILED and view.primer_status is None
    assert view.ready_night == 2 and view.ready_night_label == "Night 2"

    other = h.make_mosque(session, "other", fixed_night=None)  # an ordinary mosque on its eighth night
    view = build_night(session, other, h.make_schedule(other, tonight=8), None, "en")
    assert view.state == viewmodel.FAILED
    assert view.ready_night is None and view.ready_night_label == ""


def test_the_demo_offers_english_before_it_offers_another_night(session):
    demo = h.make_mosque(session, "demo", fixed_night=8)
    plan = h.make_schedule(demo, tonight=8)
    _ready(session, plan, (8,), language="en")
    _ready(session, plan, (2,), language="ur")
    view = build_night(session, demo, plan, None, "ur")
    assert view.offer_language == "en" and view.ready_night is None


# -- Urdu ------------------------------------------------------------------------


def test_urdu_night_is_right_to_left_with_the_named_urdu_translation(session):
    mosque = h.make_mosque(session)
    h.seed_night_one(session)

    view = night_one(session, mosque, "ur")

    assert view.state == viewmodel.TONIGHT and view.language == "ur" and view.direction == "rtl"
    assert view.summary[0] == "[ur summary paragraph one]"
    assert view.translation_name == "Bayan-ul-Quran"
    assert view.listen_for[0].translation.name == "Bayan-ul-Quran"
    assert view.listen_for[0].translation.parts == (("text", "[ur translation of 1:5]"),)
    # The Urdu label names the English translation the summary was written from.
    assert "Saheeh International" in view.ai_label and "اردو" in view.ai_label
    assert view.night_label == "پہلی رات"
    # Surah and book names are the Arabic ones on an Urdu page.
    assert view.range.start.surah_name_lang == "ar" and view.range.start.surah_name
    assert view.lesson.quote.lead_in == "[مؤلف] «[كتاب]» میں لکھتے ہیں:"
    assert view.lesson.quote.citation.line == "[كتاب] — [مؤلف]، جلد 2، صفحات 429 تا 430"


# -- the trust line ----------------------------------------------------------------


def test_trust_line_today_earlier_and_never(session):
    # Karachi is five hours ahead of UTC all year, so the sums below stay true.
    now = datetime(2026, 12, 10, 15, 0, tzinfo=timezone.utc)  # 8:00 PM on 10 Dec in Karachi
    mosque = h.make_mosque(
        session,
        timezone="Asia/Karachi",
        range_set_at=datetime(2026, 12, 10, 13, 42, tzinfo=timezone.utc),
    )
    assert viewmodel.trust_line(mosque, "en", now_utc=now) == "Range set by the mosque today, 6:42 PM"
    assert "شام 6:42 بجے" in viewmodel.trust_line(mosque, "ur", now_utc=now)

    mosque.range_set_at = datetime(2026, 12, 7, 13, 42)  # stored without a zone: read as UTC
    assert (
        viewmodel.trust_line(mosque, "en", now_utc=now)
        == "Range set by the mosque on Monday 7 December 2026, 6:42 PM"
    )

    mosque.range_set_at = None
    assert viewmodel.trust_line(mosque, "en", now_utc=now) == (
        "Range from the mosque's plan: one juz a night"
    )


# -- progress, moon and ring ---------------------------------------------------------


def test_progress_and_ring_follow_the_range(session):
    mosque = h.make_mosque(session, preset="finish27", fixed_night=2)
    view = build_night(session, mosque, h.make_schedule(mosque, tonight=2), None, "en")

    # Night 2 of "finish on the 27th" covers quarters 10 to 18: most of juz 2 and part
    # of juz 3. Neither is whole, so the line says where the night lies and no more.
    assert view.progress.label == "In juz 2–3 of 30" and not view.progress.whole_juz
    assert (view.progress.quarters_before, view.progress.quarters_after) == (9.0, 18.0)
    fills = [round(s.fill, 3) for s in view.moon.shapes[:4]]
    assert fills == [1.0, 1.0, 0.25, 0.0]
    assert [s.index for s in view.moon.shapes if s.tonight] == [1, 2]
    assert all(s.dot is None for s in view.moon.shapes)  # dots only under one juz a night


# The juz line under "Night N". "Juz 8 of 30" says the night is juz 8. A lead can
# set any range, and a nine-quarter plan never lands on a juz's edges, so the
# line keeps those words for a night that is exactly one juz or exactly several
# and otherwise says only where the night lies.


def _juz_edges(juz: int) -> tuple[str, str]:
    """A juz's first and last verse, from the quarters file."""
    return META.quarter_start((juz - 1) * 8 + 1), META.quarter_end(juz * 8)


def _juz_line(from_key: str, to_key: str, language: str = "en") -> str:
    return viewmodel._progress(META, from_key, to_key, language).label


def test_under_one_juz_a_night_every_night_keeps_its_juz_line():
    plan = compute_nights("juz")
    assert len(plan) == 30
    for night in plan:
        progress = viewmodel._progress(META, night.from_key, night.to_key, "en")
        assert progress.whole_juz and progress.label == f"Juz {night.number} of 30"
        assert _juz_line(night.from_key, night.to_key, "ur") == f"پارہ {night.number}، کل 30"


def test_a_range_that_is_not_a_whole_juz_says_only_where_it_lies():
    first_1, last_1 = _juz_edges(1)
    first_2, last_2 = _juz_edges(2)
    first_30, last_30 = _juz_edges(30)
    assert (first_1, last_30) == ("1:1", META.last_key)

    # The range a lead really set (about three quarters of a hizb, inside juz 1).
    assert META.juz_of("2:92") == META.juz_of("2:141") == 1 and "2:141" == last_1
    assert _juz_line("2:92", "2:141") == "In juz 1 of 30"
    assert _juz_line("2:92", "2:141", "ur") == "پارہ 1 کا حصہ، کل 30"

    whole = {
        (first_1, last_1): "Juz 1 of 30",
        (first_2, last_2): "Juz 2 of 30",
        (first_30, last_30): "Juz 30 of 30",
        (first_1, last_2): "Juz 1–2 of 30",  # exactly two
        (first_1, _juz_edges(3)[1]): "Juz 1–3 of 30",
    }
    part = {
        # one verse short at either end
        (first_1, META.prev_key(last_1)): "In juz 1 of 30",
        (META.next_key(first_1), last_1): "In juz 1 of 30",
        (first_2, first_2): "In juz 2 of 30",  # a single verse
        (last_30, last_30): "In juz 30 of 30",
        # across an edge: the last verse of one juz and the first of the next
        (last_1, first_2): "In juz 1–2 of 30",
        # a whole juz and a little of the next, or of the one before
        (first_1, first_2): "In juz 1–2 of 30",
        (last_1, last_2): "In juz 1–2 of 30",
        # twelve quarters from a juz's last quarter touch three juz
        (META.quarter_start(8), META.quarter_end(19)): "In juz 1–3 of 30",
    }
    for (from_key, to_key), line in whole.items():
        progress = viewmodel._progress(META, from_key, to_key, "en")
        assert (progress.label, progress.whole_juz) == (line, True), (from_key, to_key)
    for (from_key, to_key), line in part.items():
        progress = viewmodel._progress(META, from_key, to_key, "en")
        assert (progress.label, progress.whole_juz) == (line, False), (from_key, to_key)
        # The numbers are the juz the two ends fall in, whatever the wording.
        assert (progress.juz_first, progress.juz_last) == (META.juz_of(from_key), META.juz_of(to_key))
    # Urdu says the same two things with the same numbers.
    assert _juz_line(first_1, last_2, "ur") == "پارہ 1 تا 2، کل 30"
    assert _juz_line(last_1, first_2, "ur") == "پارہ 1 تا 2 کا حصہ، کل 30"
    # A key spelled another way is the same verse.
    assert _juz_line("001:001", f"{last_1.split(':')[0]}:0{last_1.split(':')[1]}") == "Juz 1 of 30"


@pytest.mark.parametrize(
    "preset, whole_nights",
    [
        # Nine quarters a night never fit a juz's edges; the eight-quarter nights at the end do.
        ("finish27", {25: 28, 26: 29, 27: 30}),
        # Eight nights of nine quarters make nine juz exactly: from night 9 on, a night is a juz.
        ("finish29", {number: number + 1 for number in range(9, 30)}),
    ],
)
def test_a_plan_of_nine_quarters_a_night_says_juz_only_where_a_night_is_one(preset, whole_nights):
    plan = compute_nights(preset)
    said = {}
    for night in plan:
        progress = viewmodel._progress(META, night.from_key, night.to_key, "en")
        said[night.number] = progress.label
        first, last = _juz_edges(progress.juz_first)[0], _juz_edges(progress.juz_last)[1]
        assert progress.whole_juz == ((night.from_key, night.to_key) == (first, last))
        assert progress.label.startswith("Juz " if progress.whole_juz else "In juz ")
    expected_whole = {number: f"Juz {juz} of 30" for number, juz in whole_nights.items()}
    assert {n: line for n, line in said.items() if line.startswith("Juz ")} == expected_whole
    assert said[1] == "In juz 1–2 of 30"  # all of juz 1 and an eighth of juz 2


def test_a_range_the_lead_set_carries_its_true_juz_line_to_tonight_and_to_the_list(session):
    mosque = h.make_mosque(session, fixed_night=None, first_night=date.today() - timedelta(days=2))
    now = schedule.get_schedule(session, mosque)
    tonight = now.tonight  # 2 or 3: the night turns at noon by the mosque's clock
    assert now.state == schedule.ACTIVE and tonight in (2, 3)
    now = schedule.set_tonight_range(session, mosque, "2:150", "2:200")
    for language, line in (("en", "In juz 2 of 30"), ("ur", "پارہ 2 کا حصہ، کل 30")):
        view = build_night(session, mosque, now, None, language)
        assert view.progress.label == line and view.range.keys == ("2:150", "2:200")
    # The next evening it is a past night, listed with the same line; the nights before it were the plan's whole juz.
    mosque.first_night = mosque.first_night - timedelta(days=1)
    session.commit()
    later = schedule.get_schedule(session, mosque)
    rows = {row.number: row.progress.label for row in viewmodel.build_nights(session, mosque, later, "en").rows}
    assert rows == {tonight: "In juz 2 of 30", **{n: f"Juz {n} of 30" for n in range(1, tonight)}}


def test_odd_night_pill_and_dots_under_one_juz_a_night(session):
    mosque = h.make_mosque(session, fixed_night=23)
    view = build_night(session, mosque, h.make_schedule(mosque, tonight=23), None, "en")

    assert view.last_ten_odd
    assert [s.index + 1 for s in view.moon.shapes if s.dot] == [21, 23, 25, 27, 29]
    even = build_night(session, mosque, h.make_schedule(mosque, tonight=22), None, "en")
    assert not even.last_ten_odd


def test_the_last_night_has_no_tomorrow(session):
    mosque = h.make_mosque(session, fixed_night=30)
    schedule = h.make_schedule(mosque, tonight=30)
    last = schedule.night(30)
    h.add_primer(session, {"summary": "[summary]"}, span=(last.from_key, last.to_key))

    view = build_night(session, mosque, schedule, None, "en")

    assert view.next_range is None
    assert view.next_label == "Tonight completes the khatm at this mosque."


# -- past nights -----------------------------------------------------------------------


def test_past_nights_are_listed_newest_first(session):
    mosque = h.make_mosque(session, fixed_night=4)
    h.add_primer(session, {"summary": "[summary]"})
    schedule = h.make_schedule(mosque, tonight=4)

    nights = build_nights(session, mosque, schedule, "en")

    assert not nights.complete and nights.tonight == 4
    assert [row.number for row in nights.rows] == [3, 2, 1]
    assert [row.ready for row in nights.rows] == [False, False, True]
    assert nights.rows[0].label == "Night 3"


def test_page_labels():
    label = viewmodel._pages_label
    assert label([{"vol": "2", "page": 429}], "en") == "vol. 2, p. 429"
    assert label([{"vol": "2", "page": 429}, {"vol": "2", "page": 430}], "en") == "vol. 2, pp. 429–430"
    assert label([{"vol": "2", "page": 600}, {"vol": "3", "page": 1}], "en") == "vol. 2, p. 600 – vol. 3, p. 1"
    assert label([{"page": 12}], "en") == "p. 12"
    assert label([], "en") == "" and label(None, "en") == ""


# -- Arabic kept inside a translation ----------------------------------------------


def test_arabic_inside_an_english_translation_is_marked_and_nothing_is_changed():
    text = f"[before] ﴿{h.NEUTRAL_ARABIC_WORDS}﴾ [between] البيت. [after]"
    parts = viewmodel.mark_arabic(text, "en")
    assert "".join(piece for piece, _ in parts) == text
    assert [piece for piece, arabic in parts if arabic] == [f"﴿{h.NEUTRAL_ARABIC_WORDS}﴾", "البيت"]
    assert all("[" in piece for piece, arabic in parts if not arabic and piece.strip(" ."))


def test_text_without_arabic_is_one_plain_piece_and_empty_text_is_nothing():
    assert viewmodel.mark_arabic("[plain words]", "en") == (("[plain words]", False),)
    assert viewmodel.mark_arabic("", "en") == ()
    assert viewmodel.mark_arabic(None, "ur") == ()


def test_in_urdu_only_bracketed_words_and_words_copied_from_the_source_are_marked():
    urdu = f"یہ ایک جملہ ہے ﴿{h.NEUTRAL_ARABIC_WORDS}﴾ اور پھر البيت الكبير یہاں، اور کتاب اکیلی"
    parts = viewmodel.mark_arabic(urdu, "ur", h.NEUTRAL_ARABIC)
    assert "".join(piece for piece, _ in parts) == urdu
    assert [piece for piece, arabic in parts if arabic] == [f"﴿{h.NEUTRAL_ARABIC_WORDS}﴾", "البيت الكبير"]
    # Without the source, only the bracketed words can be told from Urdu.
    alone = viewmodel.mark_arabic(urdu, "ur")
    assert [piece for piece, arabic in alone if arabic] == [f"﴿{h.NEUTRAL_ARABIC_WORDS}﴾"]


def test_a_quote_carries_its_translation_in_marked_pieces(session):
    mosque = h.make_mosque(session)
    h.seed_night_one(session, languages=())
    h.add_passage(session, "arabic-passage", text=h.NEUTRAL_ARABIC)
    content = h.full_content("en")
    content["lesson"] = {
        "verse_key": "2:21",
        "id": "lesson-ar",
        "passage_id": "arabic-passage",
        "sentences": [1],
        "quote_translation": f"[the first sentence, with] ﴿{h.NEUTRAL_ARABIC_WORDS}﴾ [kept in Arabic]",
    }
    h.add_primer(session, content)
    view = viewmodel.build_night(session, mosque, h.make_schedule(mosque), None, "en")
    quote = view.lesson.quote
    assert "".join(piece for piece, _ in quote.translation_parts) == quote.translation
    assert [piece for piece, arabic in quote.translation_parts if arabic] == [f"﴿{h.NEUTRAL_ARABIC_WORDS}﴾"]


# -- the large-print sheet's plan ------------------------------------------------


def _night_one_view(session, content=None, language="en"):
    mosque = h.make_mosque(session)
    h.seed_night_one(session, languages=() if content else ("en", "ur"))
    if content:
        h.add_primer(session, content, language=language)
    return viewmodel.build_night(session, mosque, h.make_schedule(mosque), None, language)


@pytest.mark.parametrize("language", ["en", "ur"])
def test_a_short_night_prints_whole(session, language):
    plan = viewmodel.plan_print(_night_one_view(session, language=language))
    assert (plan.show_notes, plan.show_lesson, plan.show_gists) == (True, True, True)
    assert plan.fits and 0 < plan.points <= viewmodel.PRINT_BUDGET


def test_the_estimate_counts_every_part_and_ignores_vowel_marks(session):
    view = _night_one_view(session)
    parts = viewmodel.estimate_print(view)
    assert set(parts) == {"head", "summary", "themes", "listen", "lesson", "foot"}
    assert all(points > 0 for points in parts.values())
    assert viewmodel.estimate_print(view, lesson=False)["lesson"] < parts["lesson"]
    assert viewmodel.estimate_print(view, notes=False)["listen"] < parts["listen"]
    assert viewmodel.estimate_print(view, gists=False)["themes"] < parts["themes"]
    # Marks sit above and below letters and take no room on the line.
    assert viewmodel._printed_width("ab\u064e\u064f\u0650c") == 3


def test_a_long_night_leaves_out_footnotes_first_then_the_lesson_then_the_gists(session):
    view = _night_one_view(session)
    whole = sum(viewmodel.estimate_print(view).values())
    without_notes = sum(viewmodel.estimate_print(view, notes=False).values())
    without_lesson = sum(viewmodel.estimate_print(view, notes=False, lesson=False).values())
    assert whole > without_notes > without_lesson

    def shown(budget: float) -> tuple[bool, bool, bool]:
        plan = viewmodel.plan_print(view, budget=budget)
        return plan.show_notes, plan.show_lesson, plan.show_gists

    assert shown(whole) == (True, True, True)
    assert shown(whole - 1) == (False, True, True)
    assert shown(without_notes - 1) == (False, False, True)
    assert shown(without_lesson - 1) == (False, False, False)
    assert shown(1) == (False, False, False)


def test_when_that_is_not_enough_verses_keep_their_text_only_while_there_is_room(session):
    view = _night_one_view(session)
    bare = sum(
        viewmodel.estimate_print(
            view, notes=False, lesson=False, gists=False, verse_texts=frozenset()
        ).values()
    )
    one = sum(
        viewmodel.estimate_print(
            view, notes=False, lesson=False, gists=False, verse_texts=frozenset({0})
        ).values()
    )
    assert one > bare
    plan = viewmodel.plan_print(view, budget=one)
    assert plan.verse_texts == frozenset({0}) and plan.fits
    assert plan.prints_text(0) and not plan.prints_text(1)
    nothing = viewmodel.plan_print(view, budget=bare)
    assert nothing.verse_texts == frozenset() and nothing.fits
    # Even with no room at all the summary, themes and references print, and the plan says it runs over.
    over = viewmodel.plan_print(view, budget=1)
    assert over.verse_texts == frozenset() and not over.fits


def test_a_plan_that_prints_everything_prints_every_verse(session):
    plan = viewmodel.plan_print(_night_one_view(session))
    assert plan.verse_texts is None
    assert all(plan.prints_text(index) for index in range(5))


def test_a_night_without_a_lesson_or_footnotes_has_nothing_to_leave_out(session):
    content = h.full_content("ur")
    content["lesson"] = None
    for theme in content["themes"]:
        theme["gist"] = ""
    plan = viewmodel.plan_print(_night_one_view(session, content, language="ur"))
    assert (plan.show_notes, plan.show_lesson, plan.show_gists) == (True, True, True)



# -- the in-depth summary --------------------------------------------------------------


def _with(session, *, detail=None, quiz=None, language="en"):
    """Night 1 seeded, with one English (or Urdu) primer carrying the given parts."""
    h.seed_night_one(session, languages=())
    content = h.full_content(language)
    if detail is not None:
        content["detail"] = detail
    if quiz is not None:
        content["quiz"] = quiz
    h.add_primer(session, content, language=language)


def test_a_primer_without_the_two_new_parts_has_neither(session):
    mosque = h.make_mosque(session)
    h.seed_night_one(session)

    view = night_one(session, mosque)

    assert view.detail is None and view.quiz is None
    assert view.cards == ("cover", "summary", "themes", "listen", "lesson", "share")


def test_the_in_depth_summary_comes_in_parts_with_their_spans_and_paragraphs(session):
    mosque = h.make_mosque(session)
    _with(session, detail=h.detail_content())

    detail = night_one(session, mosque).detail

    assert [s.number for s in detail.sections] == [1, 2, 3]
    assert [s.heading for s in detail.sections] == [f"[en detail heading {n}]" for n in (1, 2, 3)]
    assert [(s.start.key, s.end.key) for s in detail.sections] == list(h.DETAIL_SPANS)
    assert detail.sections[0].start.label == "Al-Fatihah 1:1"  # surah names where the app has them
    assert detail.sections[1].paragraphs == ("[en detail 2 paragraph one]", "[en detail 2 paragraph two]")
    assert detail.minutes == 1
    # The night's listen-for verses sit under the part that covers them.
    assert [[v.ref.key for v in s.verses] for s in detail.sections] == [["1:5"], ["2:2", "2:21"], []]
    assert detail.sections[0].verses[0].arabic and detail.sections[0].verses[0].translation is not None


def test_the_reading_time_follows_the_length(session):
    mosque = h.make_mosque(session)
    detail = h.detail_content()
    for section in detail["sections"]:
        section["paragraphs"] = [" ".join(["[word]"] * 100), " ".join(["[word]"] * 100)]
    _with(session, detail=detail)

    assert night_one(session, mosque).detail.minutes == 3  # about 600 words at 200 a minute


def _broken_detail(change) -> dict:
    detail = h.detail_content()
    change(detail)
    return detail


@pytest.mark.parametrize(
    "detail",
    [
        "not a part",
        {},
        {"sections": []},
        {"sections": "none"},
        _broken_detail(lambda d: d["sections"].append("not a section")),
        _broken_detail(lambda d: d["sections"][1].update(heading="  ")),
        _broken_detail(lambda d: d["sections"][1].pop("heading")),
        _broken_detail(lambda d: d["sections"][1].update(paragraphs=[])),
        _broken_detail(lambda d: d["sections"][1].update(paragraphs="one string")),
        _broken_detail(lambda d: d["sections"][1].update(paragraphs=["[fine]", 7])),
        _broken_detail(lambda d: d["sections"][1].update(paragraphs=["[fine]", " "])),
        _broken_detail(lambda d: d["sections"][1].update(to_key="2:999")),
        _broken_detail(lambda d: d["sections"][1].update(from_key=None)),
        _broken_detail(lambda d: d["sections"][0].update(from_key="1:2")),  # the first verse is not covered
        _broken_detail(lambda d: d["sections"][2].update(to_key="2:140")),  # the last verse is not covered
        _broken_detail(lambda d: d["sections"][2].update(to_key="2:142")),  # past the night's end
        _broken_detail(lambda d: d["sections"][1].update(from_key="2:2")),  # a gap
        _broken_detail(lambda d: d["sections"][1].update(from_key="1:7")),  # an overlap
        _broken_detail(lambda d: d["sections"][1].update(to_key="1:7")),  # ends before it starts
        _broken_detail(lambda d: d["sections"].reverse()),  # out of recitation order
        _broken_detail(lambda d: d["sections"].pop(1)),  # a part missing from the middle
    ],
)
def test_a_malformed_in_depth_summary_is_dropped_whole(session, detail):
    mosque = h.make_mosque(session)
    _with(session, detail=detail, quiz=h.quiz_content())

    view = night_one(session, mosque)

    assert view.detail is None  # never half of it
    # Nothing else is lost with it.
    assert view.state == viewmodel.TONIGHT and len(view.summary) == 2
    assert view.quiz is not None and len(view.quiz.questions) == 3


def test_one_part_may_cover_the_whole_night_and_a_part_may_be_one_verse(session):
    mosque = h.make_mosque(session)
    _with(session, detail=h.detail_content(spans=(("1:1", "1:1"), ("1:2", "2:141"))))

    detail = night_one(session, mosque).detail

    assert [(s.start.key, s.end.key) for s in detail.sections] == [("1:1", "1:1"), ("1:2", "2:141")]


# -- the quiz ------------------------------------------------------------------------------


def test_the_quiz_carries_each_question_with_its_options_answer_and_verses(session):
    mosque = h.make_mosque(session)
    _with(session, quiz=h.quiz_content())

    quiz = night_one(session, mosque).quiz

    assert [q.number for q in quiz.questions] == [1, 2, 3]
    first, second, third = quiz.questions
    assert first.question == "[en question 1]" and first.explain == "[en explanation 1]"
    assert first.options == ("[en option 1a]", "[en option 1b]", "[en option 1c]")  # the stored order
    assert (first.answer, second.answer, third.answer) == (2, 3, 1)
    assert first.answer_text == "[en option 1b]" and third.answer_text == "[en option 3a]"
    assert first.id == "quiz-1-5-00000001"
    # The verse, or the run of verses, behind each answer: the stored text and the named translation.
    assert [[v.ref.key for v in q.verses] for q in quiz.questions] == [["1:5"], ["2:2"], ["2:127", "2:128"]]
    assert (third.start.key, third.end.key) == ("2:127", "2:128")
    verse = first.verses[0]
    assert verse.arabic == "[w1-1:5] [w2-1:5] [w3-1:5]"
    assert verse.translation.name == "Saheeh International"
    assert verse.translation.footnotes == ("translator's note on 1:5",)
    assert re.fullmatch(r"[0-9a-f]{12}", quiz.key)


def _broken_quiz(change) -> list:
    quiz = h.quiz_content()
    change(quiz)
    return quiz


@pytest.mark.parametrize(
    "quiz",
    [
        "not a quiz",
        {},
        [],
        _broken_quiz(lambda q: q.append("not a question")),
        _broken_quiz(lambda q: q[1].update(question="")),
        _broken_quiz(lambda q: q[1].pop("explain")),
        _broken_quiz(lambda q: q[1].update(options=["[a]", "[b]"])),
        _broken_quiz(lambda q: q[1].update(options=["[a]", "[b]", "[c]", "[d]"])),
        _broken_quiz(lambda q: q[1].update(options=["[a]", "[b]", "[a] "])),  # two the same
        _broken_quiz(lambda q: q[1].update(options=["[a]", "[b]", ""])),
        _broken_quiz(lambda q: q[1].update(options=["[a]", "[b]", 3])),
        _broken_quiz(lambda q: q[1].update(options="[a] [b] [c]")),
        _broken_quiz(lambda q: q[1].update(answer=0)),
        _broken_quiz(lambda q: q[1].update(answer=4)),
        _broken_quiz(lambda q: q[1].update(answer="2")),
        _broken_quiz(lambda q: q[1].update(answer=True)),
        _broken_quiz(lambda q: q[1].update(answer=None)),
        _broken_quiz(lambda q: q[1].update(from_key="2:999", to_key="2:999")),
        _broken_quiz(lambda q: q[1].update(from_key="2:142", to_key="2:142")),  # outside the night
        _broken_quiz(lambda q: q[1].update(from_key="2:3", to_key="2:2")),  # ends before it starts
        _broken_quiz(lambda q: q[1].update(from_key="2:2", to_key="2:5")),  # a run of four verses
        _broken_quiz(lambda q: q[1].pop("to_key")),
    ],
)
def test_a_malformed_quiz_is_dropped_whole(session, quiz):
    mosque = h.make_mosque(session)
    _with(session, detail=h.detail_content(), quiz=quiz)

    view = night_one(session, mosque)

    assert view.quiz is None  # never a question with a missing option or a wrong answer number
    assert view.state == viewmodel.TONIGHT and view.detail is not None


def test_a_question_whose_verse_cannot_be_shown_is_left_out(session):
    mosque = h.make_mosque(session)
    # 2:30 is not stored at all; 2:40 is stored without a translation; 1:6 to 2:1 runs through unstored verses.
    h.add_verses(session, ["2:40"])
    runs = (("1:5", "1:5"), ("2:30", "2:30"), ("2:40", "2:40"), ("1:6", "2:1"), ("2:127", "2:128"))
    _with(session, quiz=h.quiz_content(runs=runs))

    quiz = night_one(session, mosque).quiz

    assert [q.question for q in quiz.questions] == ["[en question 1]", "[en question 5]"]
    assert [q.number for q in quiz.questions] == [1, 2]  # counted as shown


def test_a_quiz_with_no_question_left_is_not_shown(session):
    mosque = h.make_mosque(session)
    _with(session, quiz=h.quiz_content(runs=(("2:30", "2:30"), ("2:31", "2:33"))))

    assert night_one(session, mosque).quiz is None


def test_the_two_parts_in_urdu_keep_the_same_keys_and_answers(session):
    mosque = h.make_mosque(session)
    h.seed_night_one(session, extras=True)

    english = night_one(session, mosque, "en")
    urdu = night_one(session, mosque, "ur")

    assert urdu.detail.sections[0].heading == "[ur detail heading 1]"
    assert urdu.detail.sections[0].start.surah_name_lang == "ar"  # the Arabic name on an Urdu page
    assert [(s.start.key, s.end.key) for s in urdu.detail.sections] == list(h.DETAIL_SPANS)
    assert urdu.quiz.questions[0].question == "[ur question 1]"
    assert urdu.quiz.questions[0].verses[0].translation.name == "Bayan-ul-Quran"
    assert urdu.quiz.questions[0].verses[0].translation.language == "ur"
    assert [q.answer for q in urdu.quiz.questions] == [q.answer for q in english.quiz.questions]
    # One name for the set in both languages, so the tab can remember it across a change of language.
    assert urdu.quiz.key == english.quiz.key


def test_the_quiz_has_its_own_ai_line_in_each_language(session):
    mosque = h.make_mosque(session)
    h.seed_night_one(session, extras=True)

    assert night_one(session, mosque).quiz_ai_label == (
        "Questions written by AI from the Saheeh International translation, checked by code"
    )
    urdu = night_one(session, mosque, "ur").quiz_ai_label
    assert "Saheeh International" in urdu and "اردو" in urdu  # written in English, then translated


def test_a_past_night_carries_both_parts_too(session):
    mosque = h.make_mosque(session, fixed_night=2)
    h.seed_night_one(session, extras=True)

    view = build_night(session, mosque, h.make_schedule(mosque, tonight=2), 1, "en")

    assert view.state == viewmodel.PAST and not view.is_tonight
    assert len(view.detail.sections) == 3 and len(view.quiz.questions) == 3
