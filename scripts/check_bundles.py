"""A second look at the shipped primers, with code and no money.

Run it from the project folder, with the virtual environment on, before
submitting or after anything in data/ or a prompt has changed:

    python scripts/check_bundles.py
    python scripts/check_bundles.py --quotes     # also list every quote, one per line
    python scripts/check_bundles.py --parts      # also list every paragraph of every summary, every quiz question,
                                                 # the lesson, every quote "From the scholars", every du'a verse,
                                                 # every sentence of the short summary and every theme's gist,
                                                 # each with the id a line of data/hidden.txt would name

It reads every bundle in data/primers/ (the pre-generated primers the app
loads when it starts) and says, for each one:

- whether its key is current: made under today's sources (data/sources.json)
  and today's prompts (app/versions.py). A bundle that is not current still
  shows, but a mosque that saves that range would start a new, paid build;
- whether it passes the same checks a primer must pass before it is saved,
  its in-depth summary and its quiz included when it has them (both are
  optional: a bundle without one is sound, and a note says so);
- whether every quote comes from a book pinned for that kind of quote;
- how long each quote's Arabic is against the limit for its kind;
- whether the app would load it: every bundle is loaded into an empty
  database held in memory, the way a first start does it.

Then, for all of them together:

- which quotes are hidden until Qasim approves them (their ids are not in
  data/approved.txt), and which ids in data/approved.txt match no quote;
- which quiz questions, which paragraphs of an in-depth summary and which
  whole summaries data/hidden.txt keeps from readers, which nights that
  leaves without a quiz (fewer than three questions left) or without a
  summary (too little left: app/hidden.py);
- which lessons, which quotes "From the scholars" and which verses of a du'a
  list it keeps from readers, which nights that leaves without a lesson or
  without a du'a list, and how many du'as each list then shows (verses that
  follow one another in one surah are shown as one);
- which sentences of a short summary, which themes' gists and which lines
  under the word of the night it keeps from readers (these three kinds of
  id are built from the words in one language, so the English and the Urdu
  bundle of a night have different ids), and which bundles that leaves
  without a short summary;
- which ids in data/hidden.txt match nothing in any bundle (a ``dua-`` line
  matches when some bundle's du'a list holds that verse). A line for one
  language (``ar:quiz-...``: app/hidden.py) is weighed against the bundles
  of that language alone: it counts and is marked only there, the lists
  name it with its language ("Arabic only"), it matches nothing when no
  bundle of that language has the id, and a line whose prefix is not a
  language of the app matches nothing;
- whether the paragraphs of each Urdu summary carry the ids of the English
  summary of the same range (an id is built from the English words, so one
  line of data/hidden.txt hides a paragraph in both languages);
- which nights of the one-juz preset have no bundle yet, in each language;
- whether data/review.md still says what the bundles hold.

It only reads. It calls no outside service, needs no key and no database,
and changes no file.

Exit code: 0 when every shipped bundle is sound, 1 when one is not (or there
are none). Notes that are not faults (a hidden quote, a night not made yet)
do not change the exit code.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from functools import lru_cache, wraps
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine, func, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app import db, hidden, nights, quran_store, versions  # noqa: E402
from app.approvals import approved_ids  # noqa: E402
from app.config import DATA_DIR  # noqa: E402
from app.models import Primer  # noqa: E402
from app.pipeline import bundles, checks, review, translate, wording  # noqa: E402
from app.pipeline.build import approval_ids  # noqa: E402
from app.pipeline.keys import current_primer_key  # noqa: E402
from app.sources import get_sources  # noqa: E402
from app.viewmodel import dua_runs, theme_id_keys  # noqa: E402

REVIEW_FILE = DATA_DIR / "review.md"
LANGUAGE_NAMES = {"en": "English", "ur": "Urdu", "ar": "Arabic"}

#: The limits of each kind of quote, as ``checks.iter_quotes`` names the kinds.
PURPOSES = {
    "lesson": checks.LESSON,
    "deeper": checks.THEME,
    "word": checks.DICTIONARY,
    "occasion": checks.OCCASION,
}


@dataclass
class QuoteLine:
    kind: str
    id: str
    book: str  # the book's name when it is a pinned one, else its id
    pinned: bool
    chars: int | None  # None: its sentences could not be read
    limit: int | None
    hidden: bool | None  # None: this kind needs no approval
    where: str = ""  # the verse it is about, or its theme's verses ("26:192 to 26:227")
    translation: str = ""  # the app's own translation of it, as stored
    language: str = ""  # the language of its bundle: a line such as "ar:lesson-..." hides it there alone

    @property
    def over(self) -> bool:
        return self.chars is not None and self.limit is not None and self.chars > self.limit

    @property
    def listed(self) -> bool:
        """Whether data/hidden.txt names this quote in its bundle's language (whatever its kind, approved or not)."""
        with hidden.scoped(self.language or None):
            return hidden.is_hidden(self.id)

    @property
    def mark(self) -> str:
        """What ``--parts`` writes after its id: how data/hidden.txt hides it, or nothing."""
        with hidden.scoped(self.language or None):
            return hide_mark(self.id)


@dataclass
class Checked:
    """What was found out about one bundle file."""

    name: str
    from_key: str = ""
    to_key: str = ""
    language: str = ""
    faults: list[str] = field(default_factory=list)  # each one makes the bundle unsound
    notes: list[str] = field(default_factory=list)  # worth knowing, not a fault
    quotes: list[QuoteLine] = field(default_factory=list)
    detail: dict | None = None  # the in-depth summary, when the bundle has one
    quiz: list | None = None  # the quiz, when the bundle has one
    duas: list = field(default_factory=list)  # the du'a list's verse keys, as stored
    summary: str = ""  # the short summary, as stored: two paragraphs with a blank line between
    themes: list = field(default_factory=list)  # the themes, as stored (each with its gist)
    key_current: bool = False
    loads: bool = False
    bundle: dict | None = None

    @property
    def sound(self) -> bool:
        return not self.faults


def parts_meta():
    from app.quran_meta import get_meta

    return get_meta()


# -- one bundle's own language ---------------------------------------------------
#
# A line of data/hidden.txt may name one language ("ar:para-...": app/hidden.py).
# Every decision about one bundle below is made in that bundle's language, the
# way a page in that language makes it.


def in_language(check):
    """Make a check of one bundle (its first argument) in that bundle's language."""

    @wraps(check)
    def run(result, *args, **kwargs):
        with hidden.scoped(getattr(result, "language", "") or None):
            return check(result, *args, **kwargs)

    return run


HIDDEN_MARK = "  (HIDDEN by data/hidden.txt)"


