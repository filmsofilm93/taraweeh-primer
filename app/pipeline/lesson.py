"""Step 4 of the pipeline: find the lesson (Prompt 2, "lesson on a verse").

For each listen-for verse in turn, until one gives a usable result: search
Qaf with the verse's simple Arabic text, filtered to the pinned tafsir books
and the tafsir genre; fetch the top passage with its neighbours; split it
into numbered sentences; let the model pick. Code slices the quote from the
stored passage. At most 3 searches a night. A passage from any book but the
pinned ones is never read, whatever the search returned.

The lesson sits on a phone card, so it should be short (checks.LESSON). One
search returns several passages: the same place in other printings of the
book, and the other pinned author on the same verse. When the top passage
only offers a long quotation, the next ones that quote the verse are read
too, and then the next listen-for verse, before a long one is settled for.
No extra search is made for this. A night never goes without a lesson
because the only usable one was long: the shortest is kept and the report
says so.
"""

from __future__ import annotations

from ..providers.types import LLM, QafPassage
from ..translations import plain_text
from . import arabic, checks
from .quoting import (
    Choice,
    PassageStore,
    Report,
    SearchBudget,
    choose_quote,
    note_long_quote,
    quietly,
    quote_id,
    verse_subject,
)

FEATURE = "lesson"
#: Results of one verse's search that Prompt 2 may read, best first.
PASSAGES_TO_TRY = 3

#: How the search query is built. The verse test (scripts/verse_test.py)
#: decides which one is used: the verse's Arabic alone, or the same with the
#: surah's Arabic name and the verse number added.
STYLE_VERSE = "verse"
STYLE_VERSE_AND_SURAH = "verse+surah"
QUERY_STYLES = (STYLE_VERSE, STYLE_VERSE_AND_SURAH)
DEFAULT_QUERY_STYLE = STYLE_VERSE


def verse_query(verse, style: str = DEFAULT_QUERY_STYLE, surah_name_arabic: str = "") -> str:
    """The Qaf query for a verse: its simple Arabic text, exactly as stored.

    With ``verse+surah`` the surah's Arabic name (from the ``chapter`` table)
    and the verse number follow the text. Without a stored name the plain
    style is used, because code never types an Arabic name itself.
    """
    text = (verse.text_simple or "").strip()
    if style == STYLE_VERSE_AND_SURAH and surah_name_arabic:
        return f"{text} {surah_name_arabic} {verse.number}"
    return text


def candidates(found: list[QafPassage], verse_text: str, limit: int = PASSAGES_TO_TRY) -> list[QafPassage]:
    """Which of one search's results to read, and in what order.

    Passages that quote the verse come first, in Qaf's order; the rest keep
    their order behind them (the top result can be the continuation of a
    commentary whose verse was quoted a passage earlier). After the first,
    a passage by another author is preferred to a second printing of the
    same book, because another printing mostly repeats the same words.
    """
    quoting = [p for p in found if arabic.quotes_verse(verse_text, p.text)]
    ranked = quoting + [p for p in found if p not in quoting]
    if not ranked:
        return []
    chosen = [ranked[0]]
    other_author = next((p for p in ranked[1:] if p.author_id != ranked[0].author_id), None)
    if other_author is not None:
        chosen.append(other_author)
    chosen += [p for p in ranked[1:] if p not in chosen]
    return chosen[:limit]


def find_lesson(
    qaf: SearchBudget,
    llm: LLM,
    *,
    listen_for: list[dict],
    verses: dict,
    translations: dict[str, str],
    translation_name: str,
    book_ids: list[str],
    genre: str,
    passages: PassageStore,
    label: str,
    report: Report,
    query_style: str = DEFAULT_QUERY_STYLE,
    surah_names: dict[int, str] | None = None,
) -> dict | None:
    """The lesson quote: the first one short enough for the card, else the shortest usable one."""
    if not book_ids:
        report.note(FEATURE, "no pinned tafsir book: lesson skipped")
        return None
    surah_names = surah_names or {}
    long_one: tuple[Choice, str] | None = None  # the shortest over-long choice, and its verse
    for item in listen_for:
        if qaf.left(FEATURE) <= 0:
            break
        key = item["verse_key"]
        verse = verses.get(key)
        if verse is None or not (verse.text_simple or "").strip():
            report.drop(FEATURE, key, "the verse has no stored Arabic text to search with")
            continue
        with quietly(report, FEATURE, key):
            query = verse_query(verse, query_style, surah_names.get(verse.chapter, ""))
            found = qaf.search(FEATURE, query, book_ids=book_ids, genres=[genre], limit=5)
            if not found:
                report.drop(FEATURE, key, "the search found no passage")
                continue
            subject = verse_subject(
                key, verse.display_text, translation_name, plain_text(translations.get(key, ""))
            )
            for hit in candidates(found, verse.text_simple):
                passage = passages.get(hit.id, book_ids, stage=FEATURE, item=key)
                if passage is None:  # not from a pinned book: noted in the report
                    continue
                choice = choose_quote(
                    llm, checks.LESSON, subject=subject, passage=passage,
                    label=label, report=report, item=key,
                )
                if choice is None:
                    continue
                if not choice.over:
                    return _lesson(key, choice, passages)
                if long_one is None or choice.chars < long_one[0].chars:
                    long_one = (choice, key)
    if long_one is None:
        return None
    choice, key = long_one
    note_long_quote(report, checks.LESSON, key, choice)
    return _lesson(key, choice, passages)


def _lesson(key: str, choice: Choice, passages: PassageStore) -> dict:
    passages.keep(choice.passage_id)
    quote = choice.quote
    return {
        "id": quote_id("lesson", key, quote["passage_id"], quote["sentences"]),
        "verse_key": key,
        **quote,
    }
