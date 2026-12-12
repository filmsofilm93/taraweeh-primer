"""Fakes and seed data for the pipeline and generation tests. No network.

- Passage text comes from the saved Qaf response in tests/fixtures/qaf/.
- Verse text, translations and everything "model-written" are obvious
  placeholders such as ``[verse 2:2]`` and ``[summary placeholder]``.
- The two verses the tests listen for carry a plain everyday Arabic sentence
  instead (``NEUTRAL_VERSES``), because an occasion of revelation is found
  by comparing a verse's letters with a passage. No Quran text is typed here.
- The saved passage is from one of the pinned tafsir books. Where a test
  needs a passage of the pinned dictionary or of the book of occasions, the
  same saved text is filed under that book with an id of its own
  (``filed_under``). ``FakeQaf`` does this by itself for every search, the
  way the real Qaf honours a book filter; ``honours_filter=False`` makes it
  hand back whatever it holds, for the tests of what code does then.
"""

from __future__ import annotations

import pytest

import copy
import json
import re
from dataclasses import dataclass, field, replace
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


def filed_under(passage: QafPassage, book_id: str) -> QafPassage:
    """The same text as a passage of another book: that book's id, and a passage id of its own."""
    if passage.book_id == book_id:
        return passage
    tag = f"-{book_id[:6]}"
    return replace(passage, id=passage.id[: -len(tag)] + tag, book_id=book_id)


def dictionary_passage(passage: QafPassage | None = None) -> QafPassage:
    """A saved passage as the pinned dictionary's: what a search of that book returns."""
    return filed_under(passage or main_passage(), get_sources().dictionary_author.book_id)


def unpinned(passage: QafPassage | None = None) -> QafPassage:
    """A saved passage filed under a book and an author that are pinned for nothing."""
    passage = filed_under(passage or main_passage(), "99999999-not-a-pinned-book")
    return replace(passage, book_title="[a book that is not pinned]", author_id=999999,
                   author_name="[an author who is not pinned]")


def other_author(passage: QafPassage, author_id: int = 128, suffix: str = "-b") -> QafPassage:
    """The same text filed under a second author, so "top passage per author" has two."""
    return replace(passage, id=passage.id[: -len(suffix)] + suffix, author_id=author_id)


#: Stand-in text for the two verses the tests listen for. They are everyday
#: sentences, not Quran text: "this is a new book on the table in the big
#: house" and "the pen is beside the book in the big house".
NEUTRAL_VERSES = {
    "1:5": "هذا كتاب جديد على الطاولة في البيت الكبير",
    "2:2": "القلم بجانب الكتاب في البيت الكبير",
}


def verse_text(key: str) -> str:
    """What the seeded verse holds as its text: a stand-in sentence or ``[verse <key>]``."""
    return NEUTRAL_VERSES.get(key, f"[verse {key}]")


def entry_on(key: str, passage: QafPassage | None = None, words: int = 4) -> QafPassage:
    """A saved passage made to read like a book of occasions' entry on a stand-in verse.

    Such a book heads an entry with the first words of its verse and the
    verse's number. The heading here is cut from the stand-in sentence; the
    rest is the saved passage, unchanged.
    """
    passage = passage or main_passage()
    chapter, number = key.split(":")
    opening = " ".join(NEUTRAL_VERSES[key].split()[:words])
    tag = f"o{chapter}{number}"
    book_id = passage.book_id
    if book_id in {a.book_id for a in get_sources().tafsir_authors}:
        book_id = get_sources().occasions_author.book_id  # an entry is the occasions book's
    return replace(
        passage, id=passage.id[: -len(tag)] + tag, book_id=book_id,
        text=f"{opening} [{number}] {passage.text}",
    )


