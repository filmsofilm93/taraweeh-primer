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

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .. import quotes
from ..quran_meta import QuranMeta, get_meta
from ..sources import Sources, get_sources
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

#: A model counts words and characters loosely. The outline is asked for
#: twice at most, and the reply nearer its limits is used. A summary, a title
#: or a gist cannot be dropped without breaking the primer, so one that is
#: still over its limit is kept and listed in the flag report with the exact
#: figure. Only a reply further out than this factor is no outline at all.
TOLERANCE = 1.5
SUMMARY_WORDS_TOLERATED = (90, 190)

#: A listen-for reason is one short line. The brief says an item that fails
#: is dropped, but a night needs its listen-for verses (the lesson, the play
#: buttons and "why it was revealed" hang on them). So: a reason up to this
#: many characters over the limit is kept and reported; a longer one is
#: dropped while two verses remain, and kept and reported when they would not.
LISTEN_WHY_GRACE = 6


def within_tolerance(length: int, limit: int) -> bool:
    return length <= int(limit * TOLERANCE)


def over_by(length: int, limit: int, unit: str = "characters") -> str:
    """ "33 characters, 3 over the limit of 30": the exact figure, for the model and the report."""
    return f"{length} {unit}, {length - limit} over the limit of {limit}"


# --------------------------------------------------------------------------
# Verse keys and themes


def key_problem(key, from_key: str, to_key: str, meta: QuranMeta | None = None) -> str | None:
    """Why ``key`` cannot be used for this range, or None when it can."""
    meta = meta or get_meta()
    # ASCII only: int() also reads the digits of other scripts, and a stored key
    # is always written with 0 to 9.
    if not isinstance(key, str) or not key.isascii() or not meta.is_valid(key):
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
    #: How far outside its limits the reply is, as one number (0 when inside
    #: them all), so the nearer of two replies can be told.
    excess: float = 0.0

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
    excess = 0.0

    summary = outline.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        structure.append("the summary is missing")
    else:
        words = word_count(summary)
        low, high = SUMMARY_WORDS
        if words > high:
            length.append(f"the summary is {over_by(words, high, 'words')}; it must be {low} to {high}")
            excess += (words - high) / high
        elif words < low:
            length.append(
                f"the summary is {words} words, {low - words} under the least of {low}; "
                f"it must be {low} to {high}"
            )
            excess += (low - words) / low
        if len(paragraphs(summary)) != 2:
            length.append("the summary must be two short paragraphs, with one blank line between them")
            excess += 1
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
        elif len(title.strip()) > TITLE_CHARS:
            length.append(f"theme {number}'s title is {over_by(len(title.strip()), TITLE_CHARS)}")
            excess += (len(title.strip()) - TITLE_CHARS) / TITLE_CHARS
        if not isinstance(gist, str) or not gist.strip():
            structure.append(f"theme {number} has no gist")
        elif len(gist.strip()) > GIST_CHARS:
            length.append(f"theme {number}'s gist is {over_by(len(gist.strip()), GIST_CHARS)}")
            excess += (len(gist.strip()) - GIST_CHARS) / GIST_CHARS
        if arabic.has_arabic(f"{title} {gist}"):
            structure.append(f"theme {number} contains Arabic text; refer to verses by key only")

    items = outline.get("listen_for")
    if not isinstance(items, list):
        structure.append("listen_for is missing")
        items = []
    low, high = LISTEN_FOR_COUNT
    if not low <= len(items) <= high:
        length.append(f"listen_for has {len(items)} verses; it must have {low} or {high}")
        excess += 1
    seen: set[str] = set()
    for number, item in enumerate(items, start=1):
        problem = listen_item_problem(item, from_key, to_key, meta)
        if problem is None and meta.normalize(item["verse_key"]) in seen:
            problem = f"{item['verse_key']} is listed twice"
        if problem:
            listen.append((number, f"listen_for item {number}: {problem}"))
            excess += 1
            continue
        seen.add(meta.normalize(item["verse_key"]))
        why = len(item["why"].strip())
        if why > LISTEN_WHY_CHARS:
            length.append(f"listen_for item {number}'s why is {over_by(why, LISTEN_WHY_CHARS)}")
            excess += (why - LISTEN_WHY_CHARS) / LISTEN_WHY_CHARS
    return OutlineProblems(tuple(structure), tuple(length), tuple(listen), excess)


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
    """One use of Prompt 2: its wording, which topics fit, and its limits.

    Lengths are counted in characters of the quoted Arabic. A classical
    "sentence" can run to a page, so three sentences are no promise of a
    short quote, and the primer is a 2-minute read:

    - ``aim_chars`` is what Prompt 2 is told to stay within.
    - ``max_chars`` is the longest quote code accepts without comment.
    - ``hard_limit``: a longer quote is dropped (True), or kept only when
      nothing shorter was usable, with a line in the report (False).
    """

    name: str  # "lesson", "theme", "dictionary", "occasion"
    text: str  # the Purpose line of Prompt 2
    stage: str  # key of versions.STAGE_VERSIONS
    topics: tuple[str, ...]  # the topics that fit this purpose
    max_sentences: int = 3
    term_filter: bool = True  # occasion reports are narrations by nature: exempt
    aim_chars: int | None = None
    max_chars: int | None = None
    hard_limit: bool = False
    #: The largest share of a quote that may be words of the Quran. The app's
    #: translation leaves those in Arabic, so a quote made mostly of them
    #: gives a reader who knows no Arabic almost nothing.
    max_quran_share: float | None = None


