"""Step 7 of the pipeline: translate a finished English primer (Prompts 3 and 7).

Model-written strings (the summary, theme titles and gists, every "why") go
to Prompt 3 as a flat list of ids and texts; a reply whose ids differ from
the request is rejected. Each book quote goes to Prompt 7, which translates
from the Arabic sliced out of the stored passage, with the English as a
reference only. Verse translations are never made here: pages show that
language's own named translation.

The translated primer keeps the English one's structure, verse keys, quote
ids and sentence numbers exactly.

The in-depth summary and the quiz are translated apart from all of that,
each in a request of its own (Prompt 11) under a stage of its own, so that
Prompt 3's request and every reply saved for it stay exactly as they were
before those parts existed. Both parts are optional: one whose translation
cannot be kept is left out of the translated primer, and never fails it.
See ``translate_detail`` and ``translate_quiz``.

Urdu is written in Arabic script, so code cannot tell an Urdu word from an
Arabic one by its letters. It goes by the two signs that mark Quran text on
a page: the ornate brackets, and vowel marks on a word. Inside a quote's
translation those may only be the stored passage's own words, copied by
code. In the model's own strings (Prompt 3) they may not appear at all: a
string that holds an ornate bracket, or a word with two or more vowel
marks, is asked about once, and a reply that still holds one is never
kept. Code does not repair such a string, because it cannot tell an Urdu
word the model chose to vocalise from a word of a verse the model wrote
out; when neither reply is free of them the translation fails.
"""

from __future__ import annotations

import copy
import re

from ..models import Passage
from ..providers.types import LLM, LLMError
from . import arabic, checks, prompts, wording
from . import detail as detail_stage
from . import quiz as quiz_stage
from .errors import PipelineError
from .quoting import Report, quote_arabic

STAGE = "translate"

_VERSE_KEY = re.compile(r"\b\d{1,3}:\d{1,3}\b")
#: Latin letters, plain or with the marks transliteration uses.
_LATIN = re.compile(r"[A-Za-z\u00C0-\u024F\u1E00-\u1EFF]")

#: A fault in the Urdu strings that cannot be kept for review: it would put
#: text written as Quran text, by the model, into a stored primer.
_QURAN_SIGNS = "must not hold Arabic written with vowel marks or inside ornate brackets"


def collect_strings(content: dict) -> list[dict]:
    """Every model-written string of a primer as ``{"id", "text"}``, in a fixed order."""
    items = [{"id": "summary", "text": content["summary"]}]
    for number, theme in enumerate(content["themes"], start=1):
        items.append({"id": f"theme.{number}.title", "text": theme["title"]})
        items.append({"id": f"theme.{number}.gist", "text": theme["gist"]})
    for number, item in enumerate(content["listen_for"], start=1):
        items.append({"id": f"listen.{number}.why", "text": item["why"]})
    if content.get("word"):
        items.append({"id": "word.why", "text": content["word"]["why"]})
    return items


def model_lines(content: dict) -> list[tuple[str, str]]:
    """Every model-written line of a stored primer as ``(where, text)``: Prompt 3's strings and both parts.

    For the checks made on a whole stored primer (scripts/check_bundles.py
    holds an Arabic one to ``wording.QuranWording``).
    """
    lines = [(item["id"], item["text"]) for item in collect_strings(content)]
    if isinstance(content.get("detail"), dict):
        lines += [(f"detail {i['id']}", i["text"]) for i in detail_strings(content["detail"])]
    if isinstance(content.get("quiz"), list):
        lines += [(f"quiz {i['id']}", i["text"]) for i in quiz_strings(content["quiz"])]
    return lines


def apply_strings(content: dict, texts: dict[str, str]) -> None:
    """Put translated strings back where ``collect_strings`` took them from."""
    content["summary"] = texts["summary"]
    for number, theme in enumerate(content["themes"], start=1):
        theme["title"] = texts[f"theme.{number}.title"]
        theme["gist"] = texts[f"theme.{number}.gist"]
    for number, item in enumerate(content["listen_for"], start=1):
        item["why"] = texts[f"listen.{number}.why"]
    if content.get("word"):
        content["word"]["why"] = texts["word.why"]


def _as_list(reply):
    """Prompt 3 asks for a list; accept one wrapped in an object too."""
    if isinstance(reply, dict):
        lists = [v for v in reply.values() if isinstance(v, list)]
        return lists[0] if len(lists) == 1 else None
    return reply if isinstance(reply, list) else None