class FakeQaf:
    """Stands in for the Qaf client. Records every search and fetch.

    A search of the occasions book returns ``entries``: by default the first
    passage dressed as an entry on each stand-in verse (``entry_on``). Every
    other search returns ``passages``.

    Like the real Qaf, it honours a search's book filter: a passage it holds
    under another book is handed back as that book's (``filed_under``).
    With ``honours_filter=False`` every passage comes back as it is held,
    whatever book the search asked for.
    """

    def __init__(
        self,
        passages: list[QafPassage] | None = None,
        error: Exception | None = None,
        entries: list[QafPassage] | None = None,
        honours_filter: bool = True,
    ):
        self.passages = passages if passages is not None else [main_passage()]
        if entries is None:
            entries = [entry_on(key, self.passages[0]) for key in NEUTRAL_VERSES] if self.passages else []
        self.entries = entries
        self.error = error
        self.honours_filter = honours_filter
        self.searches: list[dict] = []
        self.fetches: list[tuple[str, int]] = []
        self._handed: dict[str, QafPassage] = {}  # every passage a search returned, by id

    def search(self, query, *, author_ids=None, book_ids=None, genres=None, limit=5):
        self.searches.append(
            {"query": query, "author_ids": author_ids, "book_ids": book_ids, "genres": genres,
             "limit": limit}
        )
        if self.error is not None:
            raise self.error
        held = self.entries if book_ids == [get_sources().occasions_author.book_id] else self.passages
        found = list(held[:limit])
        if self.honours_filter and book_ids:
            found = [p if p.book_id in book_ids else filed_under(p, book_ids[0]) for p in found]
        self._handed.update((p.id, p) for p in found)
        return found

    def get_passage(self, passage_id, radius=0):
        self.fetches.append((passage_id, radius))
        if passage_id in self._handed:
            return self._handed[passage_id]
        for passage in [*self.passages, *self.entries]:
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


#: Prompts 8 to 11: the in-depth summary and the quiz. Prompt 11 opens as Prompt 3
#: does, so it is told apart by the line that says which part its texts are.
_NEW_OPENINGS = {
    "You are writing the longer summary": "detail",
    "Write a short quiz for a taraweeh primer": "quiz",
    "Check a quiz about a passage of the Quran": "quiz_check",
    "Check the longer summary of a taraweeh primer": "detail_check",
    "You are mending the longer summary": "detail_rewrite",
}
_PART_STRINGS = {
    "are the headings and paragraphs of a longer summary": "detail_strings",
    "are the questions, answer options and explanations": "quiz_strings",
}


def prompt_kind(prompt: str) -> str:
    for opening, kind in _NEW_OPENINGS.items():
        if prompt.startswith(opening):
            return kind
    if prompt.startswith('Translate each "text" below'):
        for line, kind in _PART_STRINGS.items():
            if line in prompt[:300]:
                return kind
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
        reply = {"topic": "definition", "quote_sentences": [2]}  # a short line, as an entry is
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


#: The fake Urdu summary: two bracketed placeholders ("Urdu summary 1", "Urdu summary 2").
URDU_SUMMARY = "[اردو خلاصہ 1]\n\n[اردو خلاصہ 2]"


def urdu_text(position: int) -> str:
    """The fake Urdu for the string at this place in the request, from 1 ("Urdu text 3").

    Urdu strings may hold no Latin letters, so the placeholder is in Urdu script.
    """
    return f"[اردو متن {position}]"


def strings_reply(prompt: str) -> list[dict]:
    reply = []
    for position, item in enumerate(items_in(prompt), start=1):
        text = URDU_SUMMARY if item["id"] == "summary" else urdu_text(position)
        reply.append({"id": item["id"], "text": text})
    return reply


def phrases_reply(prompt: str) -> list[dict]:
    themes = json.JSONDecoder().raw_decode(prompt[prompt.index("Themes: ") + 8 :])[0]
    return [
        {"theme": t["theme"], "query_ar": f"placeholder search phrase for theme {t['theme']}"}
        for t in themes
    ]


# -- the in-depth summary and the quiz ---------------------------------------
#
# Placeholders only. A right option is written ``[right n]`` (in Urdu
# ``[درست n]``, the Urdu word for "right"), so the stand-in for the blind
# second pass can pick it out of a request that does not say which one it is.

