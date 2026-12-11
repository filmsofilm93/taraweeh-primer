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

No line may repeat the stored translation word for word
(``wording.lifted_problem``): the summary is the model's own words, and a
quotation is something code copies. A reply that does is asked for once
more with the words named; a second one is not kept.

A summary that passed all of that is then read by a second request beside
its verses (Prompt 12, ``read_detail``). Code cuts it into numbered lines,
one for each heading and each sentence; for every line the reader names
the verses that say it and copies out any words that say something those
verses do not, widen or drop a condition, give a ruling in the summary's
own voice, put something on Allah or a prophet that the verses do not, or
use a name the translation does not. Code decides from what was copied
(``faults_found``). The sections at fault are written again once (Prompt
13), the others are left exactly as they were, and the new sections go
through the code checks and the second reader again.

What is still at fault after that one mending is taken out by code, and
the rest of the summary is kept (11 Dec 2026; until then one sentence cost
a night its whole summary, and seven of the first eight nights had none).
A sentence the second reader still faults, one it found no verse for, and
one that still holds a run of the translation's words long enough to
refuse, is removed from its paragraph, and so is a later sentence that
points back at it (``leans``); a paragraph left empty is removed. A heading
still at fault leaves the whole summary out, because a section cannot go
without its heading, and so does a cut that leaves too little
(``cut_problem``): a section with nothing left, more than a fifth of the
sentences gone, or fewer words than a summary of this range may have.
Every sentence taken out is written in the report with its reason. Nothing
is reworded by code, and no sentence is shown that the second reader did
not read and pass.

The stored part is ``{"sections": [{"from_key", "to_key", "heading",
"paragraphs", "paragraph_ids"}]}``: keys, the model's own English, an id
for each paragraph that code builds from its words
(``checks.paragraph_id``; a line of data/hidden.txt can name it), and no
verse text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..providers.types import LLM, LLMError
from ..quran_meta import QuranMeta, get_meta
from . import checks, prompts, wording
from .quoting import Report
from .spelling import plain_latin

STAGE = "detail"
CHECK_STAGE = "detail_check"  # Prompt 12, the second reader
REWRITE_STAGE = "detail_rewrite"  # Prompt 13, the sections at fault written again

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


@dataclass(frozen=True)
class Fault:
    """Words of the summary that are at fault, and why: found by code or by the second reader."""

    section: int
    line: str  # where they stand: "heading", "paragraph 2", or the whole line the reader was given
    words: str  # the words themselves
    kind: str  # one of prompts.DETAIL_FAULTS
    told_as: str = ""  # the full line for a retry note and the report, when code found it
    at: str = ""  # the number of the line the second reader was given ("3.4"; "3.0" is the heading)

    def reason(self) -> str:
        return prompts.DETAIL_FAULTS.get(self.kind, prompts.DETAIL_FAULTS["not_said"])

    def told(self) -> str:
        return self.told_as or f"section {self.section}: {self.words!r}: {self.reason()}"