def ids_problem(items: list[dict], reply) -> str | None:
    """Why a Prompt 3 reply is rejected outright: its ids differ from the request."""
    entries = _as_list(reply)
    if entries is None or any(not isinstance(e, dict) for e in entries):
        return "the reply is not a list of {id, text} objects"
    wanted = [item["id"] for item in items]
    got = [entry.get("id") for entry in entries]
    if got != wanted:
        return (
            "the ids differ from the request: return exactly these ids, once each, "
            f"in this order: {wanted}"
        )
    if any(not isinstance(e.get("text"), str) or not e["text"].strip() for e in entries):
        return "a text is empty"
    return None


def wording_problems(
    items: list[dict], texts: dict[str, str], language: str, quran: wording.QuranWording | None = None
) -> list[str]:
    """Smaller faults in a translation: changed verse keys, lost paragraphs, and Urdu's or Arabic's own rules.

    In Arabic, ``quran`` (the stored Quran text of the night) is what no
    line may repeat four words of in a row (``wording.QuranWording``).
    """
    problems: list[str] = []
    for item in items:
        source, target = item["text"], texts[item["id"]]
        if sorted(_VERSE_KEY.findall(source)) != sorted(_VERSE_KEY.findall(target)):
            problems.append(f'"{item["id"]}": verse keys and numbers must stay unchanged')
        if len(checks.paragraphs(source)) != len(checks.paragraphs(target)):
            problems.append(f'"{item["id"]}": keep the same paragraphs, with a blank line between them')
        if language == "ar":
            problems += arabic_problems(item["id"], target, quran)
            continue
        if language != "ur":
            continue
        if arabic.has_honorific_sign(target):
            problems.append(
                f'"{item["id"]}": write the honorific after a prophet\'s name out in words, '
                "not as a small sign"
            )
        if _LATIN.search(target):
            problems.append(
                f'"{item["id"]}": write every word in Urdu script; leave none in Latin letters'
            )
        if quran_signs(target):
            problems.append(f'"{item["id"]}": {_QURAN_SIGNS}; write plain Urdu')
        elif arabic.vocalised_words(target):
            problems.append(
                f'"{item["id"]}": write Urdu words without Arabic vowel marks '
                f"({arabic.vocalised_words(target)} word(s) carry them)"
            )
    return problems


def arabic_problems(where: str, text: str, quran: wording.QuranWording | None) -> list[str]:
    """Arabic's own rules for one model-written line (Prompts 3 and 11).

    No small honorific sign, no Latin letters, nothing written the way
    Quran text is (an ornate bracket, a word with two or more vowel marks),
    and no run of the Quran's own wording (``quran``; not checked when the
    night's Quran text is not given).
    """
    problems: list[str] = []
    if arabic.has_honorific_sign(text):
        problems.append(f'"{where}": write the honorific after a prophet\'s name out in words, not as a small sign')
    if _LATIN.search(text):
        problems.append(f'"{where}": write every word in Arabic script; leave none in Latin letters')
    if quran_signs(text):
        problems.append(f'"{where}": {_QURAN_SIGNS}; write plain Arabic')
    elif arabic.vocalised_words(text):
        problems.append(
            f'"{where}": write plain Arabic without vowel marks '
            f"({arabic.vocalised_words(text)} word(s) carry them)"
        )
    found = quran.problem(text) if quran else None
    if found:
        problems.append(f'"{where}": {found}')
    return problems


def plain_arabic(text: str) -> str:
    """An Arabic line of the model's with the vowel marks taken off each single vocalised word.

    Modern Arabic prose now and then marks one word to tell it from
    another (a doubled letter and its vowel: two marks), and on the first
    real Arabic night (12 Dec 2026) such words cost two summaries whole.
    Taking the marks off leaves the model's own word, plain; nothing is
    added. Two or more vocalised words side by side are left as they are:
    that is a phrase written the way the Quran is written, and it is
    refused (``checks.written_like_quran_text``), never repaired. Four
    plain words of the Quran in a row are refused too, by their letters
    (``wording.QuranWording``), so taking marks off hides nothing.
    """
    return arabic.strip_unverified_marks(text, "")


def refused_in_arabic(texts: dict[str, str], quran: wording.QuranWording | None) -> list[str]:
    """The ids of Arabic strings that may never be kept: written like Quran text, or the Quran's own wording."""
    return [
        key for key, text in texts.items()
        if checks.written_like_quran_text(text) or (quran and quran.problem(text))
    ]


