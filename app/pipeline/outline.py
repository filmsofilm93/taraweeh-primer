"""Step 3 of the pipeline: outline the range in English (Prompt 1).

One model call for the whole range gives the summary, the themes and the
listen-for verses. Code then checks that the themes tile the range exactly
and that everything is inside its limits. A reply that fails is asked for
once more with the reasons, each length with its exact figure. A second
reply is not always the better one, so the reply nearer its limits is the
one used. If the themes still do not tile the range, the primer cannot be
built.
"""

from __future__ import annotations

from ..providers.types import LLM, LLMError
from ..quran_meta import QuranMeta, get_meta
from ..translations import plain_text
from . import checks, prompts
from .errors import PipelineError
from .quoting import Report

STAGE = "outline"


def verse_lines(verse_keys: list[str], translations: dict[str, str]) -> str:
    """The range as Prompts 1 and 5 read it: one verse per line as ``key|text``.

    The text is the named translation with its footnotes removed and nothing
    else changed.
    """
    lines = []
    for key in verse_keys:
        text = " ".join(plain_text(translations.get(key, "")).split())
        lines.append(f"{key}|{text}")
    return "\n".join(lines)


def make_outline(
    llm: LLM,
    *,
    from_key: str,
    to_key: str,
    translation_name: str,
    lines: str,
    label: str,
    report: Report,
    meta: QuranMeta | None = None,
) -> dict:
    """Ask for the outline, check it, ask once more if needed, and settle it.

    Returns ``{"summary", "themes", "listen_for"}`` with keys normalised.
    Raises PipelineError when no usable outline comes back.
    """
    meta = meta or get_meta()
    base = prompts.outline_prompt(from_key, to_key, translation_name, lines)
    tries: list[tuple[object, checks.OutlineProblems]] = []
    for attempt in (1, 2):
        prompt = base if attempt == 1 else prompts.with_retry_note(base, tries[0][1].all)
        try:
            reply = llm.call_json(
                stage=STAGE,
                prompt=prompt,
                schema=prompts.OUTLINE_SCHEMA,
                system=prompts.SYSTEM,
                max_tokens=12000,
                label=label,
            )
        except LLMError as exc:
            if tries and not tries[0][1].structure:
                # The first reply was only outside a length limit: better kept than no primer.
                report.note(STAGE, f"the second request failed ({exc}); the first reply was used")
                break
            raise PipelineError(f"the outline could not be written: {exc}") from exc
        problems = checks.outline_problems(reply, from_key, to_key, meta)
        tries.append((reply, problems))
        if not problems:
            break
        report.failed(STAGE, "outline", problems.all, attempt)

    sound = [number for number, (_, problems) in enumerate(tries, start=1) if not problems.structure]
    if not sound:
        raise PipelineError(
            "the outline failed its checks twice: " + "; ".join(tries[-1][1].structure)
        )
    # The nearer reply wins; when they are equally near, the later one, which
    # answered the reasons it was given.
    chosen = min(sound, key=lambda number: (tries[number - 1][1].excess, -number))
    if len(tries) == 2 and chosen == 1:
        report.note(STAGE, "the first reply was nearer its limits than the second, and was used")
    reply, problems = tries[chosen - 1]
    other = tries[2 - chosen][0] if len(tries) == 2 else None
    return _settle(reply, problems, other, from_key, to_key, report, meta)