def wording_faults(
    detail: dict,
    names: wording.Names,
    texts: dict[str, str] | None = None,
    meta: QuranMeta | None = None,
    translation: wording.Translation | None = None,
) -> tuple[list[Fault], bool]:
    """What the words of an in-depth summary show to be wrong with it (``wording.py``), and whether its headings are in Title Case.

    ``names`` holds the names the translation of the range uses. Found: a
    heading or a paragraph that uses a name the translation does not; a
    paragraph that turns to the reader; and, when ``texts`` holds the
    translation by verse key, a section that writes an explanation where
    its own verses write the religion's name. With ``translation`` (the
    range's stored translation, ready to compare): a heading or a
    paragraph that repeats it word for word. Each fault lies in one
    section, so one section can be written again for it.
    """
    faults: list[Fault] = []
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
                faults.append(Fault(number, where, ", ".join(foreign), "name", (
                    f"section {number}'s {where} uses a name that the translation of this range does "
                    f"not use ({', '.join(foreign)}); call things only what the translation calls them, "
                    "and name no verse or surah"
                )))
            glossed = wording.religion_glossed(text, own_verses) if own_verses else None
            if glossed:
                faults.append(Fault(number, where, glossed, "gloss", (
                    f"section {number}'s {where} says {glossed!r} where its verses say Islam or Muslim; "
                    "use the translation's own word, not the explanation the translator adds in brackets"
                )))
            lifted = wording.lifted_problem(text, translation) if translation is not None else None
            if lifted:
                run = wording.lifted_words(text, translation) or text
                faults.append(Fault(number, where, run, "lifted", f"section {number}'s {where}: {lifted}"))
            said = wording.speaks_to_reader(text) if where != "heading" else None
            if said:
                faults.append(Fault(number, where, said, "reader", (
                    f"section {number}'s {where} turns to the reader ({said!r}); say what the passage "
                    "tells those it addresses, and give no advice of your own"
                )))
    return faults, title_case


def wording_problems(
    detail: dict,
    names: wording.Names,
    texts: dict[str, str] | None = None,
    meta: QuranMeta | None = None,
    translation: wording.Translation | None = None,
) -> list[str]:
    """The same as ``wording_faults``, as the lines a retry note and the report carry."""
    faults, title_case = wording_faults(detail, names, texts, meta, translation)
    return [fault.told() for fault in faults] + ([TITLE_CASE] if title_case else [])


def in_own_spelling(detail: dict, names: wording.Names) -> tuple[dict, list[str]]:
    """The summary with each name of the translation spelled as the translation spells it, and what was changed."""
    changed: list[str] = []

    def spelled(text: str) -> str:
        text, found = wording.spelled_as_translation(text, names)
        changed.extend(line for line in found if line not in changed)
        return text

    sections = [
        {**section, "heading": spelled(section["heading"]), "paragraphs": [spelled(p) for p in section["paragraphs"]]}
        for section in detail["sections"]
    ]
    return {"sections": sections}, changed


def in_sentence_case(detail: dict, names: wording.Names) -> dict:
    """The same summary with every heading written in sentence case by code."""
    return {
        **detail,
        "sections": [
            {**section, "heading": wording.sentence_case(section["heading"], names)}
            for section in detail["sections"]
        ],
    }


# -- the second reader (Prompt 12) and the one mending (Prompt 13) ------------------------

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z'(])")


def sentences(paragraph: str) -> list[str]:
    """A paragraph cut into its sentences, for the second reader to take one at a time."""
    return [part.strip() for part in _SENTENCE_END.split(paragraph or "") if part.strip()]


def numbered_lines(section: dict, number: int) -> list[tuple[str, str]]:
    """A section as numbered lines: ``("<n>.0", heading)``, then one for each sentence in order."""
    lines = [(f"{number}.0", section["heading"])]
    for paragraph in section["paragraphs"]:
        for sentence in sentences(paragraph):
            lines.append((f"{number}.{len(lines)}", sentence))
    return lines


def _section_verses(section: dict, texts: dict[str, str], meta: QuranMeta) -> str:
    return "\n".join(f"{key}|{texts.get(key, '')}" for key in meta.keys(section["from_key"], section["to_key"]))


#: Words that report what the passage tells someone, standing at the head of what the reader copied.
_REPORTS = re.compile(
    r"^(?:and |then |but |also )?(?:[a-z' ]{0,40}? )?"
    r"(?:(?:is|are|was|were) (?:also |then |again |not )?(?:told|asked|commanded|warned|urged|instructed|reminded|ordered)"
    r"|tells?|asks?|commands?|warns?|urges?|instructs?|orders?|told|asked)\b"
)
#: Words of a ruling given in the writer's own voice, wherever they stand in what was copied.
_OWN_VOICE = re.compile(
    r"\b(?:should|must|ought|have to|has to|need to|needs to)\b"
    r"|\b(?:is|are) (?:not )?(?:to be|forbidden|lawful|unlawful|permitted|allowed|better|best|obligatory|required|wrong|right)\b"
)


