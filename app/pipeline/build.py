"""Building a primer: the eight steps of the build brief's "Core pipeline".

A primer is built once per range in English, translated once per extra
language, and served from the database from then on:

1. Check the cache: a ready primer with this key is returned as it is.
2. Fetch the verses (the stored Quran, with what the Quran API can add).
3. Outline in English (Prompt 1); code checks the themes tile the range.
4. Find the lesson (Prompt 2) from the pinned tafsir books on Qaf.
5. Add the Quran-data extras: du'as (Prompt 5) and new surahs.
6. Add the Qaf extras: go deeper, word of the night, occasions. Each one is
   optional and fails quietly.
6b. Add the two parts written from the translation alone (10 Dec 2026): the
   in-depth summary (Prompt 8) and the quiz (Prompts 9 and 10). Each one is
   optional: a part that fails its checks is left out with a line in the
   report, and never fails the night.
7. Translate (Prompts 3 and 7, and Prompt 11 for the two parts of 6b) into
   each other language.
8. Check and save.

The stored content holds keys, sentence numbers and model-written strings.
It holds no Arabic: the model never supplies Quran text, hadith or tafsir,
and every quotation is sliced by code from the stored passage.

A primer that fails can be built again. The model's replies are cached, and
a reply can be cached and still fail one of the checks here, so a build that
fails has every reply it used forgotten (``replies.py``): the next attempt
asks the model again. Qaf answers always stay cached. See ``build_language``.
The optional parts of step 6b each keep a note of their own replies
(``optional_part``): a part that fails forgets its own replies and no
others, and a failed primer does not forget theirs.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import versions
from ..config import get_settings
from ..models import Chapter, EventLog, Passage, Primer, Verse, VerseTranslation
from ..providers.types import LLM, QafBudgetReached, QafClient
from ..quran_meta import get_meta
from ..sources import Sources, get_sources
from . import checks, deeper, detail, duas, lesson, occasions, outline, quiz, translate, word, wording
from .costs import BUILT_EVENT
from .errors import PipelineError
from .keys import current_primer_key, normal_range, pinned_author_set
from .quoting import PassageStore, Report, SearchBudget, quietly
from .replies import UsedReplies, own_replies
from .spelling import plain_latin

log = logging.getLogger(__name__)

Progress = Callable[[str], None]


def run_label(from_key: str, to_key: str, language: str) -> str:
    """The label every model call of a night carries, so cost_report.py can price it."""
    return f"{from_key}-{to_key}|{language}"


@dataclass
class RangeData:
    """Everything stored about a range that the pipeline reads."""

    from_key: str
    to_key: str
    verses: list[Verse]
    translations: dict[str, str]  # verse key -> the named English translation, as stored
    translation_name: str
    chapters: dict[int, Chapter] = field(default_factory=dict)

    @property
    def keys(self) -> list[str]:
        return [v.verse_key for v in self.verses]

    @property
    def by_key(self) -> dict[str, Verse]:
        return {v.verse_key: v for v in self.verses}


def load_range(
    session: Session, from_key: str, to_key: str, sources: Sources, *, fetch: bool = True
) -> RangeData:
    """Step 2: the range's verses, English translation and surahs.

    With ``fetch`` the Quran store first fills what it can from the Quran
    API (Uthmani text, words, audio, surah details); a failed or missing API
    is not an error. Tests pass ``fetch=False`` and read the tables only.
    """
    meta = get_meta()
    if fetch:
        from .. import quran_store

        try:
            quran_store.ensure_range(session, from_key, to_key)
            session.commit()
        except NotImplementedError:
            session.rollback()

    low, high = meta.index(from_key), meta.index(to_key)
    verses = list(
        session.scalars(select(Verse).where(Verse.idx.between(low, high)).order_by(Verse.idx))
    )
    if len(verses) != high - low + 1:
        raise PipelineError(
            f"the stored Quran has {len(verses)} of the {high - low + 1} verses of "
            f"{from_key} to {to_key}"
        )
    english = sources.translations.get(versions.SOURCE_LANGUAGE)
    if english is None or english.id is None:
        raise PipelineError("no English translation is named in data/sources.json")
    keys = [v.verse_key for v in verses]
    rows = session.execute(
        select(VerseTranslation.verse_key, VerseTranslation.text).where(
            VerseTranslation.translation_id == english.id,
            VerseTranslation.verse_key.in_(keys),
        )
    ).all()
    texts = {key: text for key, text in rows}
    missing = [k for k in keys if not (texts.get(k) or "").strip()]
    if missing:
        raise PipelineError(
            f"{len(missing)} verses of {from_key} to {to_key} have no stored "
            f"{english.name} translation (first: {missing[0]})"
        )
    numbers = sorted({v.chapter for v in verses})
    chapters = {
        c.number: c for c in session.scalars(select(Chapter).where(Chapter.number.in_(numbers)))
    }
    return RangeData(from_key, to_key, verses, texts, english.name, chapters)


def _query_style(sources: Sources, given: str | None) -> str:
    """The lesson's query style: as given, else as data/sources.json says, else the verse alone."""
    style = given or (sources.raw.get("qaf") or {}).get("lesson_query_style") or ""
    return style if style in lesson.QUERY_STYLES else lesson.DEFAULT_QUERY_STYLE


