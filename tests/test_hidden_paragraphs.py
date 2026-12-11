"""The hide list can hide one paragraph of an in-depth summary (11 Dec 2026).

The rule is written in ``app/hidden.py``:

1. a paragraph whose id is in data/hidden.txt is not shown, in English or in Urdu;
2. a section left with no paragraph is not shown, and the page numbers its parts from what is shown;
3. when fewer than three sections or fewer than two thirds of the paragraphs are left, the summary is
   not offered at all;
4. a ``detail-...`` line still hides the whole summary;
5. a summary no listed id touches is left exactly as it is.

Every string here is a placeholder.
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

#: Four parts that cover night 1 exactly. The night's listen-for verses (1:5, 2:2, 2:21) fall in parts 1, 2 and 3.
SPANS = (("1:1", "1:7"), ("2:1", "2:20"), ("2:21", "2:74"), ("2:75", "2:141"))


def hide(monkeypatch, *ids: str) -> None:
    """Pretend these ids are in data/hidden.txt."""
    monkeypatch.setattr(hidden, "hidden_ids", lambda: frozenset(ids))


@pytest.fixture(autouse=True)
def nothing_hidden(monkeypatch):
    hide(monkeypatch)


def summary(language: str = "en", spans=SPANS) -> dict:
    """A summary as it is stored: every paragraph with the id built from its English words."""
    made = h.detail_content(language, spans=spans)
    for section, english in zip(made["sections"], h.detail_content("en", spans=spans)["sections"]):
        section["paragraph_ids"] = checks.paragraph_ids(english)
    return made


def para(section: int, paragraph: int, spans=SPANS) -> str:
    """The id of a paragraph, both counted from 1."""
    return summary(spans=spans)["sections"][section - 1]["paragraph_ids"][paragraph - 1]


def seed(session, languages=("en", "ur"), spans=SPANS):
    mosque = h.make_mosque(session)
    h.seed_night_one(session, languages=())
    for language in languages:
        content = h.full_content(language)
        content["detail"] = summary(language, spans)
        content["quiz"] = h.quiz_content(language)
        h.add_primer(session, content, language=language)
    return mosque


def night_one(session, mosque, language="en"):
    return build_night(session, mosque, h.make_schedule(mosque), None, language)


def page(client, language="en") -> str:
    response = client.get(f"/m/test/tonight?lang={language}")
    assert response.status_code == 200
    return html.unescape(response.get_data(as_text=True))


# -- the rule ----------------------------------------------------------------------------------


def test_the_ids_are_the_same_in_both_languages_and_each_names_its_sections_first_verse():
    english, urdu = summary("en"), summary("ur")
    assert [s["paragraph_ids"] for s in english["sections"]] == [s["paragraph_ids"] for s in urdu["sections"]]
    assert english["sections"][0]["paragraphs"] != urdu["sections"][0]["paragraphs"]
    assert para(2, 1).startswith("para-2-1-") and para(4, 2).startswith("para-2-75-")
    assert len({para(s, p) for s in (1, 2, 3, 4) for p in (1, 2)}) == 8
    assert checks.paragraph_ids_problems(english) == [] and checks.paragraph_ids_problems(urdu, language="ur") == []


def test_a_summary_that_no_listed_id_touches_is_left_as_it_is(monkeypatch):
    sections = summary()["sections"]
    assert hidden.shown_detail(sections, *h.NIGHT_1) is sections
    hide(monkeypatch, "para-9-9-00000000", "quiz-2-2-00000002", "detail-2-142-2-252")
    assert hidden.shown_detail(sections, *h.NIGHT_1) is sections
    assert hidden.hidden_paragraphs(sections) == []


def test_a_listed_paragraph_is_taken_out_and_everything_else_stays(monkeypatch):
    sections = summary()["sections"]
    hide(monkeypatch, para(2, 1))
    shown = hidden.shown_detail(sections, *h.NIGHT_1)
    assert [len(s["paragraphs"]) for s in shown] == [2, 1, 2, 2]
    assert shown[1]["paragraphs"] == ("[en detail 2 paragraph two]",)
    assert shown[1]["paragraph_ids"] == (para(2, 2),)
    assert shown[0] is sections[0] and shown[2] is sections[2] and shown[3] is sections[3]
    assert shown[1]["heading"] == sections[1]["heading"]
    assert (shown[1]["from_key"], shown[1]["to_key"]) == ("2:1", "2:20")  # the part still says which verses it covers
    assert len(sections[1]["paragraphs"]) == 2  # what is stored is not changed
    assert hidden.hidden_paragraphs(sections) == [para(2, 1)]


def test_a_section_left_with_no_paragraph_goes_with_them(monkeypatch):
    sections = summary()["sections"]
    hide(monkeypatch, para(2, 1), para(2, 2))
    shown = hidden.shown_detail(sections, *h.NIGHT_1)
    assert [s["heading"] for s in shown] == [f"[en detail heading {n}]" for n in (1, 3, 4)]
    assert [len(s["paragraphs"]) for s in shown] == [2, 2, 2]


def test_too_little_left_means_no_summary(monkeypatch):
    assert hidden.DETAIL_LEAST_SECTIONS == 3 == checks.DETAIL_SECTIONS[0]
    assert hidden.DETAIL_LEAST_SHARE == (2, 3)
    sections = summary()["sections"]  # 4 sections, 8 paragraphs
    hide(monkeypatch, para(1, 1), para(2, 1))  # 6 of 8 left
    assert hidden.shown_detail(sections, *h.NIGHT_1) is not None
    hide(monkeypatch, para(1, 1), para(2, 1), para(3, 1))  # 5 of 8: fewer than two thirds
    assert hidden.shown_detail(sections, *h.NIGHT_1) is None

    three = summary(spans=h.DETAIL_SPANS)["sections"]  # 3 sections, 6 paragraphs
    hide(monkeypatch, para(1, 1, h.DETAIL_SPANS), para(2, 1, h.DETAIL_SPANS))  # 4 of 6: exactly two thirds
    assert [len(s["paragraphs"]) for s in hidden.shown_detail(three, *h.NIGHT_1)] == [1, 1, 2]
    hide(monkeypatch, para(2, 1, h.DETAIL_SPANS), para(2, 2, h.DETAIL_SPANS))  # 4 of 6, but only two sections
    assert hidden.shown_detail(three, *h.NIGHT_1) is None


def test_the_whole_summarys_line_still_hides_it_whatever_else_is_listed(monkeypatch):
    sections = summary()["sections"]
    hide(monkeypatch, hidden.detail_id(*h.NIGHT_1))
    assert hidden.shown_detail(sections, *h.NIGHT_1) is None
    hide(monkeypatch, hidden.detail_id(*h.NIGHT_1), para(1, 1))
    assert hidden.shown_detail(sections, *h.NIGHT_1) is None


def test_a_summary_stored_without_ids_cannot_lose_a_paragraph(monkeypatch):
    sections = h.detail_content(spans=SPANS)["sections"]
    hide(monkeypatch, para(2, 1))
    assert hidden.shown_detail(sections, *h.NIGHT_1) is sections


def test_a_paragraph_written_again_is_no_longer_hidden_by_the_old_line(monkeypatch):
    hide(monkeypatch, para(2, 1))
    rewritten = summary()
    section = rewritten["sections"][1]
    section["paragraphs"][0] = "[en detail 2 paragraph one, written again]"
    section["paragraph_ids"] = checks.paragraph_ids(section)
    assert hidden.shown_detail(rewritten["sections"], *h.NIGHT_1) is rewritten["sections"]


# -- what a page is given ------------------------------------------------------------------------


@pytest.mark.parametrize("language", ["en", "ur"])
def test_a_hidden_paragraph_is_not_in_the_view_and_the_parts_keep_their_numbers(session, monkeypatch, language):
    mosque = seed(session)
    whole = night_one(session, mosque, language)
    assert [s.number for s in whole.detail.sections] == [1, 2, 3, 4]
    assert [len(s.paragraphs) for s in whole.detail.sections] == [2, 2, 2, 2]

    hide(monkeypatch, para(2, 1))
    view = night_one(session, mosque, language)
    assert [s.number for s in view.detail.sections] == [1, 2, 3, 4]
    assert [len(s.paragraphs) for s in view.detail.sections] == [2, 1, 2, 2]
    assert view.detail.sections[1].paragraphs == (f"[{language} detail 2 paragraph two]",)
    assert [(s.start.key, s.end.key) for s in view.detail.sections] == list(SPANS)
    assert [q.id for q in view.quiz.questions] == [q.id for q in whole.quiz.questions]  # the quiz is not touched
    assert view.summary == whole.summary and view.state == viewmodel.TONIGHT


@pytest.mark.parametrize("language", ["en", "ur"])
def test_a_hidden_section_is_not_in_the_view_and_the_parts_are_numbered_from_what_is_shown(
    session, monkeypatch, language
):
    mosque = seed(session)
    whole = night_one(session, mosque, language)
    hide(monkeypatch, para(2, 1), para(2, 2))
    view = night_one(session, mosque, language)
    assert [s.number for s in view.detail.sections] == [1, 2, 3]
    assert [s.heading for s in view.detail.sections] == [f"[{language} detail heading {n}]" for n in (1, 3, 4)]
    # Each part still says which verses it covers, so the stretch that is not told can be seen.
    assert [(s.start.key, s.end.key) for s in view.detail.sections] == [SPANS[0], SPANS[2], SPANS[3]]
    # The verses a reader can open from a part are those of the parts that are shown.
    assert [[v.ref.key for v in s.verses] for s in view.detail.sections] == [["1:5"], ["2:21"], []]
    assert [v.ref.key for v in view.listen_for] == [v.ref.key for v in whole.listen_for]  # the card keeps all three
    assert view.detail.minutes <= whole.detail.minutes


def test_too_little_left_and_the_view_has_no_summary_in_either_language(session, monkeypatch):
    mosque = seed(session)
    hide(monkeypatch, para(1, 1), para(2, 1), para(3, 1))
    for language in ("en", "ur"):
        view = night_one(session, mosque, language)
        assert view.detail is None and view.quiz is not None and view.summary


def test_ids_that_do_not_pair_with_the_paragraphs_are_not_the_agreed_shape(session):
    mosque = h.make_mosque(session)
    h.seed_night_one(session, languages=())
    content = h.full_content("en")
    content["detail"] = summary()
    content["detail"]["sections"][0]["paragraph_ids"].pop()
    h.add_primer(session, content, language="en")
    assert night_one(session, mosque).detail is None


@pytest.mark.parametrize("language", ["en", "ur"])
def test_the_page_counts_its_parts_from_what_is_shown(client, session, monkeypatch, language):
    seed(session)
    before = page(client, language)
    assert before.count('class="detail-part"') == 4
    assert t(language, "reader_detail_part", n=4, total=4) in before
    assert before.count('class="detail-verses"') == 3  # a fold-out of verses in parts 1, 2 and 3

    # One paragraph hidden: four parts still, and its words are on no page.
    hide(monkeypatch, para(2, 1))
    text = page(client, language)
    assert text.count('class="detail-part"') == 4
    assert f"[{language} detail 2 paragraph one]" not in text and f"[{language} detail 2 paragraph two]" in text
    assert t(language, "reader_detail_part", n=2, total=4) in text

    # A whole section hidden: "Part 1 of 3" to "Part 3 of 3", and nothing of the fourth.
    hide(monkeypatch, para(2, 1), para(2, 2))
    text = page(client, language)
    assert text.count('class="detail-part"') == 3
    for n in (1, 2, 3):
        assert t(language, "reader_detail_part", n=n, total=3) in text
        assert f'id="detail-part-{n}"' in text
    assert 'id="detail-part-4"' not in text and t(language, "reader_detail_part", n=4, total=4) not in text
    assert f"[{language} detail heading 2]" not in text and f"[{language} detail 2 paragraph" not in text
    assert f"[{language} detail heading 3]" in text and f"[{language} detail heading 4]" in text
    # The fold-outs of verses are those of the parts shown, each named by its own part's heading.
    assert text.count('class="detail-verses"') == 2
    ids = set(re.findall(r'\bid="([^"]+)"', text))
    described = re.findall(r'<summary aria-describedby="(detail-part-\d)"', text)
    assert described == ["detail-part-1", "detail-part-2"] and set(described) <= ids
    # The row to the quiz is still at the foot of the summary.
    assert "detail-next" in text and t(language, "reader_quiz_invite") in text
    assert t(language, "reader_detail_open") in text


@pytest.mark.parametrize("language", ["en", "ur"])
def test_a_summary_with_too_little_left_is_on_no_page(client, session, monkeypatch, language):
    seed(session)
    hide(monkeypatch, para(1, 1), para(2, 1), para(3, 1))
    text = page(client, language)
    assert 'id="sheet-detail"' not in text and "detail-open" not in text and "detail-next" not in text
    assert f"[{language} detail" not in text and t(language, "reader_detail_open") not in text
    assert 'id="sheet-quiz"' in text  # the quiz is offered as before


# -- scripts/check_bundles.py ---------------------------------------------------------------------


def _checked(language: str = "en"):
    from scripts import check_bundles

    result = check_bundles.Checked(name=f"x.{language}.json", from_key="1:1", to_key="2:141", language=language)
    result.detail = summary(language)
    result.bundle = {}
    return check_bundles, result


def test_the_bundle_check_prints_every_paragraph_with_its_id_and_marks_the_hidden_ones(monkeypatch):
    check_bundles, result = _checked()
    lines = check_bundles.part_lines(result)
    assert lines[0] == "summary  1:1 to 2:141 [detail-1-1-2-141]"
    assert lines[1].startswith("summary  1:1 to 1:7: [en detail heading 1] (2 paragraph(s)")
    assert lines[2] == f"  paragraph [{para(1, 1)}]: [en detail 1 paragraph one]"
    assert sum(1 for text in lines if text.startswith("  paragraph [para-")) == 8
    assert "hidden" not in check_bundles.parts_summary(result)

    hide(monkeypatch, para(2, 1))
    marked = [text for text in check_bundles.part_lines(result) if "HIDDEN by data/hidden.txt" in text]
    assert marked == [f"  paragraph [{para(2, 1)}]  (HIDDEN by data/hidden.txt): [en detail 2 paragraph one]"]
    assert "(1 paragraph(s) hidden; 4 sections and 7 paragraphs shown)" in check_bundles.parts_summary(result)

    hide(monkeypatch, para(2, 1), para(2, 2))
    assert "(2 paragraph(s) hidden; 3 sections and 6 paragraphs shown)" in check_bundles.parts_summary(result)

    hide(monkeypatch, para(1, 1), para(2, 1), para(3, 1))
    assert "too little left, so readers are offered NO in-depth summary" in check_bundles.parts_summary(result)
    assert check_bundles.detail_shown(result) == []


def test_the_bundle_check_holds_the_urdu_ids_to_the_english_bundle_of_the_same_range():
    check_bundles, english = _checked("en")
    _, urdu = _checked("ur")
    check_bundles.paragraph_ids_across([english, urdu])
    assert not urdu.faults and not urdu.notes

    # A paragraph taken out of the Urdu summary when it was built: a note, not a fault.
    _, fewer = _checked("ur")
    fewer.detail["sections"][1]["paragraphs"].pop(0)
    fewer.detail["sections"][1]["paragraph_ids"].pop(0)
    check_bundles.paragraph_ids_across([english, fewer])
    assert not fewer.faults and "1 paragraph(s) fewer than the English one" in fewer.notes[0]

    # An id the English summary does not have, or ids in another order: a fault.
    for spoil in (
        lambda ids: ids.__setitem__(0, "para-2-1-00000000"),
        lambda ids: ids.reverse(),
    ):
        _, wrong = _checked("ur")
        spoil(wrong.detail["sections"][1]["paragraph_ids"])
        check_bundles.paragraph_ids_across([english, wrong])
        assert wrong.faults and "not those of the English bundle" in wrong.faults[0]
