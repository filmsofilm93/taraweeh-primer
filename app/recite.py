"""Recite: Tilawa listens while a reader recites, then questions on what was recited.

Qasim, 12 Dec 2026, asked for Tilawa (https://tilawa.dev) as a feature and
chose both uses offered: revising tonight's verses (from memory, or reading
along) and finding a verse heard in the prayer. His own addition: once the
recited range is known, ask Qaf about those verses and write questions on
them (``pipeline/recital_quiz.py``).

Tilawa runs in the reader's browser (``static/vendor/tilawa/``,
``static/js/recite.js``): the voice never leaves the phone. The server only
draws the page and, when asked, writes questions on a range of verse keys.

What this module gives the page:

- ``build_page``: tonight's (or a past night's) range, cut into stretches at
  every surah and quarter (rub') boundary, because Tilawa follows a declared
  passage inside one surah, and a quarter is a few minutes of recitation.
  Each verse comes with its words as the verse table stores them (the Quran
  Foundation's words, one element each, so the page can show a word as it is
  heard); a verse without stored words is split at its spaces.
- ``verse_view``: one verse anywhere in the Quran, for "Find a verse".

Questions (``ask_questions``): a reader's request, so they are held to caps
of their own (``MAX_SETS_PER_DAY``, ``MAX_SETS_PER_MOSQUE_PER_DAY``) besides
the weekly Qaf stop, and every set is kept (``RecitalQuiz``), so the same
verses recited again cost nothing. Writing runs on a thread of its own; the
page asks how it is going.
"""

from __future__ import annotations

import hashlib
import logging
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import db, quran_store, schedule as schedule_rules, viewmodel, words as word_data
from .i18n import pick_language
from .models import EventLog, Mosque, RecitalQuiz, Verse
from .nights import Night
from .pipeline import recital_quiz
from .providers import ProviderNotConfigured
from .quran_meta import QuranMeta, get_meta

log = logging.getLogger(__name__)

#: Sets of questions written for readers, across the app, in 24 hours, and per mosque.
#: A new set costs about 9 cents in English, about 12 with Urdu or Arabic
#: (real runs, 12 Dec 2026), so these hold the most a day can cost near $4.
MAX_SETS_PER_DAY = 30
MAX_SETS_PER_MOSQUE_PER_DAY = 10
#: EventLog kind for a set written (scope: the mosque's slug).
EVENT_KIND = "recital_quiz"
#: A set still being written this long after it began was left by a process that died.
STALE_AFTER = timedelta(minutes=10)
#: A set that failed may be asked for again after this long.
RETRY_AFTER = timedelta(minutes=5)
CAP_WINDOW = timedelta(hours=24)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(moment: datetime | None) -> datetime | None:
    if moment is not None and moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment


# -- the page ----------------------------------------------------------------------


@dataclass(frozen=True)
class ReciteVerse:
    key: str
    surah: int
    ayah: int
    words: tuple[str, ...]  # one per word, in order (the QPC Hafs text when it can be cut)
    end: str  # the verse-end mark (its number), or ""
    hafs: bool = False  # the words are the QPC Hafs text, drawn in its own font
    indopak: tuple[str, ...] = ()  # the same words in the IndoPak script, when stored
    end_indopak: str = ""


@dataclass(frozen=True)
class Stretch:
    number: int  # from 1, in reading order
    surah: int
    from_ayah: int
    to_ayah: int
    start: viewmodel.VerseRef
    end: viewmodel.VerseRef
    quarter: int
    verses: tuple[ReciteVerse, ...]

    @property
    def count(self) -> int:
        return len(self.verses)


@dataclass
class RecitePage:
    mosque: viewmodel.MosqueView
    language: str
    night: int | None = None
    night_label: str = ""
    is_tonight: bool = False
    range: viewmodel.RangeView | None = None
    stretches: tuple[Stretch, ...] = ()

    @property
    def has_verses(self) -> bool:
        return bool(self.stretches)


def shown_verse(verse: Verse, key: str, surah: int, ayah: int) -> ReciteVerse:
    """The verse as the page shows it: always vowelled (Qasim, 13 Dec 2026: "make sure
    all the harakat is present").

    The QPC Hafs text cut into the Quran Foundation's words (as Listen cuts it), with
    the IndoPak beside it for the script switch, so word N on the page is the word
    Tilawa calls N. A verse whose QPC Hafs text counts its words differently keeps
    the Quran Foundation's stored words (vowelled Uthmani); the plain Imlaei text,
    which has no vowel marks, is never shown.
    """
    from .listen import end_mark  # listen imports viewmodel too; kept local to stay light

    count = word_data.word_count(key)
    hafs = word_data.units(verse.text_hafs, count) if (verse.text_hafs and count) else None
    if hafs:
        indopak = (
            word_data.units(verse.text_indopak, count, verse.indopak_words)
            if (verse.text_indopak or verse.indopak_words)
            else None
        )
        return ReciteVerse(
            key, surah, ayah, tuple(hafs), end_mark(verse.text_hafs), hafs=True,
            indopak=tuple(indopak) if indopak else (),
            end_indopak=end_mark(verse.text_indopak) if indopak else "",
        )
    words, end = verse_words(verse)
    return ReciteVerse(key, surah, ayah, words, end)


