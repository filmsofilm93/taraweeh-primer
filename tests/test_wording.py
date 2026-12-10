"""Code's own reading of the words of the in-depth summary and the quiz (app/pipeline/wording.py).

No verse, hadith or commentary is written here, and nothing here is the
translation of any verse. The "translation" in these tests is made of
placeholders and of made-up lines that say they are made up; they hold the
names the screens look for (a name is all the screens read) and nothing
else. Questions and options are the kind the screens are shown to refuse.
"""

from __future__ import annotations

import pytest

from app.pipeline import detail, prompts, quiz, wording
from app.providers.types import LLMError
from app.quran_meta import get_meta
from tests.helpers_pipeline import good_detail, good_quiz

#: A stand-in for a translation's lines, as the prompts read them. Every line is
#: made up for these tests and says so: none is the translation of a verse.
LINES = "\n".join(
    [
        "1:1|In this made-up line the word Allah is a name. And so is the word Book, where guidance is a plain word.",
        "1:2|A made-up line names the Children of Israel, the House, and Moses [The one a test sent to them].",
        "1:3|A made-up line says the religion is Islam. It calls a man a Muslim [submitting to Allah].",
        "1:4|Someone asks, \"Is this a test?\" Of course it is, and they said, \"We have believed.\"",
        "1:5|A made-up line where everything has submitted [in obedience].",
    ]
)


@pytest.fixture()
def names():
    return wording.Names(LINES)


# -- names ----------------------------------------------------------------------


def test_a_name_is_a_word_the_translation_writes_with_a_capital_inside_a_sentence(names):
    for name in ("Allah", "Book", "Children", "Israel", "House", "Moses", "Islam", "Muslim"):
        assert name in names
    # The first word of a sentence, of a quotation or of a bracket has a capital whatever it is:
    # a word the translation also writes small is no name.
    for word in ("In", "And", "Is", "The", "Of"):
        assert word not in names
    # The names every primer may use are there whatever the range.
    assert {"Allah", "Quran", "Prophet", "Messenger", "Muhammad"} <= wording.ALWAYS_NAMES
    assert "Quran" in names and "Qur'an" in names  # one name, with or without its apostrophe


def test_a_name_the_translation_does_not_use_is_found(names):
    assert wording.names_not_in("Then comes the Throne Verse, and the Sacred Mosque.", names) == [
        "Throne", "Verse", "Sacred", "Mosque",
    ]
    assert wording.names_not_in("The Children of Israel and the House of Allah.", names) == []
    assert wording.names_not_in("Moses's people. \"The House,\" they said: Guidance.", names) == []
    assert wording.names_not_in("So I asked.", names) == []  # the pronoun is not a name
    assert wording.names_not_in("", names) == []


def test_accent_marks_and_curly_apostrophes_do_not_make_a_new_name():
    names = wording.Names("2:1|A made-up line spells Qur’ān, Mūsā and Allāh's with their marks.")
    assert wording.names_not_in("The Quran was sent to Musa.", names) == []


# -- headings ---------------------------------------------------------------------


def test_title_case_is_told_from_the_headings_together(names):
    title = ["A Call To Worship", "Stories Of Earlier Peoples", "Moses and the House"]
    sentence = ["A call to worship", "Stories of earlier peoples", "Moses and the House"]
    assert wording.in_title_case(title, names) and not wording.in_title_case(sentence, names)
    assert not wording.in_title_case(["Moses and the Children of Israel"], names)  # all names
    assert not wording.in_title_case([], names)


def test_code_can_write_a_heading_in_sentence_case_and_keeps_the_names(names):
    assert wording.sentence_case("A Call To Worship And Gratitude", names) == "A call to worship and gratitude"
    assert wording.sentence_case("Moses And The Children Of Israel", names) == "Moses and the Children of Israel"
    assert wording.sentence_case("The House of Allah", names) == "The House of Allah"
    assert wording.sentence_case("already in sentence case", names) == "already in sentence case"


# -- the summary never turns to the reader -------------------------------------------


@pytest.mark.parametrize(
    "text, said",
    [
        ("Believers are told to give from what they love.", None),
        ("The passage sets out how a debt is written down.", None),
        ("Fear your Lord and give.", "your"),
        ("We learn that patience is rewarded.", "We"),
        ("Muslims should give in charity.", "Muslims should"),
        ("Everyone must keep promises.", "Everyone must"),
        ("Let's remember this.", "Let's"),
    ],
)
def test_a_paragraph_that_turns_to_the_reader_is_found(text, said):
    assert wording.speaks_to_reader(text) == said


# -- the religion's own name ---------------------------------------------------------