def quran_signs(text: str) -> bool:
    """True when a model-written Urdu string holds what only Quran text may look like.

    An ornate bracket, or two or more words side by side written with their
    vowel marks: that is Arabic the model wrote out, not an Urdu word. It
    only chooses which of two notes the model is sent; neither kind of
    string is kept (see ``written_as_quran_text``).
    """
    return arabic.has_ornate_bracket(text) or arabic.unverified_vocalised(text, "")[0] > 0


def written_as_quran_text(texts: dict[str, str]) -> list[str]:
    """The ids of the Urdu strings that may not be kept: the saved primer's own rule.

    An ornate bracket anywhere, or any word with two or more vowel marks
    (``checks.written_like_quran_text``, which ``checks.content_problems``
    runs again before a primer is saved or loaded from a bundle).
    """
    return [key for key, text in texts.items() if checks.written_like_quran_text(text)]


def translate_strings(
    llm: LLM, items: list[dict], language: str, *, label: str, report: Report,
    quran: wording.QuranWording | None = None,
) -> dict[str, str]:
    """Prompt 3. Returns the translated text by id.

    A reply whose ids differ is rejected and asked for once more; a second
    mismatch fails the translation. Smaller faults are asked about once and
    then kept and listed in the report, because a summary cannot be dropped.
    One fault is never kept in Urdu: a string written the way Quran text is
    (an ornate bracket, or a word with two or more vowel marks). Of two
    replies the one free of it is used; when neither is, those strings have
    failed their check twice and the translation fails.

    Arabic (``quran`` is the night's stored Quran text) never keeps that
    fault either, nor a line that repeats the Quran's own wording. Each
    string is a translation of its own English line, so when neither reply
    is free of them as a whole, each string is taken from a reply in which
    it is; a string at fault in both fails the translation.
    """
    base = prompts.strings_prompt(language, items)
    problems: list[str] = []
    answers: list[tuple[dict[str, str], list[str]]] = []  # each usable reply with its faults
    for attempt in (1, 2):
        prompt = base if attempt == 1 else prompts.with_retry_note(base, problems)
        try:
            reply = llm.call_json(
                stage=STAGE, prompt=prompt, schema=prompts.STRINGS_SCHEMA,
                system=prompts.SYSTEM, max_tokens=12000, label=label,
            )
        except LLMError as exc:
            if answers:
                break
            raise PipelineError(f"the primer could not be translated: {exc}") from exc
        rejected = ids_problem(items, reply)
        if rejected:
            problems = [rejected]
            report.failed(STAGE, "strings", problems, attempt)
            continue
        texts = {entry["id"]: entry["text"].strip() for entry in _as_list(reply)}
        if language == "ar":
            texts = {key: plain_arabic(text) for key, text in texts.items()}
        if "summary" in texts:
            texts["summary"] = "\n\n".join(checks.paragraphs(texts["summary"]))
        faults = wording_problems(items, texts, language, quran)
        if not faults:
            return texts
        report.failed(STAGE, "strings", faults, attempt)
        answers.append((texts, faults))
        problems = faults
    if not answers:
        raise PipelineError("the translation was rejected twice: " + "; ".join(problems))
    if language == "ur":
        refused = [written_as_quran_text(texts) for texts, _ in answers]
        answers = [answer for answer, ids in zip(answers, refused) if not ids]
        if not answers:
            raise PipelineError(
                f"the Urdu strings {_QURAN_SIGNS}, after a second try "
                f"(failed: {', '.join(refused[-1])})"
            )
    elif language == "ar":
        answers = _arabic_answers(items, answers, quran, report)
    # The reply with fewer faults is kept; the later one when they are level.
    kept, kept_faults = min(reversed(answers), key=lambda answer: len(answer[1]))
    report.note(STAGE, "kept with these faults for review: " + "; ".join(kept_faults))
    return kept


def _arabic_answers(
    items: list[dict], answers: list[tuple[dict[str, str], list[str]]],
    quran: wording.QuranWording | None, report: Report,
) -> list[tuple[dict[str, str], list[str]]]:
    """The Arabic replies that may be kept, or one made of their sound strings. Raises when none can be."""
    refused = [set(refused_in_arabic(texts, quran)) for texts, _ in answers]
    whole = [answer for answer, ids in zip(answers, refused) if not ids]
    if whole:
        return whole
    mixed: dict[str, str] = {}
    for item in items:
        # The later reply first: it was asked with the reasons the first one failed.
        for (texts, _), ids in reversed(list(zip(answers, refused))):
            if item["id"] not in ids:
                mixed[item["id"]] = texts[item["id"]]
                break
    missing = [item["id"] for item in items if item["id"] not in mixed]
    if missing:
        raise PipelineError(
            "the Arabic strings are written like Quran text or repeat the Quran's wording, "
            f"after a second try (failed: {', '.join(missing)})"
        )
    report.note(STAGE, "each Arabic string was taken from the reply in which it passed: "
                       "neither reply passed as a whole")
    faults = wording_problems(items, mixed, "ar", quran)
    return [(mixed, faults)]


