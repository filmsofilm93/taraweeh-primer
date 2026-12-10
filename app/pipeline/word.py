"""Feature 6, word of the night (Prompts 6 and 2).

Prompt 6 picks a verse key and a word position from the candidate verses
(the listen-for verses plus the first verse of each theme). It never writes
Arabic: code reads the word from the verse's stored word data. Guards: the
position must point at a real word, not the verse-end mark, and the word
must not be in data/word_blocklist.txt. Then one Qaf search for the word,
filtered to the dictionary book, and Prompt 2 with the purpose "dictionary
entry". With no usable passage the word is kept without a quote. When the
candidate verses have no word data, the feature is skipped quietly.

The one search returns several passages of the dictionary, and the top one
is often the middle of a long entry: examples of the word in use, not what
it means. So the first few are read, and the one that defines the word is
preferred to one that only explains a use of it; between two of a kind, the
one inside the length limit, then the shorter. The entry is "a quoted line"
in a panel, so a long one is kept only when nothing better was found, and
the report says so.

Prompt 6 runs on the stage "word" and Prompt 2 on the stage "dictionary"
(app/versions.py), so a change to Prompt 2 does not choose the word again:
the word, its one Qaf search and the ID Qasim may have approved stay put.
"""

from __future__ import annotations

from ..providers.types import LLM, LLMError
from ..translations import plain_text
from . import arabic, checks, prompts
from .quoting import (
    Choice,
    PassageStore,
    Report,
    SearchBudget,
    choose_quote,
    note_long_quote,
    quietly,
    quote_id,
    word_subject,
)

FEATURE = "word"
#: Results of the one dictionary search that Prompt 2 may look at, best first.
PASSAGES_TO_TRY = 3


def candidate_keys(listen_for: list[dict], themes: list[dict]) -> list[str]:
    """The listen-for verses plus the first verse of each theme, without repeats."""
    keys: list[str] = []
    for key in [item["verse_key"] for item in listen_for] + [t["from_key"] for t in themes]:
        if key not in keys:
            keys.append(key)
    return keys


def real_words(verse) -> list[dict]:
    """A verse's words without the verse-end mark."""
    return [w for w in (verse.words or []) if w.get("char_type") == "word"]


def candidates_text(keys: list[str], verses: dict, translations: dict[str, str]) -> str:
    """Candidate verses as Prompt 6 reads them: ``key|translation``, then ``position:meaning``."""
    blocks = []
    for key in keys:
        verse = verses[key]
        meanings = " | ".join(
            f"{w['position']}:{' '.join(str(w.get('translation') or '').split())}"
            for w in real_words(verse)
        )
        text = " ".join(plain_text(translations.get(key, "")).split())
        blocks.append(f"{key}|{text}\n{meanings}")
    return "\n".join(blocks)


def choice_problems(reply, keys: list[str], verses: dict, blocklist: frozenset[str]) -> list[str]:
    """Why a Prompt 6 reply cannot be used (an empty list when it can)."""
    if not isinstance(reply, dict):
        return ["the reply is not a JSON object"]
    key = reply.get("verse_key")
    if key not in keys:
        return [f"{key!r} is not one of the candidate verses"]
    problems = []
    bad = checks.word_problem(verses[key].words, reply.get("position"), blocklist)
    if bad:
        problems.append(f"{bad}; choose another word")
    why = reply.get("why")
    if not isinstance(why, str) or not why.strip():
        problems.append("the why is empty")
    elif arabic.has_arabic(why):
        problems.append("the why contains Arabic; do not write the Arabic word")
    elif not checks.within_tolerance(len(why), checks.WORD_WHY_CHARS):
        problems.append(f"the why is {len(why)} characters; the limit is {checks.WORD_WHY_CHARS}")
    return problems