def test_an_explanation_in_place_of_the_religions_name_is_found():
    verses = "A made-up line says the religion is Islam. It calls a man a Muslim [submitting to Allah]."
    assert wording.religion_glossed("He is called one submitting to Allah.", verses) == "submitting"
    assert wording.religion_glossed("A religion other than submission to Allah.", verses) == "submission"
    assert wording.religion_glossed("He is called a Muslim, and the religion is Islam.", verses) is None
    # The verses' own verb may be retold in another tense; the bracketed word may not.
    with_verb = verses + " Everything in this made-up line has submitted [in submission]."
    assert wording.religion_glossed("Everything in the heavens submits to Him.", with_verb) is None
    assert wording.religion_glossed("They live in submission.", with_verb) == "submission"
    # Where the verses do not write the religion's name, nothing is asked.
    assert wording.religion_glossed("He submitted to his Lord.", "A made-up line with no religion's name in it.") is None


# -- the quiz: a wrong answer beside a revered name --------------------------------------


@pytest.mark.parametrize(
    "question, wrong, refused",
    [
        ("What happened to Moses and his mother?", "Struck by a thunderbolt", True),
        ("What happened to Moses and his mother?", "Made to wander for years", True),
        ("What is said of those who fear Allah?", "They deceive themselves", True),
        ("Who refused to bow down?", "The angels", True),  # a revered answer to a question of fault
        ("Who was punished for breaking the covenant?", "The believers", True),
        ("What did the people ask for?", "Moses was a liar", True),
        ("Which sign in the sky is mentioned?", "Thunder", False),
        ("Which prophet built the House?", "Jacob and Isaac", False),
        ("What came from the stone?", "Green herbs", False),
        ("What does Allah promise those who do good?", "Shade from clouds", False),
    ],
)
def test_a_wrong_answer_that_lays_harm_on_a_revered_one_is_refused(question, wrong, refused):
    assert bool(wording.lays_on_revered(question, wrong)) is refused


@pytest.mark.parametrize(
    "wrong, refused",
    [
        ("Muhammad", True), ("The Prophet", True), ("Allah", True), ("The Messenger of Allah", True),
        ("The Lord of the worlds", True), ("Abraham", False), ("The angels", False), ("A prophet's staff", False),
    ],
)
def test_allah_and_the_prophet_are_never_offered_as_a_wrong_answer(wrong, refused):
    assert bool(wording.names_as_wrong(wrong)) is refused


@pytest.mark.parametrize(
    "text, word",
    [
        ("What should a traveller seek when there is no water?", "no water"),
        ("What share of the inheritance goes to a daughter?", "share of"),
        ("Who receives the inheritance?", "inheritance"),
        ("What has Allah made unlawful?", "unlawful"),
        ("What must be written down when a debt is agreed?", "debt"),
        ("Which angel brought it down by Allah's permission?", None),
        ("On whom do they place their trust?", None),
        ("What did Allah send down from the sky?", None),
    ],
)
def test_the_words_of_a_ruling_are_found(text, word):
    assert wording.ruling_words(text) == word


@pytest.mark.parametrize(
    "text, named",
    [
        ("What would the People of the Scripture have been given?", "People of the Scripture"),
        ("What do the Jews and the Christians say?", "Jews"),
        ("How are the hypocrites described?", "hypocrites"),
        ("What awaits those who disbelieve?", "those who disbelieve"),
        ("What shaded the Children of Israel?", None),
        ("Which book was given to David?", None),
    ],
)
def test_another_faiths_people_are_never_asked_about(text, named):
    assert wording.other_faith_named(text) == named
    assert wording.other_faith_named("[question]?", "[right]", text) == named  # an option counts too


def test_a_word_the_translator_added_in_brackets_is_not_asked_about():
    # A made-up line, not a verse: a teacher, a class and a map.
    cited = "The teacher spoke to the class with [plain] words, and gave them the map [of rivers]."
    assert wording.translator_words(cited, "Whom did the teacher speak to with plain words?", "The class") == "plain"
    assert wording.translator_words(cited, "Whom did the teacher speak to plainly?", "The class") == "plainly"
    assert wording.translator_words(cited, "Who was given the map of rivers?") == "rivers"
    assert wording.translator_words(cited, "Whom did the teacher speak to?", "The class") is None
    assert wording.translator_words(cited, "Who was given the map?", "The class") is None
    # A word the line also has outside its brackets is the line's own.
    assert wording.translator_words("The map [the map of the class] was given to the class.", "Whose map?") is None
    assert wording.translator_words("No brackets here.", "Any question?") is None


