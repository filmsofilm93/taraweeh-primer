"""Step 4 of the pipeline: find the lesson (Prompt 2, "lesson on a verse").

For each listen-for verse in turn, until one gives a usable result: search
Qaf with the verse's simple Arabic text, filtered to the pinned tafsir books
and the tafsir genre; fetch the top passage with its neighbours; split it
into numbered sentences; let the model pick. Code slices the quote from the
stored passage. At most 3 searches a night.
"""

from __future__ import annotations

from ..providers.types import LLM
from ..translations import plain_text
from . import checks
from .quoting import (
    PassageStore,
    Report,
    SearchBudget,
    choose_quote,
    quietly,
    quote_id,
    verse_subject,
)

FEATURE = "lesson"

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
    """The lesson quote for the first listen-for verse that yields one, or None."""
    if not book_ids:
        report.note(FEATURE, "no pinned tafsir book: lesson skipped")
        return None
    surah_names = surah_names or {}
    for item in listen_for:
        if qaf.left(FEATURE) <= 0:
            break
        key = item["verse_key"]
        verse = verses.get(key)
        if verse is None or not (verse.text_simple or "").strip():
            report.drop(FEATURE, key, "the verse has no stored Arabic text to search with")
            continue
        lesson = None
        with quietly(report, FEATURE, key):
            query = verse_query(verse, query_style, surah_names.get(verse.chapter, ""))
            found = qaf.search(FEATURE, query, book_ids=book_ids, genres=[genre], limit=5)
            if not found:
                report.drop(FEATURE, key, "the search found no passage")
                continue
            passage = passages.get(found[0].id)
            subject = verse_subject(
                key, verse.display_text, translation_name, plain_text(translations.get(key, ""))
            )
            quote = choose_quote(
                llm, checks.LESSON, subject=subject, passage=passage,
                label=label, report=report, item=key,
            )
            if quote:
                passages.keep(passage.passage_id)
                lesson = {
                    "id": quote_id("lesson", key, quote["passage_id"], quote["sentences"]),
                    "verse_key": key,
                    **quote,
                }
        if lesson:
            return lesson
    return None
