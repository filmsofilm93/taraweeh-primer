"""The in-depth summary of what was recited (Prompt 8).

A reader who wants more than the two-paragraph summary opens it. It walks
through the night's range in order, section by section, saying plainly what
each stretch of verses says. One model call reads the named translation of
the whole range, as the outline does, with the outline's themes to follow
where they fit.

Code then checks, and does not take the model's word, that the sections
cover the range exactly (the first starts on the range's first verse, each
next one starts on the verse after the previous one ends, the last ends on
the range's last verse), that each has a short heading and one to three
paragraphs, that the whole is within its length, and that no string holds
Arabic script, a quotation mark or a verse number. Code also reads the
wording (``wording_problems``, from ``wording.py``): every word written as
a name must be a name the translation of the range uses, no paragraph may
turn to the reader ("you", "we", "Muslims should"), no section may write an
explanation where its verses write the religion's own name, and the
headings are in sentence case. A reply that fails is asked for once more with the reasons.
If neither reply is sound the primer is saved without this part: it is
optional, and never fails a night. Two faults alone do not cost the part:
a length a little outside its band, and headings still in Title Case after
the second reply, which code then writes in sentence case itself
(``wording.sentence_case``), with a line in the report.

The stored part is ``{"sections": [{"from_key", "to_key", "heading",
"paragraphs"}]}``: keys and the model's own English, and no verse text.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..providers.types import LLM, LLMError
from ..quran_meta import QuranMeta, get_meta
from . import checks, prompts, wording
from .quoting import Report
from .spelling import plain_latin

STAGE = "detail"

#: A range shorter than this gets no in-depth summary: three sections of a
#: handful of verses would only say the short summary again.
MIN_VERSES = 6

#: For a night of the usual size. Prompt 8 is asked for a band inside what
#: is accepted, because a model counts words loosely; a reply a little
#: outside the accepted band is kept with a line in the report, and one
#: outside the tolerated band is not kept.
ASKED_WORDS = (450, 600)
ACCEPTED_WORDS = (350, 650)  # the contract: about three minutes of reading
TOLERATED_WORDS = (300, 750)
#: A range whose translation is shorter than this is asked for less, in
#: proportion, down to the least a longer summary is worth writing.
FULL_TRANSLATION_WORDS = 1500
LEAST_ASKED_WORDS = (150, 220)


@dataclass(frozen=True)
class WordBands:
    asked: tuple[int, int]
    accepted: tuple[int, int]
    tolerated: tuple[int, int]


def word_bands(translation_words: int) -> WordBands:
    """How long the in-depth summary of a range may be, from the length of its translation."""
    share = min(1.0, max(0, translation_words) / FULL_TRANSLATION_WORDS)
    low = max(LEAST_ASKED_WORDS[0], int(ASKED_WORDS[0] * share))
    high = max(LEAST_ASKED_WORDS[1], int(ASKED_WORDS[1] * share))

    def scaled(band: tuple[int, int]) -> tuple[int, int]:
        return (low * band[0] // ASKED_WORDS[0], high * band[1] // ASKED_WORDS[1])

    return WordBands((low, high), scaled(ACCEPTED_WORDS), scaled(TOLERATED_WORDS))


def section_count(verses: int) -> tuple[str, int]:
    """How many sections Prompt 8 is asked for, in words, and the usual number.

    The contract allows 3 to 8; the prompt asks for a narrower span.
    """
    if verses >= 60:
        return "5 to 7", 6
    return ("3 to 5", 4) if verses >= 20 else ("3 or 4", 3)


def translation_words(lines: str) -> int:
    """The words of the range's translation, from the ``key|text`` lines the prompts read."""
    return sum(checks.word_count(line.partition("|")[2]) for line in (lines or "").splitlines())


def _clean(text) -> str:
    return plain_latin(" ".join(text.split())) if isinstance(text, str) else ""