def quote_translation_problems(text, quote_text: str, language: str) -> tuple[list[str], list[str], str]:
    """Faults in a Prompt 7 reply: ``(must_fix, may_keep, translation)``.

    Words of the Quran inside the translation are never the model's to
    supply: code copies them from the quoted Arabic (see
    ``checks.copy_quran_words``), and ``translation`` is the reply with that
    done. Arabic that is not in the quotation must be fixed.
    """
    if not isinstance(text, str) or not text.strip():
        return ["quote_translation is empty"], [], ""
    fixed, must = checks.copy_quran_words(text.strip(), quote_text, language)
    may: list[str] = []
    if language == "ur":
        # Asked for even where the Arabic itself prints the small sign: the
        # brief wants the honorific written out in Urdu.
        if arabic.has_honorific_sign(text):
            may.append(
                "write the honorific after a prophet's name out in words, not as a small sign, "
                "even where the Arabic uses the sign"
            )
        if not must:
            _, marked = checks.vocalised_urdu_words(fixed, quote_text)
            if marked:
                may.append(
                    f"{marked} Urdu word(s) in quote_translation carry Arabic vowel marks; write "
                    "Urdu words without them, and keep the marks only on the Quran words copied "
                    "from the quotation"
                )
    return must, may, fixed


def settled_quote_translation(fixed: str, quote_text: str, language: str) -> str:
    """A translation kept with a smaller fault, made safe to save.

    In Urdu the vowel marks come off any single word that is not the
    quotation's own, so the strict check before saving finds every
    vocalised word in the stored passage.
    """
    if language != "ur":
        return fixed
    return checks.vocalised_urdu_words(fixed, quote_text)[0]


def translate_quote(
    llm: LLM,
    *,
    language: str,
    passage: Passage,
    sentences: list[int],
    english: str,
    label: str,
    report: Report,
    item: str,
) -> str | None:
    """Prompt 7: the app's translation of one book quote, made from the Arabic. None if it fails twice."""
    quote_text = quote_arabic(passage, sentences)
    base = prompts.quote_translation_prompt(
        language, passage.book_title, passage.author_name, quote_text, english
    )
    problems: list[str] = []
    for attempt in (1, 2):
        prompt = base if attempt == 1 else prompts.with_retry_note(base, problems)
        try:
            reply = llm.call_json(
                stage=STAGE, prompt=prompt, schema=prompts.QUOTE_TRANSLATION_SCHEMA,
                system=prompts.SYSTEM, max_tokens=6000, label=label,
            )
        except LLMError as exc:
            report.drop(STAGE, item, f"the model's reply could not be used ({exc})")
            return None
        text = reply.get("quote_translation") if isinstance(reply, dict) else None
        must, may, fixed = quote_translation_problems(text, quote_text, language)
        problems = must + may
        if not problems:
            return fixed
        report.failed(STAGE, item, problems, attempt)
        if attempt == 2 and not must:
            report.note(STAGE, f"{item}: kept with this fault for review: " + "; ".join(may))
            return settled_quote_translation(fixed, quote_text, language)
    report.drop(STAGE, item, "failed its checks twice: " + "; ".join(problems))
    return None


def _drop_quote(content: dict, kind: str, quote: dict) -> None:
    """Take one quote out of a translated primer (its translation failed)."""
    if kind == "deeper":
        for theme in content["themes"]:
            theme["deeper"] = [q for q in theme.get("deeper") or [] if q is not quote]
    elif kind == "lesson":
        content["lesson"] = None
    elif kind == "word":
        for name in ("id", "passage_id", "sentences", "quote_translation"):
            quote.pop(name, None)
    elif kind == "occasion":
        content["occasions"] = [q for q in content.get("occasions") or [] if q is not quote]


