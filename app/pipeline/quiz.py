"""The quiz on the night's verses (Prompts 9 and 10).

Three to five questions, in recitation order. Each one cites a verse, or a
run of at most three verses, inside the night's range; the page shows that
text in the named translation once the reader has answered. A question has
three options, exactly one of them right, and a one-sentence explanation.

This is religious content written by a model, so nothing is taken on the
model's word:

1. Code checks every question (``checks.question_problems``): the keys, the
   three distinct options, the answer's number, the lengths, and that no
   string holds Arabic script, a quotation mark or a verse number. A
   question that fails is dropped.
2. Code reads the words of every question (``wording_problems``, from
   ``wording.py``) and drops one whose wrong answer would put a word of
   harm or fault beside a revered name, whose wrong answer is Allah or
   the Prophet, whose words are those of a ruling, or which uses a name
   that the translation of the range does not use. A word list is blunt
   and refuses some sound questions; it never lets through the ones it is
   there for, whatever a model says of them.
3. The model gives the right answer and the two wrong ones apart, and
   never a number: asked for one on the first real run, it gave the wrong
   number for two questions of five. Code gives each question its id and
   decides where the right option stands (``place_answers``), by a rule
   seeded with the id, so the right answers are never all in one place.
   Each wrong answer comes with the verse of the night it is taken from,
   so that nothing is made up; code checks those keys
   (``wrong_from_problems``) and does not store them.
4. A second request (Prompt 10) judges every question blind: it sees the
   question, the three options and the named translation of the cited
   verses, and not which option was meant. For each option it writes out
   the sentence the option makes as an answer and labels that sentence;
   for the question it says what kind of question it is. A question is
   kept only when that pass finds the same option right, labels the other
   two plainly wrong (not a harm or a fault said of a revered one, not a
   creed the passage rejects, not something a reader who knows the Quran
   could defend, not made up), and calls the question one of the six
   kinds that may be asked (``_verdict``). Rulings, blame and punishment,
   creeds and what someone said are refused here.
   The pass is also given the whole night's reading, once. For each
   option it copies out the keys of the verses of the night that say the
   option of the question's subject, and writes the case a well-read
   Muslim could make for it from anywhere in the Quran. A question is
   refused when either is filled in for a wrong option: a wrong answer
   must be wrong, and not only by the verse it is shown beside.
5. A question that passed is answered once more from the other language's
   named translation of its verses, so that an answer which rests on one
   translator's wording is not kept.
6. No question, answer or explanation may repeat the stored translation
   word for word (``wording.lifted_problem``): eight words in a row, a
   whole verse, or an answer of six words or more that stands whole in
   it. Such a question is dropped; when too few are left the writer is
   asked once more with the words named.

To spread the questions, code cuts the range into equal parts
(``range_parts``), as many as the most questions a page shows, and
Prompt 9 is asked to take one or two from each part that offers a
question of a kind that may be asked. Four more questions are asked for
than the page shows (``question_count``): the checks are strict, and a
spare question costs a fraction of a cent. When more than enough pass,
the ones kept are evenly spaced (``thin_out``).

With three or more sound questions the quiz is kept. With fewer, the whole
quiz is asked for once more with the reasons, and the reply that left more
sound questions is used. With fewer than three after that, the primer is
saved without a quiz: the part is optional, and never fails a night.

The stored part is a list of ``{"id", "question", "options", "answer",
"from_key", "to_key", "explain"}``: keys, a number, and the model's own
English. No verse text is stored.
"""

from __future__ import annotations

import hashlib
import re

from ..providers.types import LLM, LLMError
from ..quran_meta import QuranMeta, get_meta
from ..translations import plain_text
from . import checks, prompts, wording
from .quoting import Report
from .spelling import plain_latin

STAGE = "quiz"
CHECK_STAGE = "quiz_check"

#: A range shorter than this gets no quiz: there is too little to ask about.
MIN_VERSES = 6

#: How many more questions Prompt 9 is asked for than the page shows.
SPARE_QUESTIONS = 4