def reports_a_telling(words: str) -> bool:
    """Whether words the reader copied as "the summary's own voice" are in fact a report of what someone is told.

    Prompt 8 asks for exactly this form ("believers are told to"), and the
    kind "voice" is by its meaning the lack of it. Seen on 10 Dec 2026: the
    demo night's summary was refused for the words "and tells people to
    call on Him humbly". Such words are no fault of that kind when a verb
    of telling stands at their head and no word of a ruling follows.
    """
    plain = " ".join(str(words).lower().split())
    return bool(_REPORTS.search(plain)) and not _OWN_VOICE.search(plain)


def faults_found(checks_: list[dict], lines: dict[str, tuple[int, str]]) -> tuple[list[Fault], list[str]]:
    """What code makes of the second reader's reply: the faults, and what it let pass, as lines for the report.

    ``lines`` maps each line's number to its section and its text. Code
    decides, not the reader's opinion of the whole: a line is at fault
    when the reader copied words out under one of the kinds that refuse,
    or found no verse of the section that says a sentence (a heading may
    be a plain label). Two things are let pass and reported. "slight": an
    added word of emphasis or feeling that changes no fact, no person, no
    command and no promise. Words called the summary's own voice that are
    a report of what someone is told (``reports_a_telling``). And words copied out under "none": when
    nights 1 to 8 were built with those counted as faults (10 Dec 2026),
    every one of them was a sentence that retold its verses, copied whole
    or nearly whole, and they cost three summaries that had no other
    fault; every real fault the reader found, it had put under a kind.
    """
    faults: list[Fault] = []
    passed: list[str] = []
    for item in checks_:
        section, text = lines[item["line"]]
        words = " ".join(str(item.get("words") or "").split())
        kind = item.get("kind")
        if kind == "slight":
            passed.append(f"let pass as slight: section {section}: {words or text!r}")
        elif kind == "voice" and words and reports_a_telling(words):
            passed.append(
                "not counted: the second reader called these words the summary's own voice, and they report "
                f"what someone is told: section {section}: {words!r}"
            )
        elif kind in prompts.DETAIL_FAULT_KINDS:
            faults.append(Fault(section, text, words or text, kind, at=item["line"]))
        elif not str(item.get("verses") or "").strip() and not item["line"].endswith(".0"):
            faults.append(Fault(section, text, words or text, "not_said", at=item["line"]))
        elif words:
            passed.append(f"copied out by the second reader, which named no fault in it: section {section}: {words!r}")
    return faults, passed


def read_detail(
    llm: LLM,
    detail: dict,
    *,
    texts: dict[str, str],
    translation_name: str,
    label: str,
    meta: QuranMeta,
    only: set[int] | None = None,
) -> tuple[list[Fault] | None, list[str]]:
    """Prompt 12: have every line of the summary read beside its section's verses.

    ``only`` names the sections to read (all of them when left out).
    Returns the faults and the slight things let pass; or ``(None, [why])``
    when the reading cannot be used, and then the summary is not shown: an
    unread summary is what this stage is there to prevent.
    """
    blocks = []
    lines: dict[str, tuple[int, str]] = {}
    for number, section in enumerate(detail["sections"], start=1):
        if only is not None and number not in only:
            continue
        numbered = numbered_lines(section, number)
        lines.update({name: (number, text) for name, text in numbered})
        blocks.append({"number": number, "lines": numbered, "verses": _section_verses(section, texts, meta)})
    try:
        reply = llm.call_json(
            stage=CHECK_STAGE, prompt=prompts.detail_check_prompt(translation_name, blocks),
            schema=prompts.DETAIL_CHECK_SCHEMA, system=prompts.SYSTEM, max_tokens=8000, label=label,
        )
    except LLMError as exc:
        return None, [f"the second reader could not be used ({exc})"]
    found = reply.get("checks") if isinstance(reply, dict) else None
    named = [item.get("line") for item in found] if isinstance(found, list) else None
    if named is None or sorted(named) != sorted(lines):
        return None, ["the second reader did not answer every line once"]
    return faults_found(found, lines)


