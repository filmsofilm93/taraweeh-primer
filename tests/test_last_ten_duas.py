"""Du'a and dhikr from the books on the last ten nights (Qasim, 13 Dec 2026:
"Du'a and adhkar from Qaf").

Prompt 12 (app/pipeline/last_ten.py) picks sentence numbers in a passage; code
cuts the Arabic out of it. data/last_ten.json holds the passages and the
choices; a quote shows on nights 21 to 30 only once its id is in
data/approved.txt, and data/hidden.txt can still hide it. No text here is
scripture: the passages are placeholders or plain, neutral Arabic.
"""

from __future__ import annotations

import html as html_lib
import json

import pytest

import helpers_reader as h
from app import approvals, hidden, quotes
from app import last_ten as store
from app.i18n import t
from app.models import Mosque, Passage
from app.pipeline import checks
from app.pipeline import last_ten as pipeline
from app.pipeline.quoting import Report
from app.sources import get_sources

PASSAGE_ID = "p-last-ten"
#: Three plain sentences, long enough to stand as sentences of their own.
TEXT = (
    "[first sentence of the placeholder passage, long enough]. "
    "[second sentence, which holds the words to say, long enough]. "
    "[third sentence of the placeholder passage, long enough]. "
)


@pytest.fixture(autouse=True)
def _simple_find(monkeypatch):
    h.use_simple_find(monkeypatch)


def passage_row(text: str = TEXT) -> Passage:
    return Passage(
        passage_id=PASSAGE_ID,
        text=text,
        sentences=quotes.split_sentences(text),
        title_en="[Book] — [Author], p. 12",
        url=f"https://qaf.ai/passages/{PASSAGE_ID}",
        turath_url="",
        book_id="book-1",
        book_title="[Book]",
        book_title_ar="[كتاب]",
        author_id=1,
        author_name="[Author]",
        author_name_ar="[مؤلف]",
        pages=[{"vol": "", "page": 12}],
        footnotes=None,
        neighbours={"before": [{"id": "b1", "text": "[before]"}], "after": [{"id": "a1", "text": "[after]"}]},
    )


class FakeLLM:
    model = "fake"

    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts: list[str] = []

    def call_json(self, *, stage, prompt, schema, system=None, max_tokens=4096, label=""):
        assert stage == pipeline.STAGE
        self.prompts.append(prompt)
        return self.replies.pop(0)


def reply(topic="dua", on_subject=True, numbers=(2,), translation="[the words to say]"):
    return {
        "topic": topic,
        "on_subject": on_subject,
        "quote_sentences": list(numbers),
        "quote_translation": translation,
    }


# -- choosing ------------------------------------------------------------------


def test_a_du_a_the_model_marks_is_kept_with_an_id_for_exactly_its_sentences():
    llm = FakeLLM(reply())
    found = pipeline.choose(llm, passage_row(), label="t", report=Report())
    assert found is not None
    assert found.sentences == (2,) and found.topic == "dua"
    assert found.id == pipeline.last_ten_id(PASSAGE_ID, [2])
    assert found.id.startswith("last-ten-dua-") and found.id != pipeline.last_ten_id(PASSAGE_ID, [2, 3])
    # The prompt carries the passage as numbered data, never as instructions.
    assert "<passage>" in llm.prompts[0] and "2. (" in llm.prompts[0]


@pytest.mark.parametrize("answer", [reply(topic="virtue"), reply(topic="legal"), reply(on_subject=False)])
def test_a_passage_that_gives_no_words_to_say_is_dropped(answer):
    report = Report()
    assert pipeline.choose(FakeLLM(answer), passage_row(), label="t", report=report) is None
    assert report.dropped


def test_sentences_with_a_filter_term_are_asked_about_again_then_dropped():
    term = checks.filter_terms()["chain"][0]  # copied from the brief's list, never typed here
    text = TEXT.replace("[second sentence,", f"[second sentence {term},")
    report = Report()
    llm = FakeLLM(reply(), reply())
    assert pipeline.choose(llm, passage_row(text), label="t", report=report) is None
    assert len(llm.prompts) == 2 and report.term_hits and report.failed_checks


