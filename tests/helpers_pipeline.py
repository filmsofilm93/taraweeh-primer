"""Fakes and seed data for the pipeline and generation tests. No network.

- Passage text comes from the saved Qaf response in tests/fixtures/qaf/.
- Verse text, translations and everything "model-written" are obvious
  placeholders such as ``[verse 2:2]`` and ``[summary placeholder]``.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import jsonschema

from app.models import Verse, VerseTranslation
from app.providers.types import LLMError, QafNeighbour, QafPassage
from app.quran_meta import get_meta
from app.sources import get_sources

FIXTURE = Path(__file__).parent / "fixtures" / "qaf" / "passage_radius2.json"

#: The small range the tests build: all of surah 1 and the first five verses of surah 2.
FROM_KEY, TO_KEY = "1:1", "2:5"


def _raw() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _passage(raw: dict, before=(), after=()) -> QafPassage:
    return QafPassage(
        id=raw["id"],
        text=raw["text"],
        title_en=raw.get("title", ""),
        title_ar="",
        url=raw.get("url", ""),
        turath_url=raw.get("turathUrl", ""),
        book_id=raw["book"]["id"],
        book_title=raw["book"]["title"],
        book_title_ar=raw["book"]["titleArabic"],
        author_id=raw["author"]["id"],
        author_name=raw["author"]["name"],
        author_name_ar=raw["author"]["nameArabic"],
        pages=tuple(raw.get("pages") or ()),
        footnotes=(raw["footnotes"],) if raw.get("footnotes") else (),
        before=tuple(QafNeighbour(id=n["id"], text=n["text"]) for n in before),
        after=tuple(QafNeighbour(id=n["id"], text=n["text"]) for n in after),
    )


def main_passage() -> QafPassage:
    """The saved passage with its neighbours: five sentences, no filter terms."""
    raw = _raw()
    return _passage(raw, raw["before"], raw["after"])


def chain_passage() -> QafPassage:
    """The saved passage's next neighbour. Its first sentence carries a narrator chain."""
    return _passage(_raw()["after"][0])


def other_author(passage: QafPassage, author_id: int = 128, suffix: str = "-b") -> QafPassage:
    """The same text filed under a second author, so "top passage per author" has two."""
    from dataclasses import replace

    return replace(passage, id=passage.id[: -len(suffix)] + suffix, author_id=author_id)


class FakeQaf:
    """Stands in for the Qaf client. Records every search and fetch."""

    def __init__(self, passages: list[QafPassage] | None = None, error: Exception | None = None):
        self.passages = passages if passages is not None else [main_passage()]
        self.error = error
        self.searches: list[dict] = []
        self.fetches: list[tuple[str, int]] = []

    def search(self, query, *, author_ids=None, book_ids=None, genres=None, limit=5):
        self.searches.append(
            {"query": query, "author_ids": author_ids, "book_ids": book_ids, "genres": genres,
             "limit": limit}
        )
        if self.error is not None:
            raise self.error
        return list(self.passages[:limit])

    def get_passage(self, passage_id, radius=0):
        self.fetches.append((passage_id, radius))
        for passage in self.passages:
            if passage.id == passage_id:
                return passage
        raise KeyError(passage_id)

    def catalog_lookup(self, query, type="author"):
        return []

    def searches_this_week(self):
        return len(self.searches)

    def searches_for(self, book_id: str) -> list[dict]:
        return [s for s in self.searches if s["book_ids"] and book_id in s["book_ids"]]


# --------------------------------------------------------------------------
# The fake model

_OPENINGS = {
    "You are preparing a short primer": "outline",
    "Choose a quotation for a taraweeh primer": "quote",
    'Translate each "text" below': "strings",
    "For each theme below": "phrases",
    "Below is tonight's range": "duas",
    "Choose one Arabic word": "word",
    "Translate the Arabic quotation below": "quote_translation",
}


def prompt_kind(prompt: str) -> str:
    for opening, kind in _OPENINGS.items():
        if prompt.startswith(opening):
            return kind
    raise AssertionError(f"unknown prompt: {prompt[:60]!r}")


def _words(count: int) -> str:
    return " ".join(["placeholder"] * count)


def good_outline(listen_for: int = 2, themes: int = 3) -> dict:
    spans = {
        3: [("1:1", "1:7"), ("2:1", "2:3"), ("2:4", "2:5")],
        5: [("1:1", "1:4"), ("1:5", "1:7"), ("2:1", "2:2"), ("2:3", "2:4"), ("2:5", "2:5")],
    }[themes]
    return {
        "summary": f"[summary placeholder] {_words(63)}\n\n[second paragraph] {_words(63)}",
        "themes": [
            {"title": f"[theme {n} title]", "from_key": a, "to_key": b, "gist": f"[theme {n} gist]"}
            for n, (a, b) in enumerate(spans, start=1)
        ],
        "listen_for": [
            {"verse_key": key, "why": f"[why {n}]"}
            for n, key in enumerate(["1:5", "2:2", "2:5"][:listen_for], start=1)
        ],
    }


