"""Recite (Tilawa): the page, one verse found by listening, and questions on recited verses.

The listening runs in the browser and is not tested here; these tests cover
what the server does. Every verse, translation and model string is a
placeholder in square brackets (``helpers_reader``, ``helpers_pipeline``);
the one real book passage is the saved Qaf response in tests/fixtures.
"""

from __future__ import annotations

import html as html_lib
import json
from datetime import date, timedelta

import pytest

import helpers_pipeline as hp
import helpers_reader as h
from app import db, recite
from app.models import EventLog, RecitalQuiz
from app.pipeline import recital_quiz as rq
from app.providers import ProviderNotConfigured
from app.providers.types import QafBudgetReached
from app.quran_meta import get_meta
from helpers_lead import csrf

NIGHT_1_KEYS = get_meta().keys(*h.NIGHT_1)


@pytest.fixture(autouse=True)
def _simple_find(monkeypatch):
    h.use_simple_find(monkeypatch)


def night_one(session, **fields):
    """The test mosque on night 1, with every verse of the night stored."""
    mosque = h.make_mosque(session, **fields)
    h.add_verses(session, NIGHT_1_KEYS)
    h.add_translations(session, NIGHT_1_KEYS)
    h.add_chapters(session)
    return mosque


def text_of(response) -> str:
    return html_lib.unescape(response.get_data(as_text=True))


class InlineThread:
    """Runs a set's writing at once, in the test, instead of on a thread of its own."""

    started: list = []

    def __init__(self, target, args=(), **_):
        self.target, self.args = target, args

    def start(self):
        InlineThread.started.append(self.args)
        self.target(*self.args)


def fake_providers(monkeypatch, llm=None, qaf=None):
    llm = llm or hp.FakeLLM(quiz=[recited_quiz()])
    qaf = qaf or hp.FakeQaf()
    monkeypatch.setattr(recite, "_providers", lambda: (qaf, llm))
    InlineThread.started = []
    monkeypatch.setattr(recite.threading, "Thread", InlineThread)
    return llm, qaf


def recited_quiz():
    """A sound Prompt 9 reply about 2:3 to 2:6, the wrong answers from verses beside them."""
    return hp.good_quiz(spans=[("2:3", "2:3"), ("2:4", "2:5"), ("2:6", "2:6")], wrong_from=("2:2", "2:7"))


def ask(client, data: dict, token: str | None = None):
    form = {"lang": "en", **data}
    form["csrf_token"] = token if token is not None else csrf(client)
    return client.post("/m/test/recite/questions", data=form)


# -- the recited range --------------------------------------------------------------


def test_the_recited_range_is_put_in_order_and_kept_to_one_surah():
    assert rq.recited_range("2:10", "2:3") == ("2:3", "2:10")
    assert rq.recited_range("002:003", "2:5") == ("2:3", "2:5")
    with pytest.raises(rq.NotEnoughVerses):
        rq.recited_range("1:7", "2:1")
    with pytest.raises(rq.NotEnoughVerses):
        rq.recited_range("2:0", "2:3")
    with pytest.raises(rq.NotEnoughVerses):
        rq.recited_range("", "")


def test_a_long_recital_is_cut_to_its_first_verses():
    start, end = rq.recited_range("2:1", "2:141")
    assert start == "2:1"
    assert get_meta().count(start, end) == rq.MAX_RECITED


def test_a_short_recital_is_read_with_the_verses_around_it_in_its_surah():
    meta = get_meta()
    assert rq.AT_LEAST == 12
    assert rq.context_range("2:5", "2:6") == ("2:1", "2:12")  # after, before, after...: 2:1 is the first
    assert rq.context_range("2:20", "2:21") == ("2:15", "2:26")
    assert rq.context_range("1:6", "1:7") == ("1:1", "1:7")  # a surah shorter than that is read whole
    assert rq.context_range("2:1", "2:1") == ("2:1", "2:12")  # the surah begins: only later verses
    assert rq.context_range("108:1", "108:2") == ("108:1", "108:3")
    assert meta.count(*rq.context_range("2:3", "2:40")) == 38


# -- writing the questions ----------------------------------------------------------


