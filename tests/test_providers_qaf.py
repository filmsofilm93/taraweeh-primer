"""The Qaf client: search body and filters, passage mapping, the weekly stop, 429s.

The passages come from tests/fixtures/qaf/: real answers saved to files.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app import db, quotes
from app.models import EventLog
from app.providers.http import DiskCache, HttpClient
from app.providers.qaf import QafApiClient, QafError, QafNotFound, offline_client, passage_from_json
from app.providers.types import QafBudgetReached, QafClient
from helpers_providers import FakeResponse, FakeSession, Sleeps, fixture

KEY = "qaf_sk_test_key_never_real"
SEARCH = fixture("qaf/search_2-255_author3.json")
PASSAGE = fixture("qaf/passage_radius2.json")
BOOK_ID = "cd1ff48a-10ae-54b3-9657-3ec0636709a4"  # Tafsir Ibn Kathir, as in data/sources.json


def make(tmp_path, answers, *, counted: int = 0, weekly_stop: int = 2000):
    """A client on a fake session, with its events kept in a list."""
    sleeps = Sleeps()
    session = FakeSession(answers)
    http = HttpClient(
        namespace="qaf", cache=DiskCache(tmp_path / "cache"), session=session, sleep=sleeps, secrets=(KEY,)
    )
    events: list[tuple] = []
    client = QafApiClient(
        api_key=KEY,
        http=http,
        weekly_stop=weekly_stop,
        log_event=lambda kind, scope, data: events.append((kind, scope, data)) or True,
        count_events=lambda kind, since: counted + len(events),
        sleep=sleeps,
    )
    return client, session, events, sleeps


def test_search_sends_the_documented_body_and_bearer_key(tmp_path):
    client, session, events, _ = make(tmp_path, [SEARCH])
    client.search(
        "  some   words  ",
        author_ids=[3],
        book_ids=[BOOK_ID],
        genres=["quran-commentary"],
        limit=4,
        label="2:255",
    )
    call = session.calls[0]
    assert call["method"] == "POST" and call["url"] == "https://api.qaf.ai/v1/search"
    assert call["json"] == {
        "query": "some words",
        "limit": 4,
        "locale": "en",
        "filters": {"authorIds": [3], "bookIds": [BOOK_ID], "genres": ["quran-commentary"]},
    }
    assert call["headers"]["Authorization"] == f"Bearer {KEY}"
    found = len(SEARCH["results"])
    assert events == [("qaf_search", "week", {"label": "2:255", "query_chars": 10, "results": found})]


def test_search_without_filters_leaves_filters_out_and_clamps_the_limit(tmp_path):
    client, session, _, _ = make(tmp_path, [{"results": []}])
    assert client.search("words", limit=99) == []
    assert session.calls[0]["json"] == {"query": "words", "limit": 20, "locale": "en"}


def test_search_results_are_mapped_exactly(tmp_path):
    client, _, _, _ = make(tmp_path, [SEARCH])
    results = client.search("words", book_ids=[BOOK_ID])
    raw = SEARCH["results"][0]
    first = results[0]
    assert len(results) == len(SEARCH["results"])
    assert first.id == raw["id"]
    assert first.text == raw["text"]  # exactly as Qaf returned it
    assert first.title_en == raw["title"] and first.title_ar == ""
    assert first.url == raw["url"] and first.turath_url == raw["turathUrl"]
    assert (first.book_id, first.book_title, first.book_title_ar) == (
        raw["book"]["id"],
        raw["book"]["title"],
        raw["book"]["titleArabic"],
    )
    assert (first.author_id, first.author_name, first.author_name_ar) == (
        raw["author"]["id"],
        raw["author"]["name"],
        raw["author"]["nameArabic"],
    )
    assert first.pages == tuple(raw["pages"])
    assert first.before == () and first.after == () and first.footnotes == ()


def test_a_cached_search_costs_nothing_and_is_not_counted(tmp_path):
    client, session, events, _ = make(tmp_path, [SEARCH])
    first = client.search("words", author_ids=[3])
    second = client.search("words", author_ids=[3])
    assert first == second
    assert len(session.calls) == 1 and len(events) == 1


def test_a_script_can_ask_whether_a_search_is_already_saved(tmp_path):
    client, session, events, _ = make(tmp_path, [SEARCH])
    asked = dict(book_ids=[BOOK_ID], genres=["quran-commentary"], limit=5)
    assert not client.search_is_saved("[placeholder query]", **asked)
    client.search("[placeholder query]", **asked)
    assert client.search_is_saved("  [placeholder   query] ", **asked)  # spacing does not matter
    assert not client.search_is_saved("[placeholder query]", book_ids=[BOOK_ID], limit=5)
    assert len(session.calls) == 1 and len(events) == 1  # asking sends nothing and counts nothing


def test_a_long_query_is_cut_at_a_word_boundary(tmp_path):
    client, session, _, _ = make(tmp_path, [{"results": []}])
    client.search("word " * 600)
    sent = session.calls[0]["json"]["query"]
    assert len(sent) <= 2000 and sent.endswith("word")
    with pytest.raises(ValueError):
        client.search("   ")


def test_passage_is_mapped_with_neighbours_footnotes_and_both_citation_lines(tmp_path):
    def answer(call):
        if call["params"]["locale"] == "ar":
            return {**PASSAGE, "title": "[Arabic citation line]", "before": [], "after": []}
        return PASSAGE

    client, session, events, _ = make(tmp_path, answer)
    passage = client.get_passage(PASSAGE["id"], radius=2)

    assert session.calls[0]["method"] == "GET"
    assert session.calls[0]["url"] == f"https://api.qaf.ai/v1/passages/{PASSAGE['id']}"
    assert session.calls[0]["params"] == {"radius": 2, "locale": "en"}
    assert session.calls[1]["params"] == {"radius": 0, "locale": "ar"}

    assert passage.text == PASSAGE["text"]
    assert passage.title_en == PASSAGE["title"]
    assert passage.title_ar == "[Arabic citation line]"
    assert [n.id for n in passage.before] == [n["id"] for n in PASSAGE["before"]]
    assert [n.text for n in passage.after] == [n["text"] for n in PASSAGE["after"]]
    assert len(passage.before) == 2 and len(passage.after) == 2
    assert passage.pages == ({"vol": "2", "page": 429}, {"vol": "2", "page": 430})
    assert passage.footnotes and "\n".join(passage.footnotes) in PASSAGE["footnotes"].replace("\n\n", "\n")
    assert events == []  # reading a passage is not a search

    # The stored form splits into sentences without losing a character.
    assert "".join(quotes.split_sentences(passage.text)) == PASSAGE["text"]

    # A second read comes from the disk cache.
    client.get_passage(PASSAGE["id"], radius=2)
    assert len(session.calls) == 2


def test_passage_still_comes_back_when_the_arabic_citation_fails(tmp_path):
    def answer(call):
        if call["params"]["locale"] == "ar":
            return FakeResponse(404, {"code": "NOT_FOUND", "status": 404, "message": "No passage"})
        return PASSAGE

    client, _, _, _ = make(tmp_path, answer)
    passage = client.get_passage(PASSAGE["id"], radius=9)  # radius is capped at 5
    assert passage.title_en and passage.title_ar == ""


def test_a_missing_passage_is_a_clear_error(tmp_path):
    client, _, _, _ = make(tmp_path, [FakeResponse(404, {"code": "NOT_FOUND", "status": 404, "message": "x"})])
    with pytest.raises(QafNotFound):
        client.get_passage("00000000-0000-0000-0000-000000000000")


def test_catalog_lookup_maps_candidates(tmp_path):
    client, session, events, _ = make(tmp_path, [fixture("qaf/catalog_lookup_book_tafsir-ibn-kathir.json")])
    candidates = client.catalog_lookup("Tafsir Ibn Kathir", type="book")
    assert session.calls[0]["url"] == "https://api.qaf.ai/v1/catalog/lookup"
    assert session.calls[0]["params"] == {"type": "book", "query": "Tafsir Ibn Kathir", "locale": "en"}
    assert candidates[0].type == "book" and candidates[0].id == BOOK_ID
    assert candidates[0].label == "Tafsir Ibn Kathir" and candidates[0].death_year_ah == 774
    assert 0 < candidates[0].match_score <= 1
    assert events == []


def test_the_app_stops_at_two_thousand_searches_a_week(tmp_path):
    client, session, events, _ = make(tmp_path, [], counted=2000)
    assert client.searches_this_week() == 2000
    with pytest.raises(QafBudgetReached):
        client.search("words")
    assert session.calls == []  # nothing was sent


def test_a_cached_answer_is_still_served_after_the_stop(tmp_path):
    client, session, events, _ = make(tmp_path, [SEARCH], weekly_stop=1)
    first = client.search("words")
    assert client.searches_this_week() == 1
    assert client.search("words") == first  # from the cache: allowed
    with pytest.raises(QafBudgetReached):
        client.search("other words")
    assert len(session.calls) == 1


def test_the_count_lives_in_event_log_and_covers_seven_days(app, tmp_path):
    session = FakeSession(lambda call: {"results": []})
    http = HttpClient(namespace="qaf", cache=DiskCache(tmp_path / "cache"), session=session, sleep=Sleeps())
    client = QafApiClient(api_key=KEY, http=http, weekly_stop=3)

    # An old search (8 days ago) no longer counts.
    with db.session_scope() as s:
        s.add(
            EventLog(
                kind="qaf_search",
                scope="week",
                data={},
                created_at=datetime.now(timezone.utc) - timedelta(days=8),
            )
        )
    assert client.searches_this_week() == 0

    for n in range(3):
        client.search(f"query {n}", label="1:1-2:141")
    assert client.searches_this_week() == 3
    with pytest.raises(QafBudgetReached):
        client.search("query 3")
    assert len(session.calls) == 3

    with db.session_scope() as s:
        rows = s.execute(select(EventLog).where(EventLog.kind == "qaf_search")).scalars().all()
    recent = [r for r in rows if r.data]
    assert len(recent) == 3
    assert all(r.scope == "week" for r in recent)
    assert recent[0].data == {"label": "1:1-2:141", "query_chars": 7, "results": 0}


def rate_limited(reason: str, retry_after: int, with_headers: bool = True) -> FakeResponse:
    headers = {"Retry-After": str(retry_after)}
    if with_headers:
        headers.update({"X-RateLimit-Limit": "60", "X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "12"})
    return FakeResponse(
        429,
        {
            "code": "RATE_LIMITED",
            "status": 429,
            "message": "Too many requests. Try again later.",
            "data": {"retryAfter": retry_after, "reason": reason},
        },
        headers,
    )


def test_a_minute_limit_waits_retry_after_and_sends_again(tmp_path):
    client, session, events, sleeps = make(tmp_path, [rate_limited("minute", 23), SEARCH])
    assert len(client.search("words")) == len(SEARCH["results"])
    assert sleeps.waits == [23.0]
    assert len(session.calls) == 2 and len(events) == 1  # one search counted, not two


def test_qafs_own_weekly_limit_raises_budget_reached_without_waiting(tmp_path):
    client, session, events, sleeps = make(tmp_path, [rate_limited("week", 3 * 86400)])
    with pytest.raises(QafBudgetReached) as caught:
        client.search("words")
    assert "3 days" in str(caught.value)
    assert sleeps.waits == [] and len(session.calls) == 1 and events == []


def test_invalid_keys_is_retried_once_then_a_clear_error_that_names_no_key(tmp_path):
    client, session, events, sleeps = make(
        tmp_path, [rate_limited("invalid_keys", 30, with_headers=False)] * 2
    )
    with pytest.raises(QafError) as caught:
        client.search("words")
    assert len(session.calls) == 2 and sleeps.waits == [30.0]
    assert "QAF_API_KEY" in str(caught.value) and KEY not in str(caught.value)
    assert not isinstance(caught.value, QafBudgetReached)


def test_a_refused_key_never_appears_in_the_error(tmp_path):
    client, _, _, _ = make(
        tmp_path, [FakeResponse(401, {"code": "UNAUTHORIZED", "status": 401, "message": f"Invalid API key {KEY}."})]
    )
    with pytest.raises(QafError) as caught:
        client.search("words")
    assert KEY not in str(caught.value) and KEY not in repr(client)
    assert caught.value.status == 401


def test_filters_no_book_can_match_is_an_empty_answer(tmp_path):
    refused = FakeResponse(
        400,
        {"code": "BAD_REQUEST", "status": 400, "message": "No book matches.", "data": {"reason": "no_matching_books"}},
    )
    client, _, events, _ = make(tmp_path, [refused])
    assert client.search("words", author_ids=[3], genres=["hanbali-fiqh"]) == []
    assert events == []  # Qaf does not count a failed search, and neither does the app


def test_an_unknown_author_id_is_an_error_with_qafs_reason(tmp_path):
    refused = FakeResponse(
        400,
        {"code": "BAD_REQUEST", "status": 400, "message": "Unknown author.", "data": {"reason": "unknown_author_id"}},
    )
    client, _, _, _ = make(tmp_path, [refused])
    with pytest.raises(QafError) as caught:
        client.search("words", author_ids=[999999])
    assert caught.value.reason == "unknown_author_id"


def test_requests_pause_when_qaf_says_the_minute_is_used_up(tmp_path):
    used_up = FakeResponse(
        200,
        {"results": []},
        {"X-RateLimit-Limit": "60", "X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "9"},
    )
    client, session, _, sleeps = make(tmp_path, [used_up, {"results": []}])
    client.search("first")
    assert sleeps.waits == []
    client.search("second")
    assert len(sleeps.waits) == 1 and 8.0 <= sleeps.waits[0] <= 9.6


def test_the_client_satisfies_the_contract(tmp_path):
    client, _, _, _ = make(tmp_path, [])
    typed: QafClient = client  # the Protocol in app/providers/types.py
    for name in ("search", "get_passage", "catalog_lookup", "searches_this_week"):
        assert callable(getattr(typed, name))
    assert passage_from_json(PASSAGE).id == PASSAGE["id"]


# -- offline: saved answers only (dry runs) --------------------------------------


def test_an_offline_client_answers_from_the_saved_answers_and_sends_nothing(tmp_path):
    # A normal client asks once, so the answers are saved on disk.
    client, session, _, _ = make(tmp_path, [SEARCH, PASSAGE, PASSAGE])
    asked = client.search("some words", book_ids=[BOOK_ID], limit=5)
    read = client.get_passage(asked[0].id, radius=2)
    assert len(session.calls) == 3

    events: list[tuple] = []
    offline = offline_client(
        DiskCache(tmp_path / "cache"),
        log_event=lambda kind, scope, data: events.append((kind, scope, data)) or True,
        count_events=lambda kind, since: 0,
    )
    # No key is needed, and the same questions get the same answers.
    assert offline.search_is_saved("some words", book_ids=[BOOK_ID], limit=5)
    assert offline.search("some words", book_ids=[BOOK_ID], limit=5) == asked
    assert offline.get_passage(asked[0].id, radius=2) == read
    # A question with no saved answer fails at once, and nothing is counted as a search.
    assert not offline.search_is_saved("other words", book_ids=[BOOK_ID], limit=5)
    with pytest.raises(QafError, match="could not be reached"):
        offline.search("other words", book_ids=[BOOK_ID], limit=5)
    with pytest.raises(QafError, match="could not be reached"):
        offline.get_passage("a-passage-that-was-never-read")
    assert events == [] and len(session.calls) == 3
