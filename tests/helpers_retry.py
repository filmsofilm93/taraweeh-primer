"""Stand-ins for the tests of a retried build (tests/test_retry.py). No network.

The fault those tests guard against lives between the real model client and
its reply cache, so both are real here and only the two ends are faked:

- ``ScriptedSDK`` stands in for Anthropic's SDK client *under* the real
  ``AnthropicLLM``. It answers by prompt kind, as ``FakeLLM`` does, and it
  only sees a request that was really sent: a reply served from the cache
  never reaches it.
- ``qaf_over_http`` puts a ``FakeQaf`` *behind* the real ``QafApiClient``,
  as the server its HTTP requests reach. A search answered from the cache
  never reaches it either.

Passage text is the saved Qaf answer the other pipeline tests use; every
"model-written" string is a placeholder. No Quran text is typed here.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

from app import quotes
from app.pipeline import arabic
from app.providers.http import DiskCache, HttpClient
from app.providers.llm import AnthropicLLM
from app.providers.qaf import QafApiClient
from app.providers.types import QafPassage
from tests.helpers_pipeline import FakeLLM, FakeQaf, main_passage, prompt_kind
from tests.helpers_providers import FakeSession, model_message

MODEL = "claude-sonnet-5-5"


class _Stream:
    """What the SDK's ``messages.stream(...)`` hands back, for one prepared message."""

    def __init__(self, message):
        self._message = message

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> bool:
        return False

    def get_final_message(self):
        return self._message


class ScriptedSDK:
    """Stands in for ``anthropic.Anthropic`` and answers by prompt kind.

    ``script[kind]`` is a list of replies (used in order, the last one
    repeating) or a function ``(prompt) -> reply``, exactly as for
    ``FakeLLM``, whose default replies it starts from. A reply that is an
    exception is raised. ``calls`` holds every request that reached "the
    model", oldest first.
    """

    def __init__(self, **script):
        self.script = FakeLLM(**script).script
        self.calls: list[dict] = []
        self.messages = SimpleNamespace(stream=self._stream)
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self._stream))

    def _stream(self, **request) -> _Stream:
        prompt = request["messages"][0]["content"]
        kind = prompt_kind(prompt)
        seen = self.count(kind)
        self.calls.append({"kind": kind, "prompt": prompt})
        source = self.script[kind]
        reply = source(prompt) if callable(source) else source[min(seen, len(source) - 1)]
        if isinstance(reply, BaseException):
            raise reply
        if isinstance(reply, list):  # the client wraps a list schema for the API
            reply = {"result": reply}
        return _Stream(model_message(json.dumps(reply, ensure_ascii=False)))

    def count(self, kind: str | None = None) -> int:
        return sum(1 for call in self.calls if kind in (None, call["kind"]))

    def kinds(self) -> list[str]:
        return [call["kind"] for call in self.calls]


def model_client(sdk: ScriptedSDK, cache: DiskCache) -> AnthropicLLM:
    """The real model client on a stand-in SDK. Its event rows go to the test database."""
    return AnthropicLLM(api_key="[no key]", model=MODEL, cache=cache, client=sdk)


def _as_qaf_json(passage: QafPassage) -> dict:
    """A passage in the shape Qaf's API sends it (what ``passage_from_json`` reads)."""
    return {
        "id": passage.id,
        "text": passage.text,
        "title": passage.title_en,
        "url": passage.url,
        "turathUrl": passage.turath_url,
        "book": {"id": passage.book_id, "title": passage.book_title, "titleArabic": passage.book_title_ar},
        "author": {"id": passage.author_id, "name": passage.author_name,
                   "nameArabic": passage.author_name_ar},
        "pages": [dict(page) for page in passage.pages],
        "footnotes": "\n".join(passage.footnotes),
        "before": [{"id": n.id, "text": n.text} for n in passage.before],
        "after": [{"id": n.id, "text": n.text} for n in passage.after],
    }


def qaf_over_http(fake: FakeQaf, cache: DiskCache, **options) -> tuple[QafApiClient, FakeSession]:
    """The real Qaf client, with ``fake`` as the server its requests reach.

    Returns the client and the session, whose ``calls`` are the requests
    that really left (searches and passage fetches). ``fake.searches`` are
    the searches that reached "Qaf".
    """

    def answer(call: dict):
        url = call["url"]
        if call["method"] == "POST" and url.endswith("/search"):
            body = call["json"]
            filters = body.get("filters") or {}
            found = fake.search(
                body["query"], author_ids=filters.get("authorIds"), book_ids=filters.get("bookIds"),
                genres=filters.get("genres"), limit=body["limit"],
            )
            return {"results": [_as_qaf_json(passage) for passage in found]}
        if call["method"] == "GET" and "/passages/" in url:
            passage = fake.get_passage(url.rsplit("/", 1)[1], radius=call["params"]["radius"])
            return _as_qaf_json(passage)
        raise AssertionError(f"unexpected request: {call['method']} {url}")

    session = FakeSession(answer)
    http = HttpClient(namespace="qaf", cache=cache, session=session, sleep=lambda seconds: None)
    return QafApiClient(api_key="[no key]", http=http, **options), session


def cached_replies(cache: DiskCache) -> int:
    """How many model replies the cache folder holds."""
    return len(list((cache.directory / "llm").glob("*.json"))) if cache.directory else 0


def kept_stages(cache: DiskCache) -> set[str]:
    """The stages whose model replies the cache folder still holds."""
    if not cache.directory:
        return set()
    return {
        json.loads(path.read_text(encoding="utf-8"))["stage"]
        for path in (cache.directory / "llm").glob("*.json")
    }


# The two optional parts keep a note of their own replies: when a build fails
# for another stage's reason, theirs passed their own checks and stay saved.
PART_STAGES = {"detail", "detail_check", "quiz", "quiz_check"}


def cached_qaf_answers(cache: DiskCache) -> int:
    """How many Qaf answers (searches and passages) the cache folder holds."""
    return len(list((cache.directory / "qaf").glob("*.json"))) if cache.directory else 0


def word_with_vowel_marks() -> str:
    """A word written the way Quran text is: a vowel mark on every letter.

    It stands in for an Urdu word the model wrote out with its marks. The
    letters are a word of the saved passage's own commentary, taken by code
    from a sentence no test quotes; the marks are added by code.
    """
    sentences = quotes.split_sentences(main_passage().text)
    quoted = {arabic.keyboard_plain(t.text) for s in sentences[:3] for t in arabic.tokens(s)}
    plain = next(
        arabic.letters(t.text) for t in arabic.tokens(sentences[4])
        if len(arabic.letters(t.text)) >= 4 and arabic.keyboard_plain(t.text) not in quoted
    )
    return "".join(letter + "ْ" for letter in plain)