def verse_words(verse: Verse) -> tuple[tuple[str, ...], str]:
    """A verse's words as stored, and its verse-end mark ("" when none is stored).

    Without the Quran Foundation's words: the QPC Hafs text cut at its spaces, else
    the stored Uthmani text; the plain Imlaei text only if nothing vowelled is stored."""
    words: list[str] = []
    end = ""
    for item in verse.words or ():
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        if item.get("char_type") == "end":
            end = text
        elif item.get("char_type") in (None, "word"):
            words.append(text)
    if not words:
        words = (verse.text_hafs or verse.display_text).split()
    return tuple(words), end


def stretches_for(
    session: Session, from_key: str, to_key: str, builder, meta: QuranMeta
) -> tuple[Stretch, ...]:
    """The range cut at every surah and quarter boundary, each piece with its verses' words."""
    keys = meta.keys(from_key, to_key)
    rows = {
        v.verse_key: v
        for v in session.scalars(select(Verse).where(Verse.idx.between(meta.index(from_key), meta.index(to_key))))
    }
    groups: list[list[str]] = []
    last: tuple[int, int] | None = None
    for key in keys:
        place = (meta.parse(key)[0], meta.quarter_of(key))
        if place != last:
            groups.append([])
            last = place
        groups[-1].append(key)
    stretches: list[Stretch] = []
    for group in groups:
        verses = []
        for key in group:
            row = rows.get(key)
            if row is None or not (row.text_hafs or row.display_text):
                continue
            surah, ayah = meta.parse(key)
            verses.append(shown_verse(row, key, surah, ayah))
        if not verses:
            continue
        start, end_ref = builder.ref(verses[0].key), builder.ref(verses[-1].key)
        stretches.append(
            Stretch(
                number=len(stretches) + 1,
                surah=verses[0].surah,
                from_ayah=verses[0].ayah,
                to_ayah=verses[-1].ayah,
                start=start,
                end=end_ref,
                quarter=meta.quarter_of(verses[0].key),
                verses=tuple(verses),
            )
        )
    return tuple(stretches)


def fill_text(session: Session, from_key: str, to_key: str) -> None:
    """Fetch, once, the Uthmani script and its words for verses that lack them.

    The QUL files hold the simple script only; the Uthmani script and its
    words come from the Quran Foundation API, and a shipped primer stores
    them only for the verses it shows. The Recite page shows a whole night
    and marks each word as it is heard, which needs the stored words (the
    simple script splits some words differently). The first visitor to a
    night waits for one call (about two seconds for a juz); after that the
    rows are stored. An API that is not set up or fails changes nothing, and
    ``quran_store`` remembers what it could not get for a day.
    """
    meta = get_meta()
    rows = session.scalars(
        select(Verse).where(Verse.idx.between(meta.index(from_key), meta.index(to_key)))
    ).all()
    if len(rows) == meta.count(from_key, to_key) and all(r.text_uthmani and r.words for r in rows):
        return
    try:
        quran_store.ensure_range(session, from_key, to_key)
        session.commit()
    except Exception as exc:  # noqa: BLE001 - a reader's page must never break on the API
        session.rollback()
        log.warning("could not fill %s to %s for the Recite page (%s)", from_key, to_key, type(exc).__name__)


def night_of(mosque: Mosque, now: schedule_rules.Schedule, number: int | None) -> Night | None:
    """The night the page is for: tonight when ``number`` is None, else that night if it is open."""
    if number is None:
        return now.tonight_night
    night = now.night(number)
    if night is None:
        return None
    reached = now.state != schedule_rules.BEFORE and number <= now.tonight
    return night if (reached or mosque.is_demo) else None


