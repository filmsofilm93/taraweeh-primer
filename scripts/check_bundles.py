"""A second look at the shipped primers, with code and no money.

Run it from the project folder, with the virtual environment on, before
submitting or after anything in data/ or a prompt has changed:

    python scripts/check_bundles.py
    python scripts/check_bundles.py --quotes     # also list every quote, one per line
    python scripts/check_bundles.py --parts      # also list every paragraph of every summary and every quiz question, each with its id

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
  summary (too little left: app/hidden.py), and which ids in
  data/hidden.txt match nothing;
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
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine, func, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app import db, hidden, nights, versions  # noqa: E402
from app.approvals import approved_ids  # noqa: E402
from app.config import DATA_DIR  # noqa: E402
from app.models import Primer  # noqa: E402
from app.pipeline import bundles, checks, review  # noqa: E402
from app.pipeline.build import approval_ids  # noqa: E402
from app.pipeline.keys import current_primer_key  # noqa: E402
from app.sources import get_sources  # noqa: E402

REVIEW_FILE = DATA_DIR / "review.md"
LANGUAGE_NAMES = {"en": "English", "ur": "Urdu"}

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

    @property
    def over(self) -> bool:
        return self.chars is not None and self.limit is not None and self.chars > self.limit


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
    key_current: bool = False
    loads: bool = False
    bundle: dict | None = None

    @property
    def sound(self) -> bool:
        return not self.faults


def parts_meta():
    from app.quran_meta import get_meta

    return get_meta()


def part_lines(result: Checked) -> list[str]:
    """One bundle's in-depth summary and quiz: every heading, every paragraph and every question, each with its id."""
    lines: list[str] = []
    if result.detail:
        mark = "  (HIDDEN by data/hidden.txt)" if detail_hidden(result) else ""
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
                mark = "  (HIDDEN by data/hidden.txt)" if hidden.is_hidden(own_id) else ""
                lines.append(f"  paragraph [{own_id}]{mark}: {paragraph}")
    for question in result.quiz or []:
        options = question.get("options") or []
        answer = question.get("answer")
        mark = "  (HIDDEN by data/hidden.txt)" if hidden.is_hidden(question.get("id")) else ""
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


def detail_hidden(result: Checked) -> bool:
    """Whether this bundle has an in-depth summary that data/hidden.txt keeps whole from readers by its range."""
    return bool(result.detail) and hidden.is_hidden(detail_id_of(result))


def detail_sections(result: Checked) -> list[dict]:
    return [s for s in (result.detail or {}).get("sections") or [] if isinstance(s, dict)]


def paragraph_ids_of(result: Checked) -> list[str]:
    """Every paragraph id of a bundle's in-depth summary, in reading order."""
    return [own_id for section in detail_sections(result) for own_id in section.get("paragraph_ids") or []]


def paragraphs_hidden(result: Checked) -> list[str]:
    """The ids of this bundle's paragraphs that data/hidden.txt names."""
    return hidden.hidden_paragraphs(detail_sections(result))


def detail_shown(result: Checked) -> list[dict]:
    """The sections of a bundle's in-depth summary as a reader is offered them (none: it is not offered)."""
    return list(hidden.shown_detail(detail_sections(result), result.from_key, result.to_key) or [])


def hidden_count(result: Checked) -> int:
    """How many of a bundle's quiz questions data/hidden.txt keeps from readers."""
    return sum(1 for question in result.quiz or [] if hidden.is_hidden(question.get("id")))


