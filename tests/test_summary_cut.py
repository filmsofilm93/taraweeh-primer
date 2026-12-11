"""The in-depth summary's last step (11 Dec 2026): what is still at fault is taken out, and the rest is kept.

Until then one sentence still at fault after the one mending cost a night
its whole summary. Now code takes the sentence out of its paragraph
(``detail.take_out``), with every later sentence of the paragraph that
points back at it (``detail.leans``); a paragraph left empty goes; and the
summary is left out only when a heading is at fault or too little would be
left (``detail.cut_problem``). Every paragraph is stored with an id that
code builds from its English words (``checks.paragraph_id``), and the Urdu
summary carries the same ids. A translated paragraph still at fault after
its one retry is taken out of that language alone
(``translate.without_paragraphs_at_fault``).

Every string here is a placeholder: no scripture and no real summary.
"""

from __future__ import annotations

import pytest

from app import versions
from app.pipeline import checks, detail, prompts, translate
from app.quran_meta import get_meta
from tests.helpers_pipeline import good_detail
from tests.test_wording import SUMMARY_LINES, Lines, Scripted, _words_of

SPANS = (("1:1", "1:7"), ("2:1", "2:3"), ("2:4", "2:5"))


def line(section: int, paragraph: int, place: int) -> str:
    """One plain sentence that points back at nothing and joins on to nothing."""
    return f"The passage tells [point {section}{paragraph}{place}] in plain words here now."


def paragraph(section: int, number: int, **other) -> str:
    """Three sentences; ``s2="..."`` puts another sentence in the second place."""
    return " ".join(other.get(f"s{place}") or line(section, number, place) for place in (1, 2, 3))


def summary(**changed) -> dict:
    """Three sections of two paragraphs of three sentences: 18 sentences, 180 words."""
    made = {
        "sections": [
            {
                "from_key": a, "to_key": b, "heading": f"[section {n} heading]",
                "paragraphs": [paragraph(n, 1), paragraph(n, 2)],
            }
            for n, (a, b) in enumerate(SPANS, start=1)
        ]
    }
    for where, text in changed.items():  # "p21" is section 2, paragraph 1
        made["sections"][int(where[1]) - 1]["paragraphs"][int(where[2]) - 1] = text
    return made


def make(llm):
    report = Lines()
    made = detail.make_detail(
        llm, from_key="1:1", to_key="2:5", translation_name="[translation name]", lines=SUMMARY_LINES,
        themes=[], label="[label]", report=report, meta=get_meta(),
    )
    return made, report


FIRST = {"2.2": {"words": "[words at fault]", "kind": "not_said"}}


def mended(*paragraphs: str) -> dict:
    """Section 2 as the one mending returns it."""
    return {2: {"heading": "[section 2 heading]", "paragraphs": list(paragraphs)}}


# -- a sentence still at fault ----------------------------------------------------------------


def test_the_fixture_is_a_sound_summary_and_comes_out_word_for_word_with_its_ids():
    llm = Scripted(summary())
    made, report = make(llm)
    assert _words_of(made) == summary() and not llm.mends and not report.drops
    assert detail.sentence_count(made) == 18


def test_a_sentence_still_at_fault_after_the_mending_is_taken_out_and_the_rest_is_kept():
    again = mended(paragraph(2, 1, s2="The passage widens [a condition] in plain words here."), paragraph(2, 2))
    still = {"2.2": {"words": "widens [a condition]", "kind": "condition"}}
    llm = Scripted(summary(), readings=[FIRST, still], mended=again)
    made, report = make(llm)

    assert made is not None and len(llm.mends) == 1 and len(llm.read) == 2  # nothing is written a second time
    section = made["sections"][1]
    assert section["paragraphs"] == [f"{line(2, 1, 1)} {line(2, 1, 3)}", paragraph(2, 2)]
    assert "[a condition]" not in str(made)
    # The sections that were not at fault are exactly as they were written.
    assert _words_of(made)["sections"][0] == summary()["sections"][0]
    assert _words_of(made)["sections"][2] == summary()["sections"][2]
    # The cut is named in the report, with the reader's reason.
    assert len(report.drops) == 1
    assert "The passage widens [a condition] in plain words here." in report.drops[0]
    assert "widens [a condition]" in report.drops[0] and prompts.DETAIL_FAULTS["condition"] in report.drops[0]
    assert "section 2, paragraph 1" in report.drops[0]
    assert any("code took out 1 of the summary's 18 sentences" in note for note in report.notes)
    # The ids are those of the words that are left.
    assert section["paragraph_ids"] == checks.paragraph_ids(section)
    assert section["paragraph_ids"][0] != checks.paragraph_id("2:1", "2:3", again[2]["paragraphs"][0])
    assert checks.paragraph_ids_problems(made) == []