def pick_word(
    llm: LLM,
    *,
    themes: list[dict],
    keys: list[str],
    verses: dict,
    translations: dict[str, str],
    blocklist: frozenset[str],
    label: str,
    report: Report,
) -> dict | None:
    """Prompt 6: ``{"verse_key", "position", "why"}``, or None after two failed tries."""
    base = prompts.word_prompt(themes, candidates_text(keys, verses, translations))
    problems: list[str] = []
    for attempt in (1, 2):
        prompt = base if attempt == 1 else prompts.with_retry_note(base, problems)
        try:
            reply = llm.call_json(
                stage=FEATURE, prompt=prompt, schema=prompts.WORD_SCHEMA,
                system=prompts.SYSTEM, max_tokens=4096, label=label,
            )
        except LLMError as exc:
            report.drop(FEATURE, "word of the night", f"the model's reply could not be used ({exc})")
            return None
        problems = choice_problems(reply, keys, verses, blocklist)
        if not problems:
            return {
                "verse_key": reply["verse_key"],
                "position": reply["position"],
                "why": reply["why"].strip(),
            }
        report.failed(FEATURE, "word of the night", problems, attempt)
    report.drop(FEATURE, "word of the night", "failed its checks twice: " + "; ".join(problems))
    return None


def search_text(verse, position: int) -> str:
    """The word as a dictionary search query: plain letters, no vowel marks.

    The simple-script verse text is used when it splits into the same number
    of words as the word data; otherwise the marks are stripped from the
    word itself. Either way the letters come from the stored verse.
    """
    words = real_words(verse)
    simple = (verse.text_simple or "").split()
    index = next((i for i, w in enumerate(words) if w.get("position") == position), None)
    if index is not None and len(simple) == len(words):
        return simple[index]
    entry = next(w for w in words if w.get("position") == position)
    return arabic.bare_word(entry["text"])


def find_word(
    qaf: SearchBudget,
    llm: LLM,
    *,
    themes: list[dict],
    listen_for: list[dict],
    verses: dict,
    translations: dict[str, str],
    dictionary_book_id: str,
    blocklist: frozenset[str],
    passages: PassageStore,
    label: str,
    report: Report,
) -> dict | None:
    """The word of the night, with a dictionary quote when one is usable."""
    keys = [k for k in candidate_keys(listen_for, themes) if k in verses and real_words(verses[k])]
    if not keys:
        report.note(FEATURE, "no word data for the candidate verses: word of the night skipped")
        return None
    word = pick_word(
        llm, themes=themes, keys=keys, verses=verses, translations=translations,
        blocklist=blocklist, label=label, report=report,
    )
    if word is None or not dictionary_book_id:
        return word

    verse = verses[word["verse_key"]]
    entry = next(w for w in verse.words if w.get("position") == word["position"])
    item = f"{word['verse_key']} word {word['position']}"
    with quietly(report, FEATURE, item):
        found = qaf.search(
            FEATURE, search_text(verse, word["position"]), book_ids=[dictionary_book_id], limit=5
        )
        if not found:
            report.drop(FEATURE, item, "the dictionary search found no passage")
        subject = word_subject(
            entry["text"],
            str(entry.get("translation") or ""),
            word["verse_key"],
            verse.display_text,
            plain_text(translations.get(word["verse_key"], "")),
        )
        best: Choice | None = None
        for hit in found[:PASSAGES_TO_TRY]:
            passage = passages.get(hit.id, [dictionary_book_id], stage=FEATURE, item=item)
            if passage is None:  # not from the pinned dictionary: noted in the report
                continue
            choice = choose_quote(
                llm, checks.DICTIONARY, subject=subject, passage=passage,
                label=label, report=report, item=item,
            )
            if choice is None:
                continue
            if best is None or entry_rank(choice) < entry_rank(best):
                best = choice
            if entry_rank(best)[:2] == (False, False):
                break  # a definition inside the limit: nothing better to look for
        if best is not None:
            if best.over:
                because = (
                    "it is the passage that defines the word"
                    if best.topic == "definition"
                    else "no shorter usable one was found"
                )
                note_long_quote(report, checks.DICTIONARY, item, best, because=because)
            return _with_quote(word, best, passages)
    return word


def entry_rank(choice: Choice) -> tuple[bool, bool, int]:
    """How good a dictionary quote is; the smallest is the best.

    A passage that defines the word comes before one that explains a use of
    it; then one inside the length limit; then the shorter.
    """
    return (choice.topic != "definition", choice.over, choice.chars)


def _with_quote(word: dict, choice: Choice, passages: PassageStore) -> dict:
    passages.keep(choice.passage_id)
    quote = choice.quote
    subject_id = f"{word['verse_key']}-{word['position']}"
    return {
        "id": quote_id("word", subject_id, quote["passage_id"], quote["sentences"]),
        **word,
        **quote,
    }
