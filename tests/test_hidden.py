"""The hide list (data/hidden.txt): a marked question or summary never reaches a reader.

The rules under test are written in ``app/hidden.py``. For a quiz:

1. a listed id is taken out of the quiz, its count and its key, in English
   and in Urdu;
2. when that leaves fewer than three questions the night has no quiz;
3. a quiz no listed id touches is left as it is.

For an in-depth summary: when the id of its range is listed, the night has no
in-depth summary, in English and in Urdu, and nothing else changes.
"""

from __future__ import annotations

import html
import re

import pytest

from app import hidden, viewmodel
from app.i18n import t
from app.pipeline import checks
from app.viewmodel import build_night
from tests import helpers_reader as h

FIVE_RUNS = (("1:5", "1:5"), ("2:2", "2:2"), ("2:21", "2:21"), ("2:127", "2:128"), ("2:136", "2:136"))


def hide(monkeypatch, *ids: str) -> None:
    """Pretend these ids are in data/hidden.txt."""
    monkeypatch.setattr(hidden, "hidden_ids", lambda: frozenset(ids))


@pytest.fixture(autouse=True)
def nothing_hidden(monkeypatch):
    """Each test starts with an empty list, whatever the real file holds."""
    hide(monkeypatch)


def night_one(session, mosque, language="en"):
    return build_night(session, mosque, h.make_schedule(mosque), None, language)


def seed(session, runs=FIVE_RUNS, languages=("en", "ur")):
    """Night 1 with a quiz of placeholder questions on ``runs``, in each language."""
    mosque = h.make_mosque(session)
    h.seed_night_one(session, languages=())
    h.add_verses(session, ["2:21", "2:136"])
    h.add_translations(session, ["2:21", "2:136"])
    for language in languages:
        content = h.full_content(language)
        content["quiz"] = h.quiz_content(language, runs=runs)
        h.add_primer(session, content, language=language)
    return mosque


def ids_of(runs=FIVE_RUNS) -> list[str]:
    return [question["id"] for question in h.quiz_content(runs=runs)]


def page(client, language="en") -> str:
    response = client.get(f"/m/test/tonight?lang={language}")
    assert response.status_code == 200
    return html.unescape(response.get_data(as_text=True))



# -- the file --------------------------------------------------------------------


