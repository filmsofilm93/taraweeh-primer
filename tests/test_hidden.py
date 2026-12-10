"""The hide list (data/hidden.txt): a marked quiz question never reaches a reader.

The rule under test is written in ``app/hidden.py``:

1. a listed id is taken out of the quiz, its count and its key, in English
   and in Urdu;
2. when that leaves fewer than three questions the night has no quiz;
3. a quiz no listed id touches is left as it is.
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


def test_the_shipped_file_holds_only_ids_of_quiz_questions():
    """Every line of the real data/hidden.txt that is not a note has the form of a question's id."""
    lines = hidden.HIDDEN_FILE.read_text(encoding="utf-8").splitlines()
    ids = [line.split("#", 1)[0].strip() for line in lines if line.split("#", 1)[0].strip()]
    assert ids, "the list ships with at least the question hidden on 10 Dec 2026"
    assert all(checks.QUIZ_ID.match(item) for item in ids)
    assert len(ids) == len(set(ids))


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


# -- what a page is given ------------------------------------------------------------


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


def page(client, language="en") -> str:
    response = client.get(f"/m/test/tonight?lang={language}")
    assert response.status_code == 200
    return html.unescape(response.get_data(as_text=True))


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

    hide(monkeypatch, "quiz-2-2-00000002")
    assert check_bundles.hidden_count(result) == 1 and check_bundles.quiz_shown(result) == 4
    assert check_bundles.parts_summary(result).endswith("quiz: 5 questions (1 hidden; 4 shown)")
    marked = [line for line in check_bundles.part_lines(result) if "HIDDEN by data/hidden.txt" in line]
    assert len(marked) == 1 and "[quiz-2-2-00000002]" in marked[0]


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
    assert "Ids in data/hidden.txt that match no quiz question in any bundle:" in out
    assert "Quiz questions kept from readers by data/hidden.txt:" in out