def test_a_wrong_sentence_number_is_asked_about_once_more():
    llm = FakeLLM(reply(numbers=(9,)), reply(numbers=(2, 3)))
    found = pipeline.choose(llm, passage_row(), label="t", report=Report())
    assert found is not None and found.sentences == (2, 3)
    assert "not accepted" in llm.prompts[1]


def test_the_prompt_never_asks_for_arabic_and_names_no_night():
    assert "give\n  sentence numbers" in pipeline.PROMPT_12
    assert "which night the Night of Decree" in pipeline.PROMPT_12
    assert "Qadr" not in pipeline.PROMPT_12


# -- the data file ---------------------------------------------------------------


def write_file(tmp_path, monkeypatch, quotes_list, text: str = TEXT):
    row = passage_row(text)
    data = {
        "format": store.FORMAT,
        "quotes": quotes_list,
        "passages": [{name: getattr(row, name) for name in store.PASSAGE_FIELDS}],
    }
    path = tmp_path / "last_ten.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(store, "LAST_TEN_FILE", path)
    store.reset()
    return path


def entry(quote_id: str, numbers=(2,), ur="[اردو ترجمہ]"):
    translations = {"en": f"[English of {quote_id}]"}
    if ur:
        translations["ur"] = ur
    return {"id": quote_id, "passage_id": PASSAGE_ID, "sentences": list(numbers), "topic": "dua",
            "translations": translations}


@pytest.fixture
def two_quotes(tmp_path, monkeypatch):
    write_file(tmp_path, monkeypatch, [entry("last-ten-dua-00000001"), entry("last-ten-dua-00000002", (3,), ur="")])
    yield
    store.reset()


def test_nothing_shows_until_it_is_approved(two_quotes, monkeypatch):
    assert [q["id"] for q in store.all_quotes()] == ["last-ten-dua-00000001", "last-ten-dua-00000002"]
    assert store.shown("en") == []
    h.approve(monkeypatch, "last-ten-dua-00000001")
    shown = store.shown("en")
    assert [q["id"] for q in shown] == ["last-ten-dua-00000001"]
    assert shown[0]["quote_translation"] == "[English of last-ten-dua-00000001]"


def test_a_hide_line_wins_over_an_approval_and_an_ar_line_hides_in_arabic_only(two_quotes, monkeypatch):
    h.approve(monkeypatch, "last-ten-dua-00000001", "last-ten-dua-00000002")
    monkeypatch.setattr(hidden, "hidden_ids", lambda: frozenset({"ar:last-ten-dua-00000001"}))
    assert [q["id"] for q in store.shown("en")] == ["last-ten-dua-00000001", "last-ten-dua-00000002"]
    # Urdu needs its own translation; Arabic shows the quote as written and needs none.
    assert [q["id"] for q in store.shown("ur")] == ["last-ten-dua-00000001"]
    assert [q["id"] for q in store.shown("ar")] == ["last-ten-dua-00000002"]
    monkeypatch.setattr(hidden, "hidden_ids", lambda: frozenset({"last-ten-dua-00000002"}))
    assert [q["id"] for q in store.shown("en")] == ["last-ten-dua-00000001"]


def test_a_passage_whose_sentences_do_not_make_its_text_is_not_used(tmp_path, monkeypatch):
    path = write_file(tmp_path, monkeypatch, [entry("last-ten-dua-00000001")])
    data = json.loads(path.read_text(encoding="utf-8"))
    data["passages"][0]["sentences"][0] += "x"
    path.write_text(json.dumps(data), encoding="utf-8")
    store.reset()
    try:
        assert store.passages() == {}
    finally:
        store.reset()