def optional_part(llm: LLM, report: Report, stage: str, item: str, make: Callable[[LLM], object]):
    """Make one optional part of a primer (the in-depth summary, the quiz), or return None.

    ``make`` is given the model through a note of this part's own replies
    (``replies.own_replies``) and returns the checked part, or None when it
    could not be made. Whatever goes wrong inside it is written in the
    report and the primer carries on without the part.

    A part that was not made has its own replies forgotten, so that a later
    build of the same range asks for it afresh instead of being served the
    replies that failed. Nothing else is forgotten: the stages that
    succeeded keep every reply that was paid for.
    """
    own = own_replies(llm)
    part = None
    try:
        part = make(own)
    except Exception as exc:  # noqa: BLE001 - an optional part must never fail the primer
        report.note(stage, f"{item}: skipped after an error ({type(exc).__name__}: {exc})")
    if part is None:
        own.forget()
    return part


def keep_sound_parts(content: dict, report: Report, *, language: str, meta) -> None:
    """Take out of ``content`` an optional part that the last check would refuse.

    The stages check their own parts, so this finds nothing unless a check
    and a stage have come to disagree. If they have, the part is left out
    and listed, and the primer is still saved.
    """
    for name in checks.OPTIONAL_PARTS:
        if content.get(name) is None:
            content.pop(name, None)
            continue
        problems = checks.part_problems(content, (name,), language=language, meta=meta)
        if problems:
            del content[name]
            report.drop(name, name, "left out by the last check: " + "; ".join(problems[:3]))


