"""The check of the Quran quoted inside book quotes (scripts/check_quotes.py).

Every "verse" and every "book sentence" in this file is made up for the
tests: plain sentences about a boy, a market, a cat and a train, filed under
surah numbers the Quran does not have (201 to 203). There is no Quran, hadith
or tafsir text here. The two tests that need real stored text take it by
verse key from the file in data/qul/ and never spell it out.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import check_quotes as cq

# -- made-up "verses", written as the stored file writes: no marks, every alef plain --

VERSES = {
    "201:1": "ذهب الولد الى السوق صباحا",  # the boy went to the market in the morning
    "201:2": "واشترى خبزا وتفاحا طازجا",  # and bought bread and fresh apples
    "201:3": "ثم عاد الى البيت مسرورا",  # then went back home, glad
    "201:4": "يا صديقي هذا كتاب مفيد",  # my friend, this is a useful book
    "201:5": "جاء اصدقاء الطفل مساء",  # the child's friends came in the evening
    "202:1": "القطة نائمة فوق الكرسي الاخضر",  # the cat is asleep on the green chair
    "202:2": "ذهب الولد الى المدرسة مبكرا",  # the boy went to school early
    "202:3": "هذا اخر يوم في الاسبوع",  # this is the last day of the week
    "203:1": "يسافر القطار السريع من المدينة الى القرية كل اسبوع",  # the fast train goes from town to village weekly
    "203:2": "وجد الطفل كتابا قديما",  # the child found an old book
}

FATHA = "\N{ARABIC FATHA}"
DAMMA = "\N{ARABIC DAMMA}"
TATWEEL = "\N{ARABIC TATWEEL}"
OPEN, CLOSE = cq.ORNATE_OPEN, cq.ORNATE_CLOSE
ELLIPSIS = "\N{HORIZONTAL ELLIPSIS}"
FOOTNOTE = "[\N{NOT SIGN}\N{ARABIC-INDIC DIGIT THREE}]"  # an edition's footnote reference
VERSE_END = "\N{ARABIC END OF AYAH}\N{ARABIC-INDIC DIGIT ONE}"
NOTE_3 = "(\N{ARABIC-INDIC DIGIT THREE})"  # a footnote's number as the books print it after a word
# made-up footnotes, as a passage is stored with them: "another book", "in one copy: <the word>"
FOOTNOTES = ["(\N{ARABIC-INDIC DIGIT ONE}) كتاب اخر.", NOTE_3 + " في نسخة: «صباحا»."]


def marked(text: str) -> str:
    """The same words written with vowel marks: a fatha after every letter."""
    return "".join(char + FATHA if cq.is_letter(char) else char for char in text)


def ornate(text: str) -> str:
    return f"{OPEN}{text}{CLOSE}"


@pytest.fixture(scope="module")
def stored() -> cq.Stored:
    return cq.Stored(VERSES)


def only(pieces: list[cq.Piece]) -> cq.Piece:
    assert len(pieces) == 1, [(piece.status, piece.mark) for piece in pieces]
    return pieces[0]


def said(piece: cq.Piece, text: str, stored: cq.Stored) -> str:
    return " | ".join(cq.differences(piece, text, stored))


# -- the comparison -------------------------------------------------------------


def test_a_piece_that_is_a_run_of_whole_stored_words_matches(stored):
    text = "قال الكاتب: " + ornate(marked("الولد الى السوق")) + " أي ذهب ليشتري."
    piece = only(cq.find_pieces(text, stored))
    assert (piece.status, piece.mark) == (cq.MATCHED, cq.ORNATE)
    assert stored.label(piece.place) == "201:1"
    assert stored.text(piece.place) == "الولد الى السوق"  # copied from the stored text
    assert not piece.divided_differently and not piece.after_and
    assert cq.differences(piece, text, stored) == []


def test_a_piece_may_run_from_one_verse_into_the_next(stored):
    text = ornate(marked("السوق صباحا واشترى خبزا"))
    piece = only(cq.find_pieces(text, stored))
    assert piece.status == cq.MATCHED
    assert stored.label(piece.place) == "201:1 to 201:2"


def test_a_last_word_that_lost_its_final_letter_is_seen(stored):
    """The fault a reader found on night 19: as a plain substring the piece is still there."""
    text = "ثم قال: " + ornate(marked("ذهب الولد الى السوق صباح")) + "."
    piece = only(cq.find_pieces(text, stored))
    whole = "".join(VERSES["201:1"].split())
    assert piece.letters in whole  # which is how a substring check misses it
    assert piece.status == cq.DIFFERS and piece.cost == 1
    assert stored.label(piece.place) == "201:1"
    assert stored.text(piece.place) == VERSES["201:1"]
    lines = cq.differences(piece, text, stored)
    assert len(lines) == 1
    assert "the piece lacks ARABIC LETTER ALEF (U+0627), letter 5 of 5 of the stored word" in lines[0]
    assert "(201:1)" in lines[0]


def test_a_first_word_that_lost_its_first_letter_is_seen(stored):
    text = ornate(marked("هب الولد الى السوق"))
    piece = only(cq.find_pieces(text, stored))
    assert piece.status == cq.DIFFERS and not piece.after_and
    assert "the piece lacks ARABIC LETTER THAL (U+0630), letter 1 of 3" in said(piece, text, stored)


def test_a_letter_changed_in_the_middle_is_named(stored):
    text = ornate(marked("ذهب الولد الى الشوق صباحا"))
    piece = only(cq.find_pieces(text, stored))
    assert piece.status == cq.DIFFERS and piece.cost == 1
    line = said(piece, text, stored)
    assert "word 4 of the piece" in line
    assert "has ARABIC LETTER SHEEN (U+0634) where the stored text has ARABIC LETTER SEEN (U+0633)" in line
    assert "letter 3 of 5 of the stored word" in line


def test_a_letter_added_is_named(stored):
    text = ornate(marked("ذهب الوالد الى السوق صباحا"))
    piece = only(cq.find_pieces(text, stored))
    assert piece.status == cq.DIFFERS and piece.cost == 1
    assert "has ARABIC LETTER ALEF (U+0627) that the stored text does not have" in said(piece, text, stored)


def test_a_word_left_out_is_a_difference(stored):
    text = ornate(marked("ذهب الولد الى صباحا"))
    piece = only(cq.find_pieces(text, stored))
    assert piece.status == cq.DIFFERS and piece.cost == len("السوق")


def test_words_in_quran_brackets_that_no_verse_is_near_are_listed_as_not_found(stored):
    text = ornate(marked("قال المعلم للتلاميذ اجلسوا"))
    piece = only(cq.find_pieces(text, stored))
    assert piece.status == cq.NOT_FOUND and piece.place is None


def test_one_letter_quoted_alone_is_counted_and_not_compared(stored):
    piece = only(cq.find_pieces("حرف " + ornate("و" + FATHA) + " هنا للعطف", stored))
    assert piece.status == cq.PARTICLE


# -- each rule of the normalisation, one at a time --------------------------------


def test_rule_1_marks_are_not_compared(stored):
    plain = only(cq.find_pieces(ornate("ذهب الولد الى السوق صباحا"), stored))
    with_marks = only(cq.find_pieces(ornate(marked("ذهب الولد الى السوق صباحا")), stored))
    other_marks = only(cq.find_pieces(ornate(marked("ذهب الولد الى السوق صباحا").replace(FATHA, DAMMA)), stored))
    dagger = only(cq.find_pieces(ornate("ذهب الولد ال\N{ARABIC LETTER SUPERSCRIPT ALEF}ى السوق صباحا"), stored))
    assert {plain.status, with_marks.status, other_marks.status, dagger.status} == {cq.MATCHED}
    # ...which is also why a wrong vowel cannot be seen: the report must say so.
    lines = cq.report([], stored, [], show_all=False, context=False, read_on=False)
    assert any("VOWEL MARKS ARE NOT CHECKED" in line for line in lines)


def test_rule_2_the_stretching_stroke_and_the_small_letters_are_not_compared(stored):
    text = ornate("ذهب الول" + TATWEEL + TATWEEL + "د الى السوق\N{ARABIC SMALL WAW} صباحا")
    assert only(cq.find_pieces(text, stored)).status == cq.MATCHED


@pytest.mark.parametrize(
    "form",
    [
        "\N{ARABIC LETTER ALEF WITH HAMZA ABOVE}",
        "\N{ARABIC LETTER ALEF WITH HAMZA BELOW}",
        "\N{ARABIC LETTER ALEF WITH MADDA ABOVE}",
        "\N{ARABIC LETTER ALEF WASLA}",
    ],
)
def test_rule_3_every_form_of_alef_is_alef(stored, form):
    # "this is the last day of the week", its second word written with each form in turn
    text = ornate(f"هذا {form}خر يوم في الاسبوع")
    piece = only(cq.find_pieces(text, stored))
    assert piece.status == cq.MATCHED and stored.label(piece.place) == "202:3"


def test_rule_4_where_a_word_is_divided_is_not_compared_but_it_is_noted(stored):
    joined = only(cq.find_pieces(ornate(marked("ياصديقي هذا كتاب مفيد")), stored))
    parted = only(cq.find_pieces(ornate(marked("يا صديقي هذا كتاب مفيد")), stored))
    assert joined.status == parted.status == cq.MATCHED
    assert joined.divided_differently and not parted.divided_differently


def test_rule_4_still_needs_both_ends_on_a_stored_word_boundary(stored):
    # "...ديقي هذا كتاب": the letters stand in the verse, but they begin inside a word
    piece = only(cq.find_pieces(ornate(marked("ديقي هذا كتاب")), stored))
    assert piece.status == cq.DIFFERS


def test_rule_5_an_editions_mark_inside_a_piece_only_parts_words(stored):
    text = ornate(marked("ذهب الولد") + f" {FOOTNOTE} " + marked("الى السوق صباحا") + f" {VERSE_END} * " + marked("واشترى [خبزا]"))
    piece = only(cq.find_pieces(text, stored))
    assert piece.status == cq.MATCHED
    assert stored.label(piece.place) == "201:1 to 201:2"
    marks = cq.inner_marks(text, piece)
    assert FOOTNOTE in marks and "*" in marks and "\N{ARABIC-INDIC DIGIT ONE}" in "".join(marks)


def test_rule_6_an_ellipsis_parts_a_quotation_in_two(stored):
    text = ornate(marked("ذهب الولد") + f" {ELLIPSIS} " + marked("وتفاحا طازجا"))
    first, second = cq.find_pieces(text, stored)
    assert (first.status, second.status) == (cq.MATCHED, cq.MATCHED)
    assert stored.label(second.place) == "201:2"


def test_rule_7_the_older_spelling_of_a_final_hamza_after_alef(stored):
    older = "اصدقا\N{ARABIC LETTER WAW WITH HAMZA ABOVE}ا"
    piece = only(cq.find_pieces(ornate(f"جاء {older} الطفل"), stored))
    assert piece.status == cq.MATCHED and stored.label(piece.place) == "201:5"
    # Only at the end of a word, and only after an alef.
    inside = only(cq.find_pieces(ornate("جاء اصدق\N{ARABIC LETTER WAW WITH HAMZA ABOVE}ا الطفل"), stored))
    assert inside.status == cq.DIFFERS


def test_rule_8_a_piece_that_begins_after_the_and_of_a_stored_word_matches_and_is_noted(stored):
    text = "قوله " + ornate(marked("اشترى خبزا")) + " أي ابتاع."
    piece = only(cq.find_pieces(text, stored))
    assert piece.status == cq.MATCHED and piece.after_and
    assert stored.label(piece.place) == "201:2"
    assert stored.text(piece.place) == "واشترى خبزا"


def test_rule_8_is_for_the_first_letter_waw_alone(stored):
    # A waw lost inside a word, or another first letter lost, is still a difference.
    inside = only(cq.find_pieces(ornate(marked("ذهب الولد الى السق صباحا")), stored))
    first = only(cq.find_pieces(ornate(marked("م عاد الى البيت مسرورا")), stored))
    assert inside.status == cq.DIFFERS and first.status == cq.DIFFERS
    assert not inside.after_and and not first.after_and


@pytest.mark.parametrize(
    ("book", "book_letter", "stored_letter"),
    [
        # the cat ... : teh marbuta written as heh
        ("القطه نائمة فوق الكرسي الاخضر", "ARABIC LETTER HEH", "ARABIC LETTER TEH MARBUTA"),
        # ... to the market ... : alef maksura written as yeh
        ("ذهب الولد الي السوق صباحا", "ARABIC LETTER YEH", "ARABIC LETTER ALEF MAKSURA"),
        # ... asleep ... : hamza on a yeh written as hamza on the line
        ("القطة نا\N{ARABIC LETTER HAMZA}مة فوق الكرسي الاخضر", "ARABIC LETTER HAMZA", "ARABIC LETTER YEH WITH HAMZA ABOVE"),
    ],
)
def test_letters_that_are_not_folded_on_purpose_still_differ(stored, book, book_letter, stored_letter):
    text = ornate(book)
    piece = only(cq.find_pieces(text, stored))
    assert piece.status == cq.DIFFERS and piece.cost == 1
    assert f"has {book_letter} " in said(piece, text, stored)
    assert f"where the stored text has {stored_letter} " in said(piece, text, stored)


# -- finding the pieces: what is a quotation and what is not ------------------------


def test_round_brackets_hold_a_quotation_only_when_it_matches(stored):
    quotation = "(" + marked("الولد الى السوق") + ")"
    aside = "(وهذا رأي الكاتب نفسه)"
    short_plain = "(الولد الى السوق)"  # three words, no vowel marks: too little to tell
    long_plain = "(ذهب الولد الى السوق)"
    assert only(cq.find_pieces(f"قال {quotation} ثم سكت", stored)).mark == cq.ROUND
    assert cq.find_pieces(f"قال {aside} ثم سكت", stored) == []
    assert cq.find_pieces(f"قال {short_plain} ثم سكت", stored) == []
    assert only(cq.find_pieces(f"قال {long_plain} ثم سكت", stored)).status == cq.MATCHED


def test_a_quotation_in_round_brackets_with_one_letter_wrong_is_seen(stored):
    text = "وقوله (" + marked("ذهب الولد الى الشوق صباحا") + ") معناه كذا"
    piece = only(cq.find_pieces(text, stored))
    assert (piece.status, piece.mark, piece.cost) == (cq.DIFFERS, cq.ROUND, 1)


def test_other_brackets_are_not_taken_for_quotations(stored):
    text = "قال [الولد الى السوق] ثم «الولد الى السوق» ثم سكت"
    assert cq.find_pieces(text, stored) == []


def test_a_quotation_with_no_bracket_is_found_when_it_is_written_with_vowel_marks(stored):
    book = "نحو قوله:\n" + marked("يسافر القطار السريع من المدينة") + "\nوقيل غير ذلك"
    piece = only(cq.find_pieces(book, stored))
    assert (piece.status, piece.mark) == (cq.MATCHED, cq.NO_BRACKETS)
    assert stored.label(piece.place) == "203:1"
    # The same words woven into the author's own unmarked prose are his words, not a quotation.
    assert cq.find_pieces("وكان يسافر القطار السريع من المدينة في زمانهم", stored) == []
    # Fewer than three words is too little to tell.
    assert cq.find_pieces("نحو قوله: " + marked("القطار السريع") + " وقيل", stored) == []


def test_a_miswritten_word_inside_an_unbracketed_quotation_is_seen(stored):
    book = "نحو قوله: " + marked("يسافر القطار السريع من المدينه الى القرية كل اسبوع")
    piece = only(cq.find_pieces(book, stored))
    assert piece.status == cq.DIFFERS and not piece.edge and piece.cost == 1
    assert "has ARABIC LETTER HEH (U+0647) where the stored text has ARABIC LETTER TEH MARBUTA (U+0629)" in said(piece, book, stored)


def test_a_miswritten_word_at_the_edge_of_an_unbracketed_quotation_is_listed_apart(stored):
    book = "نحو قوله: " + marked("يسافر القطار السريع من المدينة الى القريه")
    piece = only(cq.find_pieces(book, stored))
    assert piece.status == cq.DIFFERS and piece.edge


def test_a_reference_after_a_quotation_is_not_a_piece_and_chooses_the_verse(stored):
    # "the boy went to" stands in 201:1 and in 202:2
    words = marked("ذهب الولد الى")
    plain = only(cq.find_pieces(ornate(words) + " ثم مضى", stored))
    named = only(cq.find_pieces(ornate(words) + " [اسم السورة: \N{ARABIC-INDIC DIGIT TWO}] ثم مضى", stored))
    wrong = only(cq.find_pieces(ornate(words) + " [اسم السورة: \N{ARABIC-INDIC DIGIT SEVEN}] ثم مضى", stored))
    assert plain.places == named.places == 2
    assert stored.label(plain.place) == "201:1" and plain.reference is None
    assert stored.label(named.place) == "202:2" and named.reference == 2 and named.reference_agrees is True
    assert wrong.reference == 7 and wrong.reference_agrees is False


def test_the_editions_footnote_after_a_piece_is_found_by_its_number(stored):
    text = "قال: (" + marked("ذهب الولد الى السوق صباح") + ") " + NOTE_3 + " ثم " + ornate(marked("القطة نائمة")) + " وسكت."
    first, second = cq.find_pieces(text, stored)
    assert first.status == cq.DIFFERS and first.mark == cq.ROUND
    assert cq.footnotes_after(text, first.end, FOOTNOTES) == [FOOTNOTES[1]]  # as stored, and only that one
    assert cq.footnotes_after(text, first.end, FOOTNOTES + ["(3) the same number on the next page"]) == [
        FOOTNOTES[1], "(3) the same number on the next page",
    ]
    assert cq.footnotes_after(text, first.end, []) == []
    assert cq.footnotes_after(text, second.end, FOOTNOTES) == []  # no number follows that piece


def test_among_several_verses_the_quotes_own_come_first(stored):
    words = ornate(marked("ذهب الولد الى"))
    about_school = cq.About((("202:1", "202:3"), ("201:1", "202:3")))
    assert stored.label(only(cq.find_pieces(words, stored, about_school)).place) == "202:2"
    about_market = cq.About((("201:1", "201:5"),))
    assert stored.label(only(cq.find_pieces(words, stored, about_market)).place) == "201:1"


def test_a_verse_the_same_quote_quotes_without_doubt_outweighs_the_quotes_own_span(stored):
    # "school early" stands only in 202:2, so "the boy went to" beside it is 202:2 as well.
    text = ornate(marked("ذهب الولد الى")) + " ثم قال " + ornate(marked("المدرسة مبكرا"))
    about_market = cq.About((("201:1", "201:5"),))
    first, second = cq.find_pieces(text, stored, about_market)
    assert stored.label(first.place) == stored.label(second.place) == "202:2"


def test_a_single_word_one_letter_from_a_word_of_the_quoted_verse_is_noted(stored):
    # "a book" in its other case ending is a real word of 203:2, far from 201:4, which the same
    # quote quotes without doubt and where the word stands one letter shorter: worth a look.
    text = ornate(marked("هذا كتاب مفيد")) + " وقوله " + ornate(marked("كتابا"))
    first, second = cq.find_pieces(text, stored)
    assert (first.status, second.status) == (cq.MATCHED, cq.MATCHED)
    assert stored.label(first.place) == "201:4" and stored.label(second.place) == "203:2"
    assert second.one_letter_from == "201:4"
    # A single word that stands in the quoted verse itself is simply that verse's word.
    first, second = cq.find_pieces(ornate(marked("هذا كتاب مفيد")) + " " + ornate(marked("كتاب")), stored)
    assert stored.label(second.place) == "201:4" and not second.one_letter_from


# -- the Arabic kept inside a translation ------------------------------------------


ARABIC = "قال الكاتب: " + ornate(marked("ذهب الولد الى السوق")) + " ثم سكت."


def test_arabic_copied_from_the_quote_passes(stored):
    english = "The writer said: " + ornate(marked("ذهب الولد الى السوق")) + " and then fell silent."
    urdu = "مصنف نے کہا: " + ornate(marked("ذهب الولد الى السوق")) + " پھر خاموش ہو گئے۔"
    assert cq.retyped_in(english, "en", ARABIC, stored) == []
    assert cq.retyped_in(urdu, "ur", ARABIC, stored) == []
    assert len(cq.translation_stretches(english, "en")) == 1
    assert len(cq.translation_stretches(urdu, "ur")) == 1  # the Urdu words themselves are not held to the quote


@pytest.mark.parametrize("language", ["en", "ur"])
def test_a_piece_in_the_translation_with_another_letter_is_listed(stored, language):
    lead = "The writer said: " if language == "en" else "مصنف نے کہا: "
    translation = lead + ornate(marked("ذهب الولد الى الشوق"))
    (found,) = cq.retyped_in(translation, language, ARABIC, stored)
    assert found.language == language
    assert "it differs from the quote's Arabic" in found.why
    assert "ARABIC LETTER SHEEN (U+0634) where the quote's Arabic has ARABIC LETTER SEEN (U+0633)" in found.why
    assert found.text == marked("ذهب الولد الى الشوق")  # as the translation has it


def test_a_piece_in_the_translation_with_other_marks_is_listed(stored):
    retyped = marked("ذهب الولد الى السوق").replace(FATHA, DAMMA, 1)
    (found,) = cq.retyped_in("He said: " + ornate(retyped), "en", ARABIC, stored)
    assert "its marks are not the quote's own" in found.why


def test_arabic_in_the_translation_that_is_not_in_the_quote_is_listed(stored):
    from_elsewhere = "He said: " + ornate(marked("القطة نائمة فوق الكرسي"))
    made_up = "He said: " + ornate(marked("قال المعلم للتلاميذ اجلسوا"))
    (first,) = cq.retyped_in(from_elsewhere, "en", ARABIC, stored)
    (second,) = cq.retyped_in(made_up, "en", ARABIC, stored)
    assert "not in the quote's Arabic; the same letters stand in the stored Quran at 202:1" in first.why
    assert second.why == "it is not in the quote's Arabic"


def test_in_urdu_words_with_vowel_marks_outside_brackets_are_held_to_the_quote(stored):
    kept = "مصنف نے کہا " + marked("ذهب الولد") + " پھر خاموش ہو گئے۔"
    changed = "مصنف نے کہا " + marked("ذهب الوالد") + " پھر خاموش ہو گئے۔"
    assert cq.retyped_in(kept, "ur", ARABIC, stored) == []
    assert len(cq.retyped_in(changed, "ur", ARABIC, stored)) == 1


# -- the real stored text, taken by key and never spelled out ----------------------


@pytest.fixture(scope="module")
def real() -> cq.Stored:
    return cq.read_stored()


def test_the_stored_quran_is_read_whole_and_holds_no_marks(real):
    assert real.verses == 6236
    assert len(real.surahs) == 114
    assert real.with_marks == 0  # the reason vowel marks cannot be checked


@pytest.mark.parametrize("key", ["17:37", "2:255", "9:117"])
def test_a_real_verse_cut_by_code_matches_and_differs_when_its_last_letter_is_cut(real, key):
    place = real.verse_place(key)
    verse = real.text(place)
    about = cq.About(((key, key),))
    whole = only(cq.find_pieces(ornate(verse), real, about))
    assert whole.status == cq.MATCHED and real.label(whole.place) == key

    cut = ornate(verse[:-1])
    piece = only(cq.find_pieces(cut, real, about))
    assert piece.status == cq.DIFFERS and piece.cost == 1
    assert real.label(piece.place) == key
    (line,) = cq.differences(piece, cut, real)
    assert line.startswith(f"the piece lacks {cq.letter_name(verse[-1])}")


# -- the script as a whole ----------------------------------------------------------


def bundle(language: str, lesson_translation: str, deeper_translation: str) -> dict:
    lesson_sentences = ["قال الكاتب: " + ornate(marked("ذهب الولد الى السوق صباح")) + f" {NOTE_3}. ", "ثم سكت."]
    deeper_sentences = ["باب في القطط. ", "قوله " + ornate(marked("القطة نائمة فوق الكرسي")) + f" {FOOTNOTE} أي مستريحة."]
    return {
        "format": 1,
        "primer": {
            "from_key": "201:1", "to_key": "201:5", "language": language,
            "content": {
                "themes": [{
                    "title": "t", "from_key": "201:1", "to_key": "201:5", "gist": "g",
                    "deeper": [{
                        "id": "deeper-made-up-1", "passage_id": "p-deeper", "sentences": [2],
                        "quote_translation": deeper_translation,
                    }],
                }],
                "lesson": {
                    "verse_key": "201:1", "id": "lesson-made-up-1", "passage_id": "p-lesson", "sentences": [1],
                    "quote_translation": lesson_translation,
                },
            },
        },
        "passages": [
            {"passage_id": "p-lesson", "sentences": lesson_sentences, "text": "".join(lesson_sentences),
             "book_title": "A made-up book", "pages": [{"vol": "2", "page": 7}], "footnotes": FOOTNOTES},
            {"passage_id": "p-deeper", "sentences": deeper_sentences, "text": "".join(deeper_sentences),
             "book_title": "Another made-up book", "pages": [{"page": 12}]},
        ],
    }


@pytest.fixture()
def folder(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setattr(cq, "read_stored", lambda directory=None: cq.Stored(VERSES))
    lesson = ornate(marked("ذهب الولد الى السوق صباح"))
    deeper = ornate(marked("القطة نائمة فوق الكرسي"))
    english = bundle("en", f"The writer said: {lesson}.", f"His words {deeper} mean: at rest.")
    urdu = bundle("ur", f"مصنف نے کہا: {lesson}۔", "اس کا قول " + ornate(marked("القطه نائمة فوق الكرسي")) + " یعنی آرام سے۔")
    (tmp_path / "201-1_201-5.en.json").write_text(json.dumps(english, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "201-1_201-5.ur.json").write_text(json.dumps(urdu, ensure_ascii=False), encoding="utf-8")
    return tmp_path


def test_the_script_reports_and_never_fails_a_build(folder, capsys):
    before = sorted((path.name, path.stat().st_mtime_ns, path.stat().st_size) for path in folder.iterdir())
    assert cq.main(["--primers", str(folder), "--all", "--context"]) == 0  # differences are not a failure
    out = capsys.readouterr().out
    assert sorted((path.name, path.stat().st_mtime_ns, path.stat().st_size) for path in folder.iterdir()) == before

    assert "Read: 2 quote(s) from 2 bundle(s)." in out
    assert "VOWEL MARKS ARE NOT CHECKED" in out
    # the lesson's quotation lost its last letter
    assert "== 1. Pieces that differ from the stored Quran: 1 ==" in out
    assert "lesson-made-up-1: the lesson on 201:1" in out
    assert "A made-up book, vol. 2, p. 7" in out
    assert "the nearest stored words, 201:1: " + VERSES["201:1"] in out
    assert "the piece lacks ARABIC LETTER ALEF (U+0627), letter 5 of 5" in out
    # the footnote whose number follows that piece is printed as stored, and no other footnote
    assert "the edition's footnote of that number, stored with the passage and not shown on a page: " + FOOTNOTES[1] in out
    assert FOOTNOTES[0] not in out
    # the Urdu translation of the other quote retyped a letter
    assert "== 4. Arabic in a translation that is not copied from its own quote: 1 ==" in out
    assert "in the Urdu translation" in out
    assert "ARABIC LETTER HEH (U+0647) where the quote's Arabic has ARABIC LETTER TEH MARBUTA (U+0629)" in out
    # the other quote explains a verse outside its range, and the page hides the footnote mark
    assert "6a. Quotes none of whose pieces is from their own night's range: 1 of 2" in out
    assert "deeper-made-up-1 (night -, deeper on 201:1 to 201:5): it quotes 202:1" in out
    assert FOOTNOTE not in out
    # the table
    table = [line.split() for line in out.splitlines() if line.strip().startswith("all ")]
    assert table == [["all", "2", "2", "2", "1", "1", "0", "0", "1"]]


def test_the_script_cannot_run_without_bundles(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cq, "read_stored", lambda directory=None: cq.Stored(VERSES))
    assert cq.main(["--primers", str(tmp_path)]) == 2
    assert "It cannot run" in capsys.readouterr().err


def test_the_script_cannot_run_without_the_stored_quran(folder, monkeypatch, capsys):
    monkeypatch.setattr(cq, "read_stored", lambda directory=None: cq.Stored({}))
    assert cq.main(["--primers", str(folder)]) == 2
    assert "no stored Quran text" in capsys.readouterr().err


def test_the_scripts_own_code_spells_no_arabic():
    """Every letter the code names is named by its Unicode name: nothing that could be scripture is typed in it."""
    source = (Path(cq.__file__)).read_text(encoding="utf-8")
    assert all(ord(char) < 128 for char in source)