#: The lesson sits on a phone card: about 450 characters of Arabic, some 70
#: words. A longer one is used only when no shorter one could be found.
LESSON = Purpose(
    "lesson", "lesson on a verse", "lesson", ("meaning",),
    aim_chars=450, max_chars=450, max_quran_share=0.5,
)
#: "From the scholars" opens on request, so it may run longer; past 900 it
#: is no longer a quotation to read on a phone, and the theme goes without.
THEME = Purpose(
    "theme", "explanation of a theme", "deeper", ("meaning",),
    aim_chars=600, max_chars=900, hard_limit=True, max_quran_share=0.5,
)
#: The dictionary entry is "a quoted line" in a panel on the Share card. Its
#: stage is apart from Prompt 6's ("word"), so that a change to Prompt 2
#: leaves the chosen word as it was, and with it the one Qaf search for it.
DICTIONARY = Purpose(
    "dictionary", "dictionary entry for a word", "dictionary", ("definition", "meaning"),
    aim_chars=300, max_chars=450,
)
#: An occasion must hold the whole report with its attribution, so it is
#: never refused for length; a long one is noted for Qasim, who approves each.
OCCASION = Purpose(
    "occasion", "occasion of revelation", "occasions", ("occasion",), max_sentences=5,
    term_filter=False, max_chars=900,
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
ARABIC_SCRIPT_LANGUAGES = frozenset({"ur", "ar"})
#: Languages whose primers carry each book quote as the book writes it, with no
#: translation (``quote_translation`` is absent): the quote's own Arabic is what
#: a reader of that language is shown. Arabic, since 12 Dec 2026.
QUOTES_AS_WRITTEN = frozenset({"ar"})
#: What a line in each Arabic-script language must be written in, for messages.
SCRIPT_LANGUAGE_NAMES = {"ur": "Urdu", "ar": "Arabic"}


def copy_quran_words(translation: str, quote_text: str, language: str = "en") -> tuple[str, list[str]]:
    """Put the stored passage's own characters wherever the translation holds its Arabic.

    The app's translation leaves words of the Quran in Arabic. The model
    types them, and a model's typing is not the source, so code finds the
    same words in the quoted sentences and copies them from there. Returns
    ``(translation, problems)``: the translation with every stretch of Arabic
    cut afresh from the quote, and a problem when some Arabic is not in the
    quoted sentences at all (the model supplied it; the reply is refused).

    In English every stretch of Arabic is treated this way. Urdu is written
    in the same script, so there code goes by two signs of Arabic left in
    place: the ornate brackets, and vowel marks. What stands inside the
    brackets must be in the quote. Outside them, a word written with its
    vowel marks is copied from the quote when it stands there; two or more
    such words side by side that do not stand there are Arabic the model
    supplied, and the reply is refused. (A single one is nearly always an
    Urdu word written with its marks: see ``vocalised_urdu_words``.)
    """
    if language in ARABIC_SCRIPT_LANGUAGES:
        fixed, missing = arabic.copy_into_arabic_script(translation, quote_text)
        problems = []
        if arabic.unpaired_brackets(translation):
            problems.append(
                "an ornate bracket in quote_translation is opened and not closed, or closed "
                "and not opened; put one before and one after each piece of Quran text"
            )
        if missing:
            problems.append(
                f"{missing} piece(s) of text inside ornate brackets in quote_translation are not "
                "words of the Arabic quotation; put inside the brackets only words of the Quran "
                "that stand in the quotation, as it writes them"
            )
        stretches, _ = arabic.unverified_vocalised(fixed, quote_text)
        if stretches:
            problems.append(
                f"{stretches} stretch(es) of Arabic written with vowel marks in quote_translation "
                "do not stand in the Arabic quotation; keep in Arabic only words that are in the "
                "quotation, exactly as it writes them, and write everything else in plain Urdu"
            )
        return (translation, problems) if problems else (fixed, [])
    fixed, missing = arabic.copy_from_source(translation, quote_text)
    if missing:
        return translation, [
            f"{missing} stretch(es) of Arabic in quote_translation do not stand in the chosen "
            "sentences; keep in Arabic only words of the Quran that are in the sentences you "
            "chose, written as the passage writes them, and put everything else in English"
        ]
    return fixed, []


def vocalised_urdu_words(translation: str, quote_text: str) -> tuple[str, int]:
    """Single words in an Urdu translation that carry vowel marks and are not the quote's.

    Returns ``(repaired, count)``. Such a word is the translation's own,
    written the way Arabic is written. It is asked about once; if it is
    still there, ``repaired`` is the translation with the marks taken off
    those words, so that every vocalised word in a saved translation is
    the stored passage's own text.
    """
    _, singles = arabic.unverified_vocalised(translation, quote_text)
    if not singles:
        return translation, 0
    return arabic.strip_unverified_marks(translation, quote_text), singles


def arabic_not_copied(translation: str, quote_text: str, language: str = "en") -> list[str]:
    """The strict check on a translation about to be saved or loaded.

    After ``copy_quran_words`` every stretch of Arabic in the translation is
    the quote's own text, mark for mark. This says so again from scratch, so
    a primer edited by hand or a changed seed file cannot carry Arabic that
    is not in its stored passage. An empty list is a pass.

    In Urdu "Arabic" means what stands inside ornate brackets and every word
    written with its vowel marks.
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
    share = arabic.bracketed_share(quote.text)
    if purpose.max_quran_share is not None and share > purpose.max_quran_share:
        problems.append(
            f"{round(share * 100)}% of the chosen sentences is quoted Quran text, which the "
            "translation must leave in Arabic; choose sentences that explain in the author's "
            'own words, or answer "on_subject": false if there are none'
        )
    translation = reply.get("quote_translation")
    if not isinstance(translation, str) or not translation.strip():
        problems.append("quote_translation is empty")
        return problems, codes, ""
    translation, uncopied = copy_quran_words(translation.strip(), quote.text)
    problems.extend(uncopied)
    return problems, codes, translation


def quote_chars(sentences: list[str], numbers: list[int]) -> int:
    """How long a quote is: the characters of Arabic a page would show."""
    return len(quotes.slice_quote(sentences, numbers).text)


def too_long(sentences: list[str], numbers: list[int], purpose: Purpose) -> str | None:
    """Why a quote is over its purpose's length, with the exact figures, or None when it fits."""
    if purpose.max_chars is None:
        return None
    chars = quote_chars(sentences, numbers)
    if chars <= purpose.max_chars:
        return None
    return (
        f"the chosen sentences are {over_by(chars, purpose.max_chars)} for a {purpose.name}"
    )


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
# The in-depth summary and the quiz (Prompts 8 and 9)
#
# Two optional parts of a primer, added on 10 Dec 2026. Both are written by
# the model from the named translation and are held to the rules of the
# short summary: no Arabic script in English, no verse key inside the text,
# nothing presented as a quotation. The functions here judge a part as it is
# stored; the stages (detail.py, quiz.py) and the last check before saving
# or loading (``content_problems``) both use them.

#: The contract: 3 to 8 sections of 1 to 3 paragraphs, about three minutes.
DETAIL_SECTIONS = (3, 8)
DETAIL_PARAGRAPHS = (1, 3)
#: Prompt 8 asks for headings of at most 45 characters. Urdu runs longer.
DETAIL_HEADING_CHARS = {"en": 60, "ur": 110, "ar": 110}
#: The most words a stored in-depth summary may hold. The stage holds a
#: reply to a narrower band set from the size of the range (detail.py);
#: this is the outer wall for content that is loaded from a file.
DETAIL_WORDS_MOST = {"en": 750, "ur": 1200, "ar": 1200}
#: A paragraph is short: Prompt 8 asks for up to three in a section.
DETAIL_PARAGRAPH_WORDS = {"en": 170, "ur": 280, "ar": 280}

#: The id of one paragraph of an in-depth summary, built by code (``paragraph_id``).
PARAGRAPH_ID = re.compile(r"^para-(\d{1,3})-(\d{1,3})-[0-9a-f]{8}$")

#: The contract: 3 to 5 questions, three options each, a run of at most 3 verses.
QUIZ_QUESTIONS = (3, 5)
QUIZ_OPTIONS = 3
QUIZ_RUN_VERSES = 3
#: Prompt 9 asks for 140, 70 and 200 characters. A model counts loosely, and
#: Urdu with its written-out honorifics runs longer.
QUIZ_CHARS = {
    "en": {"question": 170, "option": 90, "explain": 260},
    "ur": {"question": 320, "option": 180, "explain": 480},
    "ar": {"question": 320, "option": 180, "explain": 480},
}
QUIZ_ID = re.compile(r"^quiz-(\d{1,3})-(\d{1,3})-[0-9a-f]{8}$")

#: Marks that set words off as a quotation: straight and curly double
#: quotes and guillemets. (Single ones are left alone: they are apostrophes.)
_QUOTATION_MARKS = re.compile("[\"“”„‟«»]")
#: A verse key, or a verse named by its number, inside running text.
_VERSE_REFERENCE = re.compile(
    r"\b\d{1,3}\s*:\s*\d{1,3}\b"
    r"|\b(?:verses?|ayahs?|ayaat|ayat|ayas?)\s+(?:number\s+)?\d"
    "|(?:آیت|آیات)\\s*(?:نمبر\\s*)?[0-9٠-٩۰-۹]",
    re.IGNORECASE,
)
#: The same in Arabic: a verse named by its number ("the verse 5", "verses 3").
_ARABIC_VERSE_REFERENCE = re.compile(
    "(?:الآية|الآيات|الآيتين|الآيتان|آية|آيات|الاية|الايات|اية|ايات)\\s*(?:رقم\\s*)?[0-9٠-٩۰-۹]"
)
#: Characters no line of the model's may hold: control characters (NUL among
#: them) and the marks that embed, override or isolate the direction of text.
#: The zero-width joiners that Urdu spelling uses are not among them.
_HIDDEN_CHARACTER = re.compile("[\u0000-\u0008\u000b-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]")
#: Latin letters, plain or with the marks transliteration uses.
_LATIN_LETTER = re.compile(r"[A-Za-zÀ-ɏḀ-ỿ]")
#: Options that only make sense beside the other options, in a fixed order.
_ABOUT_OTHER_OPTIONS = re.compile(
    r"\b(?:all|none|both|neither|either|two|each) of (?:the|these|those)\b|\bof the above\b"
    r"|\boptions?\s+(?:[abc123]\b)",
    re.IGNORECASE,
)
_SECOND_SENTENCE = re.compile(r"[.!?]['\")\]]?\s+[A-Z]")
#: An English question that asks a second thing ("... and what did they do?", "..., and for whom?").
_SECOND_QUESTION = re.compile(
    r"\b(?:and|then|or)\s+(?:what|how|why|where|when)\b"
    r"|,\s*(?:and|then|or)\s+(?:\w+\s+){0,2}(?:who|whom|whose|which)\b",
    re.IGNORECASE,
)


def model_text_problem(text, language: str = "en") -> str | None:
    """Why a string of the in-depth summary or the quiz cannot be shown, or None.

    These strings are the model's own words. In English they hold no Arabic
    script. In Urdu, which shares the script, they hold no Latin letters, no
    small honorific sign and nothing written the way Quran text is (an
    ornate bracket, a word with its vowel marks). In both: no quotation
    marks, so nothing is presented as a quotation, and no verse key or
    verse number, which no code could check.
    """
    if not isinstance(text, str) or not text.strip():
        return "it is empty"
    if _HIDDEN_CHARACTER.search(text):
        return "it holds a control character or a mark that overrides the direction of text"
    if _QUOTATION_MARKS.search(text):
        return "it uses quotation marks; paraphrase, and quote nothing"
    if _VERSE_REFERENCE.search(text) or (language == "ar" and _ARABIC_VERSE_REFERENCE.search(text)):
        return "it names a verse by key or number; the page shows the verses from the keys"
    if language in ARABIC_SCRIPT_LANGUAGES:
        name = SCRIPT_LANGUAGE_NAMES.get(language, language)
        if written_like_quran_text(text):
            return f"it holds Arabic written with vowel marks or inside ornate brackets; write plain {name}"
        if arabic.has_honorific_sign(text):
            return "write the honorific after a prophet's name out in words, not as a small sign"
        if _LATIN_LETTER.search(text):
            return f"write every word in {name} script; leave none in Latin letters"
    elif arabic.has_arabic(text):
        return "it contains Arabic script; write English only"
    return None


def sections_problems(
    sections, from_key: str, to_key: str, meta: QuranMeta | None = None
) -> list[str]:
    """Why these sections do not cover the range exactly (an empty list when they do).

    The rule the themes follow, for the in-depth summary: the first section
    starts on the range's first verse, each next one starts on the verse
    after the previous one ends, and the last ends on the range's last verse.
    """
    meta = meta or get_meta()
    if not isinstance(sections, list) or not sections:
        return ["there are no sections"]
    problems: list[str] = []
    low, high = DETAIL_SECTIONS
    if not low <= len(sections) <= high:
        problems.append(f"there are {len(sections)} sections; there must be {low} to {high}")

    expected: str | None = meta.normalize(from_key)
    for number, section in enumerate(sections, start=1):
        if not isinstance(section, dict):
            return problems + [f"section {number} is not an object"]
        start, end = section.get("from_key"), section.get("to_key")
        bad = key_problem(start, from_key, to_key, meta) or key_problem(end, from_key, to_key, meta)
        if bad:
            return problems + [f"section {number}: {bad}"]
        start, end = meta.normalize(start), meta.normalize(end)
        if meta.index(end) < meta.index(start):
            return problems + [f"section {number} ends at {end}, before it starts at {start}"]
        if expected is None or meta.index(start) < meta.index(expected):
            must = f" but must start at {expected}" if expected else ""
            return problems + [
                f"section {number} overlaps the section before it: it starts at {start}{must}"
            ]
        if start != expected:
            return problems + [
                f"section {number} leaves a gap: it starts at {start} but must start at {expected}"
            ]
        expected = meta.next_key(end)
    last_end = meta.normalize(sections[-1]["to_key"])
    if last_end != meta.normalize(to_key):
        problems.append(f"the last section ends at {last_end}; it must end at {to_key}")
    return problems


def detail_words(detail) -> int:
    """The words in every paragraph of an in-depth summary (headings are not counted)."""
    sections = detail.get("sections") if isinstance(detail, dict) else None
    count = 0
    for section in sections if isinstance(sections, list) else []:
        paragraphs = section.get("paragraphs") if isinstance(section, dict) else None
        for paragraph in paragraphs if isinstance(paragraphs, list) else []:
            if isinstance(paragraph, str):
                count += word_count(paragraph)
    return count


def detail_problems(
    detail,
    from_key: str,
    to_key: str,
    *,
    language: str = "en",
    meta: QuranMeta | None = None,
    words: tuple[int, int] | None = None,
) -> list[str]:
    """Everything wrong with an in-depth summary (an empty list means it may be shown).

    ``words`` is the least and the most words it may hold. Left out, only
    the outer wall is checked (``DETAIL_WORDS_MOST``), which is what a
    stored summary is held to; the stage passes the band it asked for.
    """
    meta = meta or get_meta()
    if not isinstance(detail, dict):
        return ["the in-depth summary is not an object"]
    sections = detail.get("sections")
    problems = sections_problems(sections, from_key, to_key, meta)
    heading_most = DETAIL_HEADING_CHARS.get(language, DETAIL_HEADING_CHARS["en"])
    paragraph_most = DETAIL_PARAGRAPH_WORDS.get(language, DETAIL_PARAGRAPH_WORDS["en"])
    low, high = DETAIL_PARAGRAPHS
    for number, section in enumerate(sections if isinstance(sections, list) else [], start=1):
        if not isinstance(section, dict):
            continue
        heading = section.get("heading")
        bad = model_text_problem(heading, language)
        if bad:
            problems.append(f"section {number}'s heading: {bad}")
        elif len(heading.strip()) > heading_most:
            problems.append(
                f"section {number}'s heading is {over_by(len(heading.strip()), heading_most)}"
            )
        paragraphs = section.get("paragraphs")
        if not isinstance(paragraphs, list) or not low <= len(paragraphs) <= high:
            count = len(paragraphs) if isinstance(paragraphs, list) else 0
            problems.append(f"section {number} has {count} paragraphs; it must have {low} to {high}")
            continue
        for place, paragraph in enumerate(paragraphs, start=1):
            bad = model_text_problem(paragraph, language)
            if bad:
                problems.append(f"section {number}, paragraph {place}: {bad}")
            elif "\n" in paragraph.strip():
                problems.append(f"section {number}, paragraph {place} holds a line break; give each paragraph as its own item")
            elif word_count(paragraph) > paragraph_most:
                problems.append(
                    f"section {number}, paragraph {place} is "
                    f"{over_by(word_count(paragraph), paragraph_most, 'words')}"
                )
    total = detail_words(detail)
    least, most = words or (1, DETAIL_WORDS_MOST.get(language, DETAIL_WORDS_MOST["en"]))
    if total > most:
        problems.append(f"the paragraphs come to {over_by(total, most, 'words')}")
    elif total < least:
        problems.append(
            f"the paragraphs come to {total} words, {least - total} under the least of {least}"
        )
    return problems


def paragraph_id(from_key: str, to_key: str, paragraph: str) -> str:
    """A paragraph's id: ``para-<surah>-<ayah>-<8 hex>``.

    It names the first verse of the paragraph's section and ends with a
    short hash of the section's two verse keys and the paragraph's English
    words (spacing and letter case aside). So the same paragraph has the
    same id in every language, and a paragraph whose words change, even by
    one, gets another id: a line of data/hidden.txt can only ever hide the
    words that somebody read. Built the way a quiz question's id is
    (``quiz.quiz_id``).
    """
    words = " ".join(str(paragraph).split()).casefold()
    digest = hashlib.sha1(f"para|{from_key}|{to_key}|{words}".encode("utf-8")).hexdigest()[:8]
    return f"para-{str(from_key).replace(':', '-')}-{digest}"


def paragraph_ids(section: dict) -> list[str]:
    """The ids of a section's paragraphs, in order, from its English text."""
    return [
        paragraph_id(section["from_key"], section["to_key"], paragraph) for paragraph in section["paragraphs"]
    ]


def paragraph_ids_problems(detail, *, language: str = "en") -> list[str]:
    """What is wrong with the paragraph ids of a stored in-depth summary (an empty list when they are sound).

    Every section holds ``paragraph_ids``, a list beside ``paragraphs``:
    one id for each paragraph, each of the agreed form and naming the
    section's first verse, no id twice in the summary. In English, the
    language the ids are built from, each must be exactly the id of the
    paragraph beside it: a paragraph that was changed by hand, or an id
    carried over from other words, is refused. In another language the
    paragraphs are translations, so the ids can only be held to their form
    here; ``scripts/check_bundles.py`` compares them with the English
    bundle of the same range.
    """
    sections = detail.get("sections") if isinstance(detail, dict) else None
    problems: list[str] = []
    seen: set[str] = set()
    for number, section in enumerate(sections if isinstance(sections, list) else [], start=1):
        if not isinstance(section, dict):
            continue
        paragraphs, ids = section.get("paragraphs"), section.get("paragraph_ids")
        if not isinstance(paragraphs, list):
            continue  # reported by detail_problems
        if not isinstance(ids, list) or len(ids) != len(paragraphs):
            count = len(ids) if isinstance(ids, list) else 0
            problems.append(
                f"section {number} has {count} paragraph ids for {len(paragraphs)} paragraphs; "
                "every paragraph has an id that code builds from its English words"
            )
            continue
        start = str(section.get("from_key")).replace(":", "-")
        for place, (paragraph, own_id) in enumerate(zip(paragraphs, ids), start=1):
            where = f"section {number}, paragraph {place}"
            match = PARAGRAPH_ID.match(own_id) if isinstance(own_id, str) else None
            if not match or f"{match.group(1)}-{match.group(2)}" != start:
                problems.append(f"{where}: its id is not of the form para-{start}-<8 hex>")
            elif own_id in seen:
                problems.append(f"{where}: its id {own_id} stands twice in the summary")
            elif language == "en" and isinstance(paragraph, str) and own_id != paragraph_id(
                section.get("from_key"), section.get("to_key"), paragraph
            ):
                problems.append(f"{where}: its id {own_id} was not built from these words")
            if isinstance(own_id, str):
                seen.add(own_id)
    return problems


def same_option(text: str) -> str:
    """An answer option as it is compared with another: letters and digits only, in one case."""
    return re.sub(r"[\W_]+", " ", unicodedata.normalize("NFKC", str(text)).casefold()).strip()


def question_problems(
    question, from_key: str, to_key: str, *, language: str = "en", meta: QuranMeta | None = None
) -> list[str]:
    """Everything wrong with one quiz question (an empty list means it may be asked).

    Checked here, not taken on the model's word: the keys are a verse or a
    run of at most three verses inside the range; there are exactly three
    options, all different; ``answer`` is 1, 2 or 3; every string is the
    model's own plain words within its length (``model_text_problem``).
    """
    meta = meta or get_meta()
    if not isinstance(question, dict):
        return ["it is not an object"]
    problems: list[str] = []
    start, end = question.get("from_key"), question.get("to_key")
    bad = key_problem(start, from_key, to_key, meta) or key_problem(end, from_key, to_key, meta)
    if bad:
        problems.append(bad)
    else:
        run = meta.index(meta.normalize(end)) - meta.index(meta.normalize(start)) + 1
        if run < 1:
            problems.append(f"it ends at {end}, before it starts at {start}")
        elif run > QUIZ_RUN_VERSES:
            problems.append(
                f"it cites {run} verses ({start} to {end}); cite one verse or a run of at most "
                f"{QUIZ_RUN_VERSES}"
            )

    limits = QUIZ_CHARS.get(language, QUIZ_CHARS["en"])
    for name in ("question", "explain"):
        text = question.get(name)
        bad = model_text_problem(text, language)
        if bad:
            problems.append(f"its {name}: {bad}")
        elif len(text.strip()) > limits[name]:
            problems.append(f"its {name} is {over_by(len(text.strip()), limits[name])}")
    if language == "en" and isinstance(question.get("question"), str):
        if question["question"].strip() and not question["question"].strip().endswith("?"):
            problems.append("its question does not end with a question mark")
        if _SECOND_QUESTION.search(question["question"]):
            problems.append("its question asks two things; ask one")
    if language == "en" and isinstance(question.get("explain"), str):
        if _SECOND_SENTENCE.search(question["explain"].strip()):
            problems.append("its explain is more than one sentence")

    options = question.get("options")
    if not isinstance(options, list) or len(options) != QUIZ_OPTIONS:
        count = len(options) if isinstance(options, list) else 0
        problems.append(f"it has {count} options; it must have exactly {QUIZ_OPTIONS}")
    else:
        for place, option in enumerate(options, start=1):
            bad = model_text_problem(option, language)
            if bad:
                problems.append(f"option {place}: {bad}")
            elif len(option.strip()) > limits["option"]:
                problems.append(f"option {place} is {over_by(len(option.strip()), limits['option'])}")
            elif _ABOUT_OTHER_OPTIONS.search(option):
                problems.append(f"option {place} speaks of the other options; each must stand alone")
        plain = [same_option(option) for option in options if isinstance(option, str)]
        if len(set(plain)) != len(plain) or "" in plain:
            problems.append("two of its options are the same")
    answer = question.get("answer")
    # A whole number and nothing else: 2.0 and True equal a number here, and the
    # page, which asks for an int, would then show no quiz at all.
    if type(answer) is not int or answer not in (1, 2, 3):
        problems.append(f"its answer is {answer!r}; it must be 1, 2 or 3")
    return problems


def quiz_problems(
    quiz, from_key: str, to_key: str, *, language: str = "en", meta: QuranMeta | None = None
) -> list[str]:
    """Everything wrong with a stored quiz (an empty list means it may be shown).

    Each question passes ``question_problems``. Together: 3 to 5 of them, in
    recitation order, each on its own verse or run; every ``id`` has the
    form code gives it, names its question's first verse and is used once;
    and the right answers do not all sit in the same place.
    """
    meta = meta or get_meta()
    if not isinstance(quiz, list):
        return ["the quiz is not a list"]
    problems: list[str] = []
    low, high = QUIZ_QUESTIONS
    if not low <= len(quiz) <= high:
        problems.append(f"there are {len(quiz)} questions; there must be {low} to {high}")
    ids: set[str] = set()
    last_end = None
    for number, question in enumerate(quiz, start=1):
        bad = question_problems(question, from_key, to_key, language=language, meta=meta)
        problems += [f"question {number}: {problem}" for problem in bad]
        if not isinstance(question, dict):
            continue
        quiz_id = question.get("id")
        match = QUIZ_ID.match(quiz_id) if isinstance(quiz_id, str) else None
        if match is None:
            problems.append(f"question {number}: its id {quiz_id!r} is not of the form quiz-<surah>-<ayah>-<8 hex>")
        elif quiz_id in ids:
            problems.append(f"question {number}: its id is used twice")
        ids.add(quiz_id if isinstance(quiz_id, str) else "")
        if bad:
            continue
        start, end = meta.normalize(question["from_key"]), meta.normalize(question["to_key"])
        if match is not None and f"{match.group(1)}:{match.group(2)}" != start:
            problems.append(f"question {number}: its id does not name its first verse, {start}")
        if last_end is not None and meta.index(start) <= last_end:
            problems.append(
                f"question {number} is out of order or shares a verse with the question before it"
            )
        last_end = meta.index(end)
    answers = {q.get("answer") for q in quiz if isinstance(q, dict)}
    if len(quiz) > 1 and len(answers) == 1:
        problems.append("the right answers are all in the same place")
    return problems


# --------------------------------------------------------------------------
# The finished content

_QUOTE_PROPERTIES = {
    "id": {"type": "string", "minLength": 1},
    "passage_id": {"type": "string", "minLength": 1},
    "sentences": {"type": "array", "minItems": 1, "items": {"type": "integer", "minimum": 1}},
    "quote_translation": {"type": "string", "minLength": 1},
}
_QUOTE_REQUIRED = ["id", "passage_id", "sentences", "quote_translation"]
# The digits 0 to 9 only: "\d" also matches the digits of other scripts.
_KEY = {"type": "string", "pattern": r"^[0-9]{1,3}:[0-9]{1,3}$"}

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
        "detail": {
            "type": ["object", "null"],
            "required": ["sections"],
            "properties": {
                "sections": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["from_key", "to_key", "heading", "paragraphs"],
                        "properties": {
                            "from_key": _KEY,
                            "to_key": _KEY,
                            "heading": {"type": "string", "minLength": 1},
                            "paragraphs": {
                                "type": "array",
                                "items": {"type": "string", "minLength": 1},
                            },
                            # One id for each paragraph, in the same order (``paragraph_ids_problems``).
                            "paragraph_ids": {
                                "type": "array",
                                "items": {"type": "string", "minLength": 1},
                            },
                        },
                    },
                },
            },
        },
        "quiz": {
            "type": ["array", "null"],
            "items": {
                "type": "object",
                "required": ["id", "question", "options", "answer", "from_key", "to_key", "explain"],
                "properties": {
                    "id": {"type": "string", "minLength": 1},
                    "question": {"type": "string", "minLength": 1},
                    "options": {"type": "array", "items": {"type": "string", "minLength": 1}},
                    "answer": {"type": "integer"},
                    "from_key": _KEY,
                    "to_key": _KEY,
                    "explain": {"type": "string", "minLength": 1},
                },
            },
        },
        "report": {"type": "object"},
    },
}


