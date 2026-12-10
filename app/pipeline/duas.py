"""Feature 9, du'as you'll hear tonight (Prompt 5).

Prompt 5 reads the whole range's translation and returns verse keys only.
Code keeps the keys that are inside the range, in reading order. There is no
text-matching rule in code. The pages show each du'a from the stored verse
and its named translation.
"""

from __future__ import annotations

from ..providers.types import LLM, LLMError
from ..quran_meta import QuranMeta, get_meta
from . import checks, prompts
from .quoting import Report

STAGE = "duas"


def sort_keys(keys, from_key: str, to_key: str, meta: QuranMeta) -> tuple[list[str], list[str]]:
    """Split a reply's keys into those inside the range (in order, no repeats) and problems."""
    good: set[str] = set()
    problems: list[str] = []
    for key in keys if isinstance(keys, list) else []:
        bad = checks.key_problem(key, from_key, to_key, meta)
        if bad:
            problems.append(bad)
        else:
            good.add(meta.normalize(key))
    return sorted(good, key=meta.index), problems


def find_duas(
    llm: LLM,
    *,
    from_key: str,
    to_key: str,
    lines: str,
    label: str,
    report: Report,
    meta: QuranMeta | None = None,
) -> list[str]:
    """The verse keys of the supplications in the range, in order.

    A reply naming a verse outside the range is asked for once more; any key
    still outside is dropped.
    """
    meta = meta or get_meta()
    base = prompts.duas_prompt(lines)
    keys: list[str] = []
    problems: list[str] = []
    for attempt in (1, 2):
        prompt = base if attempt == 1 else prompts.with_retry_note(base, problems)
        try:
            reply = llm.call_json(
                stage=STAGE, prompt=prompt, schema=prompts.DUAS_SCHEMA,
                system=prompts.SYSTEM, max_tokens=6000, label=label,
            )
        except LLMError as exc:
            report.note(STAGE, f"du'as could not be picked ({exc})")
            return keys
        keys, problems = sort_keys(
            reply.get("duas") if isinstance(reply, dict) else None, from_key, to_key, meta
        )
        if not problems:
            return keys
        report.failed(STAGE, "duas", problems, attempt)
    for problem in problems:
        report.drop(STAGE, "a du'a key", problem)
    return keys