def build_page(
    session: Session, mosque: Mosque, now: schedule_rules.Schedule, number: int | None, language: str
) -> RecitePage:
    language = pick_language(language)
    meta = get_meta()
    page = RecitePage(mosque=viewmodel.MosqueView(mosque.slug, mosque.name, mosque.city or "", mosque.is_demo),
                      language=language)
    night = night_of(mosque, now, number)
    if night is None:
        return page
    fill_text(session, night.from_key, night.to_key)
    builder = viewmodel._Builder(session, language, meta)
    page.night = night.number
    page.night_label = viewmodel.night_label(night.number, language)
    page.is_tonight = now.state == schedule_rules.ACTIVE and night.number == now.tonight
    page.range = builder.range(night.from_key, night.to_key)
    page.stretches = stretches_for(session, night.from_key, night.to_key, builder, meta)
    return page


def verse_view(session: Session, key: str, language: str) -> viewmodel.VerseView | None:
    """One stored verse with its named translation (none on an Arabic page), for "Find a verse"."""
    meta = get_meta()
    if not meta.is_valid(key):
        return None
    key = meta.normalize(key)
    fill_text(session, key, key)
    builder = viewmodel._Builder(session, pick_language(language), meta)
    builder.load({key}, set())
    return builder.verse(key)


def night_holding(mosque: Mosque, now: schedule_rules.Schedule, key: str) -> int | None:
    """The open night of this mosque whose range holds ``key``, or None."""
    meta = get_meta()
    if not meta.is_valid(key):
        return None
    for night in now.nights:
        if meta.in_range(key, night.from_key, night.to_key) and night_of(mosque, now, night.number):
            return night.number
    return None


# -- questions ---------------------------------------------------------------------


