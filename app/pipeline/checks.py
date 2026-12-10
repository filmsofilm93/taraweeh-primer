"""The code checks every primer passes before it is saved.

From the build brief's "Content rules": every verse key falls inside the
range; themes are in order, do not overlap and tile the range; lengths are
within limits; every quote's sentence numbers exist and are consecutive; a
quotation is kept only when the model marks it as on the subject and its
topic fits the purpose; and a term filter drops quotes that carry a chain of
narrators, a hadith grading or a legal ruling (occasion reports are exempt).

The functions here only judge. They return the problems they find, in plain
words that can be sent back to the model once; ``build.py`` decides what is
asked again and what is dropped.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .. import quotes
from ..quran_meta import QuranMeta, get_meta
from . import arabic

# --------------------------------------------------------------------------
# Limits (Prompt 1 and Prompt 6)

SUMMARY_WORDS = (120, 150)
THEME_COUNT = (3, 5)
LISTEN_FOR_COUNT = (2, 3)
TITLE_CHARS = 35
GIST_CHARS = 60
LISTEN_WHY_CHARS = 30
WORD_WHY_CHARS = 60

#: A model counts words and characters loosely. After its one retry, text
#: that is still over a limit but within this factor is kept and listed in
#: the flag report for Qasim, because a theme or a summary cannot be dropped
#: without breaking the primer. Anything further out fails the item.
TOLERANCE = 1.5
SUMMARY_WORDS_TOLERATED = (90, 190)


def within_tolerance(length: int, limit: int) -> bool:
    return length <= int(limit * TOLERANCE)


# --------------------------------------------------------------------------
# Verse keys and themes


def key_problem(key, from_key: str, to_key: str, meta: QuranMeta | None = None) -> str | None:
    """Why ``key`` cannot be used for this range, or None when it can."""
    meta = meta or get_meta()
    if not isinstance(key, str) or not meta.is_valid(key):
        return f"{key!r} is not a verse key"
    if not meta.in_range(key, from_key, to_key):
        return f"{key} is outside the range {from_key} to {to_key}"
    return None


def themes_problems(
    themes, from_key: str, to_key: str, meta: QuranMeta | None = None
) -> list[str]:
    """Why these themes do not tile the range exactly (an empty list when they do).

    The first theme starts on the range's first verse, each next one starts
    on the verse after the previous one ends, and the last ends on the
    range's last verse. So themes are in order, never overlap, leave no gap.
    """
    meta = meta or get_meta()
    if not isinstance(themes, list) or not themes:
        return ["there are no themes"]
    problems: list[str] = []
    low, high = THEME_COUNT
    if not low <= len(themes) <= high:
        problems.append(f"there are {len(themes)} themes; there must be {low} to {high}")

    expected: str | None = meta.normalize(from_key)
    for number, theme in enumerate(themes, start=1):
        if not isinstance(theme, dict):
            return problems + [f"theme {number} is not an object"]
        start, end = theme.get("from_key"), theme.get("to_key")
        bad = key_problem(start, from_key, to_key, meta) or key_problem(end, from_key, to_key, meta)
        if bad:
            return problems + [f"theme {number}: {bad}"]
        start, end = meta.normalize(start), meta.normalize(end)
        if meta.index(end) < meta.index(start):
            return problems + [f"theme {number} ends at {end}, before it starts at {start}"]
        if expected is None or meta.index(start) < meta.index(expected):
            must = f" but must start at {expected}" if expected else ""
            return problems + [
                f"theme {number} overlaps the theme before it: it starts at {start}{must}"
            ]
        if start != expected:
            return problems + [
                f"theme {number} leaves a gap: it starts at {start} but must start at {expected}"
            ]
        expected = meta.next_key(end)
    last_end = meta.normalize(themes[-1]["to_key"])
    if last_end != meta.normalize(to_key):
        problems.append(f"the last theme ends at {last_end}; it must end at {to_key}")
    return problems


def word_count(text: str) -> int:
    return len((text or "").split())


def paragraphs(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n|\n", text or "") if p.strip()]


@dataclass(frozen=True)
class OutlineProblems:
    """What is wrong with a Prompt 1 reply.

    ``structure``: the primer cannot be built from this reply.
    ``length``: text over a limit (kept after the retry when within tolerance).
    ``listen_for``: by item number (from 1), the verse that cannot be used.
    """

    structure: tuple[str, ...] = ()
    length: tuple[str, ...] = ()
    listen_for: tuple[tuple[int, str], ...] = ()

    @property
    def all(self) -> list[str]:
        return [*self.structure, *self.length, *(text for _, text in self.listen_for)]

    def __bool__(self) -> bool:
        return bool(self.structure or self.length or self.listen_for)


def outline_problems(
    outline, from_key: str, to_key: str, meta: QuranMeta | None = None
) -> OutlineProblems:
    """Check a Prompt 1 reply: themes, lengths, listen-for verses, and no Arabic."""
    meta = meta or get_meta()
    if not isinstance(outline, dict):
        return OutlineProblems(structure=("the reply is not a JSON object",))
    structure: list[str] = []
    length: list[str] = []
    listen: list[tuple[int, str]] = []

    summary = outline.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        structure.append("the summary is missing")
    else:
        words = word_count(summary)
        low, high = SUMMARY_WORDS
        if not low <= words <= high:
            length.append(f"the summary is {words} words; it must be {low} to {high}")
        if len(paragraphs(summary)) != 2:
            length.append("the summary must be two short paragraphs, with one blank line between them")
        if arabic.has_arabic(summary):
            structure.append("the summary contains Arabic text; refer to verses by key only")

    themes = outline.get("themes")
    structure.extend(themes_problems(themes, from_key, to_key, meta))
    for number, theme in enumerate(themes if isinstance(themes, list) else [], start=1):
        if not isinstance(theme, dict):
            continue
        title, gist = theme.get("title"), theme.get("gist")
        if not isinstance(title, str) or not title.strip():
            structure.append(f"theme {number} has no title")
        elif len(title) > TITLE_CHARS:
            length.append(
                f"theme {number}'s title is {len(title)} characters; the limit is {TITLE_CHARS}"
            )
        if not isinstance(gist, str) or not gist.strip():
            structure.append(f"theme {number} has no gist")
        elif len(gist) > GIST_CHARS:
            length.append(
                f"theme {number}'s gist is {len(gist)} characters; the limit is {GIST_CHARS}"
            )
        if arabic.has_arabic(f"{title} {gist}"):
            structure.append(f"theme {number} contains Arabic text; refer to verses by key only")

    items = outline.get("listen_for")
    if not isinstance(items, list):
        structure.append("listen_for is missing")
        items = []
    low, high = LISTEN_FOR_COUNT
    if not low <= len(items) <= high:
        length.append(f"listen_for has {len(items)} verses; it must have {low} or {high}")
    seen: set[str] = set()
    for number, item in enumerate(items, start=1):
        problem = listen_item_problem(item, from_key, to_key, meta)
        if problem is None and meta.normalize(item["verse_key"]) in seen:
            problem = f"{item['verse_key']} is listed twice"
        if problem:
            listen.append((number, f"listen_for item {number}: {problem}"))
            continue
        seen.add(meta.normalize(item["verse_key"]))
        if len(item["why"]) > LISTEN_WHY_CHARS:
            length.append(
                f"listen_for item {number}'s why is {len(item['why'])} characters; "
                f"the limit is {LISTEN_WHY_CHARS}"
            )
    return OutlineProblems(tuple(structure), tuple(length), tuple(listen))


def listen_item_problem(
    item, from_key: str, to_key: str, meta: QuranMeta | None = None
) -> str | None:
    """Why a listen-for item cannot be used at all, or None."""
    if not isinstance(item, dict):
        return "not an object"
    bad = key_problem(item.get("verse_key"), from_key, to_key, meta)
    if bad:
        return bad
    why = item.get("why")
    if not isinstance(why, str) or not why.strip():
        return "it has no why"
    if arabic.has_arabic(why):
        return "its why contains Arabic text"
    if not within_tolerance(len(why), LISTEN_WHY_CHARS):
        return f"its why is {len(why)} characters; the limit is {LISTEN_WHY_CHARS}"
    return None


# --------------------------------------------------------------------------
# The term filter


@lru_cache(maxsize=1)
def filter_terms() -> dict[str, tuple[str, ...]]:
    """The brief's narrator-chain, grading and ruling terms.

    They were copied out of the build brief by code, never retyped, and live
    in filter_terms.json beside this file.
    """
    raw = json.loads((Path(__file__).parent / "filter_terms.json").read_text(encoding="utf-8"))
    return {
        "chain": tuple(raw["chain_or_grading"]),
        "ruling": tuple(raw["ruling"]),
    }


def term_hits(text: str) -> list[str]:
    """Which filter terms a quote contains, as codes such as "chain:1" or "ruling:2".

    The brief says a quote is dropped when it *contains* a term, so this is
    a plain containment test on the text with its vowel marks removed. It is
    strict on purpose: a term inside a longer word also counts. Codes are
    returned, not the Arabic, so the stored primer stays free of Arabic.
    """
    plain = arabic.bare(text)
    hits: list[str] = []
    for kind, terms in filter_terms().items():
        for number, term in enumerate(terms, start=1):
            if arabic.bare(term) in plain:
                hits.append(f"{kind}:{number}")
    return hits


def term_for_code(code: str) -> str:
    """The Arabic term a hit code stands for (for the printed flag report)."""
    kind, _, number = code.partition(":")
    return filter_terms()[kind][int(number) - 1]


# --------------------------------------------------------------------------
# Quotations (Prompt 2)


@dataclass(frozen=True)
class Purpose:
    """One use of Prompt 2: its wording, which topics fit, and its limits."""

    name: str  # "lesson", "theme", "dictionary", "occasion"
    text: str  # the Purpose line of Prompt 2
    stage: str  # key of versions.STAGE_VERSIONS
    topics: tuple[str, ...]  # the topics that fit this purpose
    max_sentences: int = 3
    term_filter: bool = True  # occasion reports are narrations by nature: exempt


LESSON = Purpose("lesson", "lesson on a verse", "lesson", ("meaning",))
THEME = Purpose("theme", "explanation of a theme", "deeper", ("meaning",))
DICTIONARY = Purpose(
    "dictionary", "dictionary entry for a word", "word", ("definition", "meaning")
)
OCCASION = Purpose(
    "occasion", "occasion of revelation", "occasions", ("occasion",), max_sentences=5,
    term_filter=False,
)


def choice_unusable(reply, purpose: Purpose) -> str | None:
    """Why the model's own verdict rules the passage out, or None when it is usable.

    Code keeps a result only when ``on_subject`` is true and the topic fits
    the purpose. This is the model's answer, not a mistake, so it is not
    asked again.
    """
    if not isinstance(reply, dict):
        return "the reply is not a JSON object"
    if reply.get("on_subject") is not True:
        return "the passage is not about the subject"
    if reply.get("topic") not in purpose.topics:
        return f"the passage's topic is {reply.get('topic')!r}, which does not fit a {purpose.name}"
    return None


#: Languages written in Arabic script, where code cannot tell the
#: translation's own words from Quran words by their letters.
ARABIC_SCRIPT_LANGUAGES = frozenset({"ur"})


def copy_quran_words(translation: str, quote_text: str, language: str = "en") -> tuple[str, list[str]]:
    """Put the stored passage's own characters wherever the translation holds its Arabic.

    The app's translation leaves words of the Quran in Arabic. The model
    types them, and a model's typing is not the source, so code finds the
    same words in the quoted sentences and copies them from there. Returns
    ``(translation, problems)``: the translation with every stretch of Arabic
    cut afresh from the quote, and a problem when some Arabic is not in the
    quoted sentences at all (the model supplied it; the reply is refused).

    In English every stretch of Arabic is treated this way. In Urdu only
    what stands inside ornate brackets is required to be in the quote, and
    longer stretches elsewhere are copied when they match.
    """
    if language in ARABIC_SCRIPT_LANGUAGES:
        fixed, missing = arabic.copy_into_arabic_script(translation, quote_text)
        if missing:
            return translation, [
                f"{missing} piece(s) of text inside ornate brackets in quote_translation are not "
                "words of the Arabic quotation; put inside the brackets only words of the Quran "
                "that stand in the quotation, as it writes them"
            ]
        return fixed, []
    fixed, missing = arabic.copy_from_source(translation, quote_text)
    if missing:
        return translation, [
            f"{missing} stretch(es) of Arabic in quote_translation do not stand in the chosen "
            "sentences; keep in Arabic only words of the Quran that are in the sentences you "
            "chose, written as the passage writes them, and put everything else in English"
        ]
    return fixed, []


def arabic_not_copied(translation: str, quote_text: str, language: str = "en") -> list[str]:
    """The strict check on a translation about to be saved or loaded.

    After ``copy_quran_words`` every stretch of Arabic in the translation is
    the quote's own text, mark for mark. This says so again from scratch, so
    a primer edited by hand or a changed seed file cannot carry Arabic that
    is not in its stored passage. An empty list is a pass.
    """
    bad = arabic.not_copied(
        translation, quote_text, only_bracketed=language in ARABIC_SCRIPT_LANGUAGES
    )
    if not bad:
        return []
    return [
        f"{bad} stretch(es) of Arabic in quote_translation are not, letter for letter and "
        "mark for mark, in the quoted sentences of the stored passage"
    ]


def quote_problems(
    reply: dict, sentences: list[str], purpose: Purpose
) -> tuple[list[str], list[str], str]:
    """Mechanical faults in a usable Prompt 2 reply, and any term-filter hits.

    Returns ``(problems, term_codes, translation)``. With no problems the
    quote can be sliced from the stored passage, and ``translation`` is the
    reply's translation with its Arabic copied from that passage by code.
    """
    numbers = reply.get("quote_sentences")
    if not isinstance(numbers, list):
        return ["quote_sentences is missing"], [], ""
    problem = quotes.sentences_problem(sentences, numbers, max_count=purpose.max_sentences)
    if problem:
        return [f"quote_sentences {numbers}: {problem} (the passage has {len(sentences)} sentences)"], [], ""

    problems: list[str] = []
    quote = quotes.slice_quote(sentences, numbers)
    codes = term_hits(quote.text) if purpose.term_filter else []
    if codes:
        problems.append(
            "the chosen sentences carry a chain of narrators, a hadith grading or a "
            "legal-ruling term; choose other sentences from the passage that do not, "
            'or answer "on_subject": false if there are none'
        )
    translation = reply.get("quote_translation")
    if not isinstance(translation, str) or not translation.strip():
        problems.append("quote_translation is empty")
        return problems, codes, ""
    translation, uncopied = copy_quran_words(translation.strip(), quote.text)
    problems.extend(uncopied)
    return problems, codes, translation


# --------------------------------------------------------------------------
# Word of the night (Prompt 6)


def load_blocklist(path: Path) -> frozenset[str]:
    """The words in data/word_blocklist.txt, in plain letters for comparing."""
    if not path.exists():
        return frozenset()
    words = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        entry = line.split("#", 1)[0].strip()
        if entry:
            words.add(arabic.bare_word(entry))
    return frozenset(words)


def word_problem(
    words, position, blocklist: frozenset[str] = frozenset()
) -> str | None:
    """Why this position cannot be the word of the night, or None when it can.

    The position counts from 1 and must point at a real word, not the
    verse-end mark, and the word must not be on Qasim's blocklist.
    """
    if not words:
        return "the verse has no word data"
    if not isinstance(position, int) or isinstance(position, bool):
        return "the position is not a whole number"
    entry = next((w for w in words if w.get("position") == position), None)
    if entry is None:
        return f"the verse has no word at position {position}"
    if entry.get("char_type") != "word":
        return f"position {position} is the verse-end mark, not a word"
    if not (entry.get("text") or "").strip():
        return f"position {position} has no text"
    if arabic.bare_word(entry["text"]) in blocklist:
        return f"the word at position {position} is on the blocklist"
    return None


# --------------------------------------------------------------------------
# The finished content

_QUOTE_PROPERTIES = {
    "id": {"type": "string", "minLength": 1},
    "passage_id": {"type": "string", "minLength": 1},
    "sentences": {"type": "array", "minItems": 1, "items": {"type": "integer", "minimum": 1}},
    "quote_translation": {"type": "string", "minLength": 1},
}
_QUOTE_REQUIRED = ["id", "passage_id", "sentences", "quote_translation"]
_KEY = {"type": "string", "pattern": r"^\d{1,3}:\d{1,3}$"}

#: The primer content contract (the build brief's "Primer content").
CONTENT_SCHEMA = {
    "type": "object",
    "required": ["range", "summary", "themes", "listen_for", "report"],
    "properties": {
        "range": {
            "type": "object",
            "required": ["from", "to"],
            "properties": {"from": _KEY, "to": _KEY},
        },
        "summary": {"type": "string", "minLength": 1},
        "themes": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "required": ["title", "from_key", "to_key", "gist"],
                "properties": {
                    "title": {"type": "string", "minLength": 1},
                    "from_key": _KEY,
                    "to_key": _KEY,
                    "gist": {"type": "string", "minLength": 1},
                    "deeper": {
                        "type": "array",
                        "maxItems": 2,
                        "items": {
                            "type": "object",
                            "required": _QUOTE_REQUIRED,
                            "properties": _QUOTE_PROPERTIES,
                        },
                    },
                },
            },
        },
        "listen_for": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "required": ["verse_key", "why"],
                "properties": {"verse_key": _KEY, "why": {"type": "string", "minLength": 1}},
            },
        },
        "lesson": {
            "type": ["object", "null"],
            "required": ["verse_key", *_QUOTE_REQUIRED],
            "properties": {"verse_key": _KEY, **_QUOTE_PROPERTIES},
        },
        "duas": {"type": "array", "items": _KEY},
        "new_surahs": {"type": "array", "items": {"type": "integer", "minimum": 1, "maximum": 114}},
        "word": {
            "type": ["object", "null"],
            "required": ["verse_key", "position", "why"],
            "properties": {
                "verse_key": _KEY,
                "position": {"type": "integer", "minimum": 1},
                "why": {"type": "string", "minLength": 1},
                **_QUOTE_PROPERTIES,
            },
            # A word either carries a whole quote or none of it.
            "dependentRequired": {name: _QUOTE_REQUIRED for name in _QUOTE_REQUIRED},
        },
        "occasions": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["verse_key", *_QUOTE_REQUIRED],
                "properties": {"verse_key": _KEY, **_QUOTE_PROPERTIES},
            },
        },
        "report": {"type": "object"},
    },
}


def iter_quotes(content: dict):
    """Every book quote in a primer: ``(kind, holder, max_sentences)``.

    ``holder`` is the dict that carries the quote's fields, so a caller can
    read them or change the translation in place.
    """
    for theme in content.get("themes") or []:
        for quote in theme.get("deeper") or []:
            yield "deeper", quote, THEME.max_sentences
    lesson = content.get("lesson")
    if lesson:
        yield "lesson", lesson, LESSON.max_sentences
    word = content.get("word")
    if word and word.get("passage_id"):
        yield "word", word, DICTIONARY.max_sentences
    for occasion in content.get("occasions") or []:
        yield "occasion", occasion, OCCASION.max_sentences


def content_problems(
    content: dict,
    passage_sentences: dict[str, list[str]],
    *,
    language: str = "en",
    meta: QuranMeta | None = None,
) -> list[str]:
    """The last check before a primer is saved (an empty list means it may be).

    ``passage_sentences`` maps each stored passage id to its sentences. Every
    verse key must fall inside the range, the themes must tile it, and every
    quote's sentence numbers must exist in its stored passage and be
    consecutive. English content must hold no Arabic outside the app's
    translations of quotes, where any Arabic must be copied from the quote.
    """
    import jsonschema

    meta = meta or get_meta()
    errors = sorted(
        jsonschema.Draft202012Validator(CONTENT_SCHEMA).iter_errors(content),
        key=lambda e: list(e.absolute_path),
    )
    if errors:
        return [
            f"content.{'.'.join(str(p) for p in e.absolute_path)}: {e.message}"[:300] for e in errors
        ]

    from_key, to_key = content["range"]["from"], content["range"]["to"]
    problems = list(themes_problems(content["themes"], from_key, to_key, meta))

    keys = [("listen_for", item["verse_key"]) for item in content["listen_for"]]
    keys += [("duas", key) for key in content.get("duas") or []]
    if content.get("lesson"):
        keys.append(("lesson", content["lesson"]["verse_key"]))
    if content.get("word"):
        keys.append(("word", content["word"]["verse_key"]))
    keys += [("occasions", item["verse_key"]) for item in content.get("occasions") or []]
    for where, key in keys:
        bad = key_problem(key, from_key, to_key, meta)
        if bad:
            problems.append(f"{where}: {bad}")
    starting = meta.surahs_starting_in(from_key, to_key)
    for surah in content.get("new_surahs") or []:
        if surah not in starting:
            problems.append(f"new_surahs: surah {surah} does not begin in this range")

    ids: set[str] = set()
    for kind, quote, max_sentences in iter_quotes(content):
        sentences = passage_sentences.get(quote["passage_id"])
        if sentences is None:
            problems.append(f"{kind} {quote['id']}: passage {quote['passage_id']} is not stored")
            continue
        bad = quotes.sentences_problem(sentences, quote["sentences"], max_count=max_sentences)
        if bad:
            problems.append(f"{kind} {quote['id']}: {bad}")
            continue
        if quote["id"] in ids:
            problems.append(f"{kind} {quote['id']}: the id is used twice")
        ids.add(quote["id"])
        text = quotes.slice_quote(sentences, quote["sentences"]).text
        for problem in arabic_not_copied(quote["quote_translation"], text, language):
            problems.append(f"{kind} {quote['id']}: {problem}")

    if language == "en":
        strings = [("summary", content["summary"])]
        for number, theme in enumerate(content["themes"], start=1):
            strings.append((f"theme {number}", f"{theme['title']} {theme['gist']}"))
        strings += [("listen_for", item["why"]) for item in content["listen_for"]]
        if content.get("word"):
            strings.append(("word", content["word"]["why"]))
        for where, text in strings:
            if arabic.has_arabic(text):
                problems.append(f"{where}: model-written text contains Arabic")
    return problems