def test_a_sentence_no_verse_was_found_for_is_taken_out():
    llm = Scripted(summary(), readings=[FIRST, {"2.5": {"verses": ""}}], mended=mended(paragraph(2, 1), paragraph(2, 2)))
    made, report = make(llm)
    assert made["sections"][1]["paragraphs"] == [paragraph(2, 1), f"{line(2, 2, 1)} {line(2, 2, 3)}"]
    assert line(2, 2, 2) in report.drops[0] and prompts.DETAIL_FAULTS["not_said"] in report.drops[0]


def test_a_later_sentence_that_points_back_goes_with_it_and_one_that_stands_alone_stays():
    leaning = "They are promised [a reward] in plain words here."
    again = mended(
        f"{line(2, 1, 1)} The passage speaks of [some people] in plain words. {leaning} {line(2, 1, 3)}",
        paragraph(2, 2),
    )
    still = {"2.2": {"words": "[some people]", "kind": "not_said"}}
    llm = Scripted(summary(), readings=[FIRST, still], mended=again)
    made, report = make(llm)
    assert made["sections"][1]["paragraphs"][0] == f"{line(2, 1, 1)} {line(2, 1, 3)}"
    assert len(report.drops) == 2
    assert leaning in report.drops[1] and "no fault of its own" in report.drops[1]
    assert any("(1 still at fault, 1 that pointed back at one of those)" in note for note in report.notes)


def test_the_next_paragraph_loses_its_opening_when_that_points_back_at_a_last_sentence_taken_out():
    opening = "This is told [again] in plain words here."
    again = mended(paragraph(2, 1), f"{opening} {line(2, 2, 2)} {line(2, 2, 3)}")
    still = {"2.3": {"words": "[point 213]", "kind": "revered"}}
    llm = Scripted(summary(), readings=[FIRST, still], mended=again)
    made, report = make(llm)
    assert made["sections"][1]["paragraphs"] == [f"{line(2, 1, 1)} {line(2, 1, 2)}", f"{line(2, 2, 2)} {line(2, 2, 3)}"]
    assert opening in report.drops[1] and "opens by pointing back" in report.drops[1]
    # A paragraph that opens the same way after a sentence that was kept is left alone.
    still = {"2.1": {"words": "[point 211]", "kind": "revered"}}
    llm = Scripted(summary(), readings=[FIRST, still], mended=again)
    made, report = make(llm)
    assert made["sections"][1]["paragraphs"][1].startswith(opening) and len(report.drops) == 1


def test_a_paragraph_left_empty_is_removed_and_its_section_keeps_the_other():
    still = {f"2.{n}": {"words": f"[point 21{n}]", "kind": "voice"} for n in (1, 2, 3)}
    llm = Scripted(summary(), readings=[FIRST, still], mended=mended(paragraph(2, 1), paragraph(2, 2)))
    made, report = make(llm)
    section = made["sections"][1]
    assert section["paragraphs"] == [paragraph(2, 2)] and len(section["paragraph_ids"]) == 1
    assert len(report.drops) == 3 and checks.detail_problems(made, "1:1", "2:5") == []


