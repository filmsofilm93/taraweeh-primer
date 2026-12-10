"""Choosing a book quote: Prompt 2, the checks, and slicing from the stored passage.

The model reads a passage as numbered sentences and answers with sentence
numbers and its own translation. It never returns the Arabic. Code checks
the numbers against the stored passage, runs the term filter, and the pages
later slice the very same sentences out of the ``passage`` table
(``quotes.slice_quote``), character for character.

Also here: the run's report (what failed, what was dropped and why), the
per-night Qaf search budget, and the store of passages a build has read.

Pinned sources only (build brief, "Content rules"): every search is filtered
to the pinned book or books of its feature, and code does not take Qaf's
word for it. A search result from any other book is dropped as it arrives
(``SearchBudget.search``), a passage is read only when its stored or fetched
copy belongs to one of those books (``PassageStore.get``), and both write
what they dropped into the report.
"""

from __future__ import annotations

import hashlib
import inspect
import re
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from .. import quotes
from ..models import Passage
from ..providers.types import LLM, LLMError, QafBudgetReached, QafClient, QafPassage
from . import checks, prompts

#: How many neighbours each side are stored with a quoted passage, so "Read
#: on in Arabic" and its "more" button never need a live call.
NEIGHBOUR_RADIUS = 5

#: Qaf accepts queries of up to 2,000 characters.
MAX_QUERY_CHARS = 2000

#: Qaf searches per night, at most (build brief, "Qaf search budget").
SEARCH_LIMITS = {"lesson": 3, "deeper": 5, "word": 1, "occasions": 3}

_ARABIC_RUN = re.compile(r"[؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿]+")


def _plain(text) -> str:
    """Report text never holds Arabic or verse text: anything Arabic is cut out."""
    return _ARABIC_RUN.sub("[Arabic]", str(text))[:400]


class Report:
    """Generation notes for the flag report, saved as ``content["report"]``.

    Every failed check, every dropped item and every term-filter hit is
    written down, so Qasim can see what a primer left out and why. Pages
    ignore it. It holds no Arabic and no verse text.
    """

    def __init__(self) -> None:
        self.failed_checks: list[dict] = []
        self.dropped: list[dict] = []
        self.term_hits: list[dict] = []
        self.notes: list[dict] = []
        self.searches: dict[str, int] = {}

    def failed(self, stage: str, item: str, problems: list[str], attempt: int = 1) -> None:
        self.failed_checks.append(
            {
                "stage": stage,
                "item": _plain(item),
                "attempt": attempt,
                "problems": [_plain(p) for p in problems],
            }
        )

    def drop(self, stage: str, item: str, reason: str, **extra) -> None:
        self.dropped.append(
            {"stage": stage, "item": _plain(item), "reason": _plain(reason), **extra}
        )

    def term_hit(self, stage: str, item: str, passage_id: str, sentences, codes: list[str]) -> None:
        self.term_hits.append(
            {
                "stage": stage,
                "item": _plain(item),
                "passage_id": passage_id,
                "sentences": list(sentences),
                "terms": list(codes),
            }
        )

    def note(self, stage: str, text: str) -> None:
        self.notes.append({"stage": stage, "note": _plain(text)})

    def as_dict(self, **extra) -> dict:
        return {
            "failed_checks": self.failed_checks,
            "dropped": self.dropped,
            "term_hits": self.term_hits,
            "notes": self.notes,
            "searches": dict(self.searches),
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            **extra,
        }


@contextmanager
def quietly(report: Report, stage: str, item: str):
    """Run one optional step; if an outside service fails, note it and carry on.

    Each added feature is optional and fails quietly: the primer still ships
    without it. Only the weekly Qaf stop is passed on, because it must stop
    all generation.
    """
    try:
        yield
    except QafBudgetReached:
        raise
    except Exception as exc:  # noqa: BLE001 - an optional feature must never fail the primer
        report.note(stage, f"{item}: skipped after an error ({type(exc).__name__}: {exc})")


# --------------------------------------------------------------------------
# Qaf: the per-night search budget


def not_pinned(book_id, book_ids) -> bool:
    """True when a passage's book is not one of the books a search was filtered to."""
    return str(book_id or "") not in {str(b) for b in book_ids or () if b}