def mend(
    llm: LLM,
    detail: dict,
    faults: list[Fault],
    *,
    texts: dict[str, str],
    translation_name: str,
    label: str,
    meta: QuranMeta,
) -> dict | None:
    """Prompt 13: the sections at fault written again, the others left exactly as they are.

    Returns the whole summary with the new sections in their places (same
    keys, same order), or None when the reply cannot be used.
    """
    by_section: dict[int, list[Fault]] = {}
    for fault in faults:
        by_section.setdefault(fault.section, []).append(fault)
    blocks = [
        {
            "number": number,
            "heading": detail["sections"][number - 1]["heading"],
            "paragraphs": detail["sections"][number - 1]["paragraphs"],
            "faults": [(fault.words, fault.reason()) for fault in found],
            "verses": _section_verses(detail["sections"][number - 1], texts, meta),
        }
        for number, found in sorted(by_section.items())
    ]
    try:
        reply = llm.call_json(
            stage=REWRITE_STAGE, prompt=prompts.detail_rewrite_prompt(translation_name, blocks),
            schema=prompts.DETAIL_REWRITE_SCHEMA, system=prompts.SYSTEM, max_tokens=4000, label=label,
        )
    except LLMError:
        return None
    written = reply.get("sections") if isinstance(reply, dict) else None
    if not isinstance(written, list) or [item.get("section") for item in written] != sorted(by_section):
        return None
    sections = [dict(section) for section in detail["sections"]]
    for item in written:
        paragraphs = []
        for paragraph in item.get("paragraphs") or []:
            if isinstance(paragraph, str):
                paragraphs += [_clean(part) for part in checks.paragraphs(paragraph)]
        sections[item["section"] - 1].update(heading=_clean(item.get("heading")), paragraphs=paragraphs)
    return {"sections": sections}


def _piece(detail: dict, fault: Fault) -> str:
    """The heading or the paragraph that a fault found by code lies in."""
    section = detail["sections"][fault.section - 1]
    if fault.line == "heading":
        return str(section.get("heading") or "")
    return str(section["paragraphs"][int(fault.line.rsplit(" ", 1)[-1]) - 1])


def _short_run(detail: dict, fault: Fault, translation: wording.Translation) -> bool:
    """Whether a lifted run is one that is kept once its section has been written again."""
    return wording.lifted_problem(_piece(detail, fault), translation, least=wording.LIFTED_REFUSED) is None


# -- what is still at fault after the one mending is taken out by code --------------------

#: The most of a summary's sentences that may be taken out, those at fault
#: and those that leaned on them counted together: one in five. Seen on
#: 10 and 11 Dec 2026: a summary has 34 to 39 sentences, and what was still
#: at fault after the mending was one to three of them a night. A summary
#: that loses more than a fifth is one the writer and the reader disagree
#: about, and it is left out as before.
CUT_MOST = (1, 5)

#: Words that point back at what was said before, wherever they stand in a sentence.
_POINTS_BACK = re.compile(
    r"\b(?:they|them|their|theirs|themselves|he|him|his|himself|she|her|hers|herself|it|its|itself"
    r"|this|these|such|both|another|others?|the same|the former|the latter"
    r"|those(?! (?:who|whom|whose|with|of|in|among)\b))\b",
    re.IGNORECASE,
)
#: Words that join a sentence to the one before it when they stand at its head.
_JOINS = re.compile(
    r"(?:but|yet|so|still|instead|however|otherwise|and|or|nor|because|therefore|thus|hence|that|rather"
    r"|nevertheless|likewise|similarly|even so|in return|in turn|as a result|after (?:that|this)|for (?:that|this))\b",
    re.IGNORECASE,
)
_NAMES_ALLAH = re.compile(r"\b(?:Allah|Lord)\b")
_HIS_OWN = re.compile(r"\b(?:He|Him|His|Himself)\b")


