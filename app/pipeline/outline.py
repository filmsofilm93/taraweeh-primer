"""Step 3 of the pipeline: outline the range in English (Prompt 1).

One model call for the whole range gives the summary, the themes and the
listen-for verses. Code then checks that the themes tile the range exactly
and that everything is inside its limits. A reply that fails is asked for
once more with the reasons; if the themes still do not tile the range, the
primer cannot be built.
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
    reply, problems = None, None
    for attempt in (1, 2):
        prompt = base if attempt == 1 else prompts.with_retry_note(base, problems.all)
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
            raise PipelineError(f"the outline could not be written: {exc}") from exc
        problems = checks.outline_problems(reply, from_key, to_key, meta)
        if not problems:
            break
        report.failed(STAGE, "outline", problems.all, attempt)
    return _settle(reply, problems, from_key, to_key, report, meta)


def _settle(
    reply: dict,
    problems: checks.OutlineProblems,
    from_key: str,
    to_key: str,
    report: Report,
    meta: QuranMeta,
) -> dict:
    """Turn the last reply into the outline, or fail.

    Themes that do not tile the range fail the primer: a theme cannot be
    dropped without leaving a gap. Text a little over a length limit is kept
    and listed in the report. A listen-for verse that cannot be used is
    dropped, as long as one remains.
    """
    if problems.structure:
        raise PipelineError("the outline failed its checks twice: " + "; ".join(problems.structure))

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

    unusable = dict(problems.listen_for)
    listen_for = []
    for number, item in enumerate(reply["listen_for"], start=1):
        if number in unusable:
            report.drop(STAGE, f"listen_for item {number}", unusable[number])
            continue
        if len(listen_for) == checks.LISTEN_FOR_COUNT[1]:
            report.drop(STAGE, f"listen_for item {number}", "more than 3 listen-for verses")
            continue
        listen_for.append(
            {"verse_key": meta.normalize(item["verse_key"]), "why": item["why"].strip()}
        )
    if not listen_for:
        raise PipelineError("the outline has no usable listen-for verse after a second try")
    listen_for.sort(key=lambda item: meta.index(item["verse_key"]))

    if problems.length:
        report.note(STAGE, "kept a little outside a limit: " + "; ".join(problems.length))
    return {"summary": summary, "themes": themes, "listen_for": listen_for}