def build_english(
    session: Session,
    data: RangeData,
    *,
    qaf: QafClient,
    llm: LLM,
    sources: Sources,
    query_style: str | None = None,
    progress: Progress | None = None,
) -> tuple[dict, PassageStore]:
    """Steps 3 to 6 and the final check, in English.

    Returns the content and the passages it quotes (not yet saved). Raises
    PipelineError when there is no usable outline or the final check fails,
    and lets QafBudgetReached through, because that stops all generation.
    """
    meta = get_meta()
    step = progress or (lambda name: None)
    report = Report()
    label = run_label(data.from_key, data.to_key, versions.SOURCE_LANGUAGE)
    lines = outline.verse_lines(data.keys, data.translations)
    verses = data.by_key

    step("outline")
    plan = outline.make_outline(
        llm, from_key=data.from_key, to_key=data.to_key,
        translation_name=data.translation_name, lines=lines, label=label, report=report, meta=meta,
    )
    themes, listen_for = plan["themes"], plan["listen_for"]

    budget = SearchBudget(qaf, report, label=label)
    passages = PassageStore(session, budget, report)
    tafsir_books = [a.book_id for a in sources.tafsir_authors if a.book_id]
    dictionary_book = sources.dictionary_author.book_id if sources.dictionary_author else ""
    occasions_book = sources.occasions_author.book_id if sources.occasions_author else ""
    surah_names = {n: c.name_arabic for n, c in data.chapters.items() if c.name_arabic}
    style = _query_style(sources, query_style)
    common = dict(passages=passages, label=label, report=report)

    step("lesson")
    the_lesson = None
    with quietly(report, "lesson", "lesson"):
        the_lesson = lesson.find_lesson(
            budget, llm, listen_for=listen_for, verses=verses, translations=data.translations,
            translation_name=data.translation_name, book_ids=tafsir_books,
            genre=sources.tafsir_genre, query_style=style, surah_names=surah_names, **common,
        )

    step("duas")
    the_duas: list[str] = []
    with quietly(report, "duas", "duas"):
        the_duas = duas.find_duas(
            llm, from_key=data.from_key, to_key=data.to_key, lines=lines,
            label=label, report=report, meta=meta,
        )

    step("deeper")
    quotes_by_theme: dict[int, list[dict]] = {}
    with quietly(report, "deeper", "go deeper"):
        quotes_by_theme = deeper.go_deeper(
            budget, llm, themes=themes, book_ids=tafsir_books, genre=sources.tafsir_genre, **common,
        )

    step("word")
    the_word = None
    with quietly(report, "word", "word of the night"):
        blocklist = checks.load_blocklist(get_settings().data_dir / "word_blocklist.txt")
        the_word = word.find_word(
            budget, llm, themes=themes, listen_for=listen_for, verses=verses,
            translations=data.translations, dictionary_book_id=dictionary_book,
            blocklist=blocklist, **common,
        )

    step("occasions")
    the_occasions: list[dict] = []
    with quietly(report, "occasions", "why it was revealed"):
        the_occasions = occasions.find_occasions(
            budget, llm, listen_for=listen_for, verses=verses, translations=data.translations,
            translation_name=data.translation_name, occasions_book_id=occasions_book,
            **common,
        )

    # The two parts written from the translation alone. Each is optional and
    # keeps a note of its own replies (see ``optional_part``).
    step("detail")
    the_detail = optional_part(
        llm, report, detail.STAGE, "in-depth summary",
        lambda own: detail.make_detail(
            own, from_key=data.from_key, to_key=data.to_key,
            translation_name=data.translation_name, lines=lines, themes=themes,
            label=label, report=report, meta=meta,
        ),
    )
    step("quiz")
    the_quiz = optional_part(
        llm, report, quiz.STAGE, "quiz",
        lambda own: quiz.make_quiz(
            own, from_key=data.from_key, to_key=data.to_key,
            translation_name=data.translation_name, lines=lines, translations=data.translations,
            label=label, report=report, meta=meta,
            other_translations=other_translations(session, data, sources),
        ),
    )

    # The model's own lines are stored in plain spelling (see plain_latin).
    # This comes last, so every prompt above saw the outline as it was written.
    content = {
        "range": {"from": data.from_key, "to": data.to_key},
        "summary": plain_latin(plan["summary"]),
        "themes": [
            {
                **theme,
                "title": plain_latin(theme["title"]),
                "gist": plain_latin(theme["gist"]),
                "deeper": quotes_by_theme.get(number, []),
            }
            for number, theme in enumerate(themes, start=1)
        ],
        "listen_for": [{**item, "why": plain_latin(item["why"])} for item in listen_for],
        "lesson": the_lesson,
        "duas": the_duas,
        "new_surahs": meta.surahs_starting_in(data.from_key, data.to_key),
        "word": {**the_word, "why": plain_latin(the_word["why"])} if the_word else the_word,
        "occasions": the_occasions,
        "detail": the_detail,
        "quiz": the_quiz,
    }
    keep_sound_parts(content, report, language=versions.SOURCE_LANGUAGE, meta=meta)
    content["report"] = report.as_dict(
        language=versions.SOURCE_LANGUAGE,
        model=getattr(llm, "model", ""),
        lesson_query_style=style,
        needs_approval=approval_ids(content),
    )

    step("check")
    problems = checks.content_problems(content, passages.sentences(), language="en", meta=meta)
    problems += checks.book_problems(content, passages.books(), checks.pinned_books(sources))
    if problems:
        raise PipelineError("the finished primer failed its checks: " + "; ".join(problems[:5]))
    return content, passages