def translate_content(
    llm: LLM,
    english: dict,
    language: str,
    *,
    passages: dict[str, Passage],
    label: str,
    report: Report,
    quran: wording.QuranWording | None = None,
) -> dict:
    """The primer in another language: same keys, ids and sentence numbers, translated strings.

    In a language whose readers are shown a book quote as the book writes it
    (``checks.QUOTES_AS_WRITTEN``: Arabic) no quote is translated: each keeps
    its id, passage and sentence numbers and loses its English translation,
    and Prompt 7 is not asked. ``quran`` is the night's stored Quran text,
    which an Arabic line may not repeat (``translate_strings``).
    """
    # The in-depth summary and the quiz are not copied across: they are
    # translated by their own requests (``translate_detail``, ``translate_quiz``).
    apart = ("report", *checks.OPTIONAL_PARTS)
    content = copy.deepcopy({k: v for k, v in english.items() if k not in apart})
    items = collect_strings(content)
    apply_strings(content, translate_strings(llm, items, language, label=label, report=report, quran=quran))

    for kind, quote, _ in list(checks.iter_quotes(content)):
        passage = passages.get(quote["passage_id"])
        translated = None
        if passage is None:
            report.drop(STAGE, quote["id"], "its passage is not stored")
        elif language in checks.QUOTES_AS_WRITTEN:
            quote.pop("quote_translation", None)  # shown as the book writes it
            continue
        else:
            translated = translate_quote(
                llm, language=language, passage=passage, sentences=quote["sentences"],
                english=quote["quote_translation"], label=label, report=report, item=quote["id"],
            )
        if translated is None:
            _drop_quote(content, kind, quote)
        else:
            quote["quote_translation"] = translated
    return content


# --------------------------------------------------------------------------
# The in-depth summary and the quiz (Prompt 11)

DETAIL_STAGE = "translate_detail"
QUIZ_STAGE = "translate_quiz"


def detail_strings(detail: dict) -> list[dict]:
    """Every string of an in-depth summary as ``{"id", "text"}``, in reading order."""
    items = []
    for number, section in enumerate(detail["sections"], start=1):
        items.append({"id": f"s{number}.heading", "text": section["heading"]})
        for place, paragraph in enumerate(section["paragraphs"], start=1):
            items.append({"id": f"s{number}.p{place}", "text": paragraph})
    return items


def quiz_strings(quiz: list[dict]) -> list[dict]:
    """Every string of a quiz as ``{"id", "text"}``: no key, no answer number, no id of a question."""
    items = []
    for number, question in enumerate(quiz, start=1):
        items.append({"id": f"q{number}.question", "text": question["question"]})
        for place, option in enumerate(question["options"], start=1):
            items.append({"id": f"q{number}.option{place}", "text": option})
        items.append({"id": f"q{number}.explain", "text": question["explain"]})
    return items


def _part_texts(
    llm: LLM, part: str, stage: str, items: list[dict], language: str, problems: list[str], label: str
) -> tuple[dict[str, str] | None, str | None]:
    """One Prompt 11 request: ``(texts by id, None)``, or ``(None, why the reply cannot be used)``.

    ``problems`` are the reasons the reply before this one was not accepted
    (none on the first request).
    """
    base = prompts.part_strings_prompt(part, language, items)
    prompt = prompts.with_retry_note(base, problems) if problems else base
    reply = llm.call_json(
        stage=stage, prompt=prompt, schema=prompts.STRINGS_SCHEMA,
        system=prompts.SYSTEM, max_tokens=12000, label=label,
    )
    rejected = ids_problem(items, reply)
    if rejected:
        return None, rejected
    texts = {entry["id"]: " ".join(entry["text"].split()) for entry in _as_list(reply)}
    if language == "ar":
        texts = {key: plain_arabic(text) for key, text in texts.items()}
    return texts, None


def quran_like(text: str, quran: wording.QuranWording | None) -> str | None:
    """Why an Arabic line of the model's reads as Quran text, or None.

    Written the way a mushaf writes it (an ornate bracket, a word with two
    or more vowel marks), or four words in a row of the night's stored Quran
    text. Neither is ever kept in Arabic; a paragraph of the in-depth summary
    with either is taken out (``without_paragraphs_at_fault``).
    """
    if checks.written_like_quran_text(text):
        return "it holds Arabic written with vowel marks or inside ornate brackets; write plain Arabic"
    return quran.problem(text) if quran else None


