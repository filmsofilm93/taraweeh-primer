"""The verse test: can a Qaf search find the commentary on one specific verse?

The build brief ("The verse test comes first") makes the source of every
night's lesson depend on this. Run it from the project folder, with the
virtual environment on:

    python scripts/verse_test.py              # prints the result and writes data/verse_test.md
    python scripts/verse_test.py --dry-run    # only saved answers: sends nothing, writes nothing

What it does:

1. Takes ten varied verses from surahs 1 and 2, short ones included.
2. For each, searches Qaf with the verse's simple Arabic text (from the
   stored Quran), filtered to ONE pinned book (the first tafsir author in
   data/sources.json: Tafsir Ibn Kathir) and to the tafsir genre.
3. Fetches the top passage with its neighbours (not a search, not counted)
   and decides in code whether it is that book's commentary on that verse.
4. With fewer than 8 passes, runs the ten once more with the surah's Arabic
   name and the verse number added to the query.
5. Prints every result so Qasim can judge, and writes the same text to
   data/verse_test.md.

Cost: one Qaf search per verse per round (10, or 20 with the second round).
Answers are saved in data/cache/, so running it again costs nothing.
--max-searches (default 25) stops the run before it could send more.

--dry-run reads the saved answers and the stored Quran and nothing else. It
sends nothing to Qaf or to the Quran API, so it needs no key, and it writes
nothing: no file, and no table or row in the database (which is opened
read-only). It prints its result and leaves data/verse_test.md alone.

How a pass is decided is written into the output, and in `judge()` below.
No verse or book text in this file or its output is typed by hand: the
verse comes from the stored Quran and every passage from Qaf.
"""

from __future__ import annotations

import argparse
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import db, quran_store  # noqa: E402
from app.config import DATA_DIR  # noqa: E402
from app.models import Verse  # noqa: E402
from app.providers import ProviderNotConfigured, get_qaf, get_qaf_offline  # noqa: E402
from app.providers.qaf import QafError  # noqa: E402
from app.providers.types import QafBudgetReached, QafPassage  # noqa: E402
from app.quran_meta import get_meta  # noqa: E402
from app.sources import get_sources  # noqa: E402
from scripts import _readonly  # noqa: E402

#: Ten varied verses from surahs 1 and 2: four short, three middling, three long.
VERSES = ("1:2", "1:5", "2:2", "2:21", "2:30", "2:43", "2:153", "2:183", "2:255", "2:286")
PASS_MARK = 8
RESULTS = 5  # results asked for per search (a search costs the same whatever the number)
RADIUS = 5  # neighbours fetched each side of the top passage (Qaf's maximum)
OUT = DATA_DIR / "verse_test.md"

# The thresholds of the decision, counted in consonants (see consonants()).
MIN_STRETCH = 8  # a shorter match is treated as chance
FULL_STRETCH = 25  # this many in a row is a quotation (about seven words)
QUOTED_SHARE = 0.6  # ...or this share of the verse found in stretches
PLACE_STRETCH = 15  # for the verse before or after: this many in a row
PLACE_SHARE = 0.5


# --------------------------------------------------------------------------
# Comparing Arabic written two ways

_NOT_COUNTED = set("ءآأؤإئاويىـ") | {"ی"}
_SAME = {"ة": "ه", "ک": "ك"}


def consonants(text: str) -> tuple[str, list[int]]:
    """The consonants of an Arabic text, in order, and where each one sits.

    A printed tafsir writes a verse with vowel marks and often in Quran
    spelling; the stored simple text has neither. Dropping the marks, the
    hamzas and the letters alif, waw and ya (which the two spellings use
    differently) leaves a skeleton both share.
    """
    letters: list[str] = []
    places: list[int] = []
    for place, char in enumerate(unicodedata.normalize("NFC", text)):
        char = _SAME.get(char, char)
        if "ء" <= char <= "ي" and char not in _NOT_COUNTED:
            letters.append(char)
            places.append(place)
    return "".join(letters), places


@dataclass
class Quote:
    """How much of a verse was found in a text."""

    length: int = 0  # consonants in the verse
    covered: int = 0  # of them, found in stretches of MIN_STRETCH or more
    longest: int = 0  # the longest unbroken stretch
    starts_at: int | None = None  # where that stretch starts in the text (character)

    @property
    def share(self) -> float:
        return self.covered / self.length if self.length else 0.0

    def is_quotation(self) -> bool:
        if not self.length:
            return False
        return self.longest >= min(self.length, FULL_STRETCH) or self.share >= QUOTED_SHARE

    def is_nearby(self) -> bool:
        if not self.length:
            return False
        return self.longest >= min(self.length, PLACE_STRETCH) or self.share >= PLACE_SHARE