def approval_ids(content: dict) -> list[str]:
    """The quotes that stay hidden until Qasim approves them: the word's and every occasion's."""
    ids = []
    word_quote = content.get("word") or {}
    if word_quote.get("id"):
        ids.append(word_quote["id"])
    ids += [item["id"] for item in content.get("occasions") or []]
    return ids


def build_translation(
    session: Session,
    english: dict,
    language: str,
    *,
    llm: LLM,
    progress: Progress | None = None,
) -> dict:
    """Step 7: the primer in another language, from a finished English one."""
    meta = get_meta()
    (progress or (lambda name: None))(f"translate {language}")
    report = Report()
    from_key, to_key = english["range"]["from"], english["range"]["to"]
    passages: dict[str, Passage] = {}
    for _, quote, _ in checks.iter_quotes(english):
        row = session.get(Passage, quote["passage_id"])
        if row is not None:
            passages[quote["passage_id"]] = row

    label = run_label(from_key, to_key, language)
    # Arabic: the night's stored Quran text, which no line of the model's may repeat.
    quran = quran_wording(session, from_key, to_key, meta) if language == "ar" else None
    content = translate.translate_content(
        llm, english, language, passages=passages, label=label, report=report, quran=quran,
    )

    # The in-depth summary and the quiz, each by a request of its own and
    # each optional: one that cannot be kept is left out of this language.
    reading = quran if language == "ar" else range_reading(session, from_key, to_key, language, meta)
    if english.get("detail"):
        content["detail"] = optional_part(
            llm, report, translate.DETAIL_STAGE, "in-depth summary",
            lambda own: translate.translate_detail(
                own, english["detail"], language, from_key=from_key, to_key=to_key,
                label=label, report=report, reading=reading,
            ),
        )
    if english.get("quiz"):
        content["quiz"] = optional_part(
            llm, report, translate.QUIZ_STAGE, "quiz",
            lambda own: translate.translate_quiz(
                own, english["quiz"], language, from_key=from_key, to_key=to_key,
                translations=cited_translations(session, english["quiz"], language, meta),
                translation_name=cited_name(language),
                label=label, report=report, reading=reading,
            ),
        )
    keep_sound_parts(content, report, language=language, meta=meta)
    content["report"] = report.as_dict(
        language=language,
        model=getattr(llm, "model", ""),
        translated_from=versions.SOURCE_LANGUAGE,
        needs_approval=approval_ids(content),
    )
    problems = checks.content_problems(
        content, {pid: list(row.sentences) for pid, row in passages.items()},
        language=language, meta=meta,
    )
    problems += checks.book_problems(content, {pid: str(row.book_id or "") for pid, row in passages.items()})
    if problems:
        raise PipelineError("the translated primer failed its checks: " + "; ".join(problems[:5]))
    return content


def other_translations(
    session: Session, data: RangeData, sources: Sources
) -> list[tuple[str, dict[str, str]]]:
    """The range in each other language's named translation: (its name, text by verse key).

    The English quiz is read beside these too, so that a question whose
    answer rests on one translator's wording is not kept. They are data
    for a check; nothing of them is stored with the English primer.
    """
    found = []
    for language in sorted(sources.translations):
        translation = sources.verse_translation(language)  # None for Arabic: no translation
        if language == versions.SOURCE_LANGUAGE or translation is None:
            continue
        rows = session.execute(
            select(VerseTranslation.verse_key, VerseTranslation.text).where(
                VerseTranslation.translation_id == translation.id,
                VerseTranslation.verse_key.in_(data.keys),
            )
        ).all()
        found.append((translation.name, {key: text for key, text in rows}))
    return found