def hide_mark(own_id) -> str:
    """``HIDDEN_MARK`` when a plain line hides this id here, a mark naming the language when only a line for it does."""
    line = hidden.hidden_by(own_id if isinstance(own_id, str) else None)
    if line is None:
        return ""
    if line == str(own_id).strip():
        return HIDDEN_MARK
    language = hidden.current_language() or ""
    return f"  (HIDDEN by data/hidden.txt, {LANGUAGE_NAMES.get(language, language)} only: {line})"


def listed_lines(result, own_ids: list[str]) -> tuple[list[str], str]:
    """The lines of data/hidden.txt that hide these ids of one bundle, and that bundle's language as the lists name it.

    A line is written as it stands in the file (``para-...`` or
    ``ar:para-...``); the language reads "Arabic only" when every one of
    them is a line for that language alone.
    """
    with hidden.scoped(result.language or None):
        lines = [hidden.hidden_by(own_id) or own_id for own_id in own_ids]
    name = LANGUAGE_NAMES.get(result.language, result.language)
    only = bool(lines) and all(line != own_id for line, own_id in zip(lines, own_ids))
    return lines, f"{name} only" if only else name


@in_language
def part_lines(result: Checked) -> list[str]:
    """One bundle's in-depth summary and quiz: every heading, every paragraph and every question, each with its id."""
    lines: list[str] = []
    if result.detail:
        mark = hide_mark(detail_id_of(result))
        lines.append(f"summary  {result.from_key} to {result.to_key} [{detail_id_of(result)}]{mark}")
        for section in result.detail.get("sections") or []:
            paragraphs = section.get("paragraphs") or []
            ids = section.get("paragraph_ids") or []
            words = sum(len(str(text).split()) for text in paragraphs)
            lines.append(
                f"summary  {section.get('from_key')} to {section.get('to_key')}: {section.get('heading')} "
                f"({len(paragraphs)} paragraph(s), {words} words)"
            )
            for place, paragraph in enumerate(paragraphs):
                own_id = ids[place] if place < len(ids) else "(no id)"
                mark = hide_mark(own_id)
                lines.append(f"  paragraph [{own_id}]{mark}: {paragraph}")
    for question in result.quiz or []:
        options = question.get("options") or []
        answer = question.get("answer")
        mark = hide_mark(question.get("id"))
        # Every option is listed, the right one marked: a fault in a question
        # is most often in what it offers as wrong.
        offered = "  |  ".join(
            f"{'RIGHT ' if place == answer else ''}{place}. {option}"
            for place, option in enumerate(options, start=1)
        )
        lines.append(
            f"quiz     {question.get('from_key')} to {question.get('to_key')} [{question.get('id')}]{mark}: "
            f"{question.get('question')}  ->  {offered or '?'}"
        )
    return lines


def detail_id_of(result: Checked) -> str:
    """The id a line of data/hidden.txt would name to hide this bundle's in-depth summary."""
    return hidden.detail_id(result.from_key, result.to_key)


@in_language
def detail_hidden(result: Checked) -> bool:
    """Whether this bundle has an in-depth summary that data/hidden.txt keeps whole from readers by its range."""
    return bool(result.detail) and hidden.is_hidden(detail_id_of(result))


def detail_sections(result: Checked) -> list[dict]:
    return [s for s in (result.detail or {}).get("sections") or [] if isinstance(s, dict)]


def paragraph_ids_of(result: Checked) -> list[str]:
    """Every paragraph id of a bundle's in-depth summary, in reading order."""
    return [own_id for section in detail_sections(result) for own_id in section.get("paragraph_ids") or []]


@in_language
def paragraphs_hidden(result: Checked) -> list[str]:
    """The ids of this bundle's paragraphs that data/hidden.txt names."""
    return hidden.hidden_paragraphs(detail_sections(result))


@in_language
def detail_shown(result: Checked) -> list[dict]:
    """The sections of a bundle's in-depth summary as a reader is offered them (none: it is not offered)."""
    return list(hidden.shown_detail(detail_sections(result), result.from_key, result.to_key) or [])


@in_language
def hidden_count(result: Checked) -> int:
    """How many of a bundle's quiz questions data/hidden.txt keeps from readers."""
    return sum(1 for question in result.quiz or [] if hidden.is_hidden(question.get("id")))


@in_language
def quiz_shown(result: Checked) -> int:
    """How many questions of a bundle's quiz a reader is offered (0: the quiz is not offered)."""
    return len(hidden.shown_questions(result.quiz) or [])


def lesson_of(result: Checked) -> QuoteLine | None:
    """The bundle's lesson, when it has one."""
    return next((quote for quote in result.quotes if quote.kind == "lesson"), None)


def lesson_hidden(result: Checked) -> bool:
    """Whether this bundle has a lesson that data/hidden.txt keeps from readers."""
    lesson = lesson_of(result)
    return lesson is not None and lesson.listed


def scholars_quotes(result: Checked) -> list[QuoteLine]:
    """The bundle's quotes "From the scholars", in the order of its themes."""
    return [quote for quote in result.quotes if quote.kind == "deeper"]


def dua_keys_of(result: Checked) -> list[str]:
    """The bundle's du'a verses as a page takes them: evened out, each once, in the stored order."""
    meta = parts_meta()
    keys = [meta.normalize(key) for key in result.duas if isinstance(key, str) and meta.is_valid(key)]
    return list(dict.fromkeys(keys))


@in_language
def duas_hidden(result: Checked) -> list[str]:
    """The verses of this bundle's du'a list that data/hidden.txt takes off it."""
    return [key for key in dua_keys_of(result) if hidden.is_hidden(hidden.dua_id(key))]


@in_language
def dua_entries(result: Checked) -> list[list[str]]:
    """The du'a list as a page shows it: what the hide list leaves, with neighbouring verses as one entry."""
    return dua_runs(hidden.shown_duas(dua_keys_of(result)), parts_meta())


@in_language
def duas_shown(result: Checked) -> list[str]:
    """The verses of this bundle's du'a list that a reader is shown."""
    return hidden.shown_duas(dua_keys_of(result))


@in_language
def older_summary(result: Checked) -> str:
    """ "lesson: shown; quotes from the scholars: 5 (1 hidden, 4 shown); du'a list: 18 verses ..." for one bundle."""
    lesson = lesson_of(result)
    said = "none" if lesson is None else ("HIDDEN, so readers get no lesson card" if lesson.listed else "shown")
    quotes = scholars_quotes(result)
    gone = sum(1 for quote in quotes if quote.listed)
    scholars = str(len(quotes)) + (f" ({gone} hidden, {len(quotes) - gone} shown)" if gone else "")
    keys = dua_keys_of(result)
    if not keys:
        duas = "none"
    else:
        entries = dua_entries(result)
        off = duas_hidden(result)
        duas = f"{len(keys)} verse(s)" + (f", {len(off)} hidden" if off else "")
        duas += (
            f", shown as {len(entries)} du'a(s)" if entries
            else ", none left, so readers get NO du'a list"
        )
    return f"lesson: {said}; quotes from the scholars: {scholars}; du'a list: {duas}"