class Refused(RuntimeError):
    """A request for questions that is not taken. ``reason`` names why, for the page."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def recital_key(from_key: str, to_key: str, language: str) -> str:
    return f"{from_key}-{to_key}.{language}.v{recital_quiz.VERSION}"


def within_mosque(mosque: Mosque, now: schedule_rules.Schedule, from_key: str, to_key: str) -> bool:
    """True when the verses lie inside a night this mosque has opened (the demo: any of its nights)."""
    meta = get_meta()
    for night in now.nights:
        if not night_of(mosque, now, night.number):
            continue
        if meta.in_range(from_key, night.from_key, night.to_key) and meta.in_range(to_key, night.from_key, night.to_key):
            return True
    return False


def sets_today(session: Session, slug: str | None = None) -> int:
    query = select(func.count(EventLog.id)).where(
        EventLog.kind == EVENT_KIND, EventLog.created_at >= _now() - CAP_WINDOW
    )
    if slug is not None:
        query = query.where(EventLog.scope == slug)
    return int(session.scalar(query) or 0)


def _providers():
    """The Qaf client and the model. Tests replace this function."""
    from .providers import get_llm, get_qaf

    return get_qaf(), get_llm()


def can_write() -> bool:
    try:
        _providers()
    except ProviderNotConfigured:
        return False
    return True


def find_set(session: Session, from_key: str, to_key: str, language: str) -> RecitalQuiz | None:
    return session.scalar(select(RecitalQuiz).where(RecitalQuiz.recital_key == recital_key(from_key, to_key, language)))


def ask_questions(
    session: Session, mosque: Mosque, now: schedule_rules.Schedule, from_key: str, to_key: str, language: str,
    *, start: bool = True,
) -> RecitalQuiz:
    """The set of questions for these verses in this language: kept, being written, or newly asked for.

    Raises Refused ("verses", "not_set_up", "cap") when it is not taken. A
    new set is counted against the caps and written on a thread of its own
    (``start``; tests run it themselves with ``write_set``).
    """
    language = pick_language(language)
    try:
        from_key, to_key = recital_quiz.recited_range(from_key, to_key)
    except recital_quiz.NotEnoughVerses:
        raise Refused("verses") from None
    if not within_mosque(mosque, now, from_key, to_key):
        raise Refused("verses")
    row = find_set(session, from_key, to_key, language)
    moment = _now()
    if row is not None:
        updated = _aware(row.updated_at) or moment
        if row.status in (RecitalQuiz.READY, RecitalQuiz.NONE):
            return row
        if row.status in (RecitalQuiz.QUEUED, RecitalQuiz.WRITING) and moment - updated < STALE_AFTER:
            return row
        if row.status == RecitalQuiz.FAILED and moment - updated < RETRY_AFTER:
            return row
    if not can_write():
        raise Refused("not_set_up")
    if sets_today(session) >= MAX_SETS_PER_DAY or sets_today(session, mosque.slug) >= MAX_SETS_PER_MOSQUE_PER_DAY:
        raise Refused("cap")
    if row is None:
        row = RecitalQuiz(
            recital_key=recital_key(from_key, to_key, language), from_key=from_key, to_key=to_key,
            language=language, status=RecitalQuiz.QUEUED, mosque_slug=mosque.slug,
        )
        session.add(row)
    else:
        row.status, row.error, row.content, row.updated_at = RecitalQuiz.QUEUED, None, None, moment
    session.add(EventLog(kind=EVENT_KIND, scope=mosque.slug, data={"from": from_key, "to": to_key, "lang": language}))
    try:
        session.commit()
    except IntegrityError:  # another request asked for the same set at the same moment
        session.rollback()
        return find_set(session, from_key, to_key, language)
    if start:
        threading.Thread(target=write_set, args=(row.id,), name=f"recital-{row.id}", daemon=True).start()
    return row


def _set(row_id: int, **values) -> None:
    with db.session_scope() as session:
        row = session.get(RecitalQuiz, row_id)
        if row is None:
            return
        for name, value in values.items():
            setattr(row, name, value)
        row.updated_at = _now()


def _english(session: Session, qaf, llm, from_key: str, to_key: str) -> dict:
    """The English set for these verses, from the table when it is there, written otherwise."""
    kept = find_set(session, from_key, to_key, "en")
    if kept is not None and kept.status == RecitalQuiz.READY and kept.content:
        return kept.content
    made = recital_quiz.make_recital_questions(session, llm, qaf, from_key, to_key)
    return {
        "questions": made.questions,
        "sources": made.sources,
        "language": "en",
        "context": list(made.context),
        "asked": list(made.asked),
        "recited": [from_key, to_key],
        "report": made.report.as_dict(language="en", model=getattr(llm, "model", "")),
    }


def write_set(row_id: int) -> None:
    """Write one set of questions and move its row to ready, none or failed. Never raises."""
    try:
        with db.session_scope() as session:
            row = session.get(RecitalQuiz, row_id)
            if row is None:
                return
            from_key, to_key, language = row.from_key, row.to_key, row.language
            row.status, row.updated_at = RecitalQuiz.WRITING, _now()
        qaf, llm = _providers()
        with db.session_scope() as session:
            english = _english(session, qaf, llm, from_key, to_key)
        if language != "en" and english.get("questions"):
            # The English set is kept too, so a reader in English costs nothing more.
            with db.session_scope() as session:
                if find_set(session, from_key, to_key, "en") is None:
                    session.add(RecitalQuiz(
                        recital_key=recital_key(from_key, to_key, "en"), from_key=from_key, to_key=to_key,
                        language="en", status=RecitalQuiz.READY, content=english, mosque_slug="",
                    ))
            with db.session_scope() as session:
                context = tuple(english.get("context") or recital_quiz.context_range(from_key, to_key))
                translated = recital_quiz.translate_questions(
                    session, llm, english["questions"], language, context=context,
                )
            content = dict(english)
            if translated:
                content["questions"], content["language"] = translated, language
        else:
            content = english
        status = RecitalQuiz.READY if content.get("questions") else RecitalQuiz.NONE
        _set(row_id, status=status, content=content, error=None)
    except recital_quiz.NotEnoughVerses as exc:
        _set(row_id, status=RecitalQuiz.NONE, error=str(exc)[:300])
    except Exception as exc:  # noqa: BLE001 - a reader's request must never take the app down
        log.exception("questions on recited verses %s failed", row_id)
        _set(row_id, status=RecitalQuiz.FAILED, error=type(exc).__name__)


def set_name(row: RecitalQuiz) -> str:
    """A short name for a set, for the page to remember how far the reader got (this tab only)."""
    return hashlib.sha1(row.recital_key.encode("utf-8")).hexdigest()[:12]


def quiz_view(session: Session, row: RecitalQuiz, language: str) -> viewmodel.QuizView | None:
    """The set as the quiz markup draws it: each question with its verses and their translation."""
    content = row.content or {}
    meta = get_meta()
    night = Night(0, row.from_key, row.to_key, "recital")
    context = content.get("context") or [row.from_key, row.to_key]
    if len(context) == 2 and all(meta.is_valid(k) for k in context):
        night = Night(0, context[0], context[1], "recital")
    shaped = viewmodel._quiz_shape(content.get("questions"), meta, night)
    if not shaped:
        return None
    builder = viewmodel._Builder(session, pick_language(language), meta)
    builder.load({key for item in shaped for key in item["keys"]}, set())
    questions = []
    for item in shaped:
        verses = [builder.verse(key) for key in item["keys"]]
        if any(v is None for v in verses):
            continue
        questions.append(viewmodel.QuizQuestion(
            id=item["id"], number=len(questions) + 1, question=item["question"], options=item["options"],
            answer=item["answer"], explain=item["explain"], start=verses[0].ref, end=verses[-1].ref,
            verses=tuple(verses),
        ))
    if not questions:
        return None
    return viewmodel.QuizView(tuple(questions), set_name(row))