DETAIL_SPANS = [("1:1", "1:7"), ("2:1", "2:3"), ("2:4", "2:5")]
QUIZ_SPANS = [("1:2", "1:2"), ("1:5", "1:6"), ("2:2", "2:2"), ("2:4", "2:5")]


def good_detail(spans=None, words: int = 57) -> dict:
    """A sound Prompt 8 answer for the test range: three sections, about 180 words."""
    return {
        "sections": [
            {
                "from_key": a, "to_key": b, "heading": f"[section {n} heading]",
                "paragraphs": [f"[section {n} paragraph] {_words(words)}"],
            }
            for n, (a, b) in enumerate(spans or DETAIL_SPANS, start=1)
        ]
    }


def good_quiz(spans=None, wrong_from=("1:1", "2:1")) -> dict:
    """A sound Prompt 9 answer for the test range: four questions, each on its own verses.

    The right answer and the two wrong ones come apart, as Prompt 9 asks,
    and each wrong one names the verse of the range it is taken from.
    """
    questions = []
    for n, (a, b) in enumerate(spans or QUIZ_SPANS, start=1):
        questions.append(
            {
                "from_key": a, "to_key": b, "kind": "story",
                "question": f"[question {n}]?", "right": f"[right {n}]",
                "wrong": [
                    {"option": f"[wrong {n} first]", "verse": wrong_from[0]},
                    {"option": f"[wrong {n} second]", "verse": wrong_from[1]},
                ],
                "explain": f"[explanation {n}]",
            }
        )
    return {"questions": questions}


_CHECKED_QUESTION = re.compile(r"^Question (\d+): ", re.M)
_CHECKED_OPTION = re.compile(r"^Option (\d): (.*)$", re.M)
RIGHT_MARKS = ("[right", "[درست")


def quiz_check_reply(prompt: str, changes: dict | None = None) -> dict:
    """The second pass as a careful reader would answer it: the option marked right, nothing to refuse.

    The English quiz is labelled option by option; a translated quiz is only
    answered (the two forms of Prompt 10). ``changes`` maps a question
    number to fields to change, for example ``{2: {"kind": "words"}}``,
    ``{2: {"outside": "[words]"}}``, ``{2: {"labels": ["wrong"] * 3}}`` (the
    three options' labels, in order), or ``{2: {"answer": 0}}`` for a
    translated question that cannot be settled.
    """
    labelled = is_labelled_check(prompt)
    changes = changes or {}
    checks = []
    blocks = _CHECKED_QUESTION.split(prompt)[1:]
    for number, block in zip(blocks[0::2], blocks[1::2]):
        options = _CHECKED_OPTION.findall(block)
        right = next((int(place) for place, text in options if text.startswith(RIGHT_MARKS)), 0)
        change = dict(changes.get(int(number), {}))
        if labelled:
            labels = change.pop("labels", None) or [
                "right" if int(place) == right else "wrong" for place, _ in options
            ]
            verdict = {
                "question": int(number),
                "outside": "",
                "kind": "story",
                "options": [
                    {
                        "sentence": f"[sentence {place}]", "about": "others",
                        "tonight": "", "defence": "", "label": label,
                    }
                    for place, label in enumerate(labels, start=1)
                ],
            }
        else:
            verdict = {"question": int(number), "answer": right, "note": ""}
        verdict.update(change)
        checks.append(verdict)
    return {"checks": checks}


_CHECKED_LINE = re.compile(r"^(\d+\.\d+) ", re.M)
_MENDED_SECTION = re.compile(r"^Section (\d+)\nHeading: ", re.M)


def detail_check_reply(prompt: str, changes: dict | None = None) -> dict:
    """The summary's second reader as one who finds nothing: every line retells a verse, no words copied.

    ``changes`` maps a line's number to fields to change, for example
    ``{"2.1": {"words": "[words at fault]", "kind": "not_said"}}``.
    """
    changes = changes or {}
    block = prompt[prompt.index("<summary>"):prompt.index("</summary>")]
    return {
        "checks": [
            {"line": line, "verses": "1:1", "words": "", "kind": "none", **changes.get(line, {})}
            for line in _CHECKED_LINE.findall(block)
        ]
    }