def _span_words(run: list[str]) -> str:
    return run[0] if len(run) == 1 else f"{run[0]} to {run[-1]} ({len(run)} verses)"


@in_language
def older_part_lines(result: Checked) -> list[str]:
    """One bundle's lesson, its quotes "From the scholars" and its du'a verses, each with its id."""
    lines: list[str] = []
    lesson = lesson_of(result)
    for quote in ([lesson] if lesson else []) + scholars_quotes(result):
        name = "lesson  " if quote.kind == "lesson" else "scholars"
        lines.append(f"{name} {quote.where} [{quote.id}]{quote.mark}: {quote.translation}")
    keys = dua_keys_of(result)
    if keys:
        entries = dua_entries(result)
        lines.append(
            f"du'as    {len(keys)} verse(s) listed, {len(duas_hidden(result))} hidden; shown as "
            f"{len(entries)} du'a(s)" + (": " + "; ".join(_span_words(run) for run in entries) if entries else "")
        )
        for key in keys:
            own_id = hidden.dua_id(key)
            lines.append(f"  du'a verse {key} [{own_id}]{hide_mark(own_id)}")
    return lines


# -- the short summary and the themes' gists ------------------------------------------
#
# Neither has a stored id: ``app/hidden.py`` builds one from the range and the
# words in the bundle's own language, and the page builds the same one
# (``app/viewmodel.py``). What follows spells each id exactly as the page does.


def _even(key: str) -> str:
    """A stored verse key as an id spells it: evened out when it is a real key."""
    meta = parts_meta()
    key = str(key or "").strip()
    return meta.normalize(key) if meta.is_valid(key) else key


def brief_range(result: Checked) -> tuple[str, str]:
    """The range a short-summary id is built from: the bundle's first and last verse."""
    return _even(result.from_key), _even(result.to_key)


def brief_parts(result: Checked) -> list[tuple[int, int, str, str]]:
    """Every sentence of a bundle's short summary: (paragraph, sentence, id, words), both counted from 1."""
    first, last = brief_range(result)
    return [
        (p, n, hidden.brief_id(first, last, sentence), sentence)
        for p, paragraph in enumerate(hidden.brief_paragraphs(result.summary), start=1)
        for n, sentence in enumerate(hidden.brief_sentences(paragraph), start=1)
    ]


@in_language
def brief_hidden(result: Checked) -> list[str]:
    """The ids of this bundle's short-summary sentences that data/hidden.txt names, in reading order."""
    return hidden.hidden_brief(hidden.brief_paragraphs(result.summary), *brief_range(result))


@in_language
def brief_shown(result: Checked) -> tuple[str, ...]:
    """The short summary's paragraphs as a reader is shown them (none: no Summary card)."""
    return tuple(hidden.shown_brief(hidden.brief_paragraphs(result.summary), *brief_range(result)))


def gist_parts(result: Checked) -> list[tuple[int, str, str, str, str, str]]:
    """Every theme that has a gist: (theme number, first verse, last verse, id, title, gist)."""
    parts = []
    for number, theme in enumerate(result.themes, start=1):
        if not isinstance(theme, dict):
            continue
        gist = str(theme.get("gist") or "").strip()
        if not gist:
            continue
        first, last = theme_id_keys(theme, parts_meta())
        parts.append((number, first, last, hidden.gist_id(first, last, gist), str(theme.get("title") or ""), gist))
    return parts


@in_language
def gists_hidden(result: Checked) -> list[str]:
    """The ids of this bundle's gists that data/hidden.txt names, in the order of its themes."""
    return [own_id for _, _, _, own_id, _, _ in gist_parts(result) if hidden.is_hidden(own_id)]


def why_part(result: Checked) -> tuple[str, int, str, str] | None:
    """The word of the night's line: (verse, word position, id, words), or None when the bundle has none."""
    content = ((result.bundle or {}).get("primer") or {}).get("content") or {}
    word = content.get("word") if isinstance(content, dict) else None
    if not isinstance(word, dict):
        return None
    why, key, position = str(word.get("why") or "").strip(), str(word.get("verse_key") or ""), word.get("position")
    if not why or not key:
        return None
    key = _even(key)
    return key, position, hidden.why_id(key, position, why), why


@in_language
def overview_summary(result: Checked) -> str:
    """ "short summary: 7 sentences (1 hidden, 6 shown in 2 paragraphs); theme gists: 5 (1 hidden)" for one bundle."""
    sentences = brief_parts(result)
    if not sentences:
        brief = "none"
    else:
        brief = f"{len(sentences)} sentence(s)"
        gone = brief_hidden(result)
        if gone:
            shown = brief_shown(result)
            brief += f" ({len(gone)} hidden; " + (
                f"{len(sentences) - len(gone)} shown in {len(shown)} paragraph(s))" if shown
                else "none left, so readers get NO short summary)"
            )
    gists = gist_parts(result)
    gone = gists_hidden(result)
    said = str(len(gists)) + (f" ({len(gone)} hidden, {len(gists) - len(gone)} shown)" if gone else "")
    return f"short summary: {brief}; theme gists: {said}"


@in_language
def overview_part_lines(result: Checked) -> list[str]:
    """One bundle's short summary, sentence by sentence, and its themes' gists, each with its id."""
    lines: list[str] = []
    first, last = brief_range(result)
    for paragraph, sentence, own_id, words in brief_parts(result):
        mark = hide_mark(own_id)
        lines.append(
            f"brief    {first} to {last}, paragraph {paragraph}, sentence {sentence} [{own_id}]{mark}: {words}"
        )
    for number, start, end, own_id, title, gist in gist_parts(result):
        mark = hide_mark(own_id)
        lines.append(f"gist     theme {number}, {start} to {end} ({title}) [{own_id}]{mark}: {gist}")
    why = why_part(result)
    if why is not None:
        key, position, own_id, words = why
        mark = hide_mark(own_id)
        lines.append(f"why      word of the night, {key} word {position} [{own_id}]{mark}: {words}")
    return lines