def find_quote(verse_text: str, text: str) -> Quote:
    verse, _ = consonants(verse_text)
    other, places = consonants(text)
    quote = Quote(length=len(verse))
    if not verse or not other:
        return quote
    floor = min(len(verse), MIN_STRETCH)
    matcher = SequenceMatcher(None, verse, other, autojunk=False)
    for block in matcher.get_matching_blocks():
        if block.size >= floor:
            quote.covered += block.size
            if block.size > quote.longest:
                quote.longest, quote.starts_at = block.size, places[block.b]
    return quote


# --------------------------------------------------------------------------
# One verse


@dataclass
class Outcome:
    key: str
    words: int
    verse_text: str
    query: str
    passed: bool = False
    why: str = ""
    top: QafPassage | None = None
    here: Quote = field(default_factory=Quote)
    before_index: int | None = None  # which earlier passage quotes the verse (1 = the one just before)
    place: str = ""  # which neighbouring verse was found around the passage
    others: list[tuple[QafPassage, bool]] = field(default_factory=list)  # results 2.., quotes the verse?
    first_quoting: int | None = None  # rank of the first result that quotes the verse
    error: str = ""


def edition(passage: QafPassage) -> str:
    """Which printing of the book a passage is from (the printed-page link names it)."""
    found = re.search(r"/book/(\d+)", passage.turath_url or "")
    return found.group(1) if found else "?"


def judge(outcome: Outcome, passage: QafPassage, neighbours: dict[str, str]) -> None:
    """Decide whether the top passage is the book's commentary on the verse.

    Two things must both hold:

    1. The verse is quoted. Either the top passage itself contains the verse
       (FULL_STRETCH consonants in a row, or the whole verse if it is
       shorter, or QUOTED_SHARE of the verse in stretches), or it does not
       but one of the two passages just before it does and the next verse
       has not been quoted since: then the top passage is the continuation
       of that verse's commentary.
    2. It is the verse's own place in the book. The passage or its
       neighbours (RADIUS each side) also quote the verse before or the
       verse after. A tafsir walks through the verses in order, so this
       tells the verse's own commentary from a place that only cites the
       verse while explaining another.
    """
    verse = outcome.verse_text
    outcome.here = find_quote(verse, passage.text)
    quoted = outcome.here.is_quotation()
    if not quoted:
        before = list(passage.before)  # reading order: the last one is just before the passage
        for back in (1, 2):
            if len(before) >= back and find_quote(verse, before[-back].text).is_quotation():
                since = [n.text for n in before[len(before) - back + 1 :]] + [passage.text]
                following = neighbours.get("after", "")
                if following and any(find_quote(following, text).is_quotation() for text in since):
                    outcome.why = (
                        f"the verse is quoted {back} passage(s) earlier, but the next verse has been "
                        "quoted since: the top passage has moved on"
                    )
                    return
                outcome.before_index = back
                quoted = True
                break
    if not quoted:
        outcome.why = "the top passage does not quote the verse, nor do the two passages before it"
        return

    around = "\n".join([n.text for n in passage.before] + [passage.text] + [n.text for n in passage.after])
    for side, label in (("before", "the verse before"), ("after", "the verse after")):
        text = neighbours.get(side, "")
        if text and find_quote(text, around).is_nearby():
            outcome.place = label
            break
    if not outcome.place:
        outcome.why = (
            "the verse is quoted, but neither the verse before nor the verse after is quoted "
            "around it: this looks like a citation inside the commentary on another verse"
        )
        return
    outcome.passed = True
    where = (
        "the top passage quotes the verse"
        if outcome.before_index is None
        else f"the verse is quoted {outcome.before_index} passage(s) earlier and the top passage continues its commentary"
    )
    outcome.why = f"{where}, and {outcome.place} is quoted around it"


def run_verse(qaf, session, key: str, query: str, book_id: str, genre: str, label: str) -> Outcome:
    meta = get_meta()
    verse = quran_store.get_verses(session, key, key)[0]
    outcome = Outcome(key=key, words=len(verse.text_simple.split()), verse_text=verse.text_simple, query=query)
    neighbours: dict[str, str] = {}
    for side, other in (("before", meta.prev_key(key)), ("after", meta.next_key(key))):
        if other:
            rows = quran_store.get_verses(session, other, other)
            if rows:
                neighbours[side] = rows[0].text_simple

    results = qaf.search(query, book_ids=[book_id], genres=[genre], limit=RESULTS, label=label)
    if not results:
        outcome.why = "the search returned nothing"
        return outcome
    for rank, result in enumerate(results, 1):
        quotes = find_quote(outcome.verse_text, result.text).is_quotation()
        if quotes and outcome.first_quoting is None:
            outcome.first_quoting = rank
        if rank > 1:
            outcome.others.append((result, quotes))
    outcome.top = qaf.get_passage(results[0].id, radius=RADIUS)
    judge(outcome, outcome.top, neighbours)
    return outcome