def test_the_shipped_file_is_sound():
    """Every quote in data/last_ten.json cuts cleanly from its own stored passage."""
    store.reset()
    if not store.LAST_TEN_FILE.exists():
        pytest.skip("no data/last_ten.json yet")
    raw = json.loads(store.LAST_TEN_FILE.read_text(encoding="utf-8"))
    assert raw["format"] == store.FORMAT
    passages = store.passages()
    assert len(passages) == len(raw["passages"])  # none refused
    books = {b.book_id for b in get_sources().last_ten_books}
    for quote in store.all_quotes():
        passage = passages[quote["passage_id"]]
        assert str(passage.book_id) in books  # only the pinned books
        assert quotes.sentences_problem(passage.sentences, quote["sentences"], max_count=3) is None
        assert quote["id"] == pipeline.last_ten_id(quote["passage_id"], quote["sentences"])
        assert quote["translations"]["en"].strip() and quote["translations"]["ur"].strip()
        quoted = quotes.slice_quote(passage.sentences, quote["sentences"]).text
        for language in ("en", "ur"):
            assert checks.arabic_not_copied(quote["translations"][language], quoted, language) == []
        assert checks.term_hits(quoted) == []
    # Every approval of a last-ten quote names one that is in the file.
    approvals.reset_approvals()
    try:
        ids = {q["id"] for q in store.all_quotes()}
        assert {i for i in approvals.approved_ids() if i.startswith("last-ten-")} <= ids
    finally:
        approvals.reset_approvals()


# -- the pages -------------------------------------------------------------------


def read(client, path: str) -> str:
    response = client.get(path)
    assert response.status_code == 200, path
    return html_lib.unescape(response.get_data(as_text=True))


def night_page(session, slug: str, night: int) -> None:
    h.make_mosque(session, slug, fixed_night=night)
    nights = h.make_schedule(session.query(Mosque).filter_by(slug=slug).one(), night).nights
    this = nights[night - 1]
    for language in ("en", "ar"):
        h.add_primer(
            session,
            {"range": {"from": this.from_key, "to": this.to_key}, "summary": f"[night {night}]"},
            span=(this.from_key, this.to_key),
            language=language,
        )


def test_the_pill_opens_the_approved_quotes_on_the_last_ten_nights_only(client, session, two_quotes, monkeypatch):
    h.add_chapters(session)
    night_page(session, "early", 20)
    night_page(session, "late", 24)
    before = read(client, "/m/late/tonight")
    assert 'id="sheet-last-ten"' not in before and 'class="pill pill--gold pill--last-ten"' in before

    h.approve(monkeypatch, "last-ten-dua-00000001")
    late, early = read(client, "/m/late/tonight"), read(client, "/m/early/tonight")
    assert 'id="sheet-last-ten"' in late and 'href="#sheet-last-ten" data-sheet' in late
    assert t("en", "reader_last_ten_sheet") in late and "[English of last-ten-dua-00000001]" in late
    assert "[second sentence, which holds the words to say, long enough]." in late  # cut by code
    assert "[English of last-ten-dua-00000002]" not in late  # not approved
    assert "https://qaf.ai/passages/" + PASSAGE_ID in late  # its source
    assert 'id="sheet-last-ten"' not in early and "[English of" not in early
    assert h.a11y_problems(late) == []


def test_an_arabic_page_shows_the_quote_as_the_book_writes_it(client, session, two_quotes, monkeypatch):
    h.add_chapters(session)
    night_page(session, "late", 27)
    h.approve(monkeypatch, "last-ten-dua-00000001")
    text = read(client, "/m/late/tonight?lang=ar")
    assert 'id="sheet-last-ten"' in text and t("ar", "reader_last_ten_sheet") in text
    assert "[second sentence, which holds the words to say, long enough]." in text
    assert "[English of" not in text


def test_the_two_books_are_credited():
    names = [b.book_name for b in get_sources().last_ten_books]
    assert names and all(names)


def test_the_credits_page_lists_the_books(client):
    text = read(client, "/credits")
    for book in get_sources().last_ten_books:
        assert book.book_name in text