@in_language
def parts_summary(result: Checked) -> str:
    """ "in-depth summary: 6 sections, 555 words; quiz: 5 questions" for one bundle."""
    if result.detail:
        sections = detail_sections(result)
        paragraphs = sum(len(section.get("paragraphs") or []) for section in sections)
        summary = f"{len(sections)} sections, {paragraphs} paragraphs, {checks.detail_words(result.detail)} words"
        gone = paragraphs_hidden(result)
        shown = detail_shown(result)
        if detail_hidden(result):
            summary += " (hidden, so readers are offered NO in-depth summary)"
        elif gone and shown:
            left = sum(len(section.get("paragraphs") or []) for section in shown)
            summary += f" ({len(gone)} paragraph(s) hidden; {len(shown)} sections and {left} paragraphs shown)"
        elif gone:
            summary += f" ({len(gone)} paragraph(s) hidden; too little left, so readers are offered NO in-depth summary)"
    else:
        summary = "none"
    quiz = f"{len(result.quiz)} questions" if result.quiz else "none"
    gone = hidden_count(result)
    if gone:
        shown = quiz_shown(result)
        quiz += f" ({gone} hidden; " + (
            f"{shown} shown)" if shown
            else f"fewer than {hidden.QUIZ_LEAST} left, so readers are offered NO quiz)"
        )
    return f"in-depth summary: {summary}; quiz: {quiz}"


def only_in(language: str) -> str:
    """ "Arabic only": how the lists name a line for one language."""
    return f"{LANGUAGE_NAMES.get(language, language)} only"


def all_ids(results: list[Checked]) -> dict:
    """Every id a line of data/hidden.txt could name in these bundles, by kind (``quote_kinds``: each quote's kind)."""
    quote_kinds = {quote.id: quote.kind for r in results for quote in r.quotes}
    return {
        "quiz": {q.get("id") for r in results for q in r.quiz or []},
        "detail": {detail_id_of(r) for r in results if r.detail},
        "para": {own_id for r in results for own_id in paragraph_ids_of(r)},
        "quote": set(quote_kinds),
        "quote_kinds": quote_kinds,
        "dua": {hidden.dua_id(key) for r in results for key in dua_keys_of(r)},
        "brief": {own_id for r in results for _, _, own_id, _ in brief_parts(r)},
        "gist": {own_id for r in results for _, _, _, own_id, _, _ in gist_parts(r)},
        "why": {part[2] for r in results for part in [why_part(r)] if part is not None},
    }


#: The kinds of id ``all_ids`` gathers (``quote_kinds`` beside them says which kind each quote is).
ID_KINDS = ("quiz", "detail", "para", "quote", "dua", "brief", "gist", "why")


def weigh_hide_list(readable: list[Checked]) -> dict[str, list[tuple[str | None, str]]]:
    """Each line of data/hidden.txt as ``(language or None, id)``, sorted by what it names in these bundles.

    Keys: ``quiz``, ``detail``, ``para``, ``lesson``, ``deeper``,
    ``approvable`` (a dictionary quote or an occasion report), ``dua``,
    ``brief``, ``gist``, ``why`` and ``orphans`` (the lines that name
    nothing). A plain line is weighed against every bundle; a line for one
    language ("ar:quiz-...") against the bundles of that language alone, so
    it is an orphan when none of them has the id, and so is a line whose
    prefix is not in ``versions.LANGUAGES``. Plain lines come first, in the
    order of their ids (the du'a verses in the order of the Quran).
    """
    entries = sorted(
        (hidden.language_of(line) for line in hidden.hidden_ids()),
        key=lambda entry: (entry[0] is not None, entry[0] or "", entry[1]),
    )
    every = all_ids(readable)
    per_language = {
        language: all_ids([r for r in readable if r.language == language]) for language in versions.LANGUAGES
    }

    def ids_for(prefix: str | None) -> dict | None:
        return every if prefix is None else per_language.get(prefix)

    def matching(kind: str, quote_kind=None) -> list[tuple[str | None, str]]:
        found = []
        for prefix, own_id in entries:
            ids = ids_for(prefix)
            if ids is None or own_id not in ids[kind]:
                continue
            if quote_kind is None or ids["quote_kinds"].get(own_id) in quote_kind:
                found.append((prefix, own_id))
        return found

    return {
        "quiz": matching("quiz"),
        "detail": matching("detail"),
        "para": matching("para"),
        "lesson": matching("quote", ("lesson",)),
        "deeper": matching("quote", ("deeper",)),
        "approvable": matching("quote", ("word", "occasion")),
        "dua": sorted(
            matching("dua"),
            key=lambda entry: (entry[0] is not None, entry[0] or "", tuple(int(n) for n in entry[1].split("-")[1:])),
        ),
        "brief": matching("brief"),
        "gist": matching("gist"),
        "why": matching("why"),
        "orphans": [
            (prefix, own_id)
            for prefix, own_id in entries
            if ids_for(prefix) is None or not any(own_id in ids_for(prefix)[kind] for kind in ID_KINDS)
        ],
    }


def orphan_line(prefix: str | None, own_id: str) -> str:
    """How the list of lines that match nothing names one: a plain id as it is; a prefixed one with why."""
    if prefix is None:
        return f"  {own_id}"
    if prefix in versions.LANGUAGES:
        name = LANGUAGE_NAMES.get(prefix, prefix)
        return f"  {prefix}:{own_id}  (a line for {name} only: no {name} bundle has this id)"
    return (f"  {prefix}:{own_id}  (\"{prefix}\" is not a language of the app ({', '.join(versions.LANGUAGES)}), "
            "so this line hides nothing)")


def paragraph_ids_across(results: list[Checked]) -> None:
    """Hold each translated summary's paragraph ids to the English summary of the same range.

    An id is built from the English words, so only the English bundle can
    be checked against its own text (``checks.paragraph_ids_problems``). A
    translation must carry the same ids, section by section and in the
    same order; it may lack some, because a translated paragraph still at
    fault after its one retry is taken out of that language alone
    (``translate.without_paragraphs_at_fault``).
    """
    english = {
        (r.from_key, r.to_key): r for r in results if r.language == versions.SOURCE_LANGUAGE and r.bundle is not None
    }
    for result in results:
        if result.language == versions.SOURCE_LANGUAGE or not result.detail:
            continue
        source = english.get((result.from_key, result.to_key))
        if source is None:
            continue  # a translation with no English bundle beside it is noted further down
        ours = [list(section.get("paragraph_ids") or []) for section in detail_sections(result)]
        theirs = [list(section.get("paragraph_ids") or []) for section in detail_sections(source)]
        if len(ours) != len(theirs) or not all(_in_order(a, b) for a, b in zip(ours, theirs)):
            result.faults.append(
                "the paragraph ids of its in-depth summary are not those of the English bundle of the same range"
            )
        elif ours != theirs:
            fewer = sum(len(b) - len(a) for a, b in zip(ours, theirs))
            result.notes.append(
                f"its in-depth summary has {fewer} paragraph(s) fewer than the English one "
                "(taken out of this language when it was built: see the bundle's report)"
            )


