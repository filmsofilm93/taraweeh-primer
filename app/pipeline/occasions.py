"""Feature 7, why it was revealed (Prompt 2, "occasion of revelation").

For each listen-for verse, one Qaf search filtered to the occasions book (at
most 3 a night). The quote may run to five sentences and must hold the whole
report with its attribution. It is kept only when the model marks the
passage as a report about that verse. Most verses have none, and then
nothing shows.

How the one search is used (changed after the first real runs, where no
report was ever found because the top result was never about the verse):

- A book of occasions heads each entry with the first few words of its
  verse and the verse's number, then gives the reports. So the search asks
  for the verse's opening words, not the whole verse, and for Qaf's full 20
  results (a search counts the same whatever the number).
- Code then looks through those results for a passage that really quotes
  the verse: its opening words with its number beside them, or a long
  stretch of it. Only such a passage is shown to Prompt 2. When there is
  none, the book has nothing on the verse, no model call is made, and
  nothing shows. That is the expected, common case.

Occasion reports are exempt from the term filter, because they are
narrations by nature. Every report is saved hidden: it shows only after
Qasim adds its id to data/approved.txt, and only where the mosque has
switched "Why it was revealed" on.
"""

from __future__ import annotations

from ..providers.types import LLM, QafPassage
from ..translations import plain_text
from . import arabic, checks
from .quoting import (
    PassageStore,
    Report,
    SearchBudget,
    choose_quote,
    note_long_quote,
    quietly,
    quote_id,
    verse_subject,
)

FEATURE = "occasions"
#: How many of the verse's first words make the search query.
OPENING_WORDS = 6
#: Qaf's most. A search counts once however many results it returns.
SEARCH_LIMIT = 20
#: Passages of one search that Prompt 2 may read (the same entry in two printings, say).
PASSAGES_TO_TRY = 2
#: The verse's number must stand this close after its quoted opening words.
NUMBER_WITHIN_CHARS = 160
#: Without the number beside it, this many of the verse's consonants in a row
#: (the whole verse, if it is shorter) still count as the verse being quoted.
LONG_QUOTATION = 20
#: Text that should follow the heading in the same passage for a report to be there.
ROOM_FOR_A_REPORT = 150


def opening_query(verse, words: int = OPENING_WORDS) -> str:
    """The Qaf query for a verse's entry: its first words, exactly as stored."""
    return " ".join((verse.text_simple or "").split()[:words])


def quoted_at(verse, text: str) -> arabic.Opening | None:
    """Where a passage quotes the verse as an entry on it would, or None.

    Either the verse's opening words with the verse's number shortly after
    them (the heading of its entry), or a long stretch of the verse from its
    first word (the verse recited inside its own report).
    """
    best: arabic.Opening | None = None
    for place in arabic.opening_matches(verse.text_simple, text):
        beside = text[place.end : place.end + NUMBER_WITHIN_CHARS]
        whole = len(arabic.consonants(verse.text_simple)[0])
        if arabic.has_number(beside, verse.number) or place.consonants >= min(whole, LONG_QUOTATION):
            if best is None or place.consonants > best.consonants:
                best = place
    return best


def report_passages(found: list[QafPassage], verse, limit: int = PASSAGES_TO_TRY) -> list[QafPassage]:
    """The search results that quote the verse, the likeliest to hold its report first.

    A passage where text follows the quoted verse comes before one that ends
    on the heading (there the report is in the next passage). Qaf's order
    decides between equals.
    """
    quoting: list[tuple[bool, int, QafPassage]] = []
    for rank, passage in enumerate(found):
        place = quoted_at(verse, passage.text)
        if place is not None:
            has_room = len(passage.text) - place.end >= ROOM_FOR_A_REPORT
            quoting.append((not has_room, rank, passage))
    return [passage for _, _, passage in sorted(quoting, key=lambda entry: entry[:2])][:limit]


def find_occasions(
    qaf: SearchBudget,
    llm: LLM,
    *,
    listen_for: list[dict],
    verses: dict,
    translations: dict[str, str],
    translation_name: str,
    occasions_book_id: str,
    passages: PassageStore,
    label: str,
    report: Report,
) -> list[dict]:
    """One report per listen-for verse that has one, in reading order."""
    if not occasions_book_id:
        report.note(FEATURE, "no pinned occasions book: why it was revealed skipped")
        return []
    found_reports: list[dict] = []
    for item in listen_for:
        if qaf.left(FEATURE) <= 0:
            break
        key = item["verse_key"]
        verse = verses.get(key)
        if verse is None or not (verse.text_simple or "").strip():
            continue
        with quietly(report, FEATURE, key):
            found = qaf.search(
                FEATURE, opening_query(verse), book_ids=[occasions_book_id], limit=SEARCH_LIMIT
            )
            likely = report_passages(found, verse)
            if not likely:
                report.note(
                    FEATURE,
                    f"{key}: none of the {len(found)} passages the search returned quotes this "
                    "verse, so the book is taken to have no report on it (the common case)",
                )
                continue
            subject = verse_subject(
                key, verse.display_text, translation_name, plain_text(translations.get(key, ""))
            )
            for hit in likely:
                passage = passages.get(hit.id)
                choice = choose_quote(
                    llm, checks.OCCASION, subject=subject, passage=passage,
                    label=label, report=report, item=key,
                )
                if choice is None:
                    continue
                if choice.over:
                    note_long_quote(
                        report, checks.OCCASION, key, choice,
                        because="a report is quoted whole or not at all",
                    )
                passages.keep(choice.passage_id)
                quote = choice.quote
                found_reports.append(
                    {
                        "id": quote_id("occasion", key, quote["passage_id"], quote["sentences"]),
                        "verse_key": key,
                        **quote,
                    }
                )
                break
    return found_reports
