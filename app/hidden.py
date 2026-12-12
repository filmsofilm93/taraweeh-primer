"""The things Qasim or the coordinator has marked as not to be shown.

``data/hidden.txt`` holds one id per line; blank lines and everything after
a "#" are ignored. It is read the way ``data/approved.txt`` is
(``app/approvals.py``), once, when the app starts. The two lists work in
opposite directions: a quote that needs approval stays hidden until its id
is in the approved list, while everything named below is shown until its id
is in this one. Where both lists name the same id, hidden wins.

Nine kinds of id can stand here, and ``python scripts/check_bundles.py
--parts`` prints all of them:

- a quiz question: ``quiz-<surah>-<ayah>-<8 hex>``;
- one paragraph of a night's in-depth summary: ``para-<surah>-<ayah>-<8 hex>``
  (the first verse of the paragraph's section, then a short hash of the
  section's verses and the paragraph's English words:
  ``app.pipeline.checks.paragraph_id``);
- a night's whole in-depth summary: ``detail-<surah>-<ayah>-<surah>-<ayah>``,
  the first and the last verse of the range it was written for
  (``detail_id``);
- a night's lesson: ``lesson-<surah>-<ayah>-<8 hex>``, the id stored with it
  (the lesson's verse, then a short hash of the book passage and the
  sentences chosen from it: ``app.pipeline.quoting.quote_id``);
- one quote "From the scholars": ``deeper-<surah>-<ayah>-<surah>-<ayah>-<8
  hex>``, the id stored with it (its theme's verses, then the same kind of
  hash);
- one verse's place on the du'a list: ``dua-<surah>-<ayah>`` (``dua_id``).
  Nothing is stored for it: the id is built from the verse key;
- one sentence of a night's short summary (the two paragraphs on the
  Summary card): ``brief-<first surah>-<ayah>-<last surah>-<ayah>-<8 hex>``,
  the night's range, then a short hash of the range and the sentence's own
  words (``brief_id``);
- one theme's gist (the line under its title): ``gist-<first surah>-<ayah>-
  <last surah>-<ayah>-<8 hex>``, the theme's verses, then a short hash of
  them and the gist's own words (``gist_id``);
- the one line under the word of the night that says why the word matters
  tonight: ``why-<surah>-<ayah>-<word position>-<8 hex>``, the word's verse
  and place in it, then a short hash of them and the line's own words
  (``why_id``).

A seventh use needs no new kind: the id of a report on why a verse was
revealed (``occasion-...``) or of the dictionary quote under the word of
the night (``word-...``) may stand here too. Such a quote is shown only
once its id is in ``data/approved.txt``; a line here keeps it hidden even
then (``is_hidden`` is asked beside ``approvals.is_approved``).

An id of the first six kinds is the same in the English, the Urdu and the
Arabic primer, so one line hides the thing in all three. The last three
kinds are **per language**: nothing is stored for a sentence of the short
summary, for a gist or for the word's line, so its id is built from the
words as they stand in that language, and the English, the Urdu and the
Arabic wording each have an id of their own. A fault in one language is
hidden there alone; hiding it in every language takes a line for each.

A line for one language only (``language_of``)
----------------------------------------------
A line may begin with a language code and a colon, then an id of any of
the kinds above: ``ar:para-2-1-1a2b3c4d``. Such a line hides that thing on
the pages of that language only, and every other language still shows it.
It is how a fault in the Arabic wording of a quiz question or of a
paragraph (whose ids are shared with the English and the Urdu) is hidden
without taking the English and the Urdu text away. The codes are those of
``versions.LANGUAGES`` (``en``, ``ur``, ``ar``); a line with any other
prefix hides nothing, and ``scripts/check_bundles.py`` lists it. A line
without a prefix hides in every language, exactly as before.

The page code says which language it is building for with
``with hidden.scoped(language):``. Inside it, ``is_hidden`` and every
``shown_...`` and ``hidden_...`` helper below honour that language's lines
as well as the plain ones; outside any scope they honour the plain lines
alone. ``hidden_ids()`` still returns the lines as listed, prefixes and all.

The rule for a quiz (``shown_questions``)
-----------------------------------------
1. A question whose id is listed never reaches a page: not the quiz sheet,
   not the count on the last card, not the quiz's own key.
2. When the list takes a question out of a night's quiz and fewer than
   three are left (``QUIZ_LEAST``), the quiz is not offered at all that
   night. Three is the least the pipeline itself will keep
   (``checks.QUIZ_QUESTIONS``): a night with fewer than three sound
   questions has no quiz.
3. A quiz that none of the listed ids touches is left exactly as it is.

The rule for an in-depth summary (``shown_detail``)
---------------------------------------------------
Until 11 Dec 2026 a summary could only be hidden whole, and one wrong
sentence cost a night its summary. Now a reader who finds a wrong sentence
hides the paragraph it stands in:

1. A paragraph whose id is listed is not shown, in any language (an
   ``ar:`` line: in Arabic only). Its id is built from its English words, so the line hides exactly the words that
   were read: a paragraph that is written again has another id and is shown
   until somebody reads it and lists it.
2. A section left with no paragraph is not shown, heading and all. The page
   numbers its parts from what is shown ("Part 2 of 5"), and each part still
   says which verses it covers, so a reader can see that a stretch of the
   night is not told.
3. When too little is left the summary is not offered at all: fewer than
   three sections (``DETAIL_LEAST_SECTIONS``, the fewest a summary is ever
   written with), or fewer than two thirds of its paragraphs
   (``DETAIL_LEAST_SHARE``). What is left then is a few remarks, not "what
   was recited tonight".
4. A ``detail-...`` line still hides the whole summary of that range, in
   every language (an ``ar:detail-...`` line: in Arabic only). That id names the range and not the wording, so a
   summary written again for the same range stays hidden until the line is
   taken out: someone reads the new one first.
5. A summary that no listed id touches is left exactly as it is.

A hidden paragraph may leave the next one starting in mid-thought ("They
are told ..."). Code does not judge that here (it could not in Urdu):
whoever hides a paragraph reads the one after it, and hides that too when
it leans on the hidden one.

The rule for the lesson (``shown_lesson``)
------------------------------------------
A night has one lesson: a few sentences of a named book on one verse, with
the app's translation. When its id is listed the night has no lesson, in
every language, exactly as a night whose lesson could not be made: no
lesson card, nothing of it on the large-print sheet or the imam's prep
sheet, no "Read on in Arabic" sheet for it. The id ends in a hash of the
passage and the sentences chosen, so a lesson that is made again from
other sentences has another id and is shown until somebody reads it.

The rule for a quote "From the scholars" (``shown_quotes``)
-----------------------------------------------------------
A theme carries up to two quotes. A quote whose id is listed is not shown,
in any language; the theme shows the quotes that are left, and a theme
left with none shows none (on the reader's page it then has no "From the
scholars" button; the prep sheet says it has no quote). A hidden quote has
no "Read on in Arabic" sheet either: it is taken out before anything is
built from it.

The rule for the du'a list (``shown_duas``)
-------------------------------------------
The du'a stage stores verse keys; the pages show each verse from the stored
Quran with the named translation. A verse whose ``dua-<surah>-<ayah>`` id
is listed is taken off the list, on every night and on every mosque's own
range that holds it. The list, its count and "and N more" are made from
what is left, and a night with none left has no du'a list, exactly as a
night for which none was found. Only the verse's place on the du'a list
goes: the same verse as a listen-for verse, behind a quiz answer or in the
summary's fold-out stays where it is. The pages show verses of the list
that follow one another in one surah as one du'a (``app/viewmodel.py``); a
hidden verse in the middle of such a run leaves two.

The rule for the short summary (``shown_brief``)
------------------------------------------------
The short summary is stored as one string: two paragraphs with a blank line
between them (``brief_paragraphs``). A paragraph is read as sentences
(``brief_sentences``), and each sentence has its id (``brief_id``).

1. A sentence whose id is listed is left out of its paragraph, on every
   page that shows the summary: the Summary card and the large-print sheet
   (whose length is planned from what is shown). The sentences that are
   left are joined by one space, in their order.
2. A paragraph with no sentence left is not shown.
3. A summary with nothing left gives no Summary card and no "In brief" on
   the large-print sheet, exactly as a primer stored without a summary.
   There is no floor short of that: a line hides the one sentence it names
   and nothing else, so what is shown never shrinks by more than was
   asked. The way in to the in-depth summary stands on the Summary card,
   so a language whose every sentence is hidden loses that way in too.
4. A summary that no listed id touches is left exactly as it is stored: the
   very same paragraphs, not split and joined again.
5. The id is built from the sentence's own words, so it names the words in
   one language only, and a summary that is written again has other ids:
   it is shown until somebody reads it.

Code does not judge whether the next sentence leans on a hidden one ("It
then ...", "They ..."): whoever hides a sentence reads the one after it,
in that language, and hides that too when it cannot stand alone.

The rule for a theme's gist (``shown_gist``)
--------------------------------------------
A theme whose gist is listed keeps its title, its verses and its quotes
"From the scholars" and shows no gist line, on the Themes card, the
large-print sheet and the imam's prep sheet. Like a sentence of the short
summary, the id names the words in one language.

The rule for the word of the night's line (``shown_why``)
----------------------------------------------------------
The word of the night is read from the stored word data (the Arabic word,
its sound in Latin letters and its short meaning); the model wrote only the
one line under it. A night whose line is listed keeps the word, its meaning
and its verse, and shows no line. The dictionary quote under the word is a
quote of its own (``word-...``), hidden until approved. Like a gist, the id
names the words in one language. The words of nights 4 to 30 were added on
12 Dec 2026 (``scripts/add_word.py``), after the nights were read, and these
lines were the first to need hiding.

Nothing is changed in a stored primer or in a bundle: the list only decides
what is shown. Taking a line out of the file shows the thing again the next
time the app starts.
"""