def test_a_long_run_of_the_translations_words_takes_its_sentence_out_before_the_second_reading():
    lifted = "It says about Moses and the House translation about Moses and the House translation about Moses, no more."
    again = mended(f"{line(2, 1, 1)} {lifted} {line(2, 1, 3)}", paragraph(2, 2))
    llm = Scripted(summary(), readings=[FIRST], mended=again)
    made, report = make(llm)
    assert made["sections"][1]["paragraphs"][0] == f"{line(2, 1, 1)} {line(2, 1, 3)}"
    assert "14 words in a row" in report.drops[0] and lifted in report.drops[0]
    # The second reader was given what could be shown, not the sentence already taken out.
    assert "House translation about Moses" not in llm.read[1] and "[point 213]" in llm.read[1]


def test_a_short_run_is_still_kept_and_reported_as_before():
    short = "It says about Moses and the House translation about Moses and the rest."
    again = mended(f"{line(2, 1, 1)} {short} {line(2, 1, 3)}", paragraph(2, 2))
    made, report = make(Scripted(summary(), readings=[FIRST], mended=again))
    assert short in made["sections"][1]["paragraphs"][0] and not report.drops
    assert any("kept after it was written again" in note and "10 words in a row" in note for note in report.notes)


# -- when the summary is still left out ---------------------------------------------------------


def test_a_heading_still_at_fault_costs_the_summary():
    still = {"2.0": {"words": "[heading words]", "kind": "name"}}
    llm = Scripted(summary(), readings=[FIRST, still], mended=mended(paragraph(2, 1), paragraph(2, 2)))
    made, report = make(llm)
    assert made is None and len(report.drops) == 1
    assert "a heading is still at fault" in report.drops[0] and "[heading words]" in report.drops[0]


def test_three_of_eighteen_sentences_may_go_and_four_may_not():
    assert detail.CUT_MOST == (1, 5)
    again = mended(paragraph(2, 1), paragraph(2, 2))

    def faults(count: int) -> dict:
        return {f"2.{n}": {"words": f"[fault {n}]", "kind": "not_said"} for n in range(2, 2 + count)}

    made, report = make(Scripted(summary(), readings=[FIRST, faults(3)], mended=again))
    assert made is not None and detail.sentence_count(made) == 15 and len(report.drops) == 3

    made, report = make(Scripted(summary(), readings=[FIRST, faults(4)], mended=again))
    assert made is None and len(report.drops) == 1  # the summary, not four sentences
    assert "4 of its 18 sentences" in report.drops[0] and "more than 1 in 5" in report.drops[0]
    assert "[fault 2]" in report.drops[0]  # what was at fault is still named


def test_too_few_words_left_costs_the_summary():
    # Three long sentences and fifteen short ones: with the long ones gone, too little is left.
    long = "The passage tells [a long point] " + "and more of it " * 8 + "in plain words."
    short = "The passage tells [a point]."
    written = summary()
    for section in written["sections"]:
        section["paragraphs"] = [f"{short} {short} {short}", f"{short} {short} {short}"]
    written["sections"][1]["paragraphs"][0] = f"{long} {long} {long}"
    again = mended(f"{long} {long} {long}", f"{short} {short} {short}")
    still = {f"2.{n}": {"words": "[a long point]", "kind": "condition"} for n in (1, 2, 3)}
    made, report = make(Scripted(written, readings=[FIRST, still], mended=again))
    assert made is None and "would not leave a summary" in report.drops[0] and "under the least" in report.drops[0]


# -- the pieces ---------------------------------------------------------------------------------


@pytest.mark.parametrize("sentence", [
    "They are told [a thing].", "He answers [a thing].", "It names [a thing].", "This is called [a thing].",
    "But [some] turn away.", "So [a thing] follows.", "Instead [a thing] is given.", "Such is [a thing].",
    "The Prophet is told to leave them.", "Allah promises them [a thing].", "Two who commit it are [dealt with].",
    "Those are [the limits].", "Believers are told to keep their oaths.",
])
def test_a_sentence_that_points_back_or_joins_on_leans(sentence):
    assert detail.leans(sentence)