def leans(sentence: str, *, head_only: bool = False) -> bool:
    """Whether a sentence needs the one before it to be understood, as far as its words show.

    It does when it opens with a joining word ("But", "So", "Instead"), or
    holds a word that points back ("they", "his", "this", "such") anywhere:
    with the sentence before it gone, such a word would point at nothing,
    or at the wrong people. A capital "He" or "His" after the sentence
    itself has named Allah points nowhere else and is not counted. With
    ``head_only`` only the first word or two are read (for the sentence
    that opens the next paragraph, which as a rule names its own subject).

    The test is wide on purpose: it takes many sentences that would have
    stood alone ("Believers are told to keep their oaths"), and costs a
    sentence each time; what it must not do is leave "They are promised a
    reward" standing after the people it spoke of are gone.
    """
    text = " ".join(str(sentence).split())
    if head_only:
        return bool(_JOINS.match(text) or _POINTS_BACK.match(text))
    named = _NAMES_ALLAH.search(text)
    if named:
        text = text[: named.end()] + _HIS_OWN.sub(" ", text[named.end():])
    return bool(_JOINS.match(text) or _POINTS_BACK.search(text))


@dataclass(frozen=True)
class Cut:
    """One sentence that code took out of a summary, and why."""

    section: int  # from 1
    paragraph: int  # from 1, as the paragraphs stood when it was taken out
    sentence: str
    reason: str
    leaned: bool = False  # taken out for leaning on a sentence taken out before it, not for a fault of its own

    def told(self) -> str:
        why = f"no fault of its own; {self.reason}" if self.leaned else self.reason
        return f"section {self.section}, paragraph {self.paragraph}: {self.sentence!r}: {why}"


def places(section: dict, number: int) -> dict[str, tuple[int, int]]:
    """Where each numbered line of a section stands: its paragraph and its sentence there, both from 0.

    The same numbers as ``numbered_lines`` gives; the heading (``<n>.0``) is not in it.
    """
    found: dict[str, tuple[int, int]] = {}
    for p, paragraph in enumerate(section["paragraphs"]):
        for s in range(len(sentences(paragraph))):
            found[f"{number}.{len(found) + 1}"] = (p, s)
    return found


def take_out(detail: dict, at_fault: dict[tuple[int, int, int], str]) -> tuple[dict, list[Cut]]:
    """The summary without the sentences at fault, and without those that lean on them.

    ``at_fault`` maps (section from 1, paragraph from 0, sentence from 0)
    to the reason. Once a sentence has gone from a paragraph, every later
    sentence of that paragraph is read (``leans``) and goes too when it
    points back; one that points at nothing stays. When a paragraph loses
    its last sentence, the next paragraph of the section goes the same way
    if its opening words point back. A paragraph left empty is removed; a
    section is never removed here, and may be left with no paragraph
    (``cut_problem`` then refuses the summary). A paragraph that lost
    nothing is returned exactly as it was written, and nothing is reworded.
    """
    cuts: list[Cut] = []
    sections = []
    for number, section in enumerate(detail["sections"], start=1):
        paragraphs: list[str] = []
        tail_gone = False  # the paragraph before this one lost its last sentence
        for p, paragraph in enumerate(section["paragraphs"]):
            left: list[str] = []
            lost = False
            for s, sentence in enumerate(sentences(paragraph)):
                reason, leaned = at_fault.get((number, p, s)), False
                if reason is None and lost and leans(sentence):
                    reason, leaned = "it points back at a sentence that was taken out", True
                elif reason is None and s == 0 and tail_gone and leans(sentence, head_only=True):
                    reason, leaned = "it opens by pointing back at a sentence that was taken out", True
                tail_gone = reason is not None
                if reason is None:
                    left.append(sentence)
                else:
                    lost = True
                    cuts.append(Cut(number, p + 1, sentence, reason, leaned))
            if not lost:
                paragraphs.append(paragraph)
            elif left:
                paragraphs.append(" ".join(left))
        sections.append({**section, "paragraphs": paragraphs})
    return {**detail, "sections": sections}, cuts