from __future__ import annotations

import hashlib
import re
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from typing import Iterator

from .config import DATA_DIR

HIDDEN_FILE = DATA_DIR / "hidden.txt"

#: The fewest questions a quiz may be left with by this list and still be offered.
QUIZ_LEAST = 3

#: The language of the page being built (``scoped``); None outside any scope.
_LANGUAGE: ContextVar[str | None] = ContextVar("hidden_language", default=None)


@lru_cache(maxsize=1)
def hidden_ids() -> frozenset[str]:
    """Every line of the list as it stands, a language prefix included (``ar:quiz-...``)."""
    if not HIDDEN_FILE.exists():
        return frozenset()
    lines = HIDDEN_FILE.read_text(encoding="utf-8").splitlines()
    return frozenset(
        line.split("#", 1)[0].strip() for line in lines if line.split("#", 1)[0].strip()
    )


def language_of(line: str) -> tuple[str | None, str]:
    """A listed line split into ``(language, id)``: ``("ar", "quiz-2-5-...")``, or ``(None, id)`` without a prefix.

    No id of any kind holds a colon (a verse key's colon is written "-"), so
    whatever stands before the first colon is the prefix. It is returned as
    written, known language or not: ``scripts/check_bundles.py`` names a
    prefix that is not in ``versions.LANGUAGES``.
    """
    text = str(line).strip()
    if ":" not in text:
        return None, text
    prefix, own_id = text.split(":", 1)
    return prefix.strip(), own_id.strip()