def _unmarked(detail: dict) -> dict:
    """An Arabic summary with its vowel marks and ornate brackets taken off, for the check of its shape only."""
    def plain(text: str) -> str:
        return arabic.strip_vowel_marks(text).replace("\ufd3e", "").replace("\ufd3f", "")

    return {
        "sections": [
            {**section, "heading": plain(section["heading"]), "paragraphs": [plain(p) for p in section["paragraphs"]]}
            for section in detail["sections"]
        ]
    }


def own_words_problems(
    texts: list[tuple[str, str, bool]], language: str, reading: list[str] | wording.QuranWording | None
) -> list[str]:
    """What is wrong with translated lines as the stored translation of the night shows it.

    In Arabic ``reading`` is the night's stored Quran text itself
    (``wording.QuranWording``; there is no translation beside the verse),
    and a line that repeats four of its words in a row is listed.

    ``texts`` are ``(where, text, whether it is a quiz option)``;
    ``reading`` is the night's range in this language's own named
    translation, in recitation order (None when it is not stored, and
    then nothing is checked). Listed: a line that repeats that translation
    word for word (``wording.lifted_problem``), and, in Urdu, a term of
    fiqh or a traditional name that the translation of the night does not
    use (``wording.terms_not_in``).
    """
    if not reading:
        return []
    if isinstance(reading, wording.QuranWording):
        return [f"{where}: {found}" for where, text, _ in texts if (found := quran_like(text, reading))]
    stored = wording.Translation(reading)
    whole = "\n".join(reading)
    problems: list[str] = []
    for where, text, is_option in texts:
        lifted = wording.lifted_problem(text, stored, option=is_option)
        if lifted:
            problems.append(f"{where}: {lifted}")
        terms = wording.terms_not_in(text, whole) if language == "ur" else []
        if terms:
            problems.append(
                f"{where}: it uses a term the English does not ({'، '.join(terms)}); "
                "say in plain words what the English says"
            )
    return problems


#: The least share of its paragraphs a translated summary must keep: two thirds
#: (the same share the hide list asks for, ``app.hidden.DETAIL_LEAST_SHARE``).
DETAIL_KEPT_LEAST = (2, 3)


def translate_detail(
    llm: LLM,
    detail: dict,
    language: str,
    *,
    from_key: str,
    to_key: str,
    label: str,
    report: Report,
    reading: list[str] | wording.QuranWording | None = None,
) -> dict | None:
    """The in-depth summary in another language, or None when no sound translation came back.

    The sections, their verse keys and the id of every paragraph (built
    from the English words: ``checks.paragraph_id``) are copied by code
    from the English part, so one line of data/hidden.txt hides a paragraph
    in both languages; the translator returns the heading and the
    paragraphs only, and never sees an id. The
    result must pass the same check a stored summary passes
    (``checks.detail_problems``), which for Urdu means: no Latin letters,
    no small honorific sign, no ornate bracket and no word written with its
    vowel marks. With ``reading`` (the night in this language's own named
    translation) no line may repeat that translation word for word, and
    an Urdu line may not use a term of fiqh that the translation of the
    night does not (``own_words_problems``). A reply that fails is asked
    for once more with the reasons.

    When the second reply still fails, the paragraphs at fault are taken
    out of this language's summary and the rest is kept
    (``without_paragraphs_at_fault``; 11 Dec 2026: until then one line cost
    the whole translated summary, and two of the first eight nights had
    none in Urdu, each for nine words in a row). The English summary keeps
    those paragraphs. The part is left out whole, as before, when a
    heading is at fault, when the reply is unsound in another way, or
    when too little would be left.
    """
    items = detail_strings(detail)
    problems: list[str] = []
    last: dict | None = None  # the second reply as a summary, when only its own words are at fault
    sound_shapes: list[dict] = []  # Arabic: each reply whose shape is sound, in order
    for attempt in (1, 2):
        try:
            texts, rejected = _part_texts(llm, "detail", DETAIL_STAGE, items, language, problems, label)
        except LLMError as exc:
            report.note(DETAIL_STAGE, f"the in-depth summary could not be translated ({exc})")
            return None
        last = None
        if texts is None:
            problems = [rejected]
        else:
            translated = {
                "sections": [
                    {
                        "from_key": section["from_key"],
                        "to_key": section["to_key"],
                        "heading": texts[f"s{number}.heading"],
                        "paragraphs": [
                            texts[f"s{number}.p{place}"]
                            for place in range(1, len(section["paragraphs"]) + 1)
                        ],
                        "paragraph_ids": checks.paragraph_ids(section),
                    }
                    for number, section in enumerate(detail["sections"], start=1)
                ]
            }
            problems = checks.detail_problems(translated, from_key, to_key, language=language)
            if not problems or (
                # Arabic: a paragraph written like Quran text is taken out on its own, below,
                # like one that repeats the Quran's wording, when the rest is sound.
                language == "ar"
                and not checks.detail_problems(_unmarked(translated), from_key, to_key, language=language)
            ):
                last = translated
                sound_shapes.append(translated)
            problems += own_words_problems(
                [
                    (f"section {number}", text, False)
                    for number, section in enumerate(translated["sections"], start=1)
                    for text in (section["heading"], *section["paragraphs"])
                ],
                language, reading,
            )
            if not problems:
                return translated
        report.failed(DETAIL_STAGE, "in-depth summary", problems, attempt)
    if language == "ar" and len(sound_shapes) > 1:
        mixed = _sound_lines_first(sound_shapes, reading, from_key, to_key)
        if mixed is not None and not any(
            own_words_problems([("", text, False)], language, reading)
            for section in mixed["sections"] for text in (section["heading"], *section["paragraphs"])
        ):
            report.note(DETAIL_STAGE, "each heading and paragraph was taken from the reply in which it passed: "
                                      "neither reply passed as a whole")
            return mixed
        last = mixed or last
    if last is not None:
        kept = without_paragraphs_at_fault(last, detail, language, reading, report)
        if kept is not None:
            return kept
    report.drop(DETAIL_STAGE, "in-depth summary", "failed its checks twice: " + "; ".join(problems[:6]))
    return None


