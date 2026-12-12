"""Questions on the verses a reader has just recited, built with Qaf.

Qasim, 12 Dec 2026: "send a request to the Qaf API after we confirm a range
that was recited and have it come up with questions regarding the
surah/ayat that were recited". The Recite page (``app/recite.py``) sends the
verses Tilawa heard; this module writes the questions.

How, reusing the night quiz's rules (``quiz.py``) rather than new ones:

1. The recited verses (one surah, at most ``MAX_RECITED`` verses) are the
   verses the questions may be about. When fewer than ``AT_LEAST`` were
   recited, the verses around them (same surah) are taken in, up to that
   many, so the wrong answers can come from neighbouring verses as the
   night quiz's do, and a few short verses still give something to ask
   about. Real runs on 12 Dec 2026: three short verses of Ya-Sin, and the
   six around them, gave nothing that passed the night quiz's checks
   (twice, 18 cents); the 27 verses 36:1 to 36:27 gave three questions
   (9 cents). The page says when the verses were widened.
2. One Qaf search, in the pinned commentaries (``data/sources.json``), for
   the recited verses' own Arabic. The passages found go to the writer as
   data, with one instruction: use them to choose WHAT to ask (the points
   the commentators explain), never as the source of an answer. Every
   answer must still be shown by the named translation of the cited
   verses, because that is what the page shows beside it and what the
   blind second pass checks it against.
3. The writer's request is Prompt 9 exactly as the night quiz sends it,
   followed by ``RECITAL_NOTE``. The reply goes through the night quiz's
   code checks (``quiz.sound_questions``), its blind second pass
   (Prompt 10, ``quiz.check_blind``), the second pass again beside each
   other language's named translation, and ``quiz.distinct_questions``.
   Code then keeps only questions whose verses lie inside what was
   recited.
4. Qaf is never asked again for the same verses within a day (its answers
   are cached on disk), and a set of questions is kept in the
   ``recital_quiz`` table, so the same verses recited again cost nothing.

The result is ``{"questions": [...], "sources": [...]}``: the questions in
the night quiz's stored shape (keys, numbers and the model's own English),
and for each passage the questions drew on, its citation and its address on
Qaf. No Quran text and no book text is stored.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Verse, VerseTranslation
from ..providers.types import LLM, LLMError, QafBudgetReached, QafPassage
from ..quran_meta import QuranMeta, get_meta
from ..sources import Sources, get_sources
from . import outline, prompts, quiz, wording
from .quoting import Report, SearchBudget

STAGE = "recital_quiz"
#: Raise when RECITAL_NOTE, the search or the rules of this module change: a
#: stored set made under an older number is not shown again.
VERSION = 1

#: The most verses one set of questions may be about. Tilawa's passages are
#: within one surah; a long stretch is cut to its first verses.
MAX_RECITED = 40
#: The fewest verses a set of questions is written on: a shorter recital is
#: widened to its neighbours in the same surah (``context_range``).
AT_LEAST = 12
#: How many commentary passages the writer reads, and how much of each.
SEARCH_LIMIT = 6
PASSAGES_SHOWN = 4
PASSAGE_CHARS = 1500
SEARCH_FEATURE = "recital"

RECITAL_NOTE = """\

This time the reader has just recited the verses from {recited_from}
to {recited_to}. Ask only about those verses: every
"from_key" and "to_key" lies from {recited_from} to {recited_to}.
Any other verses above are there for the wrong answers only.{widened}