@lru_cache(maxsize=32)
def _lines_for(listed: frozenset[str], language: str | None) -> dict[str, str]:
    """The ids the list hides on a page in ``language`` (None: in no scope), each with the line that names it.

    A plain line wins over a prefixed one for the same id.
    """
    found: dict[str, str] = {}
    for line in sorted(listed):
        prefix, own_id = language_of(line)
        if not own_id:
            continue
        if prefix is None:
            found[own_id] = own_id
        elif language is not None and prefix == language:
            found.setdefault(own_id, f"{prefix}:{own_id}")
    return found


def _listed() -> dict[str, str]:
    """What is hidden here: the plain lines, and the lines of the scope's language (``scoped``)."""
    return _lines_for(hidden_ids(), _LANGUAGE.get())


@contextmanager
def scoped(language: str | None) -> Iterator[None]:
    """Decide what is hidden for a page in ``language``: its own ``<language>:`` lines count too.

    The scope ends with the ``with`` block, an error included, and scopes
    may be nested (the inner one wins until it ends).
    """
    token = _LANGUAGE.set(language or None)
    try:
        yield
    finally:
        _LANGUAGE.reset(token)


def current_language() -> str | None:
    """The language of the scope this runs in (``scoped``), or None outside any."""
    return _LANGUAGE.get()