def _in_order(ours: list[str], theirs: list[str]) -> bool:
    """Whether ``ours`` is ``theirs`` with nothing added and nothing moved (some may be left out)."""
    rest = iter(theirs)
    return all(any(own_id == other for other in rest) for own_id in ours)


def book_names() -> dict[str, str]:
    """The pinned Qaf books by id, with a name a person can read."""
    sources = get_sources()
    authors = [*sources.tafsir_authors, sources.dictionary_author, sources.occasions_author]
    return {
        author.book_id: f"{author.book_name or 'book ' + author.book_id} ({author.name})"
        for author in authors
        if author is not None and author.book_id
    }


@lru_cache(maxsize=1)
def quran_scripts() -> dict[str, dict[str, str]]:
    """The Quran text of the QUL files in data/qul/, by script: what the app imports at start-up."""
    return quran_store.read_local(kinds={"script"}).scripts


def quran_wording_faults(content: dict, bundle: dict) -> list[str]:
    """An Arabic bundle's model-written lines that repeat four words in a row of the night's Quran text.

    The night's text is read from the QUL files, and from the Uthmani text the
    bundle carries for the verses its pages show. The reason names the verse
    and the place of the words, never the words.
    """
    meta = parts_meta()
    first, last = content["range"]["from"], content["range"]["to"]
    keys = meta.keys(first, last)
    lines: list[tuple[str, str]] = []
    for column in sorted(quran_scripts()):
        texts = quran_scripts()[column]
        lines += [(key, texts[key]) for key in keys if texts.get(key)]
    shown = {verse.get("verse_key"): verse.get("text_uthmani") for verse in bundle.get("verses") or []}
    lines += [(key, shown[key]) for key in keys if shown.get(key)]
    if not lines:
        return ["the Quran text of its range is not in data/qul/, so its Arabic could not be checked"]
    quran = wording.QuranWording(lines)
    faults = []
    for where, text in translate.model_lines(content):
        found = quran.problem(text) if isinstance(text, str) else None
        if found:
            faults.append(f"{where}: {found}")
    return faults