def _sound_lines_first(
    replies: list[dict], reading, from_key: str, to_key: str
) -> dict | None:
    """Arabic: one summary made of both replies, each heading and paragraph from a reply in which it is sound.

    Each line is a translation of its own English line, so either reply's is
    as good as the other's; the later reply is preferred (it was asked with
    the reasons). A line at fault in both is the later one's, and is taken
    out after (``without_paragraphs_at_fault``). None when the mixed summary
    would not pass the check of its shape.
    """
    def sound(text: str) -> bool:
        return not own_words_problems([("", text, False)], "ar", reading)

    def pick(lines: list[str]) -> str:
        return next((line for line in reversed(lines) if sound(line)), lines[-1])

    sections = []
    for number, section in enumerate(replies[-1]["sections"]):
        others = [reply["sections"][number] for reply in replies]
        sections.append({
            **section,
            "heading": pick([other["heading"] for other in others]),
            "paragraphs": [
                pick([other["paragraphs"][place] for other in others])
                for place in range(len(section["paragraphs"]))
            ],
        })
    mixed = {"sections": sections}
    if checks.detail_problems(_unmarked(mixed), from_key, to_key, language="ar"):
        return None
    return mixed


def without_paragraphs_at_fault(
    translated: dict, english: dict, language: str, reading: list[str] | wording.QuranWording | None, report: Report
) -> dict | None:
    """A translated summary without the paragraphs whose own words are still at fault, or None.

    ``translated`` is sound in its shape; what is wrong with it is what
    ``own_words_problems`` finds in single lines. A paragraph with such a
    line is taken out, and so is the paragraph after it in the same
    section when its English opens by pointing back (``detail.leans``):
    code can read that in the English, which stands paragraph for
    paragraph beside the translation. Each one taken out is written in the
    report. None (and nothing in the report) when a heading is at fault, a
    section would be left with no paragraph, or fewer than two thirds of
    the paragraphs would be left (``DETAIL_KEPT_LEAST``): then the part is
    left out whole.
    """
    sections: list[dict] = []
    gone: list[str] = []
    total = kept = 0
    for number, (section, source) in enumerate(zip(translated["sections"], english["sections"]), start=1):
        if own_words_problems([(f"section {number}'s heading", section["heading"], False)], language, reading):
            return None
        left: list[tuple[str, str]] = []
        before_gone = False
        for place, paragraph in enumerate(section["paragraphs"], start=1):
            total += 1
            where = f"section {number}, paragraph {place}"
            found = own_words_problems([(where, paragraph, False)], language, reading)
            opening = (detail_stage.sentences(source["paragraphs"][place - 1]) or [""])[0]
            if not found and before_gone and detail_stage.leans(opening, head_only=True):
                found = [f"{where}: no fault of its own; its English opens by pointing back at the paragraph taken out before it"]
            before_gone = bool(found)
            if found:
                gone += found
            else:
                left.append((paragraph, section["paragraph_ids"][place - 1]))
        if not left:
            return None
        kept += len(left)
        sections.append(
            {**section, "paragraphs": [text for text, _ in left], "paragraph_ids": [own_id for _, own_id in left]}
        )
    least, of = DETAIL_KEPT_LEAST
    if not gone or kept * of < total * least:
        return None
    for line in gone:
        report.drop(
            DETAIL_STAGE, "a paragraph of the in-depth summary",
            "taken out of this language's summary by code, still at fault after it was asked for again: " + line,
        )
    report.note(
        DETAIL_STAGE,
        f"{total - kept} of the summary's {total} paragraphs were taken out of this language's summary by code, "
        "and the rest is kept; the English summary keeps them",
    )
    return {"sections": sections}