Below are passages from the classical commentaries on these verses,
in Arabic, found on Qaf. Use them only to choose what to ask: prefer
the points of the recited verses that the commentators explain or
dwell on. Each answer must still be shown by the translation of the
verses it cites. Never take a fact, a name, a story, a reason or a
reading from the commentaries, and never quote or translate them.
{passages}"""


class NotEnoughVerses(ValueError):
    """The recited range is not one this module can ask about."""


#: Added to RECITAL_NOTE when a short recital is widened to its neighbours.
WIDENED_NOTE = """ The reader
recited only {spoken_from} to {spoken_to}; the verses beside them are
included so that there is enough to ask about. Prefer the recited ones."""


@dataclass
class RecitalQuestions:
    questions: list[dict]
    sources: list[dict]
    report: Report = field(default_factory=Report)
    context: tuple[str, str] = ("", "")
    #: The verses the questions may be about: the recited ones, or, for a
    #: short recital, those and the verses around them (``context``).
    asked: tuple[str, str] = ("", "")


def recited_range(from_key: str, to_key: str, meta: QuranMeta | None = None) -> tuple[str, str]:
    """The recited range as this module takes it: valid keys, one surah, at most MAX_RECITED verses."""
    meta = meta or get_meta()
    if not (meta.is_valid(from_key) and meta.is_valid(to_key)):
        raise NotEnoughVerses("not a verse key")
    from_key, to_key = meta.normalize(from_key), meta.normalize(to_key)
    if meta.index(to_key) < meta.index(from_key):
        from_key, to_key = to_key, from_key
    if meta.parse(from_key)[0] != meta.parse(to_key)[0]:
        raise NotEnoughVerses("the verses are not in one surah")
    if meta.count(from_key, to_key) > MAX_RECITED:
        to_key = meta.keys(from_key, to_key)[MAX_RECITED - 1]
    return from_key, to_key


def context_range(from_key: str, to_key: str, meta: QuranMeta | None = None) -> tuple[str, str]:
    """The recited verses, widened inside their surah to at least ``AT_LEAST`` verses.

    The night quiz takes each wrong answer from another verse of the range,
    and its checks refuse much of what is written about a few short verses.
    So the verses on either side are added, alternately after and before,
    while the surah has them.
    """
    meta = meta or get_meta()
    while meta.count(from_key, to_key) < AT_LEAST:
        surah = meta.parse(from_key)[0]
        after, before = meta.next_key(to_key), meta.prev_key(from_key)
        grew = False
        if after and meta.parse(after)[0] == surah:
            to_key, grew = after, True
        if meta.count(from_key, to_key) < AT_LEAST and before and meta.parse(before)[0] == surah:
            from_key, grew = before, True
        if not grew:
            break
    return from_key, to_key


def _translations(session: Session, keys: list[str], translation_id: int) -> dict[str, str]:
    rows = session.execute(
        select(VerseTranslation.verse_key, VerseTranslation.text).where(
            VerseTranslation.translation_id == translation_id,
            VerseTranslation.verse_key.in_(keys),
        )
    ).all()
    return {key: text for key, text in rows}


def search_query(session: Session, from_key: str, to_key: str, meta: QuranMeta) -> str:
    """The recited verses' own Arabic, as stored (the simple script first: it is what the books' text matches best)."""
    keys = meta.keys(from_key, to_key)
    rows = {v.verse_key: v for v in session.scalars(select(Verse).where(Verse.verse_key.in_(keys)))}
    words = [(rows[k].text_simple or rows[k].text_uthmani) for k in keys if k in rows]
    return " ".join(w for w in words if w)[:600]


def find_passages(
    session: Session, budget: SearchBudget, from_key: str, to_key: str, sources: Sources, meta: QuranMeta
) -> list[QafPassage]:
    """At most PASSAGES_SHOWN commentary passages on the recited verses, from the pinned books."""
    book_ids = [a.book_id for a in sources.tafsir_authors if a.book_id]
    query = search_query(session, from_key, to_key, meta)
    if not book_ids or not query:
        return []
    found = budget.search(
        SEARCH_FEATURE, query, book_ids=book_ids, genres=[sources.tafsir_genre], limit=SEARCH_LIMIT
    )
    # Each pinned book in turn, so one book does not fill every place.
    by_book: dict[str, list[QafPassage]] = {}
    for passage in found:
        by_book.setdefault(str(passage.book_id), []).append(passage)
    picked: list[QafPassage] = []
    while len(picked) < PASSAGES_SHOWN and any(by_book.values()):
        for book in list(by_book):
            if by_book[book] and len(picked) < PASSAGES_SHOWN:
                picked.append(by_book[book].pop(0))
    return picked


def passages_block(passages: list[QafPassage]) -> str:
    """The passages for the prompt, numbered, each cut to PASSAGE_CHARS, inside a data block."""
    if not passages:
        return "(No commentary passage was found this time: choose from the verses alone.)"
    lines = []
    for number, passage in enumerate(passages, start=1):
        text = " ".join(str(passage.text or "").split())
        if len(text) > PASSAGE_CHARS:
            text = text[:PASSAGE_CHARS].rsplit(" ", 1)[0] + " …"
        name = passage.book_title or passage.book_title_ar or "a commentary"
        lines.append(f"[{number}] ({name}) {text}")
    return prompts.data_block("passages", "\n".join(lines))


def source_of(passage: QafPassage) -> dict:
    """What the page shows for a passage the questions drew on: names and addresses, no book text."""
    return {
        "passage_id": passage.id,
        "book": passage.book_title,
        "book_ar": passage.book_title_ar,
        "author": passage.author_name,
        "author_ar": passage.author_name_ar,
        "title_en": passage.title_en,
        "title_ar": passage.title_ar,
        "url": passage.url,
    }


def recital_prompt(
    *,
    context: tuple[str, str],
    recited: tuple[str, str],
    translation_name: str,
    lines: str,
    passages: list[QafPassage],
    meta: QuranMeta,
    spoken: tuple[str, str] | None = None,
) -> str:
    """Prompt 9 for the context range, its parts cut from the verses asked about, then RECITAL_NOTE.

    ``recited`` is the range the questions may be about; ``spoken``, when it
    differs, the shorter range the reader actually recited.
    """
    most = quiz.most_questions(meta.count(*recited))
    parts = quiz.range_parts(recited[0], recited[1], most, meta)
    count = min(most + quiz.SPARE_QUESTIONS, max(most, meta.count(*context) // 2))
    base = prompts.quiz_prompt(
        context[0], context[1], translation_name, lines, parts=parts, question_count=count
    )
    widened = ""
    if spoken and tuple(spoken) != tuple(recited):
        widened = prompts.fill(WIDENED_NOTE, spoken_from=spoken[0], spoken_to=spoken[1])
    return base + prompts.fill(
        RECITAL_NOTE,
        recited_from=recited[0],
        recited_to=recited[1],
        widened=widened,
        passages=passages_block(passages),
    )


def inside(question: dict, recited: tuple[str, str], meta: QuranMeta) -> bool:
    return meta.in_range(question["from_key"], *recited) and meta.in_range(question["to_key"], *recited)


def make_recital_questions(
    session: Session,
    llm: LLM,
    qaf,
    from_key: str,
    to_key: str,
    *,
    sources: Sources | None = None,
    meta: QuranMeta | None = None,
    label: str = "",
) -> RecitalQuestions:
    """Questions in English on the recited verses, or an empty list when none passed every check.

    Raises NotEnoughVerses for a range it cannot take, and LLMError when the
    model cannot be reached at all. A spent Qaf budget is not an error: the
    questions are then written from the verses alone.
    """
    meta = meta or get_meta()
    sources = sources or get_sources()
    recited = recited_range(from_key, to_key, meta)
    context = context_range(*recited, meta)
    asked = recited if meta.count(*recited) >= AT_LEAST else context
    report = Report()
    label = label or f"recital {recited[0]}-{recited[1]}"

    english = sources.translations.get("en")
    if english is None or not english.id:
        raise NotEnoughVerses("no English translation is named in data/sources.json")
    keys = meta.keys(*context)
    translations = _translations(session, keys, english.id)
    if any(not (translations.get(k) or "").strip() for k in keys):
        raise NotEnoughVerses("the translation of these verses is not stored")
    lines = outline.verse_lines(keys, translations)

    passages: list[QafPassage] = []
    if qaf is not None:
        budget = SearchBudget(qaf, report, limits={SEARCH_FEATURE: 1}, label=label)
        try:
            passages = find_passages(session, budget, *recited, sources, meta)
        except QafBudgetReached:
            report.note(STAGE, "the weekly Qaf budget is spent: the questions were written from the verses alone")
        except Exception as exc:  # noqa: BLE001 - Qaf failing must not stop the questions
            report.note(STAGE, f"Qaf could not be searched ({type(exc).__name__})")

    others = []
    for language in sorted(sources.translations):
        other = sources.verse_translation(language)
        if language == "en" or other is None:
            continue
        others.append((other.name, _translations(session, keys, other.id)))

    base = recital_prompt(
        context=context, recited=asked, translation_name=english.name,
        lines=lines, passages=passages, meta=meta, spoken=recited,
    )
    names = wording.Names(lines)
    most = quiz.most_questions(meta.count(*asked))
    best: list[dict] = []
    problems: list[str] = []
    for attempt in (1, 2):
        prompt = base if attempt == 1 else prompts.with_retry_note(base, problems)
        reply = llm.call_json(
            stage=STAGE, prompt=prompt, schema=prompts.QUIZ_SCHEMA,
            system=prompts.SYSTEM, max_tokens=6000, label=label,
        )
        sound, problems, wrong_from = quiz.sound_questions(reply, *context, meta, names, translations)
        outside = [q for q in sound if not inside(q, asked, meta)]
        sound = [q for q in sound if inside(q, asked, meta)]
        problems += [f"the question on {q['from_key']} is outside the recited verses" for q in outside]
        passed: list[dict] = []
        if sound:
            passed, refused = quiz.check_blind(
                llm, sound, translations=translations, translation_name=english.name,
                label=label, wrong_from=wrong_from, meta=meta, night=context,
            )
            problems += refused
            for name, texts in others:
                if not passed:
                    break
                if not all((texts.get(k) or "").strip() for q in passed for k in meta.keys(q["from_key"], q["to_key"])):
                    continue
                passed, refused = quiz.check_blind(
                    llm, passed, translations=texts, translation_name=name, label=label,
                    meta=meta, reading=f", read beside the {name} translation",
                )
                problems += refused
            passed, alike = quiz.distinct_questions(passed, meta)
            problems += alike
        if len(passed) > len(best):
            best = passed
        if problems:
            report.failed(STAGE, "recital questions", problems, attempt)
        if len(best) >= min(2, most):
            break
    best = quiz.thin_out(best, most)
    quiz.spread_answers(best)
    used = passages if best else []
    return RecitalQuestions(best, [source_of(p) for p in used], report, context, asked)


def translate_questions(
    session: Session,
    llm: LLM,
    questions: list[dict],
    language: str,
    *,
    context: tuple[str, str],
    meta: QuranMeta | None = None,
    label: str = "",
) -> list[dict] | None:
    """The English questions in ``language`` (Urdu or Arabic), by the night quiz's own translation request.

    Each question is held to what ``translate.translate_quiz`` holds a
    night's to: the translator returns the question, the three options in
    their stored order and the explanation (Prompt 11's quiz request, sent
    by ``translate._part_texts``); each must pass ``checks.question_problems``
    and ``translate.own_words_problems`` in its language, and is then
    answered blind (Prompt 10) from that language's own text of the cited
    verses (the Urdu translation; on an Arabic page the verses' own Arabic).
    Unlike a night's quiz, one sound question is enough to show. Returns
    None when none passed; the page then shows the English questions,
    marked as English.
    """
    from . import build, checks, translate

    meta = meta or get_meta()
    label = label or f"recital {context[0]}-{context[1]} {language}"
    reading = (
        build.quran_wording(session, *context, meta) if language == "ar"
        else build.range_reading(session, *context, language, meta)
    )
    items = translate.quiz_strings(questions)
    problems: list[str] = []
    kept: list[dict] = []
    for attempt in (1, 2):
        try:
            texts, rejected = translate._part_texts(
                llm, "quiz", translate.QUIZ_STAGE, items, language, problems, label
            )
        except LLMError:
            return None
        if texts is None:
            problems = [rejected]
            continue
        sound, problems = [], []
        for number, question in enumerate(questions, start=1):
            translated = {
                "id": question["id"],
                "question": texts[f"q{number}.question"],
                "options": [texts[f"q{number}.option{place}"] for place in range(1, len(question["options"]) + 1)],
                "answer": question["answer"],
                "from_key": question["from_key"],
                "to_key": question["to_key"],
                "explain": texts[f"q{number}.explain"],
            }
            bad = checks.question_problems(translated, *context, language=language)
            bad += translate.own_words_problems(
                [("its question", translated["question"], False), ("its explain", translated["explain"], False)]
                + [(f"option {place}", option, True) for place, option in enumerate(translated["options"], start=1)],
                language, reading,
            )
            if bad:
                problems.append(f"question {number}: " + "; ".join(bad))
            else:
                sound.append(translated)
        if len(sound) > len(kept):
            kept = sound
        if not problems:
            break
    if not kept:
        return None
    try:
        passed, _refused = quiz.check_blind(
            llm, kept, translations=build.cited_translations(session, kept, language, meta),
            translation_name=build.cited_name(language), label=label,
        )
    except LLMError:
        return None
    return passed or None