def check_file(path: Path, session: Session) -> Checked:
    """Everything this script says about one bundle. ``session`` is an empty database of its own."""
    result = Checked(name=path.name)
    try:
        bundle = json.loads(path.read_text(encoding="utf-8"))
        raw = bundle["primer"]
        content = raw["content"]
        result.from_key, result.to_key, result.language = raw["from_key"], raw["to_key"], raw["language"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        result.faults.append(f"the file could not be read as a bundle ({type(exc).__name__})")
        return result
    result.bundle = bundle

    if bundle.get("format") != bundles.BUNDLE_FORMAT:
        result.faults.append(f"unknown bundle format {bundle.get('format')!r}")
    expected = bundles.bundle_name(result.from_key, result.to_key, result.language)
    if path.name != expected:
        result.faults.append(f"the file should be named {expected}")

    # -- the key ---------------------------------------------------------------
    try:
        result.key_current = raw.get("primer_key") == current_primer_key(
            result.from_key, result.to_key, result.language
        )
    except ValueError as exc:
        result.faults.append(f"no key can be made for it: {exc}")
    else:
        if not result.key_current:
            made_under = raw.get("stage_versions") or "(not recorded)"
            result.faults.append(
                "its key is not current: it was made under other sources or prompts "
                f"(stage versions then: {made_under}; now: {versions.primer_stage_versions(result.language)})"
            )

    # -- the content checks, against the passages the bundle itself carries ----
    passages = {p.get("passage_id"): p for p in bundle.get("passages") or []}
    sentences = {pid: list(p.get("sentences") or []) for pid, p in passages.items()}
    books = {pid: str(p.get("book_id") or "") for pid, p in passages.items()}
    for pid, passage in passages.items():
        if "".join(passage.get("sentences") or []) != passage.get("text"):
            result.faults.append(f"passage {pid}: its sentences do not add up to its text")
    try:
        result.faults += checks.content_problems(content, sentences, language=result.language)
        pinned = checks.pinned_books()
        result.faults += checks.book_problems(content, books, pinned)
    except Exception as exc:  # noqa: BLE001 - a broken bundle must not stop the others being checked
        result.faults.append(f"its content could not be checked ({type(exc).__name__}: {exc})")
        return result

    # -- Arabic: no line of the model's repeats the Quran's own wording -----------
    if result.language == "ar":
        result.faults += quran_wording_faults(content, bundle)

    # -- the two optional parts (content_problems has checked them whole) --------
    result.detail = content.get("detail") or None
    result.quiz = content.get("quiz") or None
    result.duas = [key for key in content.get("duas") or [] if isinstance(key, str)]
    result.summary = content.get("summary") if isinstance(content.get("summary"), str) else ""
    result.themes = [theme for theme in content.get("themes") or [] if isinstance(theme, dict)]
    for part, name in review.OPTIONAL_PART_NAMES.items():
        if not content.get(part):
            result.notes.append(f"it has no {name} (the part is optional)")
    shipped = {verse.get("verse_key") for verse in bundle.get("verses") or []}
    for question in result.quiz or []:
        # Not a fault: the app has every verse and translation from the QUL files.
        absent = [key for key in parts_meta().keys(question["from_key"], question["to_key"]) if key not in shipped]
        if absent and len(absent) < parts_meta().count(question["from_key"], question["to_key"]):
            result.notes.append(
                f"quiz {question.get('id')}: only some of its verses carry Uthmani text and audio in the bundle"
            )

    # -- each quote: its book and its length -----------------------------------
    names = book_names()
    approved = approved_ids()
    needs_approval = set(approval_ids(content))
    # Where each quote stands: its verse, or the verses of its theme.
    where = {
        id(quote): f"{theme.get('from_key')} to {theme.get('to_key')}"
        for theme in content.get("themes") or []
        for quote in theme.get("deeper") or []
    }
    for kind, quote, _ in checks.iter_quotes(content):
        purpose = PURPOSES[kind]
        book = books.get(quote["passage_id"], "")
        try:
            chars = checks.quote_chars(sentences[quote["passage_id"]], quote["sentences"])
        except (KeyError, ValueError):
            chars = None
        line = QuoteLine(
            kind=kind, id=str(quote.get("id")), book=names.get(book, book or "(no book)"),
            pinned=bool(book) and book in pinned.get(kind, frozenset()),
            chars=chars, limit=purpose.max_chars,
            hidden=(quote.get("id") not in approved) if quote.get("id") in needs_approval else None,
            where=where.get(id(quote)) or str(quote.get("verse_key") or ""),
            translation=str(quote.get("quote_translation") or ""),
            language=result.language,
        )
        result.quotes.append(line)
        if line.over:
            said = f"{kind} {line.id}: {line.chars} characters of Arabic, over the limit of {line.limit}"
            if purpose.hard_limit:
                result.faults.append(f"{said} (a {purpose.name} quote over its limit is never kept)")
            else:
                result.notes.append(f"{said} (allowed for a {purpose.name} when nothing shorter served)")

    # -- would the app load it? ------------------------------------------------
    try:
        with session.begin_nested():
            bundles.import_bundle(session, bundle)
        row = session.scalar(select(Primer).where(Primer.primer_key == raw.get("primer_key")))
        result.loads = row is not None and row.status == Primer.READY
        if not result.loads:
            result.faults.append("it was read but no ready primer came of it")
    except Exception as exc:  # noqa: BLE001 - whatever stops a load is the finding
        result.faults.append(f"the app would skip it at start-up: {exc}")
    return result


def _runs(numbers: list[int]) -> str:
    """ "1 to 3, 7, 9 to 30" for a list of night numbers."""
    parts: list[str] = []
    numbers = sorted(numbers)
    start = 0
    for place in range(1, len(numbers) + 1):
        if place == len(numbers) or numbers[place] != numbers[place - 1] + 1:
            first, last = numbers[start], numbers[place - 1]
            parts.append(str(first) if first == last else f"{first} to {last}")
            start = place
    return ", ".join(parts)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check the shipped primers in data/primers/. Changes nothing.")
    parser.add_argument("--quotes", action="store_true", help="also list every quote with its book and length")
    parser.add_argument("--parts", action="store_true",
                        help="also list every paragraph of the in-depth summary, every quiz question, the lesson, "
                             "every quote from the scholars, every du'a verse, every sentence of the short summary "
                             "and every theme's gist, each with its id")
    args = parser.parse_args(argv)

    files = sorted(bundles.PRIMERS_DIR.glob("*.json"))
    juz = nights.compute_nights("juz", {}, {})
    number_of = {(n.from_key, n.to_key): n.number for n in juz}
    print(f"Checking {len(files)} bundle(s) in {bundles.PRIMERS_DIR.name}/ against today's sources and prompts.")
    print("Nothing is changed: no file, no database, no outside service.")

    # An empty database in memory, loaded the way a first start loads the bundles.
    from app import models  # noqa: F401  (registers the tables)

    engine = create_engine(
        "sqlite:///:memory:", future=True, poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    db.Base.metadata.create_all(engine)
    with Session(engine) as session:
        results = [check_file(path, session) for path in files]
        paragraph_ids_across(results)
        loaded = {
            language: count
            for language, count in session.execute(
                select(Primer.language, func.count()).where(Primer.status == Primer.READY).group_by(Primer.language)
            )
        }
    engine.dispose()

    def order(result: Checked):
        number = number_of.get((result.from_key, result.to_key), 999)
        return (number, result.from_key, result.to_key, result.language != versions.SOURCE_LANGUAGE, result.name)

    # -- each bundle -------------------------------------------------------------
    last_range = None
    for result in sorted(results, key=order):
        if (result.from_key, result.to_key) != last_range:
            last_range = (result.from_key, result.to_key)
            number = number_of.get(last_range)
            where = f"{result.from_key} to {result.to_key}" if result.from_key else "(unreadable)"
            print(f"\n{'Night ' + str(number) if number else 'Not a night of the one-juz preset'}: {where}")
        over = [q for q in result.quotes if q.over]
        unpinned = [q for q in result.quotes if not q.pinned]
        print(f"  {LANGUAGE_NAMES.get(result.language, result.language or '?'):<8}{result.name}: "
              f"{'sound' if result.sound else 'NOT SOUND'}")
        print(f"      key current: {'yes' if result.key_current else 'NO'}; "
              f"loads at start-up: {'yes' if result.loads else 'NO'}; "
              f"quotes: {len(result.quotes)}, from a pinned book: {len(result.quotes) - len(unpinned)}, "
              f"over a length limit: {len(over)}")
        if result.bundle is not None:
            print(f"      {parts_summary(result)}")
            print(f"      {older_summary(result)}")
            print(f"      {overview_summary(result)}")
        for fault in result.faults:
            print(f"      FAULT: {fault}")
        for note in result.notes:
            print(f"      note: {note}")
        if args.quotes:
            for quote in result.quotes:
                length = "length unknown" if quote.chars is None else f"{quote.chars} of {quote.limit} characters"
                state = "" if quote.hidden is None else ("; hidden until approved" if quote.hidden else "; approved")
                if quote.listed:
                    state += "; HIDDEN by data/hidden.txt"
                print(f"        {quote.kind:<9}{quote.id}: {quote.book}{'' if quote.pinned else ' (NOT PINNED)'}; "
                      f"{length}{state}")
        if args.parts:
            for line in overview_part_lines(result) + older_part_lines(result) + part_lines(result):
                print(f"        {line}")

    # -- approvals ---------------------------------------------------------------
    readable = [r for r in results if r.bundle is not None]
    approved = approved_ids()
    waiting: dict[tuple[str, str], dict[str, str]] = {}
    approvable: set[str] = set()
    for result in readable:
        for quote in result.quotes:
            if quote.hidden is None:
                continue
            approvable.add(quote.id)
            if quote.hidden:
                waiting.setdefault((result.from_key, result.to_key), {})[quote.id] = quote.kind
    hidden_ids = {quote_id for ids in waiting.values() for quote_id in ids}
    shown_ids = approvable & approved
    # The last ten nights' du'a and dhikr live in data/last_ten.json, not in a bundle.
    from app import last_ten

    approvable_elsewhere = {str(q["id"]) for q in last_ten.all_quotes()}
    orphans = sorted(approved - approvable - approvable_elsewhere)
    print("\nHidden until Qasim approves them (to show one, add its id to data/approved.txt):")
    if not waiting:
        print("  none")
    for key in sorted(waiting, key=lambda k: (number_of.get(k, 999), k)):
        number = number_of.get(key)
        print(f"  {'Night ' + str(number) if number else key[0] + ' to ' + key[1]}:")
        for quote_id, kind in sorted(waiting[key].items()):
            kind_name = "word of the night" if kind == "word" else "why it was revealed"
            print(f"    {quote_id}  ({kind_name})")
    print("Ids in data/approved.txt that match no quote in any bundle or in data/last_ten.json:")
    for quote_id in orphans:
        print(f"  {quote_id}")
    if not orphans:
        print("  none")

    # -- the hide list -------------------------------------------------------------
    weighed = weigh_hide_list(readable)
    hidden_here = weighed["quiz"]
    hidden_details = weighed["detail"]
    hidden_paragraphs = weighed["para"]
    # The older parts: the lesson, the quotes "From the scholars", the du'a lists, and
    # the two kinds of quote that need approval (a line here outranks an approval).
    quote_kinds = all_ids(readable)["quote_kinds"]
    hidden_lessons = weighed["lesson"]
    hidden_scholars = weighed["deeper"]
    hidden_approvable = weighed["approvable"]
    hidden_duas = weighed["dua"]
    # The short summary's sentences and the themes' gists: ids built from the words of one language.
    hidden_brief = weighed["brief"]
    hidden_gists = weighed["gist"]
    briefless = sorted((r for r in readable if brief_parts(r) and not brief_shown(r)), key=order)
    # The word of the night's line: an id built from its words in one language.
    why_ids = all_ids(readable)["why"]
    hidden_whys = weighed["why"]
    hidden_orphans = weighed["orphans"]
    lessonless = sorted((r for r in readable if lesson_hidden(r)), key=order)
    dualess = sorted((r for r in readable if dua_keys_of(r) and not dua_entries(r)), key=order)
    quizless = sorted(
        (r for r in readable if r.quiz and not quiz_shown(r)), key=order
    )
    # A summary that is not hidden whole, and that the hidden paragraphs leave too little of.
    too_little = sorted(
        (r for r in readable if r.detail and not detail_hidden(r) and paragraphs_hidden(r) and not detail_shown(r)),
        key=order,
    )

    def night_name(r: Checked) -> str:
        number = number_of.get((r.from_key, r.to_key))
        return f"Night {number}" if number else f"{r.from_key} to {r.to_key}"

    print("\nKept from readers by data/hidden.txt (to show one again, take its line out):")
    for prefix, question_id in hidden_here:
        print(f"  {question_id}" if prefix is None else f"  {prefix}:{question_id}  ({only_in(prefix)})")
    for r in sorted((r for r in readable if detail_hidden(r)), key=order):
        (line,), language = listed_lines(r, [detail_id_of(r)])
        print(f"  {line}  (the in-depth summary of {night_name(r)}, {language}: not offered)")
    for r in sorted((r for r in readable if paragraphs_hidden(r)), key=order):
        gone = paragraphs_hidden(r)
        named, language = listed_lines(r, gone)
        shown = detail_shown(r)
        sections = detail_sections(r)
        total = sum(len(section.get("paragraphs") or []) for section in sections)
        state = (
            "the summary is hidden whole as well" if detail_hidden(r)
            else f"{len(shown)} of {len(sections)} sections and {total - len(gone)} of {total} paragraphs shown" if shown
            else "too little left: not offered"
        )
        print(f"  {', '.join(named)}  ({len(gone)} paragraph(s) of the in-depth summary of {night_name(r)}, "
              f"{language}: {state})")
    for r in lessonless:
        (line,), language = listed_lines(r, [lesson_of(r).id])
        print(f"  {line}  (the lesson of {night_name(r)}, on {lesson_of(r).where}, {language}: no lesson card)")
    for r in sorted((r for r in readable if any(q.listed for q in scholars_quotes(r))), key=order):
        quotes = scholars_quotes(r)
        gone = [q for q in quotes if q.listed]
        named, language = listed_lines(r, [q.id for q in gone])
        print(f"  {', '.join(named)}  ({len(gone)} quote(s) \"From the scholars\" of {night_name(r)}, "
              f"{language}: {len(quotes) - len(gone)} of {len(quotes)} shown)")
    for r in sorted((r for r in readable if duas_hidden(r)), key=order):
        gone, keys, entries = duas_hidden(r), dua_keys_of(r), dua_entries(r)
        state = (
            f"{len(keys) - len(gone)} of {len(keys)} verses left, shown as {len(entries)} du'a(s)" if entries
            else f"none of {len(keys)} verse(s) left: no du'a list"
        )
        named, language = listed_lines(r, [hidden.dua_id(key) for key in gone])
        print(f"  {', '.join(named)}  ({len(gone)} verse(s) of the du'a list of {night_name(r)}, {language}: {state})")
    for prefix, quote_id in hidden_approvable:
        kind_name = "word of the night" if quote_kinds.get(quote_id) == "word" else "why it was revealed"
        if prefix is None:
            print(f"  {quote_id}  ({kind_name}: kept hidden even if its id is in data/approved.txt)")
        else:
            print(f"  {prefix}:{quote_id}  ({kind_name}, {only_in(prefix)}: kept hidden there even if its id is in "
                  "data/approved.txt)")
    for r in sorted((r for r in readable if brief_hidden(r)), key=order):
        gone, total, shown = brief_hidden(r), len(brief_parts(r)), brief_shown(r)
        state = (
            f"{total - len(gone)} of {total} sentences shown, in {len(shown)} paragraph(s)" if shown
            else f"none of {total} sentence(s) left: no short summary"
        )
        named, _ = listed_lines(r, gone)
        print(f"  {', '.join(named)}  ({len(gone)} sentence(s) of the short summary of {night_name(r)}, "
              f"{LANGUAGE_NAMES.get(r.language, r.language)} only: {state})")
    for r in sorted((r for r in readable if gists_hidden(r)), key=order):
        hidden_here_too = set(gists_hidden(r))
        for number, start, end, own_id, _title, _gist in gist_parts(r):
            if own_id in hidden_here_too:
                (line,), _ = listed_lines(r, [own_id])
                print(f"  {line}  (the gist of theme {number}, {start} to {end}, of {night_name(r)}, "
                      f"{LANGUAGE_NAMES.get(r.language, r.language)} only: the theme shows no gist line)")
    if not (hidden_here or hidden_details or hidden_paragraphs or hidden_lessons or hidden_scholars
            or hidden_duas or hidden_approvable or hidden_brief or hidden_gists):
        print("  none")
    for r in quizless:
        print(f"  note: {night_name(r)} ({LANGUAGE_NAMES.get(r.language, r.language)}) is left with fewer than "
              f"{hidden.QUIZ_LEAST} questions, so its quiz is not offered")
    for r in too_little:
        print(f"  note: {night_name(r)} ({LANGUAGE_NAMES.get(r.language, r.language)}) is left with fewer than "
              f"{hidden.DETAIL_LEAST_SECTIONS} sections or fewer than {hidden.DETAIL_LEAST_SHARE[0]} in "
              f"{hidden.DETAIL_LEAST_SHARE[1]} of its paragraphs, so its in-depth summary is not offered")
    for r in briefless:
        print(f"  note: {night_name(r)} ({LANGUAGE_NAMES.get(r.language, r.language)}) has every sentence of its "
              "short summary hidden, so it has no Summary card (and no way in to its in-depth summary)")
    print("Ids in data/hidden.txt that match no quiz question, no paragraph, no in-depth summary, no lesson, "
          "no quote, no du'a verse, no sentence of a short summary and no theme's gist in any bundle:")
    for prefix, own_id in hidden_orphans:
        print(orphan_line(prefix, own_id))
    if not hidden_orphans:
        print("  none")

    # -- nights not made yet -----------------------------------------------------
    have = {(r.from_key, r.to_key, r.language) for r in readable}
    missing = {
        language: [n.number for n in juz if (n.from_key, n.to_key, language) not in have]
        for language in versions.LANGUAGES
    }
    print("\nNights of the one-juz preset with no bundle yet:")
    for language in versions.LANGUAGES:
        gone = missing[language]
        print(f"  {LANGUAGE_NAMES.get(language, language)}: "
              f"{_runs(gone) + f' ({len(gone)} of {len(juz)} nights)' if gone else 'none: all are made'}")
    lonely = sorted(
        r.name for r in readable
        if r.language != versions.SOURCE_LANGUAGE and (r.from_key, r.to_key, versions.SOURCE_LANGUAGE) not in have
    )
    for name in lonely:
        print(f"  note: {name} is a translation with no English bundle beside it")

    # -- the review list -----------------------------------------------------------
    try:
        current = REVIEW_FILE.read_text(encoding="utf-8")
    except OSError:
        current = None
    fresh = review.review_markdown([r.bundle for r in sorted(readable, key=lambda r: r.name)], number_of)
    if current is None:
        review_state = "is missing (scripts/generate.py writes it)"
    elif review.without_date(current) == review.without_date(fresh):
        review_state = "says what the bundles hold"
    else:
        review_state = "is OUT OF DATE: it no longer says what the bundles and data/approved.txt hold"
    print(f"\nThe review list data/review.md {review_state}.")

    # -- summary -----------------------------------------------------------------
    sound = [r for r in results if r.sound]
    all_quotes = [q for r in results for q in r.quotes]
    by_language = {
        language: sum(1 for r in readable if r.language == language) for language in versions.LANGUAGES
    }

    def per_language(counts: dict) -> str:
        return ", ".join(f"{LANGUAGE_NAMES.get(k, k)} {counts.get(k, 0)}" for k in versions.LANGUAGES)

    print("\nSummary")
    print(f"  Bundles: {len(results)} ({per_language(by_language)}). Sound: {len(sound)}. "
          f"With a fault: {len(results) - len(sound)}.")
    print(f"  Key current: {sum(r.key_current for r in results)} of {len(results)}.")
    print(f"  Loaded into an empty database as a first start does: {sum(r.loads for r in results)} of "
          f"{len(results)}; ready primers there: {per_language(loaded)}.")
    print(f"  Quotes: {len(all_quotes)}; from a pinned book: {sum(q.pinned for q in all_quotes)}; "
          f"over a length limit: {sum(q.over for q in all_quotes)}.")
    print(f"  With an in-depth summary: {sum(1 for r in readable if r.detail)} of {len(readable)}; "
          f"with a quiz: {sum(1 for r in readable if r.quiz)} of {len(readable)} "
          f"({sum(len(r.quiz or []) for r in readable)} questions).")
    print(f"  Quote ids hidden until approved: {len(hidden_ids)}; approved and showing: {len(shown_ids)}; "
          f"ids in data/approved.txt that match nothing: {len(orphans)}.")
    print(f"  Quiz questions kept from readers by data/hidden.txt: {len(hidden_here)} id(s) "
          f"({sum(hidden_count(r) for r in readable)} question(s) across the bundles); "
          f"shown: {sum(quiz_shown(r) for r in readable)}; bundles left without a quiz by it: {len(quizless)}; "
          f"ids in data/hidden.txt that match nothing: {len(hidden_orphans)}.")
    print(f"  In-depth summaries kept whole from readers by data/hidden.txt: {len(hidden_details)} id(s) "
          f"({sum(1 for r in readable if detail_hidden(r))} bundle(s)); "
          f"paragraphs hidden: {len(hidden_paragraphs)} id(s) "
          f"({sum(len(paragraphs_hidden(r)) for r in readable)} paragraph(s) across the bundles); "
          f"bundles left without a summary by hidden paragraphs: {len(too_little)}; "
          f"summaries shown: {sum(1 for r in readable if detail_shown(r))}.")
    with_hidden_quote = sum(1 for r in readable if any(q.listed for q in scholars_quotes(r)))
    with_hidden_dua = sum(1 for r in readable if duas_hidden(r))
    print(f"  Lessons kept from readers by data/hidden.txt: {len(hidden_lessons)} id(s) "
          f"({len(lessonless)} bundle(s) left without a lesson); "
          f"quotes \"From the scholars\": {len(hidden_scholars)} id(s) ({with_hidden_quote} bundle(s)); "
          f"du'a verses: {len(hidden_duas)} id(s) ({with_hidden_dua} bundle(s); "
          f"bundles left without a du'a list by it: {len(dualess)}); "
          f"dictionary quotes and occasion reports kept hidden whatever data/approved.txt says: "
          f"{len(hidden_approvable)} id(s).")
    print(f"  Short-summary sentences kept from readers by data/hidden.txt: {len(hidden_brief)} id(s) "
          f"({sum(1 for r in readable if brief_hidden(r))} bundle(s); an id names the words of one language); "
          f"bundles left without a short summary by it: {len(briefless)}; "
          f"theme gists: {len(hidden_gists)} id(s) ({sum(1 for r in readable if gists_hidden(r))} bundle(s)); "
          f"sentences shown: {sum(len(brief_parts(r)) - len(brief_hidden(r)) for r in readable)} of "
          f"{sum(len(brief_parts(r)) for r in readable)}; gists shown: "
          f"{sum(len(gist_parts(r)) - len(gists_hidden(r)) for r in readable)} of "
          f"{sum(len(gist_parts(r)) for r in readable)}.")
    print(f"  Lines under the word of the night kept from readers by data/hidden.txt: {len(hidden_whys)} id(s) "
          f"(the word and its meaning still show; an id names the words of one language); "
          f"lines shown: {len(why_ids) - len(hidden_whys)} of {len(why_ids)}.")
    print(f"  Du'a lists: {sum(1 for r in readable if dua_entries(r))} bundle(s) show one; "
          f"{sum(len(duas_shown(r)) for r in readable)} verse(s) shown as "
          f"{sum(len(dua_entries(r)) for r in readable)} du'a(s) across the bundles "
          "(verses that follow one another in one surah are one du'a).")
    print("  Nights with no bundle yet: "
          + "; ".join(f"{LANGUAGE_NAMES.get(k, k)} {len(v)}" for k, v in missing.items()) + ".")
    if not results:
        print("RESULT: there are no bundles in data/primers/, so the app would start with no primers.")
        return 1
    if len(sound) == len(results):
        print("RESULT: every shipped bundle is sound.")
        return 0
    print(f"RESULT: {len(results) - len(sound)} bundle(s) are NOT sound. See FAULT above.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