def test_a_bracketed_word_is_the_same_word_with_or_without_its_apostrophe():
    """Seen in the live proof of 10 Dec 2026: the bracket spelt a name with an apostrophe, the question without."""
    for bracket in ("Sa’dan", "Sa'dan", "Sadan"):
        cited = f"The clerk carried it [i.e., the {bracket} ledger] to the hall."
        for asked in ("Sadan", "Sa'dan", "Sa’dan"):
            assert wording.translator_words(cited, f"Who carried the {asked} ledger to the hall?") is not None
    assert wording.translator_words("The clerk carried it [i.e., the Sa’dan ledger] to the hall.",
                                    "Who carried it to the hall?", "The clerk") is None


# -- the quiz's own checks use them --------------------------------------------------------


def _question(**changes) -> dict:
    question = {
        "question": "[question]?", "options": ["[right]", "[wrong first]", "[wrong second]"],
        "answer": 1, "from_key": "1:2", "to_key": "1:2", "explain": "[explanation]",
    }
    return {**question, **changes}


def test_a_plain_question_has_nothing_wrong_with_its_words(names):
    assert quiz.wording_problems(_question(), names, "1:2|[translation 1:2]") == []


@pytest.mark.parametrize(
    "changes, said",
    [
        ({"question": "What happened to Moses?", "options": ["[right]", "A thunderbolt", "[wrong]"]}, "harm or fault"),
        ({"options": ["[right]", "Muhammad", "[wrong]"]}, "neither Allah nor the Prophet"),
        ({"question": "What is unlawful to eat?"}, "the words of a ruling"),
        ({"options": ["An oath", "[wrong first]", "[wrong second]"]}, "the words of a ruling"),
        ({"question": "What do the Christians say?"}, "another faith's people"),
        ({"options": ["[right]", "[wrong]", "The hypocrites"]}, "another faith's people"),
        ({"question": "What is the Throne Verse about?"}, "does not use (Throne, Verse)"),
        ({"explain": "The verse names the Sacred Mosque."}, "does not use (Sacred, Mosque)"),
    ],
)
def test_the_words_of_a_question_can_refuse_it(names, changes, said):
    problems = quiz.wording_problems(_question(**changes), names, "1:2|[translation 1:2]")
    assert problems and said in " ".join(problems)


def test_a_question_that_rests_on_the_translators_brackets_is_refused(names):
    cited = "1:2|A made-up line about the House [in the valley] and about Moses."
    problems = quiz.wording_problems(_question(question="Which House stood in the valley?"), names, cited)
    assert problems == [
        "it rests on a word the translator added in brackets ('valley'); ask only about the verse's own words"
    ]
    assert quiz.wording_problems(_question(question="What is the line about, beside the House?"), names, cited) == []
    in_answer = _question(options=["The valley", "[other first]", "[other second]"])
    assert "('valley')" in quiz.wording_problems(in_answer, names, cited)[0]
    # Only the question and the right answer are read for this: a wrong answer may be anything.
    elsewhere = _question(options=["[right]", "The valley", "[other]"])
    assert quiz.wording_problems(elsewhere, names, cited) == []
    # The small words of a bracket, and the name of who is addressed, are nobody's addition.
    addressed = "1:2|A made-up line, [O Muhammad, to those with you], says that the House is near."
    said = _question(
        question="What is Muhammad told to say with those near?",
        options=["[right]", "[other first]", "[other second]"],
    )
    assert quiz.wording_problems(said, names, addressed) == []


def test_sound_questions_reads_the_words_when_it_is_given_the_translation():
    meta = get_meta()
    reply = good_quiz()
    reply["questions"][1]["question"] = "What do the Jews say?"
    reply["questions"][2]["wrong"][0]["option"] = "Muhammad"
    translations = {key: f"[translation {key}]" for key in meta.keys("1:1", "2:5")}
    names = wording.Names("\n".join(f"{key}|{text}" for key, text in translations.items()))
    kept, problems, _ = quiz.sound_questions(reply, "1:1", "2:5", meta, names, translations)
    assert [q["from_key"] for q in kept] == ["1:2", "2:4"]
    assert "another faith's people" in problems[0] and "neither Allah nor the Prophet" in problems[1]
    # A name from outside is found only when the names of the translation are given.
    reply = good_quiz()
    reply["questions"][0]["question"] = "What is the Throne Verse about?"
    assert len(quiz.sound_questions(reply, "1:1", "2:5", meta)[0]) == 4
    kept, problems, _ = quiz.sound_questions(reply, "1:1", "2:5", meta, names, translations)
    assert len(kept) == 3 and "does not use (Throne, Verse)" in problems[0]