@pytest.mark.parametrize("sentence", [
    "Pilgrims are told to take provisions.", "Every soul will taste death.", "Some refuse [a thing].",
    "Those who hasten into [a thing] will never harm Allah.", "Allah says the east and west belong to Him.",
    "Believers are told to call on Allah and to rely on Him.", "Then comes [a story].", "A [thing] is given.",
])
def test_a_sentence_that_names_its_own_subject_and_points_nowhere_does_not_lean(sentence):
    assert not detail.leans(sentence)


def test_only_the_opening_words_are_read_of_a_sentence_that_opens_a_paragraph():
    assert detail.leans("They are told [a thing].", head_only=True)
    assert detail.leans("But [some] turn away.", head_only=True)
    assert not detail.leans("Believers are told to keep their oaths.", head_only=True)
    assert not detail.leans("The Prophet is told to leave them.", head_only=True)


def test_taking_out_rewords_nothing_and_leaves_an_untouched_paragraph_as_it_was():
    written = summary()
    out, cuts = detail.take_out(written, {(2, 0, 1): "[reason]"})
    assert [cut.sentence for cut in cuts] == [line(2, 1, 2)] and cuts[0].reason == "[reason]" and not cuts[0].leaned
    assert out["sections"][0] == written["sections"][0] and out["sections"][2] == written["sections"][2]
    assert out["sections"][1]["paragraphs"][1] is written["sections"][1]["paragraphs"][1]
    assert out["sections"][1]["paragraphs"][0] == f"{line(2, 1, 1)} {line(2, 1, 3)}"
    assert written == summary()  # the summary it was given is not changed
    assert detail.take_out(written, {}) == (written, [])


def test_the_places_of_a_sections_lines_are_those_the_reader_was_given():
    section = summary()["sections"][1]
    numbered = detail.numbered_lines(section, 2)
    places = detail.places(section, 2)
    assert list(places) == [name for name, _ in numbered[1:]]
    for name, text in numbered[1:]:
        p, s = places[name]
        assert detail.sentences(section["paragraphs"][p])[s] == text


def test_what_is_left_is_no_summary_when_a_section_is_empty_or_a_fifth_is_gone():
    written = summary()
    out, cuts = detail.take_out(written, {(1, 0, 0): "[r]"})
    assert detail.cut_problem(written, out, cuts) is None
    empty = {"sections": [{**written["sections"][0], "paragraphs": []}, *written["sections"][1:]]}
    assert "nothing under its heading" in detail.cut_problem(written, empty, cuts)
    assert "more than 1 in 5" in detail.cut_problem(written, out, cuts * 4)


# -- the id of a paragraph -----------------------------------------------------------------------


def test_a_paragraphs_id_follows_its_words_and_its_sections_verses():
    made = checks.paragraph_id("2:142", "2:167", "[a paragraph] of placeholder words.")
    assert checks.PARAGRAPH_ID.match(made) and made.startswith("para-2-142-")
    # Spacing and letter case aside, the same words give the same id.
    assert checks.paragraph_id("2:142", "2:167", "  [A paragraph]  of placeholder   WORDS. ") == made
    # One other word, or other verses, give another id.
    assert checks.paragraph_id("2:142", "2:167", "[a paragraph] of placeholder word.") != made
    assert checks.paragraph_id("2:142", "2:166", "[a paragraph] of placeholder words.") != made
    assert checks.paragraph_id("2:143", "2:167", "[a paragraph] of placeholder words.") != made
    # Not the form of a question's id, nor of a whole summary's.
    assert not checks.QUIZ_ID.match(made) and not made.startswith("detail-")


