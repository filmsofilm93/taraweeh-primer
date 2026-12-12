"""A line of data/hidden.txt for one language: ``ar:quiz-...`` hides on Arabic pages only.

An Arabic primer carries the English ids for its quiz questions, its in-depth
summary and that summary's paragraphs, as the Urdu one does, so a plain line
hides such a thing in every language. A fault in the Arabic wording must not
take the English and the Urdu text away: a line that begins with a language
code and a colon hides its id on that language's pages alone
(``app/hidden.py``), and ``scripts/check_bundles.py`` weighs it against the
bundles of that language alone.

Every string here is a placeholder.
"""

from __future__ import annotations

import html

import pytest

from app import hidden
from app.pipeline import checks
from app.viewmodel import build_night
from tests import helpers_reader as h

#: Five quiz questions, so that one hidden question still leaves a quiz.
FIVE_RUNS = (("1:5", "1:5"), ("2:2", "2:2"), ("2:21", "2:21"), ("2:127", "2:128"), ("2:136", "2:136"))
#: Four parts of an in-depth summary that cover night 1 exactly.
SPANS = (("1:1", "1:7"), ("2:1", "2:20"), ("2:21", "2:74"), ("2:75", "2:141"))
LANGUAGES = ("en", "ur", "ar")


def hide(monkeypatch, *lines: str) -> None:
    """Pretend these lines are in data/hidden.txt."""
    monkeypatch.setattr(hidden, "hidden_ids", lambda: frozenset(lines))


@pytest.fixture(autouse=True)
def nothing_hidden(monkeypatch):
    """Each test starts with an empty list, whatever the real file holds."""
    hide(monkeypatch)
    h.use_simple_find(monkeypatch)


def without_translations(value):
    """An Arabic primer's shape: an English one's, with no quote_translation anywhere."""
    if isinstance(value, dict):
        return {k: without_translations(v) for k, v in value.items() if k != "quote_translation"}
    if isinstance(value, list):
        return [without_translations(v) for v in value]
    return value


def summary(language: str) -> dict:
    """An in-depth summary as it is stored: every paragraph with the id built from the English words."""
    made = h.detail_content(language, spans=SPANS)
    for section, english in zip(made["sections"], h.detail_content("en", spans=SPANS)["sections"]):
        section["paragraph_ids"] = checks.paragraph_ids(english)
    return made


def para(section: int, paragraph: int) -> str:
    """The id of a paragraph, both counted from 1: the same in every language."""
    return summary("en")["sections"][section - 1]["paragraph_ids"][paragraph - 1]


def question_ids() -> list[str]:
    return [question["id"] for question in h.quiz_content(runs=FIVE_RUNS)]


def seed(session):
    """Night 1 in English, Urdu and Arabic, each with a five-question quiz and a four-part summary."""
    mosque = h.make_mosque(session)
    h.seed_night_one(session, languages=())
    h.add_verses(session, ["2:21", "2:136"])
    h.add_translations(session, ["2:21", "2:136"])
    for language in LANGUAGES:
        content = h.full_content(language)
        content["quiz"] = h.quiz_content(language, runs=FIVE_RUNS)
        content["detail"] = summary(language)
        if language == "ar":
            content = without_translations(content)
        h.add_primer(session, content, language=language)
    return mosque


def night_one(session, mosque, language):
    return build_night(session, mosque, h.make_schedule(mosque), None, language)


def views(session, mosque) -> dict:
    return {language: night_one(session, mosque, language) for language in LANGUAGES}


def page(client, language) -> str:
    response = client.get(f"/m/test/tonight?lang={language}")
    assert response.status_code == 200
    return html.unescape(response.get_data(as_text=True))


# -- the rule ----------------------------------------------------------------------


def test_a_line_splits_into_its_language_and_its_id():
    assert hidden.language_of("ar:quiz-1-5-00000001") == ("ar", "quiz-1-5-00000001")
    assert hidden.language_of("  ur : para-2-1-0000abcd ") == ("ur", "para-2-1-0000abcd")
    assert hidden.language_of("quiz-1-5-00000001") == (None, "quiz-1-5-00000001")
    assert hidden.language_of("xx:dua-2-201") == ("xx", "dua-2-201")  # any prefix, known or not