def quiz_shown(result: Checked) -> int:
    """How many questions of a bundle's quiz a reader is offered (0: the quiz is not offered)."""
    return len(hidden.shown_questions(result.quiz) or [])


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
                f"(stage versions then: {made_under}; now: {versions.stage_versions_string()})"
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

    # -- the two optional parts (content_problems has checked them whole) --------
    result.detail = content.get("detail") or None
    result.quiz = content.get("quiz") or None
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
                        help="also list every paragraph of the in-depth summary and every quiz question, each with its id")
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
        for fault in result.faults:
            print(f"      FAULT: {fault}")
        for note in result.notes:
            print(f"      note: {note}")
        if args.quotes:
            for quote in result.quotes:
                length = "length unknown" if quote.chars is None else f"{quote.chars} of {quote.limit} characters"
                state = "" if quote.hidden is None else ("; hidden until approved" if quote.hidden else "; approved")
                print(f"        {quote.kind:<9}{quote.id}: {quote.book}{'' if quote.pinned else ' (NOT PINNED)'}; "
                      f"{length}{state}")
        if args.parts:
            for line in part_lines(result):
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
    orphans = sorted(approved - approvable)
    print("\nHidden until Qasim approves them (to show one, add its id to data/approved.txt):")
    if not waiting:
        print("  none")
    for key in sorted(waiting, key=lambda k: (number_of.get(k, 999), k)):
        number = number_of.get(key)
        print(f"  {'Night ' + str(number) if number else key[0] + ' to ' + key[1]}:")
        for quote_id, kind in sorted(waiting[key].items()):
            kind_name = "word of the night" if kind == "word" else "why it was revealed"
            print(f"    {quote_id}  ({kind_name})")
    print("Ids in data/approved.txt that match no quote in any bundle:")
    for quote_id in orphans:
        print(f"  {quote_id}")
    if not orphans:
        print("  none")

    # -- the hide list -------------------------------------------------------------
    listed = hidden.hidden_ids()
    question_ids = {q.get("id") for r in readable for q in r.quiz or []}
    detail_ids = {detail_id_of(r) for r in readable if r.detail}
    paragraph_ids = {own_id for r in readable for own_id in paragraph_ids_of(r)}
    hidden_here = sorted(listed & question_ids)
    hidden_details = sorted(listed & detail_ids)
    hidden_paragraphs = sorted(listed & paragraph_ids)
    hidden_orphans = sorted(listed - question_ids - detail_ids - paragraph_ids)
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
    for question_id in hidden_here:
        print(f"  {question_id}")
    for r in sorted((r for r in readable if detail_hidden(r)), key=order):
        print(f"  {detail_id_of(r)}  (the in-depth summary of {night_name(r)}, "
              f"{LANGUAGE_NAMES.get(r.language, r.language)}: not offered)")
    for r in sorted((r for r in readable if paragraphs_hidden(r)), key=order):
        gone = paragraphs_hidden(r)
        shown = detail_shown(r)
        sections = detail_sections(r)
        total = sum(len(section.get("paragraphs") or []) for section in sections)
        state = (
            "the summary is hidden whole as well" if detail_hidden(r)
            else f"{len(shown)} of {len(sections)} sections and {total - len(gone)} of {total} paragraphs shown" if shown
            else "too little left: not offered"
        )
        print(f"  {', '.join(gone)}  ({len(gone)} paragraph(s) of the in-depth summary of {night_name(r)}, "
              f"{LANGUAGE_NAMES.get(r.language, r.language)}: {state})")
    if not hidden_here and not hidden_details and not hidden_paragraphs:
        print("  none")
    for r in quizless:
        print(f"  note: {night_name(r)} ({LANGUAGE_NAMES.get(r.language, r.language)}) is left with fewer than "
              f"{hidden.QUIZ_LEAST} questions, so its quiz is not offered")
    for r in too_little:
        print(f"  note: {night_name(r)} ({LANGUAGE_NAMES.get(r.language, r.language)}) is left with fewer than "
              f"{hidden.DETAIL_LEAST_SECTIONS} sections or fewer than {hidden.DETAIL_LEAST_SHARE[0]} in "
              f"{hidden.DETAIL_LEAST_SHARE[1]} of its paragraphs, so its in-depth summary is not offered")
    print("Ids in data/hidden.txt that match no quiz question, no paragraph and no in-depth summary in any bundle:")
    for question_id in hidden_orphans:
        print(f"  {question_id}")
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