def test_a_stored_summary_must_carry_the_ids_of_its_own_words():
    stored = detail.with_paragraph_ids(summary())
    assert checks.paragraph_ids_problems(stored) == []
    content = {"range": {"from": "1:1", "to": "2:5"}, "detail": stored}
    assert checks.part_problems(content, ("detail",)) == []

    # Without ids, as every bundle was before 11 Dec 2026: refused.
    content["detail"] = summary()
    assert any("paragraph ids" in problem for problem in checks.part_problems(content, ("detail",)))

    # A paragraph changed by hand under its old id: refused.
    edited = detail.with_paragraph_ids(summary())
    edited["sections"][1]["paragraphs"][0] += " One more sentence."
    assert any("was not built from these words" in problem for problem in checks.paragraph_ids_problems(edited))

    # Too few ids, an id of another section, an id twice.
    short = detail.with_paragraph_ids(summary())
    short["sections"][0]["paragraph_ids"].pop()
    assert any("1 paragraph ids for 2 paragraphs" in problem for problem in checks.paragraph_ids_problems(short))
    moved = detail.with_paragraph_ids(summary())
    moved["sections"][0]["paragraph_ids"][0] = moved["sections"][1]["paragraph_ids"][0]
    assert any("not of the form para-1-1-" in problem for problem in checks.paragraph_ids_problems(moved))
    twice = detail.with_paragraph_ids(summary())
    twice["sections"][0]["paragraphs"][1] = twice["sections"][0]["paragraphs"][0]
    twice["sections"][0]["paragraph_ids"][1] = twice["sections"][0]["paragraph_ids"][0]
    assert any("stands twice" in problem for problem in checks.paragraph_ids_problems(twice))


def test_a_translated_summary_is_held_to_the_form_of_its_ids_only():
    urdu = detail.with_paragraph_ids(summary())
    for section in urdu["sections"]:
        section["paragraphs"] = ["[اردو پیراگراف]" for _ in section["paragraphs"]]
    assert checks.paragraph_ids_problems(urdu, language="ur") == []
    assert checks.paragraph_ids_problems(urdu, language="en")  # the same ids beside other English words
    urdu["sections"][0]["paragraph_ids"][0] = "para-1-1-xyz"
    assert checks.paragraph_ids_problems(urdu, language="ur")


def test_the_last_step_has_a_version_of_its_own_and_no_saved_reply_is_named_by_it():
    # The key of every primer changes with it; the three stages that ask the model keep their numbers,
    # so the saved replies of a summary that needs no cut are still found.
    assert versions.STAGE_VERSIONS["detail_cut"] == 1
    assert "detail_cut1" in versions.stage_versions_string()
    assert {name: versions.STAGE_VERSIONS[name] for name in ("detail", "detail_check", "detail_rewrite")} == {
        "detail": 3, "detail_check": 1, "detail_rewrite": 1,
    }
    assert len(versions.stage_versions_string()) <= 200  # the column that stores it
    for name in ("STAGE", "CHECK_STAGE", "REWRITE_STAGE"):
        assert getattr(detail, name) != "detail_cut"


def test_the_quiz_and_the_nine_older_stages_are_as_they_were_on_10_dec():
    frozen = {
        "outline": 2, "lesson": 5, "phrases": 1, "deeper": 5, "word": 5, "dictionary": 1, "occasions": 5,
        "duas": 2, "translate": 4, "quiz": 3, "quiz_check": 3, "translate_quiz": 2,
    }
    assert {name: versions.STAGE_VERSIONS[name] for name in frozen} == frozen
    assert versions.STAGE_VERSIONS["translate_detail"] == 2


# -- the Urdu summary ----------------------------------------------------------------------------


class Translator:
    """A stand-in for Prompt 11: each reply maps a string's id to its text; anything else is a placeholder."""

    def __init__(self, *replies: dict):
        self.replies, self.prompts = list(replies), []

    def call_json(self, *, prompt, **_):
        self.prompts.append(prompt)
        given = self.replies.pop(0)
        return [
            {"id": item["id"], "text": given.get(item["id"], f"[اردو {item['id'].replace('.', ' ')}]".replace("s", "").replace("p", "").replace("heading", "سرخی"))}
            for item in translate.detail_strings(ENGLISH)
        ]


ENGLISH = detail.with_paragraph_ids(summary())
#: The night in the stand-in Urdu translation: ten plain words that a translated line must not repeat in a row.
RUN = "ایک دو تین چار پانچ چھ سات آٹھ نو دس"
READING = [f"{RUN} گیارہ بارہ"]