def settle(reply, meta: QuranMeta) -> dict:
    """A Prompt 8 reply as it would be stored: plain keys, plain spelling, tidy spacing.

    Nothing is reworded. A paragraph the model broke with a blank line
    becomes two paragraphs.
    """
    sections = []
    raw = reply.get("sections") if isinstance(reply, dict) else None
    for section in raw if isinstance(raw, list) else []:
        if not isinstance(section, dict):
            sections.append(section)
            continue
        keys = {}
        for name in ("from_key", "to_key"):
            key = section.get(name)
            keys[name] = meta.normalize(key) if isinstance(key, str) and meta.is_valid(key) else key
        paragraphs = []
        for paragraph in section.get("paragraphs") if isinstance(section.get("paragraphs"), list) else []:
            if isinstance(paragraph, str):
                paragraphs += [_clean(part) for part in checks.paragraphs(paragraph)]
        sections.append({**keys, "heading": _clean(section.get("heading")), "paragraphs": paragraphs})
    return {"sections": sections}


TITLE_CASE = (
    "the headings are in Title Case; write every heading in sentence case, "
    "with a capital letter on its first word and on names only"
)


def verse_texts(lines: str) -> dict[str, str]:
    """The translation by verse key, from the ``key|text`` lines the prompts read."""
    texts: dict[str, str] = {}
    for line in (lines or "").splitlines():
        key, bar, text = line.partition("|")
        if bar and key.strip():
            texts[key.strip()] = text
    return texts


def wording_problems(
    detail: dict,
    names: wording.Names,
    texts: dict[str, str] | None = None,
    meta: QuranMeta | None = None,
) -> list[str]:
    """What the words of an in-depth summary show to be wrong with it (``wording.py``).

    ``names`` holds the names the translation of the range uses. Listed: a
    heading or a paragraph that uses a name the translation does not; a
    paragraph that turns to the reader; headings in Title Case; and, when
    ``texts`` holds the translation by verse key, a section that writes an
    explanation where its own verses write the religion's name.
    """
    problems: list[str] = []
    sections = [s for s in detail.get("sections") or [] if isinstance(s, dict)]
    # In Title Case every word of a heading has a capital, so a capital there
    # says nothing about names: the headings are then read as code would
    # write them in sentence case, and the one fault reported is the case.
    title_case = wording.in_title_case([str(s.get("heading") or "") for s in sections], names)
    for number, section in enumerate(sections, start=1):
        own_verses = ""
        if texts:
            try:
                keys = (meta or get_meta()).keys(section.get("from_key"), section.get("to_key"))
            except Exception:  # noqa: BLE001 - keys that are no range are reported by checks.detail_problems
                keys = []
            own_verses = "\n".join(texts.get(key, "") for key in keys)
        pieces = [("heading", section.get("heading"))] + [
            (f"paragraph {place}", paragraph)
            for place, paragraph in enumerate(section.get("paragraphs") or [], start=1)
        ]
        for where, text in pieces:
            if not isinstance(text, str):
                continue
            read = wording.sentence_case(text, names) if title_case and where == "heading" else text
            foreign = wording.names_not_in(read, names)
            if foreign:
                problems.append(
                    f"section {number}'s {where} uses a name that the translation of this range does "
                    f"not use ({', '.join(foreign)}); call things only what the translation calls them, "
                    "and name no verse or surah"
                )
            glossed = wording.religion_glossed(text, own_verses) if own_verses else None
            if glossed:
                problems.append(
                    f"section {number}'s {where} says {glossed!r} where its verses say Islam or Muslim; "
                    "use the translation's own word, not the explanation the translator adds in brackets"
                )
            said = wording.speaks_to_reader(text) if where != "heading" else None
            if said:
                problems.append(
                    f"section {number}'s {where} turns to the reader ({said!r}); say what the passage "
                    "tells those it addresses, and give no advice of your own"
                )
    if title_case:
        problems.append(TITLE_CASE)
    return problems