def translate_quiz(
    llm: LLM,
    quiz: list[dict],
    language: str,
    *,
    from_key: str,
    to_key: str,
    translations: dict[str, str],
    translation_name: str,
    label: str,
    report: Report,
    reading: list[str] | wording.QuranWording | None = None,
) -> list[dict] | None:
    """The quiz in another language, or None when fewer than three questions can be kept.

    Each question's id, verse keys and answer number are copied by code
    from the English quiz; the translator returns the question, the three
    options in their stored order and the explanation, and nothing else.

    A translated question must pass the code checks a stored one passes
    (``checks.question_problems``); if one fails, the whole quiz is asked
    for once more with the reasons and the reply with more sound questions
    is used. The questions are then answered blind (Prompt 10) from this
    language's own named translation of the cited verses, the text its page
    shows beside the answer: one that this pass does not answer the same
    way is left out of this language's quiz. The questions that remain are
    the English ones, unchanged in order, key, answer and id.
    """
    items = quiz_strings(quiz)
    tries: list[list[dict]] = []
    problems: list[str] = []
    for attempt in (1, 2):
        try:
            texts, rejected = _part_texts(llm, "quiz", QUIZ_STAGE, items, language, problems, label)
        except LLMError as exc:
            report.note(QUIZ_STAGE, f"the quiz could not be translated ({exc})")
            break
        if texts is None:
            problems = [rejected]
            report.failed(QUIZ_STAGE, "quiz", problems, attempt)
            continue
        sound, problems = [], []
        for number, question in enumerate(quiz, start=1):
            translated = {
                "id": question["id"],
                "question": texts[f"q{number}.question"],
                "options": [texts[f"q{number}.option{place}"] for place in range(1, len(question["options"]) + 1)],
                "answer": question["answer"],
                "from_key": question["from_key"],
                "to_key": question["to_key"],
                "explain": texts[f"q{number}.explain"],
            }
            bad = checks.question_problems(translated, from_key, to_key, language=language)
            bad += own_words_problems(
                [("its question", translated["question"], False), ("its explain", translated["explain"], False)]
                + [(f"option {place}", option, True) for place, option in enumerate(translated["options"], start=1)],
                language, reading,
            )
            if bad:
                problems.append(f"question {number}: " + "; ".join(bad))
            else:
                sound.append(translated)
        tries.append(sound)
        if not problems:
            break
        report.failed(QUIZ_STAGE, "quiz", problems, attempt)

    least = checks.QUIZ_QUESTIONS[0]
    kept = max(reversed(tries), key=len) if tries else []
    if language == "ar" and len(tries) > 1:
        # Each question is translated on its own, so each may come from the reply
        # in which it is sound (the later one first), as an Arabic summary's lines do.
        found = {q["id"]: q for sound in tries for q in sound}
        kept = [found[q["id"]] for q in quiz if q["id"] in found]
    for question in quiz:
        if tries and question["id"] not in {q["id"] for q in kept}:
            report.drop(QUIZ_STAGE, f"the question on {question['from_key']}",
                        "its translation failed its checks twice")
    if len(kept) >= least:
        passed, refused = quiz_stage.check_blind(
            llm, kept, translations=translations, translation_name=translation_name, label=label,
        )
        for line in refused:
            report.drop(quiz_stage.CHECK_STAGE, "a question", line)
        kept = passed
    if len(kept) < least:
        if tries:
            report.drop(QUIZ_STAGE, "quiz",
                        f"{len(kept)} translated question(s) passed every check; at least {least} are needed")
        return None
    still = checks.quiz_problems(kept, from_key, to_key, language=language)
    if still:
        # Nearly always: the questions left all have their right answer in the same
        # place, and that place is the English quiz's to decide.
        report.drop(QUIZ_STAGE, "quiz", "; ".join(still[:3]))
        return None
    return kept