def content_schema(language: str = "en") -> dict:
    """``CONTENT_SCHEMA`` as it applies to a language.

    In a language of ``QUOTES_AS_WRITTEN`` a quote has no ``quote_translation``
    (``content_problems`` refuses one that has it); everything else is the same.
    """
    if language not in QUOTES_AS_WRITTEN:
        return CONTENT_SCHEMA
    return _AS_WRITTEN_SCHEMA


def _without_translation(schema):
    """A copy of a schema in which no quote requires ``quote_translation``."""
    if isinstance(schema, list):
        return [_without_translation(item) for item in schema if item != "quote_translation"]
    if not isinstance(schema, dict):
        return schema
    copied = {}
    for name, value in schema.items():
        if name == "dependentRequired":
            value = {k: v for k, v in value.items() if k != "quote_translation"}
        copied[name] = _without_translation(value)
    return copied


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
    Urdu is written in the same script, so there the model's own strings
    must not carry the signs of Quran text (see ``written_like_quran_text``)
    and a quote's translation is held to ``arabic_not_copied``'s Urdu rule.
    The in-depth summary and the quiz are optional; when a primer has one,
    it is checked whole (``part_problems``).
    """
    import jsonschema

    meta = meta or get_meta()
    errors = sorted(
        jsonschema.Draft202012Validator(content_schema(language)).iter_errors(content),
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
        if language in QUOTES_AS_WRITTEN:
            # The quote is shown as the book writes it: nothing of the model's goes with it.
            if "quote_translation" in quote:
                problems.append(f"{kind} {quote['id']}: a {language} primer carries no translation of a quote")
            continue
        text = quotes.slice_quote(sentences, quote["sentences"]).text
        for problem in arabic_not_copied(quote["quote_translation"], text, language):
            problems.append(f"{kind} {quote['id']}: {problem}")

    strings = [("summary", content["summary"])]
    for number, theme in enumerate(content["themes"], start=1):
        strings.append((f"theme {number}", f"{theme['title']} {theme['gist']}"))
    strings += [("listen_for", item["why"]) for item in content["listen_for"]]
    if content.get("word"):
        strings.append(("word", content["word"]["why"]))
    for where, text in strings:
        if language in ARABIC_SCRIPT_LANGUAGES:
            # Urdu shares the script, so the signs of Quran text are looked for instead.
            if written_like_quran_text(text):
                problems.append(f"{where}: model-written text is written the way Quran text is")
        elif arabic.has_arabic(text):
            problems.append(f"{where}: model-written text contains Arabic")
    problems += part_problems(content, language=language, meta=meta)
    return problems


#: The optional parts added on 10 Dec 2026, by the name each has in the content.
OPTIONAL_PARTS = ("detail", "quiz")


def part_problems(
    content: dict,
    names: tuple[str, ...] = OPTIONAL_PARTS,
    *,
    language: str = "en",
    meta: QuranMeta | None = None,
) -> list[str]:
    """Problems in the in-depth summary and the quiz of a primer, when it has them.

    Both parts are optional: a primer without them has nothing to check
    here. One that has them must hold them whole and sound.
    """
    from_key, to_key = content["range"]["from"], content["range"]["to"]
    judges = {"detail": detail_problems, "quiz": quiz_problems}
    problems: list[str] = []
    for name in names:
        if content.get(name) is None:
            continue
        found = judges[name](content[name], from_key, to_key, language=language, meta=meta)
        if name == "detail":
            # A stored summary carries the ids of its paragraphs (the stage's
            # own checks run before they are made, so they are held here).
            found = found + paragraph_ids_problems(content[name], language=language)
        problems += [f"{name}: {problem}" for problem in found]
    return problems


# --------------------------------------------------------------------------
# Pinned sources only

#: What each kind of quote (as ``iter_quotes`` names them) is called in a message.
QUOTE_KINDS = {
    "lesson": "lesson",
    "deeper": "theme quote",
    "word": "dictionary entry",
    "occasion": "report on why a verse was revealed",
}


def pinned_books(sources: Sources | None = None) -> dict[str, frozenset[str]]:
    """The Qaf books each kind of quote may come from, as data/sources.json names them.

    The lesson and the themes' quotes come from the pinned tafsir books, the
    word's entry from the pinned dictionary, a report on why a verse was
    revealed from the pinned book of occasions. A kind with no pinned book
    gets an empty set: nothing may be quoted for it.
    """
    sources = sources or get_sources()
    tafsir = frozenset(a.book_id for a in sources.tafsir_authors if a.book_id)

    def one(author) -> frozenset[str]:
        return frozenset({author.book_id}) if author is not None and author.book_id else frozenset()

    return {
        "lesson": tafsir,
        "deeper": tafsir,
        "word": one(sources.dictionary_author),
        "occasion": one(sources.occasions_author),
    }


def book_problems(
    content: dict,
    passage_books: dict[str, str],
    pinned: dict[str, frozenset[str]] | None = None,
) -> list[str]:
    """Quotes whose passage is not from a book pinned for that kind of quote.

    "Pinned sources only" is a content rule, so code checks it and does not
    lean on the search filter alone: before a primer is saved, and again
    before a pre-generated one is loaded. ``passage_books`` maps each stored
    passage id to its book id. A passage that is not stored at all is
    ``content_problems``'s to report, and is passed over here. An empty
    list means every quote is from a pinned book.
    """
    pinned = pinned if pinned is not None else pinned_books()
    problems: list[str] = []
    for kind, quote, _ in iter_quotes(content):
        book = passage_books.get(quote["passage_id"])
        if book is None:
            continue
        if not book or book not in pinned.get(kind, frozenset()):
            problems.append(
                f"{kind} {quote.get('id')}: its passage is from book {book or '(none)'}, which is "
                f"not a pinned book for a {QUOTE_KINDS.get(kind, kind)}"
            )
    return problems


def written_like_quran_text(text: str) -> bool:
    """True when Urdu prose holds ornate brackets or a word with its vowel marks.

    The summary, the themes and each "why" are the model's own words. In
    Urdu they may not carry what marks Quran text on a page.
    """
    return arabic.has_ornate_bracket(text) or arabic.vocalised_words(text) > 0


_AS_WRITTEN_SCHEMA = _without_translation(CONTENT_SCHEMA)