def range_reading(session: Session, from_key: str, to_key: str, language: str, meta) -> list[str] | None:
    """A night's range in a language's own named translation, in recitation order, footnotes out.

    The translated summary and quiz are held to it: no line of theirs may
    repeat it word for word. None when it is not stored for every verse of
    the range, and then that check is not made.
    """
    from ..translations import plain_text

    translation = get_sources().verse_translation(language)
    if translation is None:
        return None
    keys = meta.keys(from_key, to_key)
    rows = dict(
        session.execute(
            select(VerseTranslation.verse_key, VerseTranslation.text).where(
                VerseTranslation.translation_id == translation.id,
                VerseTranslation.verse_key.in_(keys),
            )
        ).all()
    )
    if any(not (rows.get(key) or "").strip() for key in keys):
        return None
    return [plain_text(rows[key]) for key in keys]


#: What the second pass over an Arabic quiz is told it reads (``cited_name``).
QURAN_ARABIC_NAME = "the Arabic text of the Quran, as the app stores it"


def cited_name(language: str) -> str:
    """The name of what a translated quiz is checked against (``cited_translations``)."""
    translation = get_sources().verse_translation(language)
    return translation.name if translation is not None else QURAN_ARABIC_NAME


def cited_translations(session: Session, quiz_part: list[dict], language: str, meta) -> dict[str, str]:
    """The verses a quiz cites, in the language's own named translation, as stored.

    A language with no translation beside the verse (Arabic: its page shows
    the verse alone) is checked against what its page shows: the verses'
    own Arabic, as stored (``Verse.display_text``). It goes to the second
    pass as data, like a translation; nothing of it is stored with the quiz.
    """
    keys = [key for question in quiz_part for key in meta.keys(question["from_key"], question["to_key"])]
    translation = get_sources().verse_translation(language)
    if translation is None:
        if language != "ar":
            return {}
        rows = session.scalars(select(Verse).where(Verse.verse_key.in_(keys)))
        return {row.verse_key: row.display_text for row in rows if row.display_text}
    rows = session.execute(
        select(VerseTranslation.verse_key, VerseTranslation.text).where(
            VerseTranslation.translation_id == translation.id,
            VerseTranslation.verse_key.in_(keys),
        )
    ).all()
    return {key: text for key, text in rows}


def quran_wording(session: Session, from_key: str, to_key: str, meta) -> wording.QuranWording:
    """The night's stored Quran text, in each script the app stores, for the Arabic check.

    Read from the ``verse`` table. When its rows for the range are missing,
    the QUL files are read into it first (offline: no API is called). Raises
    PipelineError when the range still has no stored text, because an Arabic
    primer is never written unchecked.
    """
    keys = meta.keys(from_key, to_key)
    low, high = meta.index(from_key), meta.index(to_key)

    def rows() -> list[Verse]:
        return list(session.scalars(select(Verse).where(Verse.idx.between(low, high)).order_by(Verse.idx)))

    verses = rows()
    if len(verses) < len(keys) or not all(v.text_simple or v.text_uthmani for v in verses):
        from .. import quran_store

        quran_store.load_local(session, force=True)
        session.commit()
        verses = rows()
    if len(verses) < len(keys) or not all(v.text_simple or v.text_uthmani for v in verses):
        raise PipelineError(
            f"the stored Quran lacks the text of {from_key} to {to_key}, so the Arabic cannot be checked"
        )
    lines = [(v.verse_key, v.text_simple) for v in verses if v.text_simple]
    lines += [(v.verse_key, v.text_uthmani) for v in verses if v.text_uthmani]
    return wording.QuranWording(lines)


def find_current(session: Session, from_key: str, to_key: str, language: str,
                 sources: Sources | None = None) -> Primer | None:
    """The primer row with today's key for this range and language, in any status."""
    key = current_primer_key(from_key, to_key, language, sources)
    return session.scalar(select(Primer).where(Primer.primer_key == key))


def save_primer(
    session: Session,
    from_key: str,
    to_key: str,
    language: str,
    content: dict,
    *,
    model: str = "",
    sources: Sources | None = None,
) -> Primer:
    """Step 8: write a checked primer as ready, under today's key (the caller commits)."""
    sources = sources or get_sources()
    row = find_current(session, from_key, to_key, language, sources)
    if row is None:
        row = Primer(
            primer_key=current_primer_key(from_key, to_key, language, sources),
            from_key=from_key,
            to_key=to_key,
            language=language,
            translation_id=sources.translation_id(language),
            author_set=pinned_author_set(sources),
            stage_versions=versions.primer_stage_versions(language),
        )
        session.add(row)
    row.content = content
    row.status = Primer.READY
    row.model = model
    row.error = None
    return row