def test_the_file_keeps_a_prefixed_line_as_written_and_it_hides_only_in_its_language(tmp_path, monkeypatch):
    monkeypatch.undo()  # the real reader, not the fixture's stand-in
    path = tmp_path / "hidden.txt"
    path.write_text(
        "# a note\nquiz-1-5-00000001\nar:quiz-2-2-00000002   # the Arabic wording is wrong\nxx:quiz-2-21-00000003\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(hidden, "HIDDEN_FILE", path)
    hidden.reset_hidden()
    try:
        assert hidden.hidden_ids() == frozenset({"quiz-1-5-00000001", "ar:quiz-2-2-00000002", "xx:quiz-2-21-00000003"})
        assert hidden.is_hidden("quiz-1-5-00000001") and not hidden.is_hidden("quiz-2-2-00000002")
        for language in LANGUAGES:
            with hidden.scoped(language):
                assert hidden.is_hidden("quiz-1-5-00000001")  # a plain line hides everywhere
                assert hidden.is_hidden("quiz-2-2-00000002") == (language == "ar")
                assert not hidden.is_hidden("quiz-2-21-00000003")  # a prefix that is no language hides nothing
                assert not hidden.is_hidden("ar:quiz-2-2-00000002")  # the line is not itself an id
        with hidden.scoped("ar"):
            assert hidden.hidden_by("quiz-2-2-00000002") == "ar:quiz-2-2-00000002"
            assert hidden.hidden_by("quiz-1-5-00000001") == "quiz-1-5-00000001"
            assert hidden.hidden_by("quiz-9-9-99999999") is None
    finally:
        hidden.reset_hidden()


def test_outside_any_scope_a_prefixed_line_is_ignored(monkeypatch):
    hide(monkeypatch, "ar:quiz-1-5-00000001", "ar:para-1-1-0000abcd", "ar:detail-1-1-2-141", "ar:dua-2-201")
    assert hidden.current_language() is None
    assert not hidden.is_hidden("quiz-1-5-00000001")
    assert hidden.shown_questions([{"id": "quiz-1-5-00000001"}] * 3) == [{"id": "quiz-1-5-00000001"}] * 3
    sections = summary("ar")["sections"]
    assert hidden.shown_detail(sections, *h.NIGHT_1) is sections
    assert hidden.hidden_paragraphs(sections) == []
    assert hidden.shown_duas(["2:201"]) == ["2:201"]


def test_a_plain_and_a_prefixed_line_for_the_same_id_hide_it_everywhere(monkeypatch):
    hide(monkeypatch, "quiz-1-5-00000001", "ar:quiz-1-5-00000001")
    for language in (None, *LANGUAGES):
        with hidden.scoped(language):
            assert hidden.is_hidden("quiz-1-5-00000001")
            assert hidden.hidden_by("quiz-1-5-00000001") == "quiz-1-5-00000001"  # the plain line is the one named


def test_the_scope_is_reset_after_an_error_and_scopes_nest(monkeypatch):
    hide(monkeypatch, "ar:quiz-1-5-00000001", "ur:quiz-1-5-00000001")
    with pytest.raises(RuntimeError):
        with hidden.scoped("ar"):
            assert hidden.is_hidden("quiz-1-5-00000001")
            raise RuntimeError("a page failed half-way")
    assert hidden.current_language() is None
    assert not hidden.is_hidden("quiz-1-5-00000001")
    with hidden.scoped("en"):
        assert not hidden.is_hidden("quiz-1-5-00000001")
        with hidden.scoped("ur"):
            assert hidden.current_language() == "ur" and hidden.is_hidden("quiz-1-5-00000001")
        assert hidden.current_language() == "en" and not hidden.is_hidden("quiz-1-5-00000001")
    assert hidden.current_language() is None


def test_a_page_that_fails_leaves_no_scope_behind(session, monkeypatch):
    mosque = seed(session)
    hide(monkeypatch, "ar:" + question_ids()[0])

    def broken(*args, **kwargs):
        assert hidden.current_language() == "ar"
        raise RuntimeError("a page failed half-way")

    monkeypatch.setattr("app.viewmodel._fill_from_primer", broken)
    with pytest.raises(RuntimeError):
        night_one(session, mosque, "ar")
    assert hidden.current_language() is None


# -- what a page is given ------------------------------------------------------------


def test_an_arabic_question_is_hidden_on_the_arabic_page_alone(session, monkeypatch):
    mosque = seed(session)
    whole = views(session, mosque)
    assert all([q.id for q in whole[language].quiz.questions] == question_ids() for language in LANGUAGES)

    hide(monkeypatch, "ar:" + question_ids()[1])
    view = views(session, mosque)
    assert [q.id for q in view["ar"].quiz.questions] == [i for n, i in enumerate(question_ids()) if n != 1]
    assert [q.number for q in view["ar"].quiz.questions] == [1, 2, 3, 4]
    for language in ("en", "ur"):
        assert [q.id for q in view[language].quiz.questions] == question_ids()
        assert view[language].quiz.key == whole[language].quiz.key


def test_an_arabic_paragraph_is_hidden_on_the_arabic_page_alone(session, monkeypatch):
    mosque = seed(session)
    hide(monkeypatch, "ar:" + para(2, 1))
    view = views(session, mosque)
    assert [len(s.paragraphs) for s in view["ar"].detail.sections] == [2, 1, 2, 2]
    assert view["ar"].detail.sections[1].paragraphs == ("[ar detail 2 paragraph two]",)
    for language in ("en", "ur"):
        assert [len(s.paragraphs) for s in view[language].detail.sections] == [2, 2, 2, 2]
        assert f"[{language} detail 2 paragraph one]" in view[language].detail.sections[1].paragraphs
    # Only the summary: the quiz of every language is whole.
    assert all(len(view[language].quiz.questions) == 5 for language in LANGUAGES)


def test_an_arabic_whole_summary_is_hidden_on_the_arabic_page_alone(session, monkeypatch):
    mosque = seed(session)
    hide(monkeypatch, "ar:" + hidden.detail_id(*h.NIGHT_1))
    view = views(session, mosque)
    assert view["ar"].detail is None and view["ar"].quiz is not None
    assert view["en"].detail is not None and view["ur"].detail is not None


def test_a_line_for_english_or_urdu_leaves_the_arabic_page_whole(session, monkeypatch):
    mosque = seed(session)
    hide(monkeypatch, "en:" + question_ids()[0], "ur:" + para(1, 1))
    view = views(session, mosque)
    assert len(view["en"].quiz.questions) == 4 and len(view["ur"].quiz.questions) == 5
    assert [len(s.paragraphs) for s in view["ur"].detail.sections] == [1, 2, 2, 2]
    assert [len(s.paragraphs) for s in view["en"].detail.sections] == [2, 2, 2, 2]
    assert len(view["ar"].quiz.questions) == 5
    assert [len(s.paragraphs) for s in view["ar"].detail.sections] == [2, 2, 2, 2]


def test_a_plain_line_still_hides_in_every_language(session, monkeypatch):
    mosque = seed(session)
    hide(monkeypatch, question_ids()[1], para(2, 1))
    view = views(session, mosque)
    for language in LANGUAGES:
        assert len(view[language].quiz.questions) == 4
        assert question_ids()[1] not in [q.id for q in view[language].quiz.questions]
        assert [len(s.paragraphs) for s in view[language].detail.sections] == [2, 1, 2, 2]


def test_the_pages_show_what_their_language_keeps(client, session, monkeypatch):
    seed(session)
    hide(monkeypatch, "ar:" + question_ids()[3], "ar:" + para(3, 2))
    arabic = page(client, "ar")
    for gone in ("question 4]", "option 4a]", "explanation 4]", "detail 3 paragraph two]"):
        assert f"[ar {gone}" not in arabic
    assert "[ar question 3]" in arabic and "[ar detail 3 paragraph one]" in arabic
    for language in ("en", "ur"):
        shown = page(client, language)
        assert f"[{language} question 4]" in shown and f"[{language} detail 3 paragraph two]" in shown


# -- scripts/check_bundles.py ---------------------------------------------------------


def checked(language: str):
    from scripts import check_bundles

    result = check_bundles.Checked(name=f"1-1_2-141.{language}.json", from_key="1:1", to_key="2:141", language=language)
    result.detail = summary(language)
    result.quiz = h.quiz_content(language, runs=FIVE_RUNS)
    result.bundle = {}
    return result


def test_the_bundle_check_marks_and_counts_a_prefixed_line_only_for_its_language(monkeypatch):
    from scripts import check_bundles

    question, paragraph = question_ids()[2], para(1, 2)
    hide(monkeypatch, "ar:" + question, "ar:" + paragraph)
    results = {language: checked(language) for language in LANGUAGES}

    for language, result in results.items():
        marked = [line for line in check_bundles.part_lines(result) if "HIDDEN" in line]
        said = check_bundles.parts_summary(result)
        if language == "ar":
            assert len(marked) == 2 and all("Arabic only" in line for line in marked)
            assert any(f"[{question}]" in line and f"ar:{question}" in line for line in marked)
            assert check_bundles.hidden_count(result) == 1 and check_bundles.quiz_shown(result) == 4
            assert check_bundles.paragraphs_hidden(result) == [paragraph]
            assert "(1 paragraph(s) hidden; 4 sections and 7 paragraphs shown)" in said
            assert "quiz: 5 questions (1 hidden; 4 shown)" in said
            assert check_bundles.listed_lines(result, [paragraph]) == ([f"ar:{paragraph}"], "Arabic only")
        else:
            assert marked == [] and "hidden" not in said
            assert check_bundles.hidden_count(result) == 0 and check_bundles.quiz_shown(result) == 5
            assert check_bundles.paragraphs_hidden(result) == []
    assert hidden.current_language() is None  # each check left its scope

    weighed = check_bundles.weigh_hide_list(list(results.values()))
    assert weighed["quiz"] == [("ar", question)] and weighed["para"] == [("ar", paragraph)]
    assert weighed["orphans"] == []


def test_a_plain_line_is_marked_as_before_in_every_bundle(monkeypatch):
    from scripts import check_bundles

    question = question_ids()[2]
    hide(monkeypatch, question)
    for language in LANGUAGES:
        marked = [line for line in check_bundles.part_lines(checked(language)) if "HIDDEN" in line]
        assert len(marked) == 1 and marked[0].count(check_bundles.HIDDEN_MARK) == 1 and "only" not in marked[0]
    weighed = check_bundles.weigh_hide_list([checked(language) for language in LANGUAGES])
    assert weighed["quiz"] == [(None, question)] and weighed["orphans"] == []


def test_a_prefixed_line_matches_nothing_without_a_bundle_of_its_language(monkeypatch):
    from scripts import check_bundles

    question = question_ids()[0]
    hide(monkeypatch, "ar:" + question, "ur:" + question, "xx:" + question, "AR:" + question, question_ids()[1])
    weighed = check_bundles.weigh_hide_list([checked("en"), checked("ur")])  # no Arabic bundle yet
    assert weighed["quiz"] == [(None, question_ids()[1]), ("ur", question)]
    assert sorted(weighed["orphans"]) == [("AR", question), ("ar", question), ("xx", question)]
    lines = {prefix: check_bundles.orphan_line(prefix, own_id) for prefix, own_id in weighed["orphans"]}
    assert lines["ar"] == f"  ar:{question}  (a line for Arabic only: no Arabic bundle has this id)"
    assert lines["xx"].startswith(f"  xx:{question}  (\"xx\" is not a language of the app")
    assert "hides nothing" in lines["AR"]
    assert check_bundles.orphan_line(None, "quiz-9-9-99999999") == "  quiz-9-9-99999999"  # as before


def test_the_bundle_check_lists_and_counts_prefixed_lines_in_its_report(tmp_path, monkeypatch, capsys):
    """The whole report, on two placeholder bundles: a prefixed line is named with its language."""
    from scripts import check_bundles

    question = question_ids()[2]
    hide(monkeypatch, "ar:" + question, "ar:" + para(1, 2), "xx:" + question, "ar:dua-99-1")
    results = [checked("en"), checked("ar")]
    for result in results:
        result.bundle = {"primer": {"content": {}}}
    monkeypatch.setattr(check_bundles.bundles, "PRIMERS_DIR", tmp_path)
    for result in results:
        (tmp_path / result.name).write_text("{}", encoding="utf-8")
    by_name = {result.name: result for result in results}
    monkeypatch.setattr(check_bundles, "check_file", lambda path, session: by_name[path.name])
    monkeypatch.setattr(check_bundles.review, "review_markdown", lambda *args, **kwargs: "")
    check_bundles.main([])
    out = capsys.readouterr().out
    kept = out.split("Kept from readers by data/hidden.txt", 1)[1].split("Ids in data/hidden.txt that match", 1)
    assert f"  ar:{question}  (Arabic only)" in kept[0]
    assert f"  ar:{para(1, 2)}  (1 paragraph(s) of the in-depth summary of Night 1, Arabic only:" in kept[0]
    assert f"xx:{question}" not in kept[0]
    assert f"  xx:{question}  (\"xx\" is not a language of the app" in kept[1]
    assert "  ar:dua-99-1  (a line for Arabic only: no Arabic bundle has this id)" in kept[1]
    assert "ids in data/hidden.txt that match nothing: 2." in out
    assert "(1 question(s) across the bundles)" in out


# -- scripts/check_quotes.py ----------------------------------------------------------


def test_the_quote_check_says_a_quote_is_hidden_in_one_language_only():
    from scripts import check_quotes

    quote = check_quotes.Quote(
        id="lesson-1-5-00000001", kind="lesson", from_key="1:1", to_key="2:141", night=1, about=("1:5", "1:5"),
        book="[book]", pages="p. 1", arabic="[ar quote]",
    )
    assert "hidden" not in check_quotes.quote_label(quote)
    quote.hidden_in.append("ar")
    assert check_quotes.quote_label(quote).endswith("[hidden by data/hidden.txt in Arabic only]")
    quote.hidden = True
    assert check_quotes.quote_label(quote).endswith("[hidden by data/hidden.txt]")