def test_questions_are_about_the_recited_verses_and_qaf_only_steers_them(session):
    hp.seed_verses(session, "2:1", "2:12")
    llm, qaf = hp.FakeLLM(quiz=[recited_quiz()]), hp.FakeQaf()
    made = rq.make_recital_questions(session, llm, qaf, "2:3", "2:6")
    assert len(made.questions) == 3
    # One search, in the pinned commentaries, for the recited verses' own stored text.
    assert len(qaf.searches) == 1
    search = qaf.searches[0]
    assert search["query"] == " ".join(f"[verse 2:{n}]" for n in range(3, 7))
    assert set(search["book_ids"]) == {a.book_id for a in rq.get_sources().tafsir_authors if a.book_id}
    # Prompt 9 as the night quiz sends it, then the recital note with the passages as data.
    prompt = " ".join(llm.prompts("quiz")[0].split())
    assert prompt.startswith("Write a short quiz for a taraweeh primer")
    # Four verses are few: the verses beside them are taken in, and the writer is told so.
    assert made.asked == made.context == ("2:1", "2:12")
    assert "verses from 2:1 to 2:12" in prompt
    assert "recited only 2:3 to 2:6" in prompt
    assert "Never take a fact" in prompt
    assert "<passages>" in prompt and "</passages>" in prompt
    # The page names and links the passages; no book text is kept.
    assert made.sources and all(set(s) >= {"passage_id", "url", "book"} for s in made.sources)
    assert not any("text" in s for s in made.sources)
    # The blind second pass read every question.
    assert llm.count("quiz_check") >= 1


def test_a_question_outside_the_recited_verses_is_dropped(session):
    hp.seed_verses(session, "2:1", "2:12")
    hp.seed_verses(session, "2:13", "2:16")
    reply = hp.good_quiz(spans=[("2:3", "2:3"), ("2:15", "2:15"), ("2:5", "2:6")], wrong_from=("2:4", "2:8"))
    llm = hp.FakeLLM(quiz=[reply])
    made = rq.make_recital_questions(session, llm, hp.FakeQaf(), "2:3", "2:14")
    assert made.asked == made.context == ("2:3", "2:14")  # twelve verses: nothing is added
    assert "recited only" not in llm.prompts("quiz")[0]
    assert [q["from_key"] for q in made.questions] == ["2:3", "2:5"]
    problems = [p for failed in made.report.as_dict()["failed_checks"] for p in failed["problems"]]
    assert any("2:15" in p for p in problems)


def test_only_the_recited_verses_are_asked_about_even_when_the_model_strays(session):
    meta = get_meta()
    question = {"from_key": "2:9", "to_key": "2:9"}
    assert not rq.inside(question, ("2:3", "2:8"), meta)
    assert rq.inside({"from_key": "2:4", "to_key": "2:5"}, ("2:3", "2:8"), meta)


@pytest.mark.parametrize("error", [QafBudgetReached("spent"), RuntimeError("down")])
def test_without_qaf_the_questions_come_from_the_verses_alone(session, error):
    hp.seed_verses(session, "2:1", "2:12")
    llm = hp.FakeLLM(quiz=[recited_quiz()])
    made = rq.make_recital_questions(session, llm, hp.FakeQaf(error=error), "2:3", "2:6")
    assert len(made.questions) == 3
    assert made.sources == []
    assert "No commentary passage was found" in llm.prompts("quiz")[0]
    assert made.report.as_dict()["notes"]


def test_verses_with_no_stored_translation_are_not_asked_about(session):
    hp.seed_verses(session, "2:1", "2:4")
    with pytest.raises(rq.NotEnoughVerses):
        rq.make_recital_questions(session, hp.FakeLLM(), hp.FakeQaf(), "2:3", "2:4")


def test_the_questions_are_put_into_urdu_by_the_night_quizs_own_request(session):
    hp.seed_verses(session, "2:1", "2:12")
    llm = hp.FakeLLM(quiz=[recited_quiz()])
    made = rq.make_recital_questions(session, llm, hp.FakeQaf(), "2:3", "2:6")
    urdu = rq.translate_questions(session, llm, made.questions, "ur", context=made.context)
    assert urdu and len(urdu) == len(made.questions)
    assert [q["from_key"] for q in urdu] == [q["from_key"] for q in made.questions]
    assert all(q["question"] != e["question"] for q, e in zip(urdu, made.questions))
    assert llm.count("quiz_strings") >= 1


# -- the page -----------------------------------------------------------------------