class SearchBudget:
    """Qaf for one night's build: counts searches by feature and enforces the limits.

    The limits are the build brief's: lesson 3, go deeper 5, word of the
    night 1, why it was revealed 3. Fetching a passage is not a search.

    It also keeps the searches to the pinned books. A search that names no
    book is not sent at all (there is no open search across all of Qaf's
    books), and a result from a book the search did not name is dropped
    here, before anything reads it, with a line in the report.
    """

    def __init__(
        self,
        qaf: QafClient,
        report: Report,
        limits: dict[str, int] | None = None,
        label: str = "",
    ):
        self._qaf = qaf
        self._report = report
        self.limits = dict(limits or SEARCH_LIMITS)
        self._label = label
        # The real client keeps a label with each counted search (for
        # cost_report.py); the QafClient contract itself does not require one.
        try:
            self._takes_label = "label" in inspect.signature(qaf.search).parameters
        except (TypeError, ValueError):
            self._takes_label = False

    @property
    def report(self) -> Report:
        return self._report

    def left(self, feature: str) -> int:
        return self.limits[feature] - self._report.searches.get(feature, 0)

    def search(self, feature: str, query: str, **filters) -> list[QafPassage]:
        """One search for a feature, or an empty list once its budget is spent.

        Only passages from the books named in ``book_ids`` come back.
        """
        book_ids = [str(b) for b in filters.get("book_ids") or () if b]
        if not book_ids:
            self._report.note(feature, "a search that names no pinned book is never sent")
            return []
        if self.left(feature) <= 0:
            self._report.note(feature, "search budget for this night is spent")
            return []
        self._report.searches[feature] = self._report.searches.get(feature, 0) + 1
        if self._takes_label and self._label:
            filters["label"] = f"{self._label}|{feature}"
        kept: list[QafPassage] = []
        for found in self._qaf.search(query[:MAX_QUERY_CHARS], **filters):
            if not_pinned(found.book_id, book_ids):
                self._report.drop(
                    feature, "search result",
                    f"not from a pinned book: Qaf returned a passage of book {found.book_id or '(none)'}, "
                    "which this search was not filtered to",
                    passage_id=found.id,
                )
                continue
            kept.append(found)
        return kept

    def get_passage(self, passage_id: str, radius: int = 0) -> QafPassage:
        return self._qaf.get_passage(passage_id, radius=radius)


# --------------------------------------------------------------------------
# Passages


def passage_row(found: QafPassage) -> Passage:
    """A ``passage`` row from what Qaf returned: text untouched, sentences split by code."""
    footnotes = found.footnotes
    if isinstance(footnotes, str):
        footnotes = [footnotes] if footnotes else []
    return Passage(
        passage_id=found.id,
        text=found.text,
        sentences=quotes.split_sentences(found.text),
        title_en=found.title_en or "",
        title_ar=found.title_ar or "",
        url=found.url or "",
        turath_url=found.turath_url or "",
        book_id=str(found.book_id or ""),
        book_title=found.book_title or "",
        book_title_ar=found.book_title_ar or "",
        author_id=found.author_id,
        author_name=found.author_name or "",
        author_name_ar=found.author_name_ar or "",
        pages=[dict(p) for p in found.pages or ()],
        footnotes=list(footnotes) if footnotes else None,
        neighbours={
            "before": [{"id": n.id, "text": n.text} for n in found.before or ()],
            "after": [{"id": n.id, "text": n.text} for n in found.after or ()],
        },
    )


