"""Feature 7, why it was revealed (Prompt 2, "occasion of revelation").

For each listen-for verse, one Qaf search with the verse's Arabic text,
filtered to the occasions book (at most 3 a night). The quote may run to
five sentences and must hold the whole report with its attribution. It is
kept only when the model marks the passage as a report about that verse.
Most verses have none, and then nothing shows.

Occasion reports are exempt from the term filter, because they are
narrations by nature. Every report is saved hidden: it shows only after
Qasim adds its id to data/approved.txt, and only where the mosque has
switched "Why it was revealed" on.
"""

from __future__ import annotations

from ..providers.types import LLM
from ..translations import plain_text
from . import checks
from .lesson import STYLE_VERSE, verse_query
from .quoting import (
    PassageStore,
    Report,
    SearchBudget,
    choose_quote,
    quietly,
    quote_id,
    verse_subject,
)

FEATURE = "occasions"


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
    query_style: str = STYLE_VERSE,
    surah_names: dict[int, str] | None = None,
) -> list[dict]:
    """One report per listen-for verse that has one, in reading order."""
    if not occasions_book_id:
        report.note(FEATURE, "no pinned occasions book: why it was revealed skipped")
        return []
    surah_names = surah_names or {}
    found_reports: list[dict] = []
    for item in listen_for:
        if qaf.left(FEATURE) <= 0:
            break
        key = item["verse_key"]
        verse = verses.get(key)
        if verse is None or not (verse.text_simple or "").strip():
            continue
        with quietly(report, FEATURE, key):
            query = verse_query(verse, query_style, surah_names.get(verse.chapter, ""))
            found = qaf.search(FEATURE, query, book_ids=[occasions_book_id], limit=5)
            if not found:
                continue
            passage = passages.get(found[0].id)
            subject = verse_subject(
                key, verse.display_text, translation_name, plain_text(translations.get(key, ""))
            )
            quote = choose_quote(
                llm, checks.OCCASION, subject=subject, passage=passage,
                label=label, report=report, item=key,
            )
            if quote:
                passages.keep(passage.passage_id)
                found_reports.append(
                    {
                        "id": quote_id("occasion", key, quote["passage_id"], quote["sentences"]),
                        "verse_key": key,
                        **quote,
                    }
                )
    return found_reports