def translated(*replies: dict, english: dict = ENGLISH):
    report = Lines()
    llm = Translator(*replies)
    made = translate.translate_detail(
        llm, english, "ur", from_key="1:1", to_key="2:5", label="[label]", report=report, reading=READING,
    )
    return made, report, llm


def test_the_urdu_summary_carries_the_english_ids_and_the_translator_never_sees_one():
    made, report, llm = translated({})
    assert [s["paragraph_ids"] for s in made["sections"]] == [s["paragraph_ids"] for s in ENGLISH["sections"]]
    assert "para-" not in llm.prompts[0] and len(llm.prompts) == 1
    assert checks.paragraph_ids_problems(made, language="ur") == []


def test_a_translated_paragraph_still_at_fault_after_its_retry_is_taken_out_of_urdu_alone():
    bad = {"s2.p1": f"[اردو] {RUN}"}
    made, report, llm = translated(bad, bad)
    assert len(llm.prompts) == 2 and "10 words in a row" in llm.prompts[1]  # asked for once more first
    assert made is not None
    section = made["sections"][1]
    assert len(section["paragraphs"]) == 1 and RUN not in str(made)
    assert section["paragraph_ids"] == ENGLISH["sections"][1]["paragraph_ids"][1:]
    assert [len(s["paragraphs"]) for s in made["sections"]] == [2, 1, 2]
    assert checks.detail_problems(made, "1:1", "2:5", language="ur") == []
    assert len(report.drops) == 1 and "section 2, paragraph 1" in report.drops[0]
    assert any("1 of the summary's 6 paragraphs" in note for note in report.notes)


def test_the_urdu_paragraph_after_it_goes_too_when_its_english_opens_by_pointing_back():
    english = summary()
    english["sections"][1]["paragraphs"][1] = "They are told [a thing] in plain words here. " + line(2, 2, 2)
    english = detail.with_paragraph_ids(english)
    bad = {"s3.p1": f"[اردو] {RUN}"}
    made, report, _ = translated(bad, bad, english=english)
    assert [len(s["paragraphs"]) for s in made["sections"]] == [2, 2, 1]  # section 3's second paragraph stands alone
    bad = {"s2.p1": f"[اردو] {RUN}"}
    made, report, _ = translated(bad, bad, english=english)
    assert made is None  # section 2 would have nothing left: the Urdu summary is left out whole
    assert len(report.drops) == 1 and "failed its checks twice" in report.drops[0]


def test_a_translated_heading_at_fault_or_too_many_paragraphs_at_fault_costs_the_urdu_summary():
    bad = {"s2.heading": f"[اردو] {RUN}"}
    made, report, _ = translated(bad, bad)
    assert made is None and "failed its checks twice" in report.drops[0]
    # Three of six paragraphs: fewer than two thirds would be left.
    bad = {name: f"[اردو] {RUN}" for name in ("s1.p1", "s2.p1", "s3.p1")}
    made, report, _ = translated(bad, bad)
    assert made is None and len(report.drops) == 1
    # Two of six: four are left, which is two thirds.
    bad = {name: f"[اردو] {RUN}" for name in ("s1.p1", "s3.p2")}
    made, report, _ = translated(bad, bad)
    assert made is not None and [len(s["paragraphs"]) for s in made["sections"]] == [1, 2, 1]
    assert translate.DETAIL_KEPT_LEAST == (2, 3)


def test_a_second_reply_that_is_sound_is_kept_whole():
    made, report, llm = translated({"s2.p1": f"[اردو] {RUN}"}, {})
    assert made is not None and [len(s["paragraphs"]) for s in made["sections"]] == [2, 2, 2] and not report.drops


def test_the_good_detail_of_the_other_tests_still_gets_its_ids():
    stored = detail.with_paragraph_ids(good_detail())
    assert all(len(s["paragraph_ids"]) == len(s["paragraphs"]) for s in stored["sections"])
