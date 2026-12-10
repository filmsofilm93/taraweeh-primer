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
- Code then looks through those results for the passage that holds the
  verse's own entry: its opening words with its number in brackets beside
  them. Only such a passage is shown to Prompt 2. When there is none, the
  book has nothing on the verse, no model call is made, and nothing shows.
  That is the expected, common case.
- The opening words alone are not enough. Two verses can open with the same
  words (2:164 and 3:190 do), and on night 4 the report on the first was
  taken for the second. The number settles which verse an entry is on.
- A passage holds several entries, one after another. The sentences Prompt 2
  chooses must lie inside this verse's entry: from its heading to the next
  heading. A choice outside it is a report about another verse, and is
  refused.

Occasion reports are exempt from the term filter, because they are
narrations by nature. Every report is saved hidden: it shows only after
Qasim adds its id to data/approved.txt, and only where the mosque has
switched "Why it was revealed" on.
"""

from __future__ import annotations

from dataclasses import dataclass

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
NUMBER_WITHIN_CHARS = 80
#: Text that should follow the heading in the same passage for a report to be there.
ROOM_FOR_A_REPORT = 150


def opening_query(verse, words: int = OPENING_WORDS) -> str:
    """The Qaf query for a verse's entry: its first words, exactly as stored."""
    return " ".join((verse.text_simple or "").split()[:words])


@dataclass(frozen=True)
class Entry:
    """Where a passage holds the entry on one verse."""

    start: int  # where the verse's opening words start
    end: int  # just after the verse's number
    next_start: int | None  # where the next entry's heading starts, if the passage has one


def entry_at(verse, text: str) -> Entry | None:
    """The entry on this verse in a passage, or None when the passage has none.

    An entry is headed by the verse's opening words with the verse's number
    in brackets shortly after them. The next number alone in square or
    ornate brackets after that belongs to the next entry's heading (this is
    how the printings on Qaf set their headings; in a printing that used
    such brackets for something else the entry would only be cut shorter,
    never made longer).
    """
    for place in arabic.opening_matches(verse.text_simple, text):
        beside = text[place.end : place.end + NUMBER_WITHIN_CHARS]
        number_end = arabic.verse_number_end(beside, verse.number)
        if number_end is not None:
            end = place.end + number_end
            return Entry(place.start, end, arabic.next_bracketed_number(text, end))
    return None


def entry_sentences(sentences: list[str], entry: Entry) -> tuple[int, int]:
    """The first and last sentence numbers (from 1) that belong to an entry.

    The sentences of a stored passage join back into its text, so each
    one's place in the text is known. The entry runs from the sentence that
    holds its heading to the sentence before the one that holds the next
    heading.
    """
    first = last = None
    at = 0
    for number, sentence in enumerate(sentences, start=1):
        after = at + len(sentence)
        if first is None and entry.start < after:
            first = number
        if entry.next_start is not None and last is None and entry.next_start < after:
            last = number - 1
        at = after
    first = first or 1
    if last is None:
        last = len(sentences)
    return first, max(first, last)


def outside_entry(numbers: list[int], sentences: list[str], entry: Entry) -> list[str]:
    """Why chosen sentences cannot be this verse's report (an empty list when they can)."""
    first, last = entry_sentences(sentences, entry)
    if numbers and first <= min(numbers) and max(numbers) <= last:
        return []
    return [
        f"quote_sentences {numbers} are not inside this verse's own entry in the passage, which "
        f"is sentences {first} to {last}; sentences outside it report on another verse. Choose "
        'within the entry, or answer "on_subject": false if it holds no report'
    ]


def report_passages(found: list[QafPassage], verse, limit: int = PASSAGES_TO_TRY) -> list[QafPassage]:
    """The search results that hold the verse's entry, the likeliest to hold its report first.

    A passage where text follows the heading comes before one that ends on
    it (there the report is in the next passage). Qaf's order decides
    between equals.
    """
    holding: list[tuple[bool, int, QafPassage]] = []
    for rank, passage in enumerate(found):
        entry = entry_at(verse, passage.text)
        if entry is not None:
            has_room = len(passage.text) - entry.end >= ROOM_FOR_A_REPORT
            holding.append((not has_room, rank, passage))
    return [passage for _, _, passage in sorted(holding, key=lambda item: item[:2])][:limit]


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
                    f"{key}: none of the {len(found)} passages the search returned holds an entry "
                    "on this verse, so the book is taken to have no report on it (the common case)",
                )
                continue
            subject = verse_subject(
                key, verse.display_text, translation_name, plain_text(translations.get(key, ""))
            )
            for hit in likely:
                passage = passages.get(hit.id, [occasions_book_id], stage=FEATURE, item=key)
                if passage is None:  # not from the pinned occasions book: noted in the report
                    continue
                sentences = list(passage.sentences or [])
                entry = entry_at(verse, "".join(sentences))
                if entry is None:  # the stored copy differs from the search result: not relied on
                    continue
                choice = choose_quote(
                    llm, checks.OCCASION, subject=subject, passage=passage,
                    label=label, report=report, item=key,
                    also=lambda numbers, s=sentences, e=entry: outside_entry(numbers, s, e),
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