def most_questions(verses: int) -> int:
    """The most questions a range of this many verses is shown (the contract allows 3 to 5)."""
    if verses >= 30:
        return 5
    return 4 if verses >= 12 else 3


def question_count(verses: int) -> int:
    """How many questions Prompt 9 is asked for: four more than the most that are shown.

    The code checks and the second pass are strict on purpose and refuse
    about half of what is written; a second request costs far more than a
    few spare questions. A short range is not asked for more questions
    than half its verses.
    """
    most = most_questions(verses)
    return min(most + SPARE_QUESTIONS, max(most, verses // 2))


def range_parts(from_key: str, to_key: str, count: int, meta: QuranMeta) -> list[tuple[str, str]]:
    """The range cut into ``count`` runs of verses, as equal as they can be, in order."""
    keys = meta.keys(from_key, to_key)
    count = max(1, min(count, len(keys)))
    size, extra = divmod(len(keys), count)
    parts, start = [], 0
    for number in range(count):
        end = start + size + (1 if number < extra else 0)
        parts.append((keys[start], keys[end - 1]))
        start = end
    return parts


def thin_out(questions: list[dict], most: int) -> list[dict]:
    """At most ``most`` of the questions, evenly spaced, keeping the first and the last.

    More are asked for than are shown. When more than enough are sound, the
    ones kept still reach from the beginning of the range to its end.
    """
    count = len(questions)
    if count <= most:
        return list(questions)
    if most < 2:
        return list(questions[:most])
    return [questions[round(place * (count - 1) / (most - 1))] for place in range(most)]


def quiz_id(from_key: str, to_key: str, question: str) -> str:
    """A question's id: ``quiz-<surah>-<ayah>-<8 hex>``.

    It names the first verse the question cites and ends with a short hash
    of the cited verses and the question's English words (spacing and
    letter case aside), so the same question always has the same id, in
    every language, wherever its options stand.
    """
    words = " ".join(question.split()).casefold()
    digest = hashlib.sha1(f"quiz|{from_key}|{to_key}|{words}".encode("utf-8")).hexdigest()[:8]
    return f"quiz-{from_key.replace(':', '-')}-{digest}"


def _place(question: dict, place: int) -> None:
    """Move a question's right option to ``place`` (1 to 3); the wrong ones keep their order."""
    options = list(question["options"])
    right = options.pop(question["answer"] - 1)
    options.insert(place - 1, right)
    question["options"], question["answer"] = options, place


def place_answers(questions: list[dict]) -> None:
    """Put each right option where its question's id says, in place.

    A model favours some places for the right answer. The place is taken
    from a hash of the question's id instead: stable for the same question,
    and unrelated to what the question says.
    """
    for question in questions:
        seed = int(hashlib.sha1(question["id"].encode("utf-8")).hexdigest(), 16)
        _place(question, seed % checks.QUIZ_OPTIONS + 1)


def spread_answers(questions: list[dict]) -> None:
    """Make sure the right answers are not all in the same place, in place.

    Rare, since each place comes from its own hash; when it happens the
    second question's right option moves one place on.
    """
    if len(questions) > 1 and len({question["answer"] for question in questions}) == 1:
        _place(questions[1], questions[1]["answer"] % checks.QUIZ_OPTIONS + 1)


def _clean(text) -> str:
    return plain_latin(" ".join(text.split())) if isinstance(text, str) else ""


def settle_question(raw, meta: QuranMeta):
    """One item of a Prompt 9 reply as a question in the stored shape, the right option first.

    Plain keys, spelling and spacing. ``wrong_from`` (the verse each wrong
    option is taken from, in their order) rides along for
    ``wrong_from_problems`` and is not stored.
    """
    if not isinstance(raw, dict):
        return raw
    question: dict = {}
    for name in ("from_key", "to_key"):
        key = raw.get(name)
        question[name] = meta.normalize(key) if isinstance(key, str) and meta.is_valid(key) else key
    for name in ("question", "explain"):
        question[name] = _clean(raw.get(name))
    wrong = raw.get("wrong") if isinstance(raw.get("wrong"), list) else []
    wrong = [item if isinstance(item, dict) else {} for item in wrong]
    question["options"] = [_clean(raw.get("right"))] + [_clean(item.get("option")) for item in wrong]
    question["answer"] = 1
    question["wrong_from"] = [
        meta.normalize(key) if isinstance(key, str) and meta.is_valid(key) else key
        for key in (item.get("verse") for item in wrong)
    ]
    return question


def wrong_from_problems(question: dict, from_key: str, to_key: str, meta: QuranMeta) -> list[str]:
    """What is wrong with the verses a question's wrong options are said to be taken from.

    Each must be a verse of the night's range: a wrong option names
    something the passage tells, and is never made up. (Whether the verse
    does tell it is for Prompt 10.)
    """
    problems: list[str] = []
    for place, key in enumerate(question.get("wrong_from") or [], start=1):
        bad = checks.key_problem(key, from_key, to_key, meta)
        if bad:
            problems.append(f"wrong answer {place} is not taken from a verse of the range ({bad})")
    return problems


def wording_problems(
    question: dict,
    names: wording.Names | None = None,
    cited: str | None = None,
    translation: wording.Translation | None = None,
) -> list[str]:
    """What the words of a question, as settled (the right option first), show to be wrong with it.

    Code's own reading, the same every time (``wording.py``): a wrong
    answer that would put a word of harm or fault beside a revered name; a
    wrong answer that is Allah or the Prophet; the vocabulary of a ruling
    in the question or its right answer; another faith's people, the
    hypocrites or the disbelievers named anywhere; when ``cited`` holds
    the translation of the question's verses, a word in the question or
    its right answer that those verses hold only in the translator's
    brackets; when ``names`` holds the names the translation of the
    range uses, a name that is not one of them; and, when ``translation``
    holds the range's stored translation ready to compare, a question, an
    answer or an explanation that repeats it word for word.
    """
    problems: list[str] = []
    asked = question.get("question") or ""
    options = [option for option in question.get("options") or [] if isinstance(option, str)]
    for option in options[1:]:
        for bad in (wording.lays_on_revered(asked, option), wording.names_as_wrong(option)):
            if bad and bad not in problems:
                problems.append(bad)
    word = wording.ruling_words(asked, *options[:1])
    if word:
        problems.append(f"it uses the words of a ruling ({word!r}); no question is asked about a ruling")
    named = wording.other_faith_named(asked, *options)
    if named:
        problems.append(
            f"it names another faith's people or those the passage blames ({named!r}); "
            "no question is asked about them"
        )
    if cited:
        added = wording.translator_words(cited, asked, *options[:1])
        if added:
            problems.append(
                f"it rests on a word the translator added in brackets ({added!r}); "
                "ask only about the verse's own words"
            )
    if translation is not None:
        lines = [(asked, False), (question.get("explain") or "", False)] + [(option, True) for option in options]
        for text, is_option in lines:
            lifted = wording.lifted_problem(text, translation, option=is_option)
            if lifted:
                problems.append(lifted)
                break
    if names is not None:
        foreign: list[str] = []
        for text in (asked, *options, question.get("explain") or ""):
            foreign += [name for name in wording.names_not_in(text, names) if name not in foreign]
        if foreign:
            problems.append(
                "it uses a name that the translation of this range does not use ("
                + ", ".join(foreign) + "); call things what the translation calls them"
            )
    return problems


def sound_questions(
    reply,
    from_key: str,
    to_key: str,
    meta: QuranMeta,
    names: wording.Names | None = None,
    translations: dict[str, str] | None = None,
) -> tuple[list[dict], list[str], dict[str, list[str]]]:
    """The questions of a reply that pass the code checks, and what was wrong with the rest.

    Returned in recitation order, each with its id and with its right
    option placed by code. Two of them may still share a verse or an
    answer: which of the two is kept is decided after the second pass
    (``distinct_questions``). The third value maps each kept question's id
    to the verses its wrong options are said to be taken from, for Prompt
    10; they are not part of a stored question.

    ``names`` holds the names the translation of the range uses, and
    ``translations`` the named translation by verse key; with them the
    words of each question are read too (``wording_problems``).
    """
    raw = reply.get("questions") if isinstance(reply, dict) else None
    if not isinstance(raw, list) or not raw:
        return [], ["the reply holds no questions"], {}
    problems: list[str] = []
    sound: list[dict] = []
    stored = None
    if translations:
        stored = wording.Translation(
            [plain_text(translations.get(key, "")) for key in meta.keys(from_key, to_key)]
        )
    for number, item in enumerate(raw, start=1):
        question = settle_question(item, meta)
        bad = checks.question_problems(question, from_key, to_key, language="en", meta=meta)
        if isinstance(question, dict):
            bad = bad + wrong_from_problems(question, from_key, to_key, meta)
            if not bad:
                cited = cited_lines(question, translations, meta) if translations else None
                bad = wording_problems(question, names, cited, stored)
        if bad:
            where = f" (on {question.get('from_key')})" if isinstance(question, dict) else ""
            problems.append(f"question {number}{where}: " + "; ".join(bad))
            continue
        sound.append(question)

    sound.sort(key=lambda question: (meta.index(question["from_key"]), meta.index(question["to_key"])))
    kept: list[dict] = []
    wrong_from: dict[str, list[str]] = {}
    for question in sound:
        made = {
            "id": quiz_id(question["from_key"], question["to_key"], question["question"]),
            "question": question["question"],
            "options": list(question["options"]),
            "answer": question["answer"],
            "from_key": question["from_key"],
            "to_key": question["to_key"],
            "explain": question["explain"],
        }
        if made["id"] in wrong_from:
            problems.append(f"the question on {question['from_key']} is written twice")
            continue
        kept.append(made)
        wrong_from[made["id"]] = list(question["wrong_from"])
    place_answers(kept)
    return kept, problems, wrong_from


def distinct_questions(questions: list[dict], meta: QuranMeta) -> tuple[list[dict], list[str]]:
    """The questions with no verse and no answer used twice, and a line for each one left out.

    Of two questions that share a verse, or that offer the same answer,
    the later one is left out. This is done after the second pass, among
    the questions that passed it: done before, it left out sound
    questions in favour of one that the second pass then refused (seen on
    10 Dec 2026: three questions of night 6 lost to one that was refused,
    and no quiz that night).
    """
    kept: list[dict] = []
    problems: list[str] = []
    used: dict[str, str] = {}  # an option as it is compared -> the first verse of its question
    for question in questions:
        if kept and meta.index(question["from_key"]) <= meta.index(kept[-1]["to_key"]):
            problems.append(
                f"the question on {question['from_key']} shares a verse with the one on "
                f"{kept[-1]['from_key']}; every question must be on a different verse or run"
            )
            continue
        plain = [checks.same_option(option) for option in question["options"]]
        repeated = next((used[option] for option in plain if option in used), None)
        if repeated:
            problems.append(
                f"the question on {question['from_key']} repeats an answer of the one on {repeated}; "
                "no answer may be used in two questions"
            )
            continue
        used.update({option: question["from_key"] for option in plain})
        kept.append(question)
    return kept, problems


def _lines(keys: list[str], translations: dict[str, str]) -> str:
    """Verses as Prompt 10 reads them: ``key|text``, footnotes removed."""
    return "\n".join(
        f"{key}|{' '.join(plain_text(translations.get(key, '')).split())}" for key in keys
    )


def cited_lines(question: dict, translations: dict[str, str], meta: QuranMeta) -> str:
    """The verses a question cites, as Prompt 10 reads them."""
    return _lines(meta.keys(question["from_key"], question["to_key"]), translations)


def check_blind(
    llm: LLM,
    questions: list[dict],
    *,
    translations: dict[str, str],
    translation_name: str,
    label: str,
    wrong_from: dict[str, list[str]] | None = None,
    meta: QuranMeta | None = None,
    reading: str = "",
    night: tuple[str, str] | None = None,
) -> tuple[list[dict], list[str]]:
    """Prompt 10: have every question judged from its verses alone, not knowing the answer.

    ``night`` is the range being read tonight. With it the English pass is
    given the whole night's translation, once, and names for each option
    the verses of the night that say it (see ``_verdict``).

    ``translations`` maps verse keys to the named translation the page will
    show beside the answer. Returns the questions that passed and, for each
    one that did not, a line saying why. If the pass itself cannot be used,
    no question passes: an unchecked quiz is not shown.

    For the English quiz ``wrong_from`` maps a question's id to the verses
    its wrong options are said to be taken from. They are shown too, in
    recitation order, and the pass labels every option (see
    ``_verdict``). A translated quiz is given without them and is only
    answered: its questions have been through the labelling in English.
    The English quiz is answered in that way too, from each other named
    translation of its verses (``reading`` then names the translation in
    the lines that say why a question failed).
    """
    meta = meta or get_meta()
    if not questions:
        return [], []
    missing = [
        question["from_key"] for question in questions
        if any(not (translations.get(key) or "").strip()
               for key in meta.keys(question["from_key"], question["to_key"]))
    ]
    if missing:
        return [], [f"the translation of the verses cited from {missing[0]} is not stored"]
    others = None
    if wrong_from is not None:
        others = []
        for q in questions:
            cited = set(meta.keys(q["from_key"], q["to_key"]))
            elsewhere = sorted(set(wrong_from.get(q["id"]) or []) - cited, key=meta.index)
            others.append(_lines(elsewhere, translations) if elsewhere else "(none)")
    whole = _lines(meta.keys(*night), translations) if night and others is not None else ""
    prompt = prompts.quiz_check_prompt(
        translation_name, questions, [cited_lines(q, translations, meta) for q in questions], others, whole
    )
    schema = prompts.QUIZ_CHECK_SCHEMA if others is not None else prompts.QUIZ_CHECK_TRANSLATED_SCHEMA
    try:
        reply = llm.call_json(
            stage=CHECK_STAGE, prompt=prompt, schema=schema,
            system=prompts.SYSTEM, max_tokens=6000 if others is not None else 3000, label=label,
        )
    except LLMError as exc:
        return [], [f"the second pass could not be used ({exc})"]
    verdicts = reply.get("checks") if isinstance(reply, dict) else None
    numbers = [v.get("question") for v in verdicts] if isinstance(verdicts, list) else None
    if numbers != list(range(1, len(questions) + 1)):
        return [], ["the second pass did not answer every question once, in order"]

    passed: list[dict] = []
    problems: list[str] = []
    for question, verdict in zip(questions, verdicts):
        bad = (
            _verdict(question, verdict, night, meta) if others is not None
            else _answer(question, verdict.get("answer"))
        )
        if bad:
            problems.append(f"the question on {question['from_key']}{reading}: {bad}")
        else:
            passed.append(question)
    return passed, problems


def _all_stored(questions: list[dict], translations: dict[str, str], meta: QuranMeta) -> bool:
    """Whether a translation holds every verse these questions cite."""
    return all(
        (translations.get(key) or "").strip()
        for question in questions
        for key in meta.keys(question["from_key"], question["to_key"])
    )


_NOT_SETTLED = (
    "a second reader, given only its verses, could not settle it "
    "(no option clearly right, more than one possible, or something from outside needed)"
)
_ANOTHER = "a second reader, given only its verses, chose another option than the right one"


def _answer(question: dict, chosen) -> str | None:
    """Why a question fails on the option the second pass chose (0 for none), or None."""
    if chosen == 0:
        return _NOT_SETTLED
    return None if chosen == question["answer"] else _ANOTHER


def _keys_named(text, night: tuple[str, str] | None, meta: QuranMeta | None) -> list[str]:
    """The verse keys of tonight's range that the second pass copied out for an option."""
    found = re.findall(r"\d{1,3}:\d{1,3}", text if isinstance(text, str) else "")
    if night is None or meta is None:
        return found
    return [key for key in found if checks.key_problem(key, night[0], night[1], meta) is None]


def _verdict(
    question: dict, verdict: dict, night: tuple[str, str] | None = None, meta: QuranMeta | None = None
) -> str | None:
    """Why the English second pass refuses a question, or None when it passes.

    It passes when the pass finds nothing in the question's own wording
    that its verses do not say; calls it one of the six kinds that may be
    asked (``prompts.QUIZ_KINDS``: not a ruling, not blame or punishment,
    not a creed, not someone's words, not a small detail); exactly one
    option is labelled as shown right by the question's own verses, and
    that is the stored answer; and each of the other two is labelled
    plainly "wrong". Any other label on a wrong option refuses the
    question: a harm or a fault said of a revered one, a creed the passage
    rejects, something a reader who knows the Quran could defend, or
    something no verse given tells.

    Whatever its label, a wrong option also refuses the question when the
    pass copied out for it the key of a verse of tonight's reading that
    says it of the question's subject ("tonight"), or wrote a case for it
    from elsewhere in the Quran ("defence"). The label is a judgement; a
    copied key is a finding, and code decides from the finding.
    """
    options = verdict.get("options")
    if (
        not isinstance(options, list)
        or len(options) != len(question["options"])
        or any(not isinstance(option, dict) for option in options)
    ):
        return "the second pass did not label its three options"
    labels = [option.get("label") for option in options]
    outside = verdict.get("outside")
    if not isinstance(outside, str) or outside.strip():
        return prompts.QUIZ_OUTSIDE
    kind = verdict.get("kind")
    if kind not in prompts.QUIZ_KINDS:
        return prompts.QUIZ_REFUSED_KINDS.get(kind, "the second pass could not say what kind of question it is")
    own = [place for place, label in enumerate(labels, start=1) if label == "right"]
    if len(own) != 1:
        return _NOT_SETTLED
    if own[0] != question["answer"]:
        return _ANOTHER
    for label in labels:
        if label not in ("right", "wrong"):
            return prompts.QUIZ_REFUSED_LABELS.get(label, "a wrong option was not labelled as plainly wrong")
    for place, option in enumerate(options, start=1):
        if place == question["answer"]:
            continue
        said = _keys_named(option.get("tonight"), night, meta)
        if said:
            return f"{prompts.QUIZ_SAID_TONIGHT} ({', '.join(said[:3])})"
        if isinstance(option.get("defence"), str) and option["defence"].strip():
            return prompts.QUIZ_DEFENDED
    return None


def together_questions(first: list[dict], second: list[dict], meta: QuranMeta) -> list[dict]:
    """The questions of two replies that passed every check, as one list in recitation order.

    Those of ``first`` are all kept. One of ``second`` is added when it
    shares no verse with a question already kept and repeats none of
    their answers, the two rules a single reply is held to.
    """
    kept = list(first)
    for question in second:
        low, high = meta.index(question["from_key"]), meta.index(question["to_key"])
        overlaps = any(
            meta.index(other["from_key"]) <= high and low <= meta.index(other["to_key"]) for other in kept
        )
        used = {checks.same_option(option) for other in kept for option in other["options"]}
        if overlaps or any(checks.same_option(option) in used for option in question["options"]):
            continue
        kept.append(question)
    return sorted(kept, key=lambda question: meta.index(question["from_key"]))


def thirds_missed(questions: list[dict], from_key: str, to_key: str, meta: QuranMeta) -> list[str]:
    """Which thirds of the range ("first", "middle", "last") no question falls in."""
    start, verses = meta.index(from_key), meta.count(from_key, to_key)
    held = {min(2, (meta.index(q["from_key"]) - start) * 3 // verses) for q in questions}
    return [name for place, name in enumerate(("first", "middle", "last")) if place not in held]


def make_quiz(
    llm: LLM,
    *,
    from_key: str,
    to_key: str,
    translation_name: str,
    lines: str,
    translations: dict[str, str],
    label: str,
    report: Report,
    meta: QuranMeta | None = None,
    other_translations: list[tuple[str, dict[str, str]]] | None = None,
) -> list[dict] | None:
    """Ask for the quiz, check it by code and by a blind second pass, ask once more if needed.

    ``other_translations`` holds, for each other language the app shows,
    the name of its translation and that translation's text by verse key.
    A question that passed is answered once more from each of them, so an
    answer that turns on one translator's wording is not kept.

    Returns the questions, or None when the range is too short or fewer
    than three questions passed (each with a line in the report).
    """
    meta = meta or get_meta()
    verses = meta.count(from_key, to_key)
    if verses < MIN_VERSES:
        report.note(STAGE, f"no quiz: the range has {verses} verses, fewer than {MIN_VERSES}")
        return None
    most = most_questions(verses)
    parts = range_parts(from_key, to_key, most, meta)
    base = prompts.quiz_prompt(
        from_key, to_key, translation_name, lines, parts=parts, question_count=question_count(verses)
    )
    least = checks.QUIZ_QUESTIONS[0]
    names = wording.Names(lines)

    tries: list[tuple[list[dict], list[str]]] = []  # what passed, and what was wrong with the rest
    problems: list[str] = []
    for attempt in (1, 2):
        prompt = base if attempt == 1 else prompts.with_retry_note(base, problems)
        try:
            reply = llm.call_json(
                stage=STAGE, prompt=prompt, schema=prompts.QUIZ_SCHEMA,
                system=prompts.SYSTEM, max_tokens=6000, label=label,
            )
        except LLMError as exc:
            report.note(STAGE, f"the quiz could not be written ({exc})")
            break
        sound, problems, wrong_from = sound_questions(reply, from_key, to_key, meta, names, translations)
        passed: list[dict] = []
        if sound:
            # Even when too few are left for a quiz: a question that passes
            # here may make one together with those of the second reply.
            passed, refused = check_blind(
                llm, sound, translations=translations, translation_name=translation_name,
                label=label, wrong_from=wrong_from, meta=meta, night=(from_key, to_key),
            )
            problems = problems + refused
            for name, texts in other_translations or []:
                if not passed:
                    break
                if not _all_stored(passed, texts, meta):
                    if attempt == 1:
                        report.note(
                            STAGE,
                            f"the questions were not read beside the {name} translation: "
                            "it is not stored for every verse they cite",
                        )
                    continue
                passed, refused = check_blind(
                    llm, passed, translations=texts, translation_name=name, label=label,
                    meta=meta, reading=f", read beside the {name} translation",
                )
                problems = problems + refused
            passed, alike = distinct_questions(passed, meta)
            problems = problems + alike
        if len(passed) < least:
            problems = problems + [
                f"only {len(passed)} question(s) passed every check; at least {least} are needed"
            ]
        tries.append((passed, problems))
        if problems:
            report.failed(STAGE, "quiz", problems, attempt)
        if len(passed) >= least:
            break

    if not tries:
        return None
    # The reply that left more sound questions; the later one when they are level.
    chosen = max(range(len(tries)), key=lambda number: (len(tries[number][0]), number))
    questions, left_out = tries[chosen]
    if len(tries) == 2 and chosen == 0:
        report.note(STAGE, "the first reply left more sound questions than the second, and was used")
    if len(tries) == 2 and len(questions) < least:
        # Neither reply alone left enough. Every question that passed, in
        # either reply, passed every check by itself: taken together they
        # may make a quiz, where each alone made none.
        together = together_questions(tries[chosen][0], tries[1 - chosen][0], meta)
        if len(together) >= least:
            questions = together
            report.note(STAGE, "neither reply alone left enough sound questions; those of both were put together")
    if len(questions) < least:
        report.drop(
            STAGE, "quiz",
            f"{len(questions)} question(s) passed every check after a second try; "
            f"at least {least} are needed",
        )
        return None
    for line in left_out:
        if not line.startswith("only "):
            report.drop(STAGE, "a question", line)
    questions = thin_out(questions, most)
    spread_answers(questions)
    missed = thirds_missed(questions, from_key, to_key, meta)
    if missed:
        report.note(STAGE, f"no question falls in the {' or the '.join(missed)} third of the range")
    return questions