def is_hidden(item_id: str | None) -> bool:
    """Whether this id is hidden here: listed plain, or listed for the scope's language.

    Something that is not an id (None, "", a number) never is.
    """
    if not isinstance(item_id, str):
        return False
    item_id = item_id.strip()
    return bool(item_id) and item_id in _listed()


def hidden_by(item_id: str | None) -> str | None:
    """The line that hides this id here, as it would be written (``para-...`` or ``ar:para-...``), or None."""
    if not isinstance(item_id, str) or not item_id.strip():
        return None
    return _listed().get(item_id.strip())


def reset_hidden() -> None:
    hidden_ids.cache_clear()
    _lines_for.cache_clear()


def shown_questions(questions: list[dict] | None) -> list[dict] | None:
    """A quiz's questions (each a dict with an ``"id"``) as the hide list leaves them.

    The same list when none of them is hidden. Otherwise the ones that are
    not hidden, in their order, or None when fewer than ``QUIZ_LEAST`` are
    left: then the quiz is not offered.
    """
    if not questions:
        return questions
    left = [question for question in questions if not is_hidden(question.get("id"))]
    if len(left) == len(questions):
        return questions
    return left if len(left) >= QUIZ_LEAST else None


def detail_id(from_key: str, to_key: str) -> str:
    """The id of the in-depth summary written for a range: ``detail-6-111-7-87`` for 6:111 to 7:87."""
    return "detail-" + "-".join(str(key).strip().replace(":", "-") for key in (from_key, to_key))


#: The fewest sections an in-depth summary may be left with by this list and still be offered.
DETAIL_LEAST_SECTIONS = 3
#: The least share of its paragraphs that must be left: two thirds.
DETAIL_LEAST_SHARE = (2, 3)


def shown_detail(sections: list[dict] | None, from_key: str, to_key: str) -> list[dict] | None:
    """A range's in-depth summary as the hide list leaves it.

    ``sections`` are dicts with ``"paragraphs"`` and, beside them,
    ``"paragraph_ids"`` (one id for each paragraph; a section without
    them cannot lose a paragraph). Returned: the same list when no listed
    id touches it; None when the range's own ``detail-...`` id is listed;
    otherwise the sections with the listed paragraphs taken out, a
    section left empty taken out with them, or None when too little is
    left (``DETAIL_LEAST_SECTIONS``, ``DETAIL_LEAST_SHARE``).
    """
    if not sections:
        return sections
    if is_hidden(detail_id(from_key, to_key)):
        return None
    listed = _listed()
    left: list[dict] = []
    total = kept_count = 0
    touched = False
    for section in sections:
        paragraphs = tuple(section.get("paragraphs") or ())
        ids = tuple(section.get("paragraph_ids") or ())
        total += len(paragraphs)
        if len(ids) != len(paragraphs) or not any(own_id in listed for own_id in ids):
            left.append(section)
            kept_count += len(paragraphs)
            continue
        touched = True
        kept = [(paragraph, own_id) for paragraph, own_id in zip(paragraphs, ids) if own_id not in listed]
        kept_count += len(kept)
        if kept:
            left.append(
                {
                    **section,
                    "paragraphs": tuple(paragraph for paragraph, _ in kept),
                    "paragraph_ids": tuple(own_id for _, own_id in kept),
                }
            )
    if not touched:
        return sections
    least, of = DETAIL_LEAST_SHARE
    if len(left) < DETAIL_LEAST_SECTIONS or kept_count * of < total * least:
        return None
    return left


def hidden_paragraphs(sections: list[dict] | None) -> list[str]:
    """The ids of a summary's paragraphs that the hide list names, in reading order."""
    listed = _listed()
    return [
        own_id
        for section in sections or []
        for own_id in section.get("paragraph_ids") or ()
        if own_id in listed
    ]