def quote_reply(prompt: str, sentences: list[int] | None = None, **changes) -> dict:
    """A usable Prompt 2 answer for whatever purpose the prompt names."""
    if "Purpose: occasion of revelation" in prompt:
        reply = {"topic": "occasion", "quote_sentences": [1, 2]}
    elif "Purpose: dictionary entry for a word" in prompt:
        reply = {"topic": "definition", "quote_sentences": [1]}
    else:
        reply = {"topic": "meaning", "quote_sentences": [2, 3]}
    reply.update(on_subject=True, quote_translation="[quote translation placeholder]")
    if sentences is not None:
        reply["quote_sentences"] = sentences
    reply.update(changes)
    return reply


def items_in(prompt: str) -> list[dict]:
    """The id/text list a Prompt 3 request carries."""
    start = prompt.rindex('[{"id"')
    return json.JSONDecoder().raw_decode(prompt[start:])[0]


def strings_reply(prompt: str) -> list[dict]:
    reply = []
    for item in items_in(prompt):
        text = f"[urdu placeholder for {item['id']}]"
        if item["id"] == "summary":
            text = "[urdu summary one]\n\n[urdu summary two]"
        reply.append({"id": item["id"], "text": text})
    return reply


def phrases_reply(prompt: str) -> list[dict]:
    themes = json.JSONDecoder().raw_decode(prompt[prompt.index("Themes: ") + 8 :])[0]
    return [
        {"theme": t["theme"], "query_ar": f"placeholder search phrase for theme {t['theme']}"}
        for t in themes
    ]


class FakeLLM:
    """Stands in for the model. Answers by prompt kind; records every call.

    ``script[kind]`` may be a list of replies (used in order, the last one
    repeating), or a function ``(prompt) -> reply``. A reply that is an
    Exception is raised. Like the real client, a reply that does not match
    the schema is an LLMError.
    """

    model = "fake-model"

    def __init__(self, **script):
        self.script = {
            "outline": [good_outline()],
            "quote": quote_reply,
            "strings": strings_reply,
            "phrases": phrases_reply,
            "duas": [{"duas": ["2:5", "1:5"]}],
            "word": [{"verse_key": "2:2", "position": 2, "why": "[why this word]"}],
            "quote_translation": [{"quote_translation": "[urdu quote translation placeholder]"}],
        }
        self.script.update(script)
        self.calls: list[dict] = []

    def call_json(self, *, stage, prompt, schema, system=None, max_tokens=4096, label=""):
        kind = prompt_kind(prompt)
        seen = sum(1 for call in self.calls if call["kind"] == kind)
        self.calls.append(
            {"kind": kind, "stage": stage, "prompt": prompt, "system": system, "label": label}
        )
        source = self.script[kind]
        reply = source(prompt) if callable(source) else source[min(seen, len(source) - 1)]
        if isinstance(reply, Exception):
            raise reply
        try:
            jsonschema.validate(reply, schema)
        except jsonschema.ValidationError as exc:
            raise LLMError(f"reply does not match the schema: {exc.message}") from exc
        return copy.deepcopy(reply)

    def count(self, kind: str) -> int:
        return sum(1 for call in self.calls if call["kind"] == kind)

    def prompts(self, kind: str) -> list[str]:
        return [call["prompt"] for call in self.calls if call["kind"] == kind]


# --------------------------------------------------------------------------
# Stored verses


def placeholder_words() -> list[dict]:
    """Three words and the verse-end mark, as the word data is stored."""
    words = [
        {
            "position": n,
            "text": f"[word {n}]",
            "char_type": "word",
            "translation": f"[meaning {n}]",
            "transliteration": f"[sound {n}]",
        }
        for n in (1, 2, 3)
    ]
    words.append(
        {"position": 4, "text": "[end mark]", "char_type": "end", "translation": "(n)",
         "transliteration": ""}
    )
    return words


def seed_verses(session, from_key: str = FROM_KEY, to_key: str = TO_KEY, words: bool = True) -> None:
    """Insert placeholder verses and both translations for a range."""
    meta = get_meta()
    sources = get_sources()
    for key in meta.keys(from_key, to_key):
        chapter, number = meta.parse(key)
        session.add(
            Verse(
                verse_key=key,
                chapter=chapter,
                number=number,
                idx=meta.index(key),
                text_uthmani="",
                text_simple=f"[verse {key}]",
                words=placeholder_words() if words else None,
                audio_url=None,
                quarter=meta.quarter_of(key),
            )
        )
        for language in ("en", "ur"):
            session.add(
                VerseTranslation(
                    verse_key=key,
                    translation_id=sources.translation_id(language),
                    text=f"[{language} translation {key}]",
                )
            )
    session.commit()