def test_the_writer_is_asked_for_spare_questions_and_must_say_each_ones_kind():
    assert quiz.SPARE_QUESTIONS == 4
    assert [quiz.question_count(verses) for verses in (6, 12, 20, 30, 148)] == [3, 6, 8, 9, 9]
    item = prompts.QUIZ_SCHEMA["properties"]["questions"]["items"]
    assert "kind" in item["required"] and item["properties"]["kind"]["enum"] == list(prompts.QUIZ_KINDS)
    assert prompts.QUIZ_KINDS == ("story", "parable", "promise", "quality", "sign", "call")


# -- the summary's own checks use them --------------------------------------------------------


class Scripted:
    """A model that gives the replies it was made with, in order, and keeps what it was asked."""

    def __init__(self, *replies):
        self.replies, self.prompts = list(replies), []

    def call_json(self, *, prompt, **_):
        self.prompts.append(prompt)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


class Lines:
    """What a build's report would hold."""

    def __init__(self):
        self.notes, self.failures, self.drops = [], [], []

    def note(self, stage, text):
        self.notes.append(text)

    def failed(self, stage, item, problems, attempt):
        self.failures.append((attempt, list(problems)))

    def drop(self, stage, item, reason):
        self.drops.append(reason)


SUMMARY_LINES = "\n".join(
    [f"1:{n}|[translation 1:{n}] about Moses and the House" for n in range(1, 8)]
    + ["2:1|[translation 2:1]", "2:2|[translation 2:2] the religion is Islam, a Muslim [submitting to Allah]"]
    + [f"2:{n}|[translation 2:{n}]" for n in range(3, 6)]
)


def _headed(*headings, **paragraphs) -> dict:
    made = good_detail()
    for section, heading in zip(made["sections"], headings):
        section["heading"] = heading
    for number, text in paragraphs.items():
        section = made["sections"][int(number[1:]) - 1]
        section["paragraphs"] = [section["paragraphs"][0] + ". " + text]
    return made


def _make(llm, report):
    return detail.make_detail(
        llm, from_key="1:1", to_key="2:5", translation_name="[translation name]", lines=SUMMARY_LINES,
        themes=[], label="[label]", report=report, meta=get_meta(),
    )


def test_a_sound_summary_is_kept_as_it_came():
    llm, report = Scripted(good_detail()), Lines()
    assert _make(llm, report) == good_detail()
    assert len(llm.prompts) == 1 and not report.failures and not report.notes
    assert "sentence" in llm.prompts[0] and "case" in llm.prompts[0]


@pytest.mark.parametrize(
    "bad, said",
    [
        (_headed(s1="Then comes the Throne Verse."), "does not use (Throne, Verse)"),
        (_headed("About the Sacred Mosque"), "does not use (Sacred, Mosque)"),
        (_headed(s2="So fear your Lord."), "turns to the reader ('your')"),
        (_headed(s2="He is called one submitting to Allah."), "says 'submitting' where its verses say Islam or Muslim"),
        (_headed("The First Part", "The Second Part", "The Third Part"), "Title Case"),
    ],
)
def test_a_summary_with_a_fault_in_its_words_is_asked_for_again_with_the_reason(bad, said):
    llm, report = Scripted(bad, good_detail()), Lines()
    assert _make(llm, report) == good_detail()
    assert len(llm.prompts) == 2 and said in llm.prompts[1]
    assert report.failures[0][0] == 1 and said in " ".join(report.failures[0][1])


def test_the_religions_name_is_asked_only_of_the_section_whose_verses_write_it():
    # Section 1's verses (surah 1) do not write the name, so its paragraph may say "submitted".
    fine = _headed(s1="He submitted to the one who made him.")
    llm, report = Scripted(fine), Lines()
    assert _make(llm, report) == fine and not report.failures


def test_headings_in_title_case_twice_are_written_in_sentence_case_by_code():
    title = _headed("The First Part", "Moses And The House", "The Third Part")
    llm, report = Scripted(title, title), Lines()
    made = _make(llm, report)
    assert [s["heading"] for s in made["sections"]] == ["The first part", "Moses and the House", "The third part"]
    assert [s["paragraphs"] for s in made["sections"]] == [s["paragraphs"] for s in title["sections"]]
    assert any("code wrote them in sentence case" in note for note in report.notes)
    assert title["sections"][0]["heading"] == "The First Part"  # the reply itself is not changed


def test_a_name_from_outside_twice_costs_the_summary():
    bad = _headed(s1="Then comes the Throne Verse.")
    llm, report = Scripted(bad, bad), Lines()
    assert _make(llm, report) is None
    assert report.drops and "Throne" in report.drops[0]


def test_a_summary_that_cannot_be_written_is_left_out_without_an_error():
    llm, report = Scripted(LLMError("[down]")), Lines()
    assert _make(llm, report) is None and report.notes