# -- the lesson, the scholars' quotes and the du'a list ----------------------------


def shown_lesson(lesson: dict | None) -> dict | None:
    """A night's lesson as stored (a dict with an ``"id"``), or None when the hide list names it.

    None is also what a primer without a lesson gives, so a page treats a
    hidden lesson exactly as a night whose lesson could not be made.
    """
    if not isinstance(lesson, dict) or not lesson:
        return None
    return None if is_hidden(lesson.get("id")) else lesson


def shown_quotes(quotes: list | None) -> list:
    """A theme's quotes "From the scholars" (dicts with an ``"id"``) that the hide list does not name.

    In their order. The same list when none of them is hidden; an empty
    one when every quote is hidden, or when there were none.
    """
    if not isinstance(quotes, list) or not quotes:
        return []
    left = [quote for quote in quotes if not (isinstance(quote, dict) and is_hidden(quote.get("id")))]
    return quotes if len(left) == len(quotes) else left


def dua_id(verse_key: str) -> str:
    """The id of a verse's place on the du'a list: ``dua-20-45`` for 20:45."""
    return "dua-" + str(verse_key).strip().replace(":", "-")


def shown_duas(verse_keys: list | None) -> list:
    """A du'a list's verse keys that the hide list does not name, in their order.

    The same list when none of them is hidden. A key is matched as it is
    written, so a caller evens it out first (``QuranMeta.normalize``).
    """
    if not isinstance(verse_keys, list) or not verse_keys:
        return []
    left = [key for key in verse_keys if not (isinstance(key, str) and is_hidden(dua_id(key)))]
    return verse_keys if len(left) == len(verse_keys) else left


# -- the short summary and the themes' gists (an id for each language) ------------
#
# Nothing is stored for a sentence of the short summary or for a gist, and no
# bundle may be changed to give them ids. So an id is built here, from the
# range and the words themselves, the way a paragraph's is
# (``pipeline.checks.paragraph_id``): spacing and letter case aside, a
# changed word gives another id.

_BLANK_LINE = re.compile(r"\n\s*\n")

#: Where a sentence ends: a full stop, an exclamation mark or a question
#: mark (the Latin ones, the Urdu full stop U+06D4, the Arabic question
#: mark U+061F), with any closing bracket or quotation mark after it, when
#: white space follows and the next word does not begin with a small Latin
#: letter ("e.g. the" is not two sentences). The repository's two other
#: splitters do not serve: ``pipeline.detail.sentences`` needs a capital
#: letter after the stop, which Urdu does not have, and
#: ``quotes.split_sentences`` is made for Arabic book passages (it does not
#: know the Urdu full stop and joins short pieces) and must not change,
#: because stored quotes are sentence numbers into what it returns. On the
#: English summaries shipped on 11 Dec 2026 this one and
#: ``pipeline.detail.sentences`` return the same sentences (a test holds
#: them to that).
#:
#: Changing this pattern changes what a sentence is, and so the ids: every
#: ``brief-`` line of data/hidden.txt would have to be made again.
_SENTENCE_END = re.compile("[.!?\u06d4\u061f]+[\"'\u201d\u2019\u00bb)\\]]*(?=\\s+(?![a-z\\s]))")


def _range_words(from_key: str, to_key: str) -> tuple[str, str]:
    return str(from_key).strip(), str(to_key).strip()


def _own_words_id(kind: str, from_key: str, to_key: str, text: str) -> str:
    """``<kind>-<surah>-<ayah>-<surah>-<ayah>-<8 hex>`` for a range and the words said about it."""
    first, last = _range_words(from_key, to_key)
    words = " ".join(str(text).split()).casefold()
    digest = hashlib.sha1(f"{kind}|{first}|{last}|{words}".encode("utf-8")).hexdigest()[:8]
    return f"{kind}-{first.replace(':', '-')}-{last.replace(':', '-')}-{digest}"


def brief_paragraphs(summary: str | None) -> tuple[str, ...]:
    """A stored short summary as the paragraphs a page shows: split at the blank line."""
    if not isinstance(summary, str):
        return ()
    return tuple(part.strip() for part in _BLANK_LINE.split(summary.strip()) if part.strip())