def detail_rewrite_reply(prompt: str) -> dict:
    """The sections at fault written again: a placeholder heading and one placeholder paragraph each."""
    block = prompt[prompt.index("<summary>"):prompt.index("</summary>")]
    return {
        "sections": [
            {
                "section": int(number), "heading": f"[section {number} heading, mended]",
                "paragraphs": [f"[section {number} paragraph, mended] {_words(57)}"],
            }
            for number in _MENDED_SECTION.findall(block)
        ]
    }


def is_labelled_check(prompt: str) -> bool:
    """Whether a Prompt 10 request is the English one, which labels every option."""
    return '"kind"' in prompt


def part_strings_reply(prompt: str) -> list[dict]:
    """Fake Urdu for Prompt 11: a placeholder for each string, the right options still marked."""
    reply = []
    for position, item in enumerate(items_in(prompt), start=1):
        if item["text"].startswith("[right"):
            text = "[درست " + item["text"][len("[right "):]
        elif item["id"].endswith(".question"):
            text = urdu_text(position) + "؟"
        else:
            text = urdu_text(position)
        reply.append({"id": item["id"], "text": text})
    return reply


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
            "detail": [good_detail()],
            "quiz": [good_quiz()],
            "quiz_check": quiz_check_reply,
            "detail_check": detail_check_reply,
            "detail_rewrite": detail_rewrite_reply,
            "detail_strings": part_strings_reply,
            "quiz_strings": part_strings_reply,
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
                text_simple=verse_text(key),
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


# --------------------------------------------------------------------------
# Where a stored primer holds Arabic
#
# Written apart from app/pipeline/checks.py and app/pipeline/arabic.py on
# purpose: a test that used the app's own check to grade the app's own
# output would pass whenever both were wrong the same way.

_ARABIC_CHARS = "\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF"
#: Arabic-script words standing together, with nothing but single spaces between them.
_ARABIC_STRETCH = re.compile(f"[{_ARABIC_CHARS}]+(?:[ \u200c\u200d][{_ARABIC_CHARS}]+)*")
_ARABIC_WORD = re.compile(f"[{_ARABIC_CHARS}]+")
_VOWEL_MARK = re.compile("[\u064B-\u0652]")
_IN_BRACKETS = re.compile("\uFD3F(.*?)\uFD3E", re.S)  # between the ornate brackets
_BRACKETS = ("\uFD3E", "\uFD3F")


@dataclass
class ArabicFound:
    """What ``arabic_in`` found in one stored primer."""

    problems: list[str] = field(default_factory=list)
    copied: int = 0  # stretches of Arabic that are, character for character, in their quote


def _strings(value, path=()):
    """Every string in a JSON value, with the path of keys that leads to it."""
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for key, inner in value.items():
            yield from _strings(inner, (*path, str(key)))
    elif isinstance(value, list):
        for number, inner in enumerate(value, start=1):
            yield from _strings(inner, (*path, str(number)))