# --------------------------------------------------------------------------
# The printout


def status(outcome: Outcome) -> str:
    if outcome.error:
        return "not searched"
    return "PASS" if outcome.passed else "FAIL"


def word_start(text: str, place: int) -> int:
    """Step back from a consonant to the start of its word (an opening alif is not a consonant)."""
    while place > 0 and not text[place - 1].isspace() and text[place - 1] not in "﴿«([{":
        place -= 1
    return place


def also_showed(outcomes: list[Outcome]) -> list[str]:
    """Two facts about how Qaf holds the book, counted from this run's own results."""
    searched = [o for o in outcomes if o.top is not None]
    if not searched:
        return []
    printings = sorted(
        {edition(o.top) for o in searched} | {edition(r) for o in searched for r, _ in o.others},
        key=lambda name: (len(name), name),
    )
    sizes = [len(o.top.text) for o in searched]
    repeats = sum(1 for o in searched for _, quotes in o.others if quotes)
    others = sum(len(o.others) for o in searched)
    late = [
        f"{o.key} at character {o.here.starts_at + 1:,} of {len(o.top.text):,}"
        for o in searched
        if o.here.starts_at is not None and o.here.starts_at > 200
    ]
    lines = [
        "## What else this run showed",
        "",
        f"- **Qaf holds this one book in {len(printings)} printings** (turath.io book numbers "
        f"{', '.join(printings)}). {repeats} of the {others} lower results quote the same verse, "
        "mostly the same place in another printing. So the results after the first are near-copies, "
        "and the volume and page in a citation depend on which printing ranks first.",
        f"- **A passage is a stretch of running text ({min(sizes):,} to {max(sizes):,} characters in "
        "this run), not one verse's commentary.** It can begin in the commentary on the verse before. "
        + (
            f"In {len(late)} of {len(searched)} top passages the verse is first quoted more than 200 "
            f"characters in ({'; '.join(late)}). "
            if late
            else ""
        )
        + "The commentary on a verse starts where the verse is quoted and runs on into the next "
        "passages, so a lesson should be picked from there on, not from the top of the passage.",
        "",
    ]
    return lines


def one_line(text: str, limit: int) -> str:
    return " ".join(text.split())[:limit]


def describe(outcome: Outcome) -> list[str]:
    lines = [f"### {outcome.key}: {status(outcome)}", ""]
    lines.append(f"- The verse ({outcome.words} words, simple script, from the stored Quran):")
    lines.append(f"  > {outcome.verse_text}")
    if outcome.query != outcome.verse_text:
        lines.append("- Searched with:")
        lines.append(f"  > {one_line(outcome.query, 400)}")
    if outcome.error:
        lines += [f"- Not searched: {outcome.error}", ""]
        return lines
    top = outcome.top
    if top is None:
        lines += [f"- Decision: {outcome.why}.", ""]
        return lines
    lines.append(f"- Top passage: {top.title_en or top.book_title}")
    if top.title_ar:
        lines.append(f"  - In Arabic: {top.title_ar}")
    lines.append(f"  - On Qaf: {top.url}")
    if top.turath_url:
        lines.append(f"  - The printed page: {top.turath_url}")
    lines.append(f"- First 200 characters of the passage ({len(top.text):,} characters in all):")
    lines.append(f"  > {one_line(top.text, 200)}")
    here = outcome.here
    if here.longest:
        lines.append(
            f"- Found in the passage: {here.covered} of the verse's {here.length} consonants "
            f"({here.share:.0%}), the longest unbroken stretch {here.longest}, starting at "
            f"character {(here.starts_at or 0) + 1:,}."
        )
        if (here.starts_at or 0) > 200:
            lines.append("- From where the verse is quoted (200 characters):")
            lines.append(f"  > {one_line(top.text[word_start(top.text, here.starts_at) :], 200)}")
    else:
        lines.append("- Found in the passage: no stretch of the verse.")
    lines.append(f"- Decision: {outcome.why}.")
    if outcome.others:
        lines.append("- The other results:")
        for rank, (result, quotes) in enumerate(outcome.others, 2):
            lines.append(
                f"  {rank}. {result.title_en} (printing {edition(result)}): "
                f"{'quotes the verse' if quotes else 'does not quote the verse'}. {result.url}"
            )
    lines.append("")
    return lines