def brief_sentences(paragraph: str) -> list[str]:
    """The sentences of one paragraph of a short summary, in order: what ``brief_id`` is built from.

    English and Urdu alike. Each sentence keeps its own closing mark; the
    white space between two sentences belongs to neither.
    """
    text = paragraph if isinstance(paragraph, str) else ""
    sentences: list[str] = []
    last = 0
    for match in _SENTENCE_END.finditer(text):
        sentences.append(text[last : match.end()])
        last = match.end()
    sentences.append(text[last:])
    return [sentence.strip() for sentence in sentences if sentence.strip()]


def brief_id(from_key: str, to_key: str, sentence: str) -> str:
    """The id of one sentence of a night's short summary: ``brief-23-1-25-20-<8 hex>`` for 23:1 to 25:20.

    ``from_key`` and ``to_key`` are the night's first and last verse, evened
    out by the caller (``QuranMeta.normalize``). The hash is of the range
    and the sentence's own words, so the English sentence and its Urdu
    translation have different ids.
    """
    return _own_words_id("brief", from_key, to_key, sentence)


def gist_id(from_key: str, to_key: str, gist: str) -> str:
    """The id of one theme's gist: ``gist-30-1-30-60-<8 hex>`` for the theme on 30:1 to 30:60.

    ``from_key`` and ``to_key`` are the theme's own first and last verse.
    Built like ``brief_id``, so it too names the words in one language.
    """
    return _own_words_id("gist", from_key, to_key, gist)


def shown_brief(paragraphs, from_key: str, to_key: str):
    """A night's short summary (its paragraphs, in order) as the hide list leaves it.

    The same object when no listed id names one of its sentences.
    Otherwise a tuple: each paragraph without its listed sentences (the
    rest joined by one space; an untouched paragraph as it was), and a
    paragraph left with no sentence left out. An empty tuple when nothing
    is left: the night then has no short summary.
    """
    if not paragraphs:
        return paragraphs
    listed = _listed()
    left: list[str] = []
    touched = False
    for paragraph in paragraphs:
        sentences = brief_sentences(paragraph)
        kept = [sentence for sentence in sentences if brief_id(from_key, to_key, sentence) not in listed]
        if len(kept) == len(sentences):
            left.append(paragraph)
            continue
        touched = True
        if kept:
            left.append(" ".join(kept))
    return tuple(left) if touched else paragraphs


def hidden_brief(paragraphs, from_key: str, to_key: str) -> list[str]:
    """The ids of a short summary's sentences that the hide list names, in reading order."""
    listed = _listed()
    ids = [
        brief_id(from_key, to_key, sentence)
        for paragraph in paragraphs or ()
        for sentence in brief_sentences(paragraph)
    ]
    return [own_id for own_id in ids if own_id in listed]


def shown_gist(gist: str, from_key: str, to_key: str) -> str:
    """A theme's gist, or "" when the hide list names it (a theme without a gist shows no gist line)."""
    if not isinstance(gist, str) or not gist.strip():
        return ""
    return "" if is_hidden(gist_id(from_key, to_key, gist)) else gist


def why_id(verse_key: str, position, why: str) -> str:
    """The id of the word of the night's one line: ``why-7-56-9-<8 hex>`` for word 9 of 7:56.

    ``verse_key`` is evened out by the caller (``QuranMeta.normalize``). The
    hash is of the verse, the word's place and the line's own words, so the
    English line and its Urdu translation have different ids.
    """
    key = str(verse_key).strip()
    words = " ".join(str(why).split()).casefold()
    digest = hashlib.sha1(f"why|{key}|{position}|{words}".encode("utf-8")).hexdigest()[:8]
    return f"why-{key.replace(':', '-')}-{position}-{digest}"


def shown_why(why: str, verse_key: str, position) -> str:
    """The word of the night's line, or "" when the hide list names it (the word then shows no line)."""
    if not isinstance(why, str) or not why.strip():
        return ""
    return "" if is_hidden(why_id(verse_key, position, why)) else why