def _settle(
    reply: dict,
    problems: checks.OutlineProblems,
    other,
    from_key: str,
    to_key: str,
    report: Report,
    meta: QuranMeta,
) -> dict:
    """Turn the chosen reply into the outline, or fail.

    Themes that do not tile the range fail the primer: a theme cannot be
    dropped without leaving a gap. A summary, a title or a gist a little
    over its limit is kept and listed in the report with its exact figure.
    ``other`` is the reply that was not chosen, if there were two.
    """
    summary_parts = checks.paragraphs(reply["summary"])
    summary = "\n\n".join(summary_parts)
    words = checks.word_count(summary)
    low, high = checks.SUMMARY_WORDS_TOLERATED
    if not low <= words <= high:
        raise PipelineError(f"the summary is {words} words after a second try")

    themes = []
    for number, theme in enumerate(reply["themes"], start=1):
        title, gist = theme["title"].strip(), theme["gist"].strip()
        if not checks.within_tolerance(len(title), checks.TITLE_CHARS):
            raise PipelineError(f"theme {number}'s title is {len(title)} characters after a second try")
        if not checks.within_tolerance(len(gist), checks.GIST_CHARS):
            raise PipelineError(f"theme {number}'s gist is {len(gist)} characters after a second try")
        themes.append(
            {
                "title": title,
                "from_key": meta.normalize(theme["from_key"]),
                "to_key": meta.normalize(theme["to_key"]),
                "gist": gist,
            }
        )

    listen_for = _listen_for(reply, problems, other, from_key, to_key, report, meta)
    outline = {"summary": summary, "themes": themes, "listen_for": listen_for}
    # Said again from the finished outline, so the report gives what was kept.
    kept = checks.outline_problems(outline, from_key, to_key, meta).length
    if kept:
        report.note(STAGE, "kept outside a limit: " + "; ".join(kept))
    return outline


def _listen_for(
    reply: dict,
    problems: checks.OutlineProblems,
    other,
    from_key: str,
    to_key: str,
    report: Report,
    meta: QuranMeta,
) -> list[dict]:
    """The listen-for verses of the chosen reply, each with the shortest reason on offer.

    A verse that cannot be used is dropped. Where a reason is over its limit
    and the other reply gave the same verse a shorter one, the shorter one
    is taken. A reason still more than ``checks.LISTEN_WHY_GRACE`` characters
    over is dropped with its verse, the longest first, but only while two
    verses remain: the lesson, the play buttons and "why it was revealed"
    all hang on these verses, so a night is never left with fewer.
    """
    shorter = _reasons(other, from_key, to_key, meta)
    unusable = dict(problems.listen_for)
    items: list[dict] = []
    for number, item in enumerate(reply["listen_for"], start=1):
        if number in unusable:
            report.drop(STAGE, f"listen_for item {number}", unusable[number])
            continue
        key, why = meta.normalize(item["verse_key"]), item["why"].strip()
        if len(why) > checks.LISTEN_WHY_CHARS and len(shorter.get(key, why)) < len(why):
            why = shorter[key]
        items.append({"verse_key": key, "why": why})

    low, high = checks.LISTEN_FOR_COUNT
    longest_kept = checks.LISTEN_WHY_CHARS + checks.LISTEN_WHY_GRACE
    for item in sorted(items, key=lambda entry: -len(entry["why"])):
        if len(item["why"]) <= longest_kept or len(items) <= low:
            break
        items.remove(item)
        report.drop(
            STAGE,
            f"listen_for {item['verse_key']}",
            f"its why is {checks.over_by(len(item['why']), checks.LISTEN_WHY_CHARS)} "
            "after a second try",
        )
    while len(items) > high:
        extra = items.pop()
        report.drop(STAGE, f"listen_for {extra['verse_key']}", "more than 3 listen-for verses")
    if not items:
        raise PipelineError("the outline has no usable listen-for verse after a second try")
    items.sort(key=lambda entry: meta.index(entry["verse_key"]))
    return items


def _reasons(reply, from_key: str, to_key: str, meta: QuranMeta) -> dict[str, str]:
    """The usable listen-for reasons of a reply, by verse key (empty for no reply)."""
    if not isinstance(reply, dict) or not isinstance(reply.get("listen_for"), list):
        return {}
    reasons: dict[str, str] = {}
    for item in reply["listen_for"]:
        if checks.listen_item_problem(item, from_key, to_key, meta) is None:
            reasons.setdefault(meta.normalize(item["verse_key"]), item["why"].strip())
    return reasons