def test_the_page_cuts_tonight_at_every_surah_and_quarter(client, session):
    night_one(session)
    response = client.get("/m/test/recite")
    assert response.status_code == 200
    page = recite.build_page(session, recite_mosque(session), h.make_schedule(recite_mosque(session)), None, "en")
    meta = get_meta()
    assert [(s.surah, s.from_ayah, s.to_ayah) for s in page.stretches][:3] == [(1, 1, 7), (2, 1, 25), (2, 26, 43)]
    for stretch in page.stretches:
        first = f"{stretch.surah}:{stretch.from_ayah}"
        last = f"{stretch.surah}:{stretch.to_ayah}"
        assert meta.quarter_of(first) == meta.quarter_of(last)
        assert meta.count(first, last) == stretch.count
    assert sum(s.count for s in page.stretches) == len(NIGHT_1_KEYS)
    text = text_of(response)
    assert text.count("data-stretch=") >= len(page.stretches)
    # Each word as stored, ready to be marked as it is heard.
    assert 'data-w="1"' in text and "[w2-2:255]" not in text and "[w3-2:141]" in text


def recite_mosque(session):
    from app.models import Mosque

    return session.query(Mosque).filter_by(slug="test").one()


def test_the_verses_carry_lang_dir_translate_and_sit_on_paper(client, session):
    from test_reader_pages import on_paper, outline, quran_marked

    night_one(session)
    response = client.get("/m/test/recite")
    found = [stack for data, stack in outline(response).texts if data.strip().startswith("[w1-")]
    assert found
    for stack in found:
        assert quran_marked(stack)
        assert on_paper(stack)


@pytest.mark.parametrize("language", ["en", "ar", "ur"])
def test_the_page_reads_in_each_language(client, session, language):
    night_one(session)
    response = client.get(f"/m/test/recite?lang={language}")
    assert response.status_code == 200
    text = text_of(response)
    assert f'<html lang="{language}"' in text
    from app.i18n import t

    assert t(language, "recite_title") in text
    # Tilawa's models' licence asks for the credit: it is on the Credits page, which the
    # language menu reaches (Qasim, 13 Dec 2026), and not repeated here.
    assert "tilawa.dev" not in text and 'href="/credits?from=' in text


def test_the_page_loads_the_listening_script_only_from_this_site(client, session):
    night_one(session)
    text = text_of(client.get("/m/test/recite"))
    assert "/static/vendor/tilawa/tilawa-2.4.0.min.js" in text
    assert "/static/js/recite.js" in text
    assert "cdn." not in text and "unpkg" not in text and "jsdelivr" not in text


def test_a_night_not_reached_or_not_planned_has_no_recite_page(client, session):
    night_one(session, fixed_night=None, first_night=date.today() - timedelta(days=1))
    assert client.get("/m/test/night/1/recite").status_code == 200
    assert client.get("/m/test/night/25/recite").status_code == 404
    assert client.get("/m/test/night/99/recite").status_code == 404
    assert client.get("/m/nowhere/recite").status_code == 404


def test_tonight_and_past_nights_lead_to_their_recite_page(client, session):
    h.make_mosque(session)
    h.seed_night_one(session)
    text = text_of(client.get("/m/test/tonight"))
    assert 'href="/m/test/recite"' in text
    # "Find a verse you heard" is the Recite page's second tab, not a row of its own on the card.
    assert 'href="/m/test/recite#find"' not in text
    assert 'data-tab="find"' in text_of(client.get("/m/test/recite"))


def test_opening_the_page_writes_nothing(client, session, monkeypatch):
    night_one(session)
    llm, _ = fake_providers(monkeypatch)
    client.get("/m/test/recite")
    assert llm.calls == []
    assert session.query(RecitalQuiz).count() == 0


# -- one verse, found by listening --------------------------------------------------


def test_a_verse_found_comes_on_its_paper_with_its_night(client, session):
    night_one(session)
    response = client.get("/m/test/recite/verse?key=2:5")
    assert response.status_code == 200
    body = response.get_json()
    assert body["key"] == "2:5" and body["night"] == 1
    assert 'lang="ar" dir="rtl" translate="no"' in body["html"]
    assert "[en translation of 2:5]" in html_lib.unescape(body["html"])
    assert 'href="/m/test/night/1"' in body["html"]
    assert response.headers["Cache-Control"] == "no-store"


def test_a_verse_outside_the_nights_has_no_night_link_and_a_bad_key_is_not_found(client, session, monkeypatch):
    from app import quran_store

    monkeypatch.setattr(quran_store, "ensure_range", lambda s, a, b: None)  # no QUL import, no API
    night_one(session, fixed_night=None, first_night=date.today() - timedelta(days=1))
    h.add_verses(session, ["3:2"])  # night 3: not reached yet
    body = client.get("/m/test/recite/verse?key=3:2").get_json()
    assert body["night"] is None and "/night/" not in body["html"]
    assert client.get("/m/test/recite/verse?key=2:999").status_code == 404
    assert client.get("/m/test/recite/verse?key=nonsense").status_code == 404
    assert client.get("/m/test/recite/verse?key=4:1").status_code == 404  # not stored