def build_language(
    session: Session,
    from_key: str,
    to_key: str,
    language: str,
    *,
    qaf: QafClient,
    llm: LLM,
    sources: Sources | None = None,
    fetch: bool = True,
    query_style: str | None = None,
    progress: Progress | None = None,
) -> Primer:
    """Build and save one primer: English from the sources, or a translation of the English one.

    Nothing is written while the outside services are being called, so their
    own logging can use the database at the same time.

    If the content cannot be made or fails a check, every cached model reply
    this build used is forgotten before the error goes up, so the next
    attempt asks the model again and is not served the replies that failed.
    Only this build's replies go: a failed translation leaves the replies of
    its English primer alone. The replies are kept in three cases, where
    they are not at fault and asking again would only cost money:

    - the weekly Qaf stop (``QafBudgetReached``): the build carries on from
      them once searches are allowed again;
    - the process is stopped or dies mid-build: the next run carries on;
    - the content passed every check and only saving it failed.
    """
    sources = sources or get_sources()
    from_key, to_key = normal_range(from_key, to_key)
    model = getattr(llm, "model", "")
    used = UsedReplies(llm)
    passages: PassageStore | None = None
    try:
        if language == versions.SOURCE_LANGUAGE:
            data = load_range(session, from_key, to_key, sources, fetch=fetch)
            content, passages = build_english(
                session, data, qaf=qaf, llm=used, sources=sources,
                query_style=query_style, progress=progress,
            )
        else:
            english = find_current(session, from_key, to_key, versions.SOURCE_LANGUAGE, sources)
            if english is None or english.status != Primer.READY or not english.content:
                raise PipelineError(
                    "the English primer of this range is not ready, so it cannot be translated"
                )
            content = build_translation(session, english.content, language, llm=used, progress=progress)
    except QafBudgetReached:
        raise  # not the model's doing: the replies so far are sound, and stay cached
    except Exception:
        forgotten = used.forget()
        if forgotten:
            log.info(
                "the %s primer of %s to %s failed: the %d cached model replies it used were "
                "forgotten, so the next attempt asks the model again",
                language, from_key, to_key, forgotten,
            )
        raise
    if passages is not None:
        passages.save()
    row = save_primer(session, from_key, to_key, language, content, model=model, sources=sources)
    # A marker for the cost report: every call made for this primer came before it,
    # so a range that is built again can be told from its earlier builds.
    session.add(
        EventLog(kind=BUILT_EVENT, scope=language, data={"label": run_label(from_key, to_key, language)})
    )
    session.commit()
    return row


def build_range(
    session: Session,
    from_key: str,
    to_key: str,
    *,
    qaf: QafClient,
    llm: LLM,
    languages: tuple[str, ...] | None = None,
    sources: Sources | None = None,
    force: bool = False,
    fetch: bool = True,
    query_style: str | None = None,
    progress: Progress | None = None,
) -> dict[str, Primer]:
    """The whole pipeline for one range: English first, then each other language.

    Step 1 is here: a primer that is already ready under today's key is
    returned as it is, unless ``force`` asks for a fresh one.
    """
    sources = sources or get_sources()
    from_key, to_key = normal_range(from_key, to_key)
    wanted = list(languages or versions.LANGUAGES)
    order = sorted(wanted, key=lambda code: code != versions.SOURCE_LANGUAGE)
    primers: dict[str, Primer] = {}
    for language in order:
        row = find_current(session, from_key, to_key, language, sources)
        if row is not None and row.status == Primer.READY and row.content and not force:
            primers[language] = row
            continue
        primers[language] = build_language(
            session, from_key, to_key, language, qaf=qaf, llm=llm, sources=sources,
            fetch=fetch, query_style=query_style, progress=progress,
        )
        if language == versions.SOURCE_LANGUAGE:
            force = True  # a new English primer means its translations are made again
    return primers