def sentence_count(detail: dict) -> int:
    return sum(len(sentences(paragraph)) for section in detail["sections"] for paragraph in section["paragraphs"])


def cut_problem(written: dict, left: dict, cuts: list[Cut]) -> str | None:
    """Why what is left after sentences were taken out is not a summary any more, or None.

    A section with nothing left: the sections must still cover the range,
    and a heading with no words under it says nothing. More than a fifth of
    the sentences gone (``CUT_MOST``). The third limit, too few words left
    for a range of this size, is the length check every summary passes
    (``word_bands``, the tolerated band) and is made by the caller.
    """
    for number, section in enumerate(left["sections"], start=1):
        if not section["paragraphs"]:
            return f"taking out what is still at fault would leave section {number} with nothing under its heading"
    total = sentence_count(written)
    if len(cuts) * CUT_MOST[1] > total * CUT_MOST[0]:
        return (
            f"{len(cuts)} of its {total} sentences would have to be taken out, "
            f"more than {CUT_MOST[0]} in {CUT_MOST[1]}"
        )
    return None


def with_paragraph_ids(detail: dict) -> dict:
    """The summary as it is stored: each section with the ids of its paragraphs beside them."""
    return {
        **detail,
        "sections": [
            {**section, "paragraph_ids": checks.paragraph_ids(section)} for section in detail["sections"]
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
    """Ask for the in-depth summary, check it, have it read beside its verses, mend it once, take out what is still at fault.

    Returns ``{"sections": [...]}`` with the ids of its paragraphs, or None
    when the range is too short, no sound reply came back, the second
    reader could not be used, a heading is still at fault after the one
    mending, or taking out the sentences still at fault would leave too
    little (each with a line in the report). Every sentence taken out is
    in the report as a dropped item with its reason.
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
    translation = wording.Translation(lines)

    def shape(detail: dict, words: tuple[int, int]) -> list[str]:
        """What is wrong with the summary as a whole: its sections, its lengths, its characters."""
        return checks.detail_problems(detail, from_key, to_key, language="en", meta=meta, words=words)

    def worded(detail: dict) -> list[Fault]:
        """The faults code finds in its words, each in one section (Title Case is put right first)."""
        return wording_faults(detail, names, texts, meta, translation)[0]

    def refused(detail: dict) -> list[Fault]:
        """The faults in its words that are not let stand: all but a short run of the translation's words."""
        return [
            fault for fault in worded(detail)
            if not (fault.kind == "lifted" and _short_run(detail, fault, translation))
        ]

    def alone(sentence: str, fault: Fault, section: dict) -> bool:
        """Whether one sentence, read by itself, holds the fault code found in its paragraph."""
        if fault.kind == "name":
            return bool(wording.names_not_in(sentence, names))
        if fault.kind == "reader":
            return bool(wording.speaks_to_reader(sentence))
        if fault.kind == "lifted":
            return wording.lifted_problem(sentence, translation, least=wording.LIFTED_REFUSED) is not None
        if fault.kind == "gloss":
            own = "\n".join(texts.get(key, "") for key in meta.keys(section["from_key"], section["to_key"]))
            return bool(wording.religion_glossed(sentence, own))
        return False

    def marked(detail: dict, faults: list[Fault]) -> tuple[dict[tuple[int, int, int], str], list[str]]:
        """Which sentences hold the faults code found, and the faults no sentence can be taken out for (a heading's)."""
        marks: dict[tuple[int, int, int], str] = {}
        headings: list[str] = []
        for fault in faults:
            if fault.line == "heading":
                headings.append(fault.told())
                continue
            section = detail["sections"][fault.section - 1]
            p = int(fault.line.rsplit(" ", 1)[-1]) - 1
            parts = sentences(section["paragraphs"][p])
            held = [s for s, sentence in enumerate(parts) if alone(sentence, fault, section)]
            # When no one sentence holds it (a run of words across two of them), the paragraph goes.
            for s in held or range(len(parts)):
                marks.setdefault((fault.section, p, s), fault.told())
        for number, section in enumerate(detail["sections"], start=1):
            for p, paragraph in enumerate(section["paragraphs"]):
                for s, sentence in enumerate(sentences(paragraph)):
                    bad = checks.model_text_problem(sentence, "en")
                    if bad:
                        marks.setdefault((number, p, s), bad)
        return marks, headings

    written = _write(llm, base, shape, bands, per_section, names, texts, translation, label, report, meta)
    if written is None:
        return None
    written, respelled = in_own_spelling(written, names)

    # The second reader. What it faults, and what code still faults in the
    # words, is mended once, section by section.
    reading = dict(texts=texts, translation_name=translation_name, label=label, meta=meta)
    faults, slight = read_detail(llm, written, **reading)
    if faults is None:
        report.drop(CHECK_STAGE, "in-depth summary", "; ".join(slight))
        return None
    own = worded(written)
    if faults:
        report.failed(CHECK_STAGE, "in-depth summary", [fault.told() for fault in faults], 1)
    if faults or own:
        at_fault = {fault.section for fault in [*faults, *own]}
        mended = mend(llm, written, [*own, *faults], **reading)
        if mended is None:
            report.drop(CHECK_STAGE, "in-depth summary", "the sections at fault could not be written again")
            return None
        if wording_faults(mended, names)[1]:
            mended = in_sentence_case(mended, names)
        mended, again_respelled = in_own_spelling(mended, names)
        respelled += [line for line in again_respelled if line not in respelled]

        # From here on nothing is written again. What code still faults in
        # the mended sections is taken out, sentence by sentence, before the
        # second reader is asked (it then reads what could be shown). A run
        # of the translation's words was a reason to write the section
        # again; what is still there is taken out only when it is long
        # (``wording.LIFTED_REFUSED``), and otherwise kept and reported.
        marks, headings = marked(mended, refused(mended))
        trimmed, cuts = take_out(mended, marks)
        too_little = cut_problem(mended, trimmed, cuts)
        left = headings + ([too_little] if too_little else [])
        left = left or shape(trimmed, bands.tolerated) + [fault.told() for fault in refused(trimmed)]
        if left:
            report.drop(
                CHECK_STAGE, "in-depth summary",
                "its sections at fault were written again and failed the checks: " + "; ".join(left[:6]),
            )
            return None
        faults, slight_again = read_detail(llm, trimmed, only=at_fault, **reading)
        if faults is None:
            report.drop(CHECK_STAGE, "in-depth summary", "; ".join(slight_again))
            return None
        told = "; ".join(fault.told() for fault in faults[:6])
        if any(fault.at.endswith(".0") for fault in faults):
            # A section cannot go without its heading, and code writes no heading.
            report.drop(
                CHECK_STAGE, "in-depth summary",
                "a heading is still at fault after its section was written again: " + told,
            )
            return None
        marks = {}
        for fault in faults:
            p, s = places(trimmed["sections"][fault.section - 1], fault.section)[fault.at]
            marks.setdefault((fault.section, p, s), f"{fault.words!r}: {fault.reason()}")
        final, more = take_out(trimmed, marks)
        cuts = cuts + more
        too_little = cut_problem(mended, final, cuts)
        left = [too_little] if too_little else shape(final, bands.tolerated) + [f.told() for f in refused(final)]
        if left:
            report.drop(
                CHECK_STAGE, "in-depth summary",
                "still at fault after its sections were written again"
                + (": " + told if told else "")
                + "; taking those sentences out would not leave a summary: " + "; ".join(left[:3]),
            )
            return None
        slight = slight + slight_again
        written = final
        for fault in worded(final):  # only short runs are left: see ``refused``
            report.note(
                CHECK_STAGE,
                f"kept after it was written again: section {fault.section} still has {len(fault.words.split())} "
                f"words in a row as the translation has them ({fault.words!r})",
            )
        for cut in cuts:
            report.drop(
                CHECK_STAGE, "a sentence of the in-depth summary",
                (
                    "taken out by code with the sentence before it that it points back at: "
                    if cut.leaned
                    else "taken out by code, still at fault after its section was written again: "
                )
                + cut.told(),
            )
        sections_told = ", ".join(str(number) for number in sorted(at_fault))
        if cuts:
            own_fault = sum(1 for cut in cuts if not cut.leaned)
            report.note(
                CHECK_STAGE,
                f"section(s) {sections_told} were written again once; after that, code took out {len(cuts)} "
                f"of the summary's {sentence_count(mended)} sentences ({own_fault} still at fault, "
                f"{len(cuts) - own_fault} that pointed back at one of those), and the rest is kept",
            )
        else:
            report.note(
                CHECK_STAGE,
                f"section(s) {sections_told} were written again "
                "once and then passed the second reader",
            )
    for line in slight:
        report.note(CHECK_STAGE, line)
    if respelled:
        report.note(STAGE, "a name written as the translation spells it: " + ", ".join(respelled))
    return with_paragraph_ids(written)


def _write(llm: LLM, base: str, shape, bands: WordBands, per_section: int, names: wording.Names,
           texts: dict[str, str], translation: wording.Translation, label: str, report: Report,
           meta: QuranMeta) -> dict | None:
    """Prompt 8, once or twice: a summary sound in its shape, or None.

    Returned with whatever faults code still finds in its words, each of
    which lies in one section: those are mended with the second reader's
    (``make_detail``), so a reply is not asked for again, or lost, over a
    run of words in one paragraph. A fault of shape (the sections, the
    lengths) is asked for once more with every reason found.
    """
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
        problems = shape(detail, bands.accepted)
        if problems:
            # The sections may not be ranges at all: the words are read without them.
            problems = problems + wording_problems(detail, names)
        else:
            faults, title_case = wording_faults(detail, names, texts, meta, translation)
            if not title_case:
                if faults:
                    report.failed(STAGE, "in-depth summary", [fault.told() for fault in faults], attempt)
                return detail
            # Both lists go back together, so one second request can mend everything.
            problems = [fault.told() for fault in faults] + [TITLE_CASE]
        report.failed(STAGE, "in-depth summary", problems, attempt)
        tries.append(detail)
        if checks.detail_words(detail) > bands.accepted[1]:
            # A figure alone did not shorten the second reply on the first real run.
            problems = problems + [
                f"write it again much shorter, {bands.asked[0]} to {bands.asked[1]} words in all: "
                f"one or two short paragraphs for each section, about {per_section} words a "
                "section, keeping only its main line"
            ]

    # Neither reply was sound in its shape. One whose only faults of shape
    # are a length a little outside the accepted band, or headings in Title
    # Case (which code can put right by itself), is kept and listed, the
    # later one first.
    for detail in reversed(tries):
        if shape(detail, bands.tolerated):
            continue
        if wording_faults(detail, names)[1]:
            detail = in_sentence_case(detail, names)
            report.note(STAGE, "the headings came back in Title Case twice; code wrote them in sentence case")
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
