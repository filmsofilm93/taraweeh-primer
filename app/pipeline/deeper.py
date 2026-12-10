"""Feature 3, go deeper: up to two tafsir quotes on each theme (Prompts 4 and 2).

Prompt 4 turns each theme into one Arabic search phrase. Qaf is searched
once per theme (at most 5 a night), filtered to the pinned tafsir books and
the tafsir genre. Prompt 2 is run on the top passage from each pinned
author, and the usable quotes are kept, at most two a theme. A quote longer
than checks.THEME allows is dropped, and the theme may go without.

The search phrase is the one piece of Arabic the model writes. It is sent to
Qaf as a query and goes nowhere else: it is never stored and never shown.

Prompt 4 has a stage of its own ("phrases"), apart from Prompt 2's
("deeper"). A model reply is cached on its stage's version, so a change to
Prompt 2 leaves the search phrases as they were, and with them the Qaf
searches already paid for.
"""

from __future__ import annotations

from ..providers.types import LLM, LLMError, QafPassage
from . import checks, prompts
from .quoting import PassageStore, Report, SearchBudget, choose_quote, quietly, quote_id, theme_subject

FEATURE = "deeper"
PHRASES_STAGE = "phrases"
MAX_QUOTES_PER_THEME = 2
PHRASE_WORDS = (4, 10)
#: A phrase is only a search query: nobody reads it. One still a word or two
#: outside the brief's 4 to 10 after the second try is used all the same,
#: and the report says so, because without a phrase the theme gets no quotes.
PHRASE_WORDS_TOLERATED = (3, 12)
#: Enough results for each pinned author to appear at least once.
SEARCH_LIMIT = 10


def _phrase_problems(
    reply, theme_count: int, near: dict[int, str] | None = None
) -> tuple[dict[int, str], list[str]]:
    """Sort a Prompt 4 reply into usable phrases by theme number, and problems.

    A phrase a word or two outside its size is a problem too, but it is also
    put in ``near`` (when given) for the caller to fall back on.
    """
    if isinstance(reply, dict):  # tolerate {"phrases": [...]} around the list
        lists = [v for v in reply.values() if isinstance(v, list)]
        reply = lists[0] if len(lists) == 1 else None
    if not isinstance(reply, list):
        return {}, ["the reply is not a JSON list"]
    phrases: dict[int, str] = {}
    problems: list[str] = []
    low, high = PHRASE_WORDS
    least, most = PHRASE_WORDS_TOLERATED
    for entry in reply:
        number = entry.get("theme") if isinstance(entry, dict) else None
        phrase = entry.get("query_ar") if isinstance(entry, dict) else None
        if not isinstance(number, int) or isinstance(number, bool) or not 1 <= number <= theme_count:
            problems.append(f"theme number {number!r} is not one of 1 to {theme_count}")
            continue
        if not isinstance(phrase, str) or not phrase.strip():
            problems.append(f"theme {number} has no search phrase")
            continue
        words = len(phrase.split())
        if not low <= words <= high:
            by = f"{words - high} over" if words > high else f"{low - words} under"
            problems.append(f"theme {number}'s phrase is {words} words, {by}; it must be {low} to {high}")
            if near is not None and least <= words <= most:
                near[number] = " ".join(phrase.split())
            continue
        phrases.setdefault(number, " ".join(phrase.split()))
    for number in range(1, theme_count + 1):
        if number not in phrases and not any(f"theme {number}" in p for p in problems):
            problems.append(f"theme {number} has no search phrase")
    return phrases, problems


def search_phrases(llm: LLM, themes: list[dict], *, label: str, report: Report) -> dict[int, str]:
    """Prompt 4: one Arabic search phrase per theme, by theme number (from 1).

    A reply with a missing or badly sized phrase is asked for once more. A
    phrase still a word or two outside its size is then used and noted; a
    theme still without any phrase simply gets no quotes.
    """
    base = prompts.phrases_prompt(themes)
    phrases: dict[int, str] = {}
    problems: list[str] = []
    near: dict[int, str] = {}
    for attempt in (1, 2):
        prompt = base if attempt == 1 else prompts.with_retry_note(base, problems)
        try:
            reply = llm.call_json(
                stage=PHRASES_STAGE, prompt=prompt, schema=prompts.PHRASES_SCHEMA,
                system=prompts.SYSTEM, max_tokens=4096, label=label,
            )
        except LLMError as exc:
            report.note(FEATURE, f"search phrases could not be written ({exc})")
            return phrases
        phrases, problems = _phrase_problems(reply, len(themes), near)
        if not problems:
            return phrases
        report.failed(FEATURE, "search phrases", problems, attempt)
    low, high = PHRASE_WORDS
    for number in range(1, len(themes) + 1):
        if number in phrases:
            continue
        if number in near:
            phrases[number] = near[number]
            report.note(
                FEATURE,
                f"theme {number}: its search phrase is {len(near[number].split())} words after a "
                f"second try ({low} to {high} asked for); used all the same, as it is only a search query",
            )
        else:
            report.drop(FEATURE, f"theme {number}", "no usable search phrase after a second try")
    return phrases


def top_per_author(found: list[QafPassage], limit: int = MAX_QUOTES_PER_THEME) -> list[QafPassage]:
    """The best-ranked passage from each author, in rank order."""
    seen: set = set()
    top: list[QafPassage] = []
    for passage in found:
        author = passage.author_id if passage.author_id is not None else passage.book_id
        if author in seen:
            continue
        seen.add(author)
        top.append(passage)
        if len(top) == limit:
            break
    return top


def go_deeper(
    qaf: SearchBudget,
    llm: LLM,
    *,
    themes: list[dict],
    book_ids: list[str],
    genre: str,
    passages: PassageStore,
    label: str,
    report: Report,
) -> dict[int, list[dict]]:
    """Quotes for each theme, by theme number (from 1). A theme may get none."""
    if not book_ids:
        report.note(FEATURE, "no pinned tafsir book: go deeper skipped")
        return {}
    phrases = search_phrases(llm, themes, label=label, report=report)
    result: dict[int, list[dict]] = {}
    for number, theme in enumerate(themes, start=1):
        phrase = phrases.get(number)
        if not phrase or qaf.left(FEATURE) <= 0:
            continue
        item = f"theme {number}"
        kept: list[dict] = []
        with quietly(report, FEATURE, item):
            found = qaf.search(FEATURE, phrase, book_ids=book_ids, genres=[genre], limit=SEARCH_LIMIT)
            if not found:
                report.drop(FEATURE, item, "the search found no passage")
            for hit in top_per_author(found):
                passage = passages.get(hit.id, book_ids, stage=FEATURE, item=item)
                if passage is None:  # not from a pinned book: noted in the report
                    continue
                choice = choose_quote(
                    llm, checks.THEME, subject=theme_subject(theme), passage=passage,
                    label=label, report=report, item=item,
                )
                if choice:
                    quote = choice.quote
                    passages.keep(passage.passage_id)
                    subject = f"{theme['from_key']}-{theme['to_key']}"
                    kept.append(
                        {
                            "id": quote_id("deeper", subject, quote["passage_id"], quote["sentences"]),
                            **quote,
                        }
                    )
        if kept:
            result[number] = kept[:MAX_QUOTES_PER_THEME]
    return result