def _quotes(value):
    """Every book quote in a primer: any object that points at sentences of a passage."""
    if isinstance(value, dict):
        if {"passage_id", "sentences", "quote_translation"} <= set(value):
            yield value
        for inner in value.values():
            yield from _quotes(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from _quotes(inner)


#: Punctuation that lives in the Arabic block: the comma, the semicolon, the
#: question mark and the Urdu full stop. Written straight after a word, with
#: no space, it ends the word and is no part of it.
_ARABIC_PUNCTUATION = "،؛؟۔"


def _vocalised(text: str) -> list[str]:
    """The words written the way Quran text is: two or more vowel marks.

    A word comes back without the comma or full stop written against it:
    an Urdu sentence that ends on a word of the quotation puts its full stop
    straight after that word, and the word is still the book's own (night
    17's and night 24's dictionary quotes, 12 Dec 2026).
    """
    words = (w.strip(_ARABIC_PUNCTUATION) for w in _ARABIC_WORD.findall(text))
    return [w for w in words if len(_VOWEL_MARK.findall(w)) >= 2]


def _copied(stretch: str, quoted: str) -> bool:
    """True when a stretch of Arabic is the book's own text, character for character.

    The plain case is the whole stretch, brackets included. Otherwise the
    brackets are set aside and every run of words between them must occur
    in the quoted sentences as it stands: letters, marks and spaces.
    """
    if stretch in quoted:
        return True
    runs = [run.strip() for run in re.split(f"[{''.join(_BRACKETS)}]", stretch)]
    runs = [run for run in runs if run]
    return bool(runs) and all(run in quoted for run in runs)


def arabic_in(content: dict, passage_sentences: dict[str, list[str]], language: str) -> ArabicFound:
    """Check the one true rule about Arabic in a stored primer.

    English: the only Arabic anywhere in the primer is inside a quote's
    translation, and every stretch of it there occurs, character for
    character, in the quoted sentences of the stored passage (code copied
    it from there). The ornate brackets are punctuation, as they are in
    the Urdu rule below: a translation may put a pair around a few words
    of a verse that the book quotes inside a longer bracketed quotation
    (night 24 does), and then each run of words between the brackets must
    still occur, character for character, in the quoted sentences.

    Urdu is written in the same script, so there the rule is about the two
    signs of Quran text. Outside a quote's translation: no ornate bracket
    and no word with two or more vowel marks. Inside one: whatever stands
    between ornate brackets, and every such word outside them, occurs in
    the quoted sentences.
    """
    found = ArabicFound()
    quotes = list(_quotes(content))
    translations = {id(quote) for quote in quotes}

    for quote in quotes:
        where = f"quote {quote.get('id')}"
        sentences = passage_sentences.get(quote["passage_id"])
        if sentences is None:
            found.problems.append(f"{where}: its passage is not stored")
            continue
        quoted = "".join(sentences[number - 1] for number in quote["sentences"])
        text = quote["quote_translation"]
        if language == "en":
            stretches = _ARABIC_STRETCH.findall(text)
        else:
            if text.count(_BRACKETS[0]) != text.count(_BRACKETS[1]):
                found.problems.append(f"{where}: an ornate bracket has no partner")
            stretches = [inside.strip() for inside in _IN_BRACKETS.findall(text)]
            stretches += _vocalised(_IN_BRACKETS.sub(" ", text))
        for stretch in stretches:
            if stretch and _copied(stretch, quoted):
                found.copied += 1
            else:
                found.problems.append(f"{where}: Arabic that is not in its quoted sentences ({len(stretch)} characters)")

    def outside(value, path=()):
        if isinstance(value, dict):
            for key, inner in value.items():
                if key == "quote_translation" and id(value) in translations:
                    continue
                outside(inner, (*path, str(key)))
        elif isinstance(value, list):
            for number, inner in enumerate(value, start=1):
                outside(inner, (*path, str(number)))
        elif isinstance(value, str):
            where = ".".join(path)
            if language == "en":
                if _ARABIC_WORD.search(value):
                    found.problems.append(f"{where}: Arabic outside a quote's translation")
            else:
                if any(bracket in value for bracket in _BRACKETS):
                    found.problems.append(f"{where}: an ornate bracket outside a quote's translation")
                if _vocalised(value):
                    found.problems.append(f"{where}: a word with vowel marks outside a quote's translation")

    outside(content)
    return found


# --------------------------------------------------------------------------
# The languages the older tests were written for


@pytest.fixture
def en_and_ur_only(monkeypatch):
    """The app as it was before 12 Dec 2026: primers in English and Urdu only.

    The tests written then count primers, requests and queue rows for those
    two languages, and what they test is unchanged by a third. Arabic's own
    flows (queued and built beside them, its retry, its keys, its checks) are
    tested in tests/test_arabic_pipeline.py.
    """
    from app import versions

    monkeypatch.setattr(versions, "LANGUAGES", ("en", "ur"))