def test_an_arabic_page_shows_the_verse_alone(client, session):
    night_one(session)
    body = client.get("/m/test/recite/verse?key=2:5&lang=ar").get_json()
    assert "translation of 2:5" not in html_lib.unescape(body["html"])


# -- questions on recited verses ----------------------------------------------------


def test_asking_without_the_token_is_refused(client, session, monkeypatch):
    night_one(session)
    llm, _ = fake_providers(monkeypatch)
    response = client.post("/m/test/recite/questions", data={"from": "2:3", "to": "2:6", "lang": "en"})
    assert response.status_code == 400
    assert llm.calls == []


def test_questions_are_written_kept_and_shown(client, session, monkeypatch):
    night_one(session)
    llm, qaf = fake_providers(monkeypatch)
    response = ask(client, {"from": "2:6", "to": "2:3"})
    assert response.status_code == 200
    body = response.get_json()
    assert body["status"] == RecitalQuiz.READY
    html = html_lib.unescape(body["html"])
    assert html.count("data-quiz-item") == 3
    assert "[question 1]?" in html
    assert 'lang="ar" dir="rtl" translate="no"' in html  # each answer's verse, on its paper
    assert "qaf.ai" in html  # the passages the questions drew on, linked
    from app.i18n import t

    assert t("en", "recite_questions_widened") in html  # four verses: their neighbours were taken in
    row = session.query(RecitalQuiz).one()
    assert (row.from_key, row.to_key, row.language, row.mosque_slug) == ("2:3", "2:6", "en", "test")
    assert session.query(EventLog).filter_by(kind=recite.EVENT_KIND).count() == 1
    # The same verses again cost nothing.
    calls, searches = len(llm.calls), len(qaf.searches)
    again = ask(client, {"from": "2:3", "to": "2:6"}).get_json()
    assert again["id"] == body["id"]
    assert (len(llm.calls), len(qaf.searches)) == (calls, searches)
    poll = client.get(body["poll"]).get_json()
    assert poll["status"] == RecitalQuiz.READY and "data-quiz-item" in poll["html"]


def test_urdu_questions_keep_the_english_set_too(client, session, monkeypatch):
    night_one(session)
    llm, _ = fake_providers(monkeypatch)
    body = ask(client, {"from": "2:3", "to": "2:6", "lang": "ur"}).get_json()
    assert body["status"] == RecitalQuiz.READY
    assert 'lang="ur"' in body["html"]
    assert {row.language for row in session.query(RecitalQuiz)} == {"en", "ur"}
    quiz_calls = llm.count("quiz")
    english = ask(client, {"from": "2:3", "to": "2:6", "lang": "en"}).get_json()
    assert english["status"] == RecitalQuiz.READY
    assert llm.count("quiz") == quiz_calls


def test_questions_that_cannot_be_translated_are_shown_in_english_and_say_so(client, session, monkeypatch):
    from app.providers.types import LLMError

    night_one(session)
    llm = hp.FakeLLM(quiz=[recited_quiz()], quiz_strings=[LLMError("down")])
    fake_providers(monkeypatch, llm=llm)
    body = ask(client, {"from": "2:3", "to": "2:6", "lang": "ar"}).get_json()
    assert body["status"] == RecitalQuiz.READY
    html = html_lib.unescape(body["html"])
    assert 'class="quiz-question-text" lang="en" dir="ltr"' in html
    from app.i18n import t

    assert t("ar", "recite_questions_in_english") in html


def test_verses_outside_the_mosques_open_nights_are_refused(client, session, monkeypatch):
    night_one(session, fixed_night=None, first_night=date.today() - timedelta(days=1))
    llm, _ = fake_providers(monkeypatch)
    for data in ({"from": "3:2", "to": "3:5"}, {"from": "1:7", "to": "2:3"}, {"from": "x", "to": "y"}):
        response = ask(client, data)
        assert response.status_code == 400
        assert response.get_json()["reason"] == "verses"
    assert llm.calls == []


def test_without_keys_the_page_is_told_and_nothing_is_counted(client, session, monkeypatch):
    night_one(session)

    def missing():
        raise ProviderNotConfigured("no key")

    monkeypatch.setattr(recite, "_providers", missing)
    response = ask(client, {"from": "2:3", "to": "2:6"})
    assert response.status_code == 503
    assert response.get_json()["reason"] == "not_set_up"
    assert session.query(EventLog).count() == 0