def test_the_list_is_read_like_the_approved_list(tmp_path, monkeypatch):
    monkeypatch.undo()  # the real reader, not the fixture's stand-in
    path = tmp_path / "hidden.txt"
    path.write_text(
        "# a note\n\nquiz-1-5-00000001\n  quiz-2-2-00000002   # why it is hidden\n#quiz-9-9-99999999\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(hidden, "HIDDEN_FILE", path)
    hidden.reset_hidden()
    try:
        assert hidden.hidden_ids() == frozenset({"quiz-1-5-00000001", "quiz-2-2-00000002"})
        assert hidden.is_hidden("quiz-1-5-00000001") and hidden.is_hidden("quiz-2-2-00000002")
        assert not hidden.is_hidden("quiz-9-9-99999999")  # a line that is all comment
        assert not hidden.is_hidden(None) and not hidden.is_hidden("")
    finally:
        hidden.reset_hidden()


def test_a_missing_file_hides_nothing(tmp_path, monkeypatch):
    monkeypatch.undo()
    monkeypatch.setattr(hidden, "HIDDEN_FILE", tmp_path / "no-such-file.txt")
    hidden.reset_hidden()
    try:
        assert hidden.hidden_ids() == frozenset()
        assert not hidden.is_hidden("quiz-1-5-00000001")
    finally:
        hidden.reset_hidden()


DETAIL_ID = re.compile(r"^detail-(\d{1,3})-(\d{1,3})-(\d{1,3})-(\d{1,3})$")
#: The older parts (11 Dec 2026): a lesson, a quote "From the scholars", a verse's place on the
#: du'a list, and the two kinds of quote that need approval (tests/test_hidden_older.py).
OLDER_ID = re.compile(
    r"^(?:lesson-\d{1,3}-\d{1,3}-[0-9a-f]{8}"
    r"|deeper-\d{1,3}-\d{1,3}-\d{1,3}-\d{1,3}-[0-9a-f]{8}"
    r"|dua-\d{1,3}-\d{1,3}"
    r"|occasion-\d{1,3}-\d{1,3}-[0-9a-f]{8}"
    r"|word-\d{1,3}-\d{1,3}-\d{1,3}-[0-9a-f]{8})$"
)
#: The overview (11 Dec 2026): one sentence of a night's short summary and one theme's gist, each
#: named by a range and a hash of the words in one language (tests/test_hidden_overview.py).
OVERVIEW_ID = re.compile(r"^(?:brief|gist)-(\d{1,3})-(\d{1,3})-(\d{1,3})-(\d{1,3})-[0-9a-f]{8}$")
#: The word of the night's one line (12 Dec 2026): its verse, its place in the verse and a hash of the
#: line's words in one language (tests/test_hidden_why.py).
WHY_ID = re.compile(r"^why-\d{1,3}-\d{1,3}-\d{1,3}-[0-9a-f]{8}$")
#: A line for one language (12 Dec 2026): a language code and a colon before any id above
#: (tests/test_hidden_language.py).
LANGUAGE_PREFIX = re.compile(r"^(en|ur|ar):")


def test_the_shipped_file_holds_only_ids_of_questions_and_summaries():
    """Every line of the real data/hidden.txt that is not a note has the form of one of the ids it may hold."""
    lines = hidden.HIDDEN_FILE.read_text(encoding="utf-8").splitlines()
    ids = [line.split("#", 1)[0].strip() for line in lines if line.split("#", 1)[0].strip()]
    assert ids, "the list ships with at least the question hidden on 10 Dec 2026"
    plain = [LANGUAGE_PREFIX.sub("", item, count=1) for item in ids]
    assert all(
        checks.QUIZ_ID.match(item) or DETAIL_ID.match(item) or checks.PARAGRAPH_ID.match(item) or OLDER_ID.match(item)
        or OVERVIEW_ID.match(item) or WHY_ID.match(item)
        for item in plain
    )
    assert len(ids) == len(set(ids))
    # An id that names a range names a real one: its first verse is not after its last.
    for item in plain:
        match = DETAIL_ID.match(item) or OVERVIEW_ID.match(item)
        if match:
            first, last = (int(match[1]), int(match[2])), (int(match[3]), int(match[4]))
            assert first <= last


# -- the rule ----------------------------------------------------------------------


def _questions(count: int) -> list[dict]:
    return [{"id": f"quiz-2-{number}-0000000{number}"} for number in range(1, count + 1)]


def test_a_quiz_that_no_listed_id_touches_is_left_as_it_is(monkeypatch):
    hide(monkeypatch, "quiz-9-9-99999999")
    for count in (1, 2, 3, 5):  # even one shorter than the floor: the floor is the hide list's own
        questions = _questions(count)
        assert hidden.shown_questions(questions) is questions
    assert hidden.shown_questions(None) is None and hidden.shown_questions([]) == []


def test_a_listed_question_is_taken_out_and_the_rest_keep_their_order(monkeypatch):
    questions = _questions(5)
    hide(monkeypatch, questions[1]["id"])
    assert hidden.shown_questions(questions) == [questions[0], questions[2], questions[3], questions[4]]
    hide(monkeypatch, questions[0]["id"], questions[4]["id"])
    assert hidden.shown_questions(questions) == questions[1:4]  # three are left: still a quiz


@pytest.mark.parametrize("stored, gone", [(5, 3), (5, 5), (4, 2), (3, 1), (3, 3)])
def test_fewer_than_three_left_means_no_quiz(monkeypatch, stored, gone):
    questions = _questions(stored)
    hide(monkeypatch, *(question["id"] for question in questions[:gone]))
    assert stored - gone < hidden.QUIZ_LEAST
    assert hidden.shown_questions(questions) is None


def test_the_floor_is_the_least_the_pipeline_itself_keeps():
    assert hidden.QUIZ_LEAST == checks.QUIZ_QUESTIONS[0] == 3


# -- the rule for a summary ------------------------------------------------------------


def test_a_summary_takes_its_id_from_the_range_it_was_written_for():
    assert hidden.detail_id("6:111", "7:87") == "detail-6-111-7-87"
    assert hidden.detail_id("1:1", "2:141") == "detail-1-1-2-141"
    assert DETAIL_ID.match(hidden.detail_id("114:1", "114:6"))
    # Not the form of a question's id, so one can never be taken for the other.
    assert not checks.QUIZ_ID.match(hidden.detail_id("6:111", "7:87"))


def test_a_listed_summary_is_hidden_whole_and_any_other_is_left_as_it_is(monkeypatch):
    sections = h.detail_content()["sections"]
    assert hidden.shown_detail(sections, "1:1", "2:141") is sections
    assert hidden.shown_detail(None, "1:1", "2:141") is None

    hide(monkeypatch, "detail-1-1-2-141")
    assert hidden.shown_detail(sections, "1:1", "2:141") is None
    assert hidden.shown_detail(sections, "2:142", "2:252") is sections  # another night's
    assert hidden.shown_detail(sections, "1:1", "2:140") is sections  # another range from the same verse


# -- what a page is given ------------------------------------------------------------


def test_a_hidden_summary_is_not_in_the_view_in_either_language_and_the_quiz_stays(session, monkeypatch):
    mosque = h.make_mosque(session)
    h.seed_night_one(session, languages=())
    h.add_verses(session, ["2:21", "2:136"])
    h.add_translations(session, ["2:21", "2:136"])
    for language in ("en", "ur"):
        content = h.full_content(language)
        content["detail"] = h.detail_content(language)
        content["quiz"] = h.quiz_content(language, runs=FIVE_RUNS)
        h.add_primer(session, content, language=language)

    whole = night_one(session, mosque)
    assert [s.heading for s in whole.detail.sections] == [f"[en detail heading {n}]" for n in (1, 2, 3)]

    hide(monkeypatch, hidden.detail_id(*h.NIGHT_1))
    for language in ("en", "ur"):
        view = night_one(session, mosque, language)
        assert view.detail is None
        assert [q.id for q in view.quiz.questions] == ids_of()  # the quiz is not touched
        assert view.state == viewmodel.TONIGHT and view.summary  # nor is the rest of the night
    assert night_one(session, mosque).quiz.key == whole.quiz.key

    hide(monkeypatch, "detail-2-142-2-252")  # another night's summary is listed: this one shows
    assert night_one(session, mosque).detail is not None


def test_no_page_carries_a_hidden_summary(client, session, monkeypatch):
    mosque = h.make_mosque(session)
    h.seed_night_one(session, languages=())
    content = h.full_content("en")
    content["detail"] = h.detail_content("en")
    h.add_primer(session, content, language="en")
    assert mosque is not None

    before = page(client)
    assert "[en detail heading 2]" in before and "[en detail 2 paragraph one]" in before

    hide(monkeypatch, hidden.detail_id(*h.NIGHT_1))
    after = page(client)
    assert "[en detail" not in after
    assert "[en theme three]" in after  # the cards are as they were


def test_a_hidden_question_is_not_in_the_view_and_the_rest_are_counted_as_shown(session, monkeypatch):
    mosque = seed(session)
    whole = night_one(session, mosque).quiz
    assert [q.id for q in whole.questions] == ids_of()

    gone = ids_of()[2]
    hide(monkeypatch, gone)
    quiz = night_one(session, mosque).quiz

    assert [q.id for q in quiz.questions] == [i for i in ids_of() if i != gone]
    assert [q.number for q in quiz.questions] == [1, 2, 3, 4]
    assert all("question 3]" not in q.question for q in quiz.questions)
    # The quiz's own key names the set that is left, so a tab that remembered the
    # five-question quiz does not carry its place over to this one.
    assert quiz.key != whole.key and re.fullmatch(r"[0-9a-f]{12}", quiz.key)


def test_one_line_hides_the_question_in_both_languages_and_the_keys_still_agree(session, monkeypatch):
    mosque = seed(session)
    hide(monkeypatch, ids_of()[0])

    english = night_one(session, mosque, "en").quiz
    urdu = night_one(session, mosque, "ur").quiz

    assert [q.id for q in english.questions] == [q.id for q in urdu.questions] == ids_of()[1:]
    assert english.questions[0].question == "[en question 2]"
    assert urdu.questions[0].question == "[ur question 2]"
    assert english.key == urdu.key


def test_hiding_down_to_two_questions_leaves_the_night_without_a_quiz(session, monkeypatch):
    mosque = seed(session)
    hide(monkeypatch, *ids_of()[:3])

    view = night_one(session, mosque)

    assert view.quiz is None
    assert view.state == viewmodel.TONIGHT and view.summary  # the rest of the night is untouched
    assert night_one(session, mosque, "ur").quiz is None


def test_a_three_question_quiz_loses_its_quiz_to_one_hidden_question(session, monkeypatch):
    mosque = seed(session, runs=h.QUIZ_RUNS)
    hide(monkeypatch, ids_of(h.QUIZ_RUNS)[1])
    assert night_one(session, mosque).quiz is None


# -- the pages -----------------------------------------------------------------------


@pytest.mark.parametrize("language", ["en", "ur"])
def test_no_page_carries_a_hidden_question_and_the_count_follows(client, session, monkeypatch, language):
    seed(session)
    before = page(client, language)
    assert f"[{language} question 4]" in before and f"[{language} option 4b]" in before
    assert t(language, "reader_quiz_invite_many", n=5) in before

    hide(monkeypatch, ids_of()[3])
    after = page(client, language)

    for gone in ("question 4]", "option 4a]", "option 4b]", "option 4c]", "explanation 4]"):
        assert f"[{language} {gone}" not in after
    assert t(language, "reader_quiz_invite_many", n=4) in after
    assert t(language, "reader_quiz_invite_many", n=5) not in after
    assert t(language, "reader_quiz_count", n=4, total=4) in after
    assert t(language, "reader_quiz_count", n=5, total=5) not in after
    assert len(after.split("data-quiz-item")) == 5  # four questions
    # The print sheet and the large-print sheet never held the quiz; they still do not.
    printed = client.get(f"/m/test/tonight/print?lang={language}")
    if printed.status_code == 200:
        assert f"[{language} question" not in printed.get_data(as_text=True)


def test_a_night_left_with_two_questions_offers_no_quiz_on_its_page(client, session, monkeypatch):
    seed(session)
    hide(monkeypatch, *ids_of()[:3])
    text = page(client)
    for absent in ("sheet-quiz", "quiz-invite", "js/quiz.js", "[en question", "[en option"):
        assert absent not in text
    assert t("en", "reader_quiz_invite") not in text


# -- scripts/check_bundles.py ----------------------------------------------------------


def _checked(count: int):
    from scripts import check_bundles

    result = check_bundles.Checked(name="x.en.json", from_key="1:1", to_key="2:141", language="en")
    result.quiz = [
        {"id": f"quiz-2-{n}-0000000{n}", "question": f"[question {n}]", "options": ["[a]", "[b]", "[c]"],
         "answer": 1, "from_key": f"2:{n}", "to_key": f"2:{n}"}
        for n in range(1, count + 1)
    ]
    return check_bundles, result


def test_the_bundle_check_counts_and_marks_what_is_hidden(monkeypatch):
    check_bundles, result = _checked(5)
    assert check_bundles.parts_summary(result).endswith("quiz: 5 questions")
    assert not any("HIDDEN" in line for line in check_bundles.part_lines(result))
    # Every option is listed, and the right one is marked.
    assert check_bundles.part_lines(result)[0].endswith("[question 1]  ->  RIGHT 1. [a]  |  2. [b]  |  3. [c]")

    hide(monkeypatch, "quiz-2-2-00000002")
    assert check_bundles.hidden_count(result) == 1 and check_bundles.quiz_shown(result) == 4
    assert check_bundles.parts_summary(result).endswith("quiz: 5 questions (1 hidden; 4 shown)")
    marked = [line for line in check_bundles.part_lines(result) if "HIDDEN by data/hidden.txt" in line]
    assert len(marked) == 1 and "[quiz-2-2-00000002]" in marked[0]


def test_the_bundle_check_names_a_summary_by_its_id_and_marks_it_when_hidden(monkeypatch):
    check_bundles, result = _checked(3)
    result.detail = h.detail_content()
    first = check_bundles.part_lines(result)[0]
    assert first == "summary  1:1 to 2:141 [detail-1-1-2-141]"
    assert "hidden" not in check_bundles.parts_summary(result)

    hide(monkeypatch, "detail-1-1-2-141")
    assert check_bundles.detail_hidden(result)
    assert check_bundles.part_lines(result)[0] == "summary  1:1 to 2:141 [detail-1-1-2-141]  (HIDDEN by data/hidden.txt)"
    assert "readers are offered NO in-depth summary" in check_bundles.parts_summary(result)
    assert check_bundles.parts_summary(result).endswith("quiz: 3 questions")  # the quiz is not touched

    result.detail = None  # a bundle with no summary has nothing to hide
    assert not check_bundles.detail_hidden(result)
    assert check_bundles.parts_summary(result).startswith("in-depth summary: none")


def test_the_bundle_check_says_when_hiding_leaves_no_quiz(monkeypatch):
    check_bundles, result = _checked(4)
    hide(monkeypatch, "quiz-2-1-00000001", "quiz-2-2-00000002")
    assert check_bundles.quiz_shown(result) == 0
    assert "readers are offered NO quiz" in check_bundles.parts_summary(result)


def test_the_bundle_check_reports_the_real_list_and_ends_sound(capsys, monkeypatch):
    """The whole script on the shipped bundles and the shipped list."""
    monkeypatch.undo()
    hidden.reset_hidden()
    from scripts import check_bundles

    code = check_bundles.main([])
    out = capsys.readouterr().out
    assert code == 0 and "RESULT: every shipped bundle is sound." in out
    assert "Kept from readers by data/hidden.txt" in out
    assert (
        "Ids in data/hidden.txt that match no quiz question, no paragraph, no in-depth summary, no lesson, "
        "no quote, no du'a verse, no sentence of a short summary and no theme's gist in any bundle:"
    ) in out
    assert "Short-summary sentences kept from readers by data/hidden.txt:" in out
    assert "Lessons kept from readers by data/hidden.txt:" in out
    assert "Quiz questions kept from readers by data/hidden.txt:" in out
    assert "In-depth summaries kept whole from readers by data/hidden.txt:" in out
    assert "paragraphs hidden:" in out
    # Nothing in the shipped list is left over from words that were written again.
    assert "ids in data/hidden.txt that match nothing: 0." in out