class PassageStore:
    """The passages one build reads.

    A passage already in the ``passage`` table is used as stored, so sentence
    numbers always refer to the stored text. A new one is fetched from Qaf
    once, with its neighbours, and is written to the table only if a quote
    is taken from it.

    A passage is handed out only for the books its feature is pinned to. The
    copy that would be quoted (the stored row, or what Qaf's fetch returned)
    is what is checked, not the search result that pointed at it.
    """

    def __init__(self, session: Session, qaf: SearchBudget | QafClient, report: Report | None = None):
        self._session = session
        self._qaf = qaf
        self._report = report or getattr(qaf, "report", None) or Report()
        self._rows: dict[str, Passage] = {}
        self._new: set[str] = set()
        self._quoted: set[str] = set()

    def get(self, passage_id: str, book_ids, *, stage: str, item: str) -> Passage | None:
        """The passage, or None when it is not from one of ``book_ids`` (noted in the report).

        ``book_ids`` are the pinned books the search was filtered to;
        ``stage`` and ``item`` say in the report what was being looked for.
        """
        if passage_id not in self._rows:
            row = self._session.get(Passage, passage_id)
            if row is None:
                row = passage_row(self._qaf.get_passage(passage_id, radius=NEIGHBOUR_RADIUS))
                self._new.add(passage_id)
            self._rows[passage_id] = row
        row = self._rows[passage_id]
        if not_pinned(row.book_id, book_ids):
            self._report.drop(
                stage, item,
                f"not from a pinned book: the passage belongs to book {row.book_id or '(none)'}, "
                "which this search was not filtered to",
                passage_id=passage_id,
            )
            return None
        return row

    def keep(self, passage_id: str) -> None:
        """Mark a passage as quoted, so ``save`` stores it."""
        self._quoted.add(passage_id)

    def quoted(self) -> dict[str, Passage]:
        return {pid: self._rows[pid] for pid in sorted(self._quoted)}

    def sentences(self) -> dict[str, list[str]]:
        return {pid: list(row.sentences) for pid, row in self.quoted().items()}

    def books(self) -> dict[str, str]:
        """The book of each quoted passage, for the last check (``checks.book_problems``)."""
        return {pid: str(row.book_id or "") for pid, row in self.quoted().items()}

    def save(self) -> None:
        """Add the quoted passages that are not in the table yet (the caller commits)."""
        for passage_id in sorted(self._quoted & self._new):
            if self._session.get(Passage, passage_id) is None:
                self._session.add(self._rows[passage_id])
        self._new -= self._quoted


# --------------------------------------------------------------------------
# Subjects for Prompt 2


def verse_subject(verse_key: str, verse_arabic: str, translation_name: str, translation: str) -> str:
    """The subject line for a lesson or an occasion: the verse, with its text as data."""
    block = prompts.data_block(
        "subject", f"Arabic: {verse_arabic}\nTranslation ({translation_name}): {translation}"
    )
    return f"verse {verse_key}, given here with its Arabic and its translation:\n{block}"


def theme_subject(theme: dict) -> str:
    return (
        f'the theme "{theme["title"]}" (verses {theme["from_key"]} to {theme["to_key"]}): '
        f'{theme["gist"]}'
    )


def word_subject(
    word_arabic: str, meaning: str, verse_key: str, verse_arabic: str, translation: str
) -> str:
    """The subject line for a dictionary entry: the Arabic word with its verse."""
    block = prompts.data_block(
        "subject",
        f"Word: {word_arabic}\nShort meaning: {meaning}\n"
        f"Verse {verse_key}: {verse_arabic}\nTranslation: {translation}",
    )
    return f"an Arabic word from verse {verse_key}, given here with its verse:\n{block}"


# --------------------------------------------------------------------------
# Prompt 2


def quote_id(kind: str, subject: str, passage_id: str, sentences: list[int]) -> str:
    """A quote's id: readable, stable, and the same in every language.

    It names the kind and the verse (or range) and ends with a short hash of
    the passage and the sentence numbers, so an approval in
    data/approved.txt can only ever apply to the exact text Qasim read.
    Examples: ``occasion-2-142-1a2b3c4d``, ``word-2-2-5-9f8e7d6c``.
    """
    digest = hashlib.sha1(
        f"{kind}|{subject}|{passage_id}|{','.join(str(n) for n in sentences)}".encode("utf-8")
    ).hexdigest()[:8]
    slug = re.sub(r"[^0-9a-z]+", "-", subject.lower()).strip("-")
    return f"{kind}-{slug}-{digest}"


@dataclass(frozen=True)
class Choice:
    """A quotation Prompt 2 chose and code checked."""

    quote: dict  # {"passage_id", "sentences", "quote_translation"}
    chars: int  # characters of Arabic a page will show
    over: bool  # longer than its purpose's limit: to be used only if nothing shorter serves
    topic: str = ""  # what the model said the passage mainly does ("meaning", "definition", ...)

    @property
    def passage_id(self) -> str:
        return self.quote["passage_id"]