def test_a_mosque_has_a_daily_cap_and_so_does_the_app(client, session, monkeypatch):
    night_one(session)
    llm, _ = fake_providers(monkeypatch)
    for _ in range(recite.MAX_SETS_PER_MOSQUE_PER_DAY):
        session.add(EventLog(kind=recite.EVENT_KIND, scope="test", data={}))
    session.commit()
    response = ask(client, {"from": "2:3", "to": "2:6"})
    assert response.status_code == 429
    assert response.get_json()["reason"] == "cap"
    assert llm.calls == []
    session.query(EventLog).delete()
    for _ in range(recite.MAX_SETS_PER_DAY):
        session.add(EventLog(kind=recite.EVENT_KIND, scope="elsewhere", data={}))
    session.commit()
    assert ask(client, {"from": "2:3", "to": "2:6"}).status_code == 429


def test_a_set_that_found_no_sound_question_says_so(client, session, monkeypatch):
    night_one(session)
    bad = hp.good_quiz(spans=[("2:20", "2:20")], wrong_from=("2:2", "2:8"))  # outside 2:1 to 2:12
    llm = hp.FakeLLM(quiz=[bad])
    fake_providers(monkeypatch, llm=llm)
    body = ask(client, {"from": "2:3", "to": "2:6"}).get_json()
    assert body["status"] == RecitalQuiz.NONE
    assert "html" not in body


def test_a_set_whose_writing_failed_is_marked_and_may_be_asked_again_later(client, session, monkeypatch):
    from app.providers.types import LLMError

    night_one(session)
    llm = hp.FakeLLM(quiz=[LLMError("down")])
    fake_providers(monkeypatch, llm=llm)
    body = ask(client, {"from": "2:3", "to": "2:6"}).get_json()
    assert body["status"] == RecitalQuiz.FAILED
    assert len(InlineThread.started) == 1
    ask(client, {"from": "2:3", "to": "2:6"})
    assert len(InlineThread.started) == 1  # not again at once
    row = session.query(RecitalQuiz).one()
    row.updated_at = row.updated_at - recite.RETRY_AFTER - timedelta(seconds=1)
    session.commit()
    ask(client, {"from": "2:3", "to": "2:6"})
    assert len(InlineThread.started) == 2


def test_a_set_is_named_the_same_way_each_time_and_versioned():
    assert recite.recital_key("2:3", "2:6", "ur") == f"2:3-2:6.ur.v{rq.VERSION}"


def test_the_demo_may_ask_about_any_of_its_nights(client, session, monkeypatch):
    mosque = night_one(session)  # a fixed night: the demo's rules
    assert mosque.is_demo
    keys = get_meta().keys("2:142", "2:160")  # night 2
    h.add_verses(session, keys)
    h.add_translations(session, keys)
    fake_providers(
        monkeypatch,
        llm=hp.FakeLLM(quiz=[hp.good_quiz(spans=[("2:150", "2:150"), ("2:151", "2:152")], wrong_from=("2:149", "2:153"))]),
    )
    response = ask(client, {"from": "2:150", "to": "2:152"})
    assert response.status_code == 200, response.get_json()
    assert response.get_json()["status"] == RecitalQuiz.READY
    assert client.get("/m/test/night/2/recite").status_code == 200


# -- the stored words -----------------------------------------------------------------


def test_a_night_whose_words_are_stored_asks_the_api_for_nothing(client, session, monkeypatch):
    from app import quran_store

    night_one(session)
    asked = []
    monkeypatch.setattr(quran_store, "ensure_range", lambda s, a, b: asked.append((a, b)))
    assert client.get("/m/test/recite").status_code == 200
    assert client.get("/m/test/recite/verse?key=2:5").status_code == 200
    assert asked == []


def test_a_night_without_its_words_is_filled_once_and_an_api_failure_breaks_nothing(client, session, monkeypatch):
    from app import quran_store

    h.make_mosque(session)
    h.add_verses(session, NIGHT_1_KEYS, words=False)
    h.add_translations(session, NIGHT_1_KEYS)
    h.add_chapters(session)
    asked = []

    def failing(s, a, b):
        asked.append((a, b))
        raise RuntimeError("the API is down")

    monkeypatch.setattr(quran_store, "ensure_range", failing)
    response = client.get("/m/test/recite")
    assert response.status_code == 200
    assert asked == [h.NIGHT_1]
    # Without stored words a verse is split at its spaces, and still shown.
    assert "[w2-2:5]" in text_of(response)
    assert client.get("/m/test/recite/verse?key=2:5").status_code == 200
    assert asked[-1] == ("2:5", "2:5")