def table(outcomes: list[Outcome]) -> list[str]:
    lines = [
        "| Verse | Words | Result | Top passage | Printing | Verse quoted in result no. |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for o in outcomes:
        title = (o.top.title_en if o.top else "") or (o.error or "none")
        printing = edition(o.top) if o.top else ""
        first = "" if o.error else (str(o.first_quoting) if o.first_quoting else "none of them")
        lines.append(f"| {o.key} | {o.words} | {status(o)} | {title} | {printing} | {first} |")
    return lines


def verdict(first: int, second: int | None) -> list[str]:
    if first >= PASS_MARK:
        return [
            f"**{first} of {len(VERSES)} verses passed. The pass mark is {PASS_MARK}, so lessons use Qaf:** "
            "a search with the verse's own Arabic text, filtered to the pinned tafsir book, lands on "
            "that book's commentary on the verse.",
        ]
    if second is not None and second >= PASS_MARK:
        return [
            f"**{first} of {len(VERSES)} passed with the verse text alone, and {second} of {len(VERSES)} "
            f"with the surah's Arabic name and the verse number added. The pass mark is {PASS_MARK}, so "
            "lessons use Qaf, and each lesson search adds the surah name and verse number.**",
        ]
    retry = "" if second is None else f", and {second} of {len(VERSES)} with the surah name and verse number added"
    return [
        f"**{first} of {len(VERSES)} verses passed{retry}. The pass mark is {PASS_MARK}, so by the "
        "brief's rule lessons use the Quran Foundation's tafsir data instead of Qaf, and "
        '"Why it was revealed" is judged by its own results.** Go deeper, the prep sheet and word '
        "of the night search by topic or by word and do not depend on this test.",
    ]


HOW = f"""A verse passes when two things both hold, decided in code (`judge()` in scripts/verse_test.py):

1. **The verse is quoted.** The top passage contains the verse: {FULL_STRETCH} of its consonants in a
   row (the whole verse, if it is shorter), or {QUOTED_SHARE:.0%} of the verse in stretches of {MIN_STRETCH} or more.
   Or it does not, but one of the two passages just before it does and the next verse has not
   been quoted since: then the top passage is the continuation of that verse's commentary.
2. **It is the verse's own place in the book.** The passage or its neighbours ({RADIUS} each side) also
   quote the verse before or the verse after. A tafsir walks through the verses in order, so this
   tells the verse's own commentary from a place that only cites the verse while explaining another.

Texts are compared by their consonants only: the book prints verses with vowel marks and often in
Quran spelling, the stored simple text has neither, so the marks, the hamzas and the letters alif,
waw and ya are left out on both sides. This is a mechanical check. The passages are printed below
so that Qasim can judge each one by eye."""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The verse test (see the top of this file).")
    parser.add_argument("--max-searches", type=int, default=25, help="stop before sending more real searches than this")
    parser.add_argument("--dry-run", action="store_true", help="use saved answers only; send no search")
    parser.add_argument("--no-write", action="store_true", help="print only; leave data/verse_test.md alone")
    args = parser.parse_args(argv)

    sources = get_sources()
    pinned = next((a for a in sources.tafsir_authors if a.book_id), None)
    if pinned is None:
        print("No tafsir author with a pinned book is named in data/sources.json.")
        return 2
    if args.dry_run:
        # Saved answers only: no key is needed, nothing is sent, and the database is
        # opened read-only, so nothing in it can be created or changed.
        qaf = get_qaf_offline()
        url = _readonly.readonly_url()
        stored = False
        if url is not None:
            db.init_engine(url)
            if Verse.__tablename__ in _readonly.tables(db.get_engine()):
                with db.session_scope() as session:
                    stored = all(quran_store.get_verses(session, key, key) for key in VERSES)
        if not stored:
            print(
                "The stored Quran is not in the database yet, and --dry-run creates nothing.\n"
                "Start the app once (python main.py) or run: python scripts/import_quran.py --no-api\n"
                "Then run this again."
            )
            return 2
    else:
        try:
            qaf = get_qaf()
        except ProviderNotConfigured as exc:
            print(exc)
            return 2
        db.init_engine()
        db.create_all()
        with db.session_scope() as session:
            quran_store.load_local(session)
        with db.session_scope() as session:  # surah names for the second round, from the Quran API
            for surah in sorted({int(key.split(":")[0]) for key in VERSES}):
                quran_store.ensure_range(session, f"{surah}:1", f"{surah}:1")

    started = qaf.searches_this_week()
    limit = 0 if args.dry_run else args.max_searches

    def run_round(make_query, label: str) -> list[Outcome]:
        outcomes: list[Outcome] = []
        with db.session_scope() as session:
            chapters = quran_store.get_chapters(session)
            for key in VERSES:
                verse = quran_store.get_verses(session, key, key)[0]
                query = make_query(key, verse.text_simple, chapters)
                # A saved answer costs nothing; a new one must fit the allowance.
                saved = qaf.search_is_saved(
                    query, book_ids=[pinned.book_id], genres=[sources.tafsir_genre], limit=RESULTS
                )
                if not saved and qaf.searches_this_week() - started >= limit:
                    outcome = Outcome(key=key, words=len(verse.text_simple.split()), verse_text=verse.text_simple, query=query)
                    outcome.error = (
                        "no saved answer, and --dry-run sends nothing"
                        if args.dry_run
                        else f"the run's limit of {args.max_searches} searches was reached"
                    )
                    outcomes.append(outcome)
                    continue
                try:
                    outcomes.append(
                        run_verse(qaf, session, key, query, pinned.book_id, sources.tafsir_genre, f"{label} {key}")
                    )
                except QafBudgetReached as exc:
                    outcome = Outcome(key=key, words=len(verse.text_simple.split()), verse_text=verse.text_simple, query=query)
                    outcome.error = str(exc)
                    outcomes.append(outcome)
                except QafError:
                    if not args.dry_run:
                        raise
                    # The search is saved but the passage it led to is not.
                    outcome = Outcome(key=key, words=len(verse.text_simple.split()), verse_text=verse.text_simple, query=query)
                    outcome.error = "its top passage is not among the saved answers, and --dry-run sends nothing"
                    outcomes.append(outcome)
        return outcomes

    def plain(key, text, chapters):
        return text

    def with_name(key, text, chapters):
        surah, number = key.split(":")
        chapter = chapters.get(int(surah))
        name = chapter.name_arabic if chapter else ""
        return f"سورة {name} آية {number}: {text}" if name else f"{key}: {text}"

    first = run_round(plain, "verse test")
    first_passes = sum(o.passed for o in first)
    second: list[Outcome] | None = None
    if first_passes < PASS_MARK and not any(o.error for o in first):
        second = run_round(with_name, "verse test, second round")
    second_passes = sum(o.passed for o in second) if second is not None else None
    used = qaf.searches_this_week() - started
    skipped = sum(1 for o in first + (second or []) if o.error)
    if skipped:
        result = [
            f"**The test did not finish: {skipped} searches were not made, so this run settles nothing.** "
            "See the reason beside each verse below.",
        ]
    else:
        result = verdict(first_passes, second_passes)

    now = datetime.now(timezone.utc).strftime("%d %b %Y, %H:%M UTC")
    lines = [
        "# The verse test",
        "",
        f"Run by `scripts/verse_test.py` on {now}. Nothing here was typed by hand: each verse comes "
        "from the stored Quran and each passage from Qaf.",
        "",
        "**The question.** Given a verse's Arabic text, does a Qaf search find the commentary on that very verse?",
        "",
        f"**The search.** The verse's simple Arabic text, filtered to one book, {pinned.book_name or 'the pinned tafsir'} "
        f"by {pinned.name} (Qaf book id `{pinned.book_id}`), and to the genre `{sources.tafsir_genre}`. "
        f"The top {RESULTS} results were asked for; the top one is judged.",
        "",
        "## Result",
        "",
        *result,
        "",
        f"Qaf searches this run sent: {used} (saved answers cost nothing). "
        f"The app's count for the last seven days: {qaf.searches_this_week():,} of its stop at 2,000.",
        "",
        *also_showed(first),
        "## How a pass is decided",
        "",
        HOW,
        "",
        "## Round 1: the verse text alone",
        "",
        *table(first),
        "",
    ]
    for outcome in first:
        lines += describe(outcome)
    if second is not None:
        lines += [
            "## Round 2: the surah's Arabic name and the verse number added",
            "",
            *table(second),
            "",
        ]
        for outcome in second:
            lines += describe(outcome)

    text = "\n".join(lines).rstrip() + "\n"
    print(text)
    unfinished = bool(skipped)
    if args.no_write or args.dry_run or unfinished:
        if unfinished and not args.dry_run:
            print("Not every verse was searched, so data/verse_test.md was left as it was.")
    else:
        OUT.write_text(text, encoding="utf-8")
        print(f"Written to {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