def in_sentence_case(detail: dict, names: wording.Names) -> dict:
    """The same summary with every heading written in sentence case by code."""
    return {
        **detail,
        "sections": [
            {**section, "heading": wording.sentence_case(section["heading"], names)}
            for section in detail["sections"]
        ],
    }


def make_detail(
    llm: LLM,
    *,
    from_key: str,
    to_key: str,
    translation_name: str,
    lines: str,
    themes: list[dict],
    label: str,
    report: Report,
    meta: QuranMeta | None = None,
) -> dict | None:
    """Ask for the in-depth summary, check it, ask once more if needed.

    Returns ``{"sections": [...]}``, or None when the range is too short or
    no sound reply came back (each with a line in the report).
    """
    meta = meta or get_meta()
    verses = meta.count(from_key, to_key)
    if verses < MIN_VERSES:
        report.note(STAGE, f"no in-depth summary: the range has {verses} verses, fewer than {MIN_VERSES}")
        return None
    bands = word_bands(translation_words(lines))
    asked_sections, usual_sections = section_count(verses)
    per_section = round(sum(bands.asked) / 2 / usual_sections / 10) * 10
    base = prompts.detail_prompt(
        from_key, to_key, translation_name, lines, themes,
        section_count=asked_sections, word_low=bands.asked[0], word_high=bands.asked[1],
        per_section=per_section,
    )

    names = wording.Names(lines)
    texts = verse_texts(lines)

    def judge(detail: dict, words: tuple[int, int]) -> list[str]:
        problems = checks.detail_problems(detail, from_key, to_key, language="en", meta=meta, words=words)
        if problems:
            # The sections may not be ranges at all: the words are read once they are.
            return problems + wording_problems(detail, names)
        # Both lists go back together, so one second request can mend everything.
        return wording_problems(detail, names, texts, meta)

    tries: list[dict] = []
    problems: list[str] = []
    for attempt in (1, 2):
        prompt = base if attempt == 1 else prompts.with_retry_note(base, problems)
        try:
            reply = llm.call_json(
                stage=STAGE, prompt=prompt, schema=prompts.DETAIL_SCHEMA,
                system=prompts.SYSTEM, max_tokens=8000, label=label,
            )
        except LLMError as exc:
            report.note(STAGE, f"the in-depth summary could not be written ({exc})")
            break
        detail = settle(reply, meta)
        problems = judge(detail, bands.accepted)
        if not problems:
            return detail
        report.failed(STAGE, "in-depth summary", problems, attempt)
        tries.append(detail)
        if checks.detail_words(detail) > bands.accepted[1]:
            # A figure alone did not shorten the second reply on the first real run.
            problems = problems + [
                f"write it again much shorter, {bands.asked[0]} to {bands.asked[1]} words in all: "
                f"one or two short paragraphs for each section, about {per_section} words a "
                "section, keeping only its main line"
            ]

    # Neither reply was sound. One whose only faults are a length a little
    # outside the accepted band, or headings in Title Case (which code can
    # put right by itself), is kept and listed, the later one first.
    for detail in reversed(tries):
        left = judge(detail, bands.tolerated)
        if left == [TITLE_CASE]:
            detail = in_sentence_case(detail, names)
            left = judge(detail, bands.tolerated)
            if not left:
                report.note(STAGE, "the headings came back in Title Case twice; code wrote them in sentence case")
        if not left:
            words = checks.detail_words(detail)
            if not bands.accepted[0] <= words <= bands.accepted[1]:
                report.note(
                    STAGE,
                    f"kept outside its length: {words} words; {bands.accepted[0]} to "
                    f"{bands.accepted[1]} are asked of a range this size",
                )
            return detail
    if tries:
        report.drop(STAGE, "in-depth summary", "failed its checks twice: " + "; ".join(problems[:6]))
    return None