def choose_quote(
    llm: LLM,
    purpose: checks.Purpose,
    *,
    subject: str,
    passage: Passage,
    label: str,
    report: Report,
    item: str,
    also: Callable[[list[int]], list[str]] | None = None,
) -> Choice | None:
    """Ask Prompt 2 about one passage. Returns the checked choice, or None.

    The quote is ``{"passage_id", "sentences", "quote_translation"}``. It is
    kept only when the model marks the passage as on the subject with a
    topic that fits the purpose. A reply with a mechanical fault (sentence
    numbers that do not exist or are not consecutive, too many sentences, a
    term-filter hit, mostly quoted verses, Arabic that does not stand in
    the chosen sentences) is asked for once more with the reasons, then
    dropped.

    Length: a choice of several sentences that runs over the purpose's
    limit is asked for once more, with the exact figures, because it can be
    cut down to fewer sentences. What is still over the limit is dropped
    where the limit is hard (a theme's quote), and otherwise comes back
    marked ``over`` for the caller to use only if nothing shorter serves.

    Any Arabic the model leaves inside its translation (words of the Quran)
    is replaced by the same words cut from the stored passage.

    ``also`` is one more check a caller may add on the chosen sentence
    numbers; what it returns is treated like any other mechanical fault.
    """
    sentences = list(passage.sentences or [])
    if not sentences:
        report.drop(purpose.stage, item, "the passage is empty", passage_id=passage.passage_id)
        return None
    base = prompts.quotation_prompt(
        purpose.text,
        subject,
        passage.book_title,
        passage.author_name,
        passage.pages,
        sentences,
        purpose.aim_chars,
    )
    problems: list[str] = []
    long_choice: Choice | None = None  # a sound first answer that was only too long
    for attempt in (1, 2):
        prompt = base if attempt == 1 else prompts.with_retry_note(base, problems)
        try:
            reply = llm.call_json(
                stage=purpose.stage,
                prompt=prompt,
                schema=prompts.QUOTATION_SCHEMA,
                system=prompts.SYSTEM,
                max_tokens=6000,
                label=label,
            )
        except LLMError as exc:
            if long_choice is not None:
                break
            report.drop(
                purpose.stage, item, f"the model's reply could not be used ({exc})",
                passage_id=passage.passage_id,
            )
            return None

        verdict = checks.choice_unusable(reply, purpose)
        if verdict:
            if long_choice is not None:
                break
            report.drop(purpose.stage, item, verdict, passage_id=passage.passage_id)
            return None

        problems, codes, translation = checks.quote_problems(reply, sentences, purpose)
        if also is not None and isinstance(reply.get("quote_sentences"), list) and not problems:
            problems = list(also(list(reply["quote_sentences"])))
        if codes:
            report.term_hit(
                purpose.stage, item, passage.passage_id, reply.get("quote_sentences") or [], codes
            )
        if problems:
            report.failed(purpose.stage, item, problems, attempt)
            continue

        numbers = list(reply["quote_sentences"])
        # ``translation`` is the model's, with any Arabic in it copied by code
        # from the stored passage: the model's own typing of it is not kept.
        choice = Choice(
            {"passage_id": passage.passage_id, "sentences": numbers, "quote_translation": translation},
            chars=checks.quote_chars(sentences, numbers),
            over=checks.too_long(sentences, numbers, purpose) is not None,
            topic=str(reply.get("topic") or ""),
        )
        if not choice.over:
            return choice
        if long_choice is None or choice.chars < long_choice.chars:
            long_choice = choice
        if attempt == 1 and len(numbers) > 1:
            problems = [
                f"{checks.too_long(sentences, numbers, purpose)}; choose fewer of them, or "
                "shorter ones that serve the purpose as well"
            ]
            report.failed(purpose.stage, item, problems, attempt)
            continue
        break

    if long_choice is None:
        report.drop(
            purpose.stage, item, "failed its checks twice: " + "; ".join(problems),
            passage_id=passage.passage_id,
        )
        return None
    if purpose.hard_limit:
        report.drop(
            purpose.stage, item,
            f"its shortest usable quotation is {long_choice.chars} characters of Arabic; "
            f"the limit for a {purpose.name} is {purpose.max_chars}",
            passage_id=passage.passage_id,
        )
        return None
    return long_choice


def note_long_quote(
    report: Report,
    purpose: checks.Purpose,
    item: str,
    choice: Choice,
    because: str = "no shorter usable one was found",
) -> None:
    """Say in the report that a quote over its limit was kept, and why."""
    report.note(
        purpose.stage,
        f"{item}: the {purpose.name} quotation is "
        f"{checks.over_by(choice.chars, purpose.max_chars or 0)}, kept because {because}",
    )


def quote_arabic(passage: Passage, sentences: list[int]) -> str:
    """The quoted Arabic, copied from the stored passage."""
    return quotes.slice_quote(list(passage.sentences), sentences).text

