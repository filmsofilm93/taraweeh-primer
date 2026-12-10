"""Pre-generated primers as files: one JSON bundle per range and language.

A published app has a production database that starts empty, so the primers
made by scripts/generate.py ship in the repo as ``data/primers/*.json`` and
are upserted at start-up (``generation.load_seeds``).

A bundle, named like ``1-1_2-141.en.json``, holds:

- ``primer``: the primer row's fields, with its content;
- ``passages``: every Qaf passage the content quotes, as stored (text,
  sentences, citation fields, neighbours), so "Read on in Arabic" needs no
  live call;
- ``verses``: for the verses the pages show (listen-for verses, du'as, the
  word's verse), what the Quran API added that the QUL files lack: Uthmani
  text, word data, audio link;
- ``chapters``: the surahs of the range.

Every piece of Arabic in a bundle was copied by code from the database,
where it was stored exactly as its source sent it.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import DATA_DIR
from ..models import Chapter, Passage, Primer, Verse
from ..quran_meta import get_meta
from . import checks

BUNDLE_FORMAT = 1
PRIMERS_DIR = DATA_DIR / "primers"

_PASSAGE_FIELDS = (
    "passage_id", "text", "sentences", "title_en", "title_ar", "url", "turath_url",
    "book_id", "book_title", "book_title_ar", "author_id", "author_name", "author_name_ar",
    "pages", "footnotes", "neighbours",
)
_CHAPTER_FIELDS = (
    "number", "name_arabic", "name_simple", "meanings", "revelation_place", "verses_count",
)


def bundle_name(from_key: str, to_key: str, language: str) -> str:
    """``1-1_2-141.en.json`` for the range 1:1 to 2:141 in English."""
    return f"{from_key.replace(':', '-')}_{to_key.replace(':', '-')}.{language}.json"


def shown_verse_keys(content: dict) -> list[str]:
    """The verses a primer's pages show, in reading order."""
    keys = {item["verse_key"] for item in content.get("listen_for") or []}
    keys.update(content.get("duas") or [])
    for part in (content.get("lesson"), content.get("word")):
        if part:
            keys.add(part["verse_key"])
    keys.update(item["verse_key"] for item in content.get("occasions") or [])
    meta = get_meta()
    # The quiz shows the verse or short run each question cites, beside its answer.
    for question in content.get("quiz") or []:
        if not isinstance(question, dict):
            continue
        start, end = question.get("from_key"), question.get("to_key")
        if not (isinstance(start, str) and isinstance(end, str)):
            continue
        if meta.is_valid(start) and meta.is_valid(end) and 1 <= meta.count(start, end) <= checks.QUIZ_RUN_VERSES:
            keys.update(meta.keys(start, end))
    return sorted((k for k in keys if meta.is_valid(k)), key=meta.index)


def export_bundle(session: Session, primer: Primer) -> dict:
    """Everything a fresh database needs to show this primer with no live call."""
    content = primer.content or {}
    passage_ids = sorted({quote["passage_id"] for _, quote, _ in checks.iter_quotes(content)})
    passages = []
    for passage_id in passage_ids:
        row = session.get(Passage, passage_id)
        if row is None:
            raise ValueError(f"passage {passage_id} is quoted but not stored")
        passages.append({name: getattr(row, name) for name in _PASSAGE_FIELDS})

    verses = []
    for key in shown_verse_keys(content):
        row = session.get(Verse, key)
        if row is None:
            continue
        extra = {"verse_key": key}
        if row.text_uthmani:
            extra["text_uthmani"] = row.text_uthmani
        if row.words:
            extra["words"] = row.words
        if row.audio_url:
            extra["audio_url"] = row.audio_url
        if len(extra) > 1:
            verses.append(extra)

    meta = get_meta()
    first, last = meta.parse(primer.from_key)[0], meta.parse(primer.to_key)[0]
    chapters = [
        {name: getattr(row, name) for name in _CHAPTER_FIELDS}
        for row in session.scalars(
            select(Chapter).where(Chapter.number.between(first, last)).order_by(Chapter.number)
        )
    ]
    created = primer.created_at or datetime.now(timezone.utc)
    return {
        "format": BUNDLE_FORMAT,
        "primer": {
            "primer_key": primer.primer_key,
            "from_key": primer.from_key,
            "to_key": primer.to_key,
            "language": primer.language,
            "translation_id": primer.translation_id,
            "author_set": primer.author_set,
            "stage_versions": primer.stage_versions,
            "model": primer.model,
            "created_at": created.isoformat(timespec="seconds"),
            "content": content,
        },
        "passages": passages,
        "verses": verses,
        "chapters": chapters,
    }


def write_bundle(session: Session, primer: Primer, directory: Path | None = None) -> Path:
    directory = directory or PRIMERS_DIR
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / bundle_name(primer.from_key, primer.to_key, primer.language)
    text = json.dumps(export_bundle(session, primer), ensure_ascii=False, indent=1)
    path.write_text(text + "\n", encoding="utf-8")
    return path


def read_bundles(directory: Path | None = None) -> list[tuple[Path, dict]]:
    """Every readable bundle in the directory, by file name."""
    bundles = []
    for path in sorted((directory or PRIMERS_DIR).glob("*.json")):
        try:
            bundles.append((path, json.loads(path.read_text(encoding="utf-8"))))
        except (OSError, ValueError):
            continue
    return bundles


def _import_passages(session: Session, raw_passages: list[dict]) -> None:
    for raw in raw_passages:
        if "".join(raw["sentences"]) != raw["text"]:
            raise ValueError(f"passage {raw['passage_id']}: its sentences do not add up to its text")
        if session.get(Passage, raw["passage_id"]) is None:
            # A stored passage is never rewritten: sentence numbers refer to it.
            session.add(Passage(**{name: raw.get(name) for name in _PASSAGE_FIELDS}))


def _import_verses(session: Session, raw_verses: list[dict]) -> None:
    """Fill what a stored verse still lacks. Never blanks or replaces a filled field."""
    for raw in raw_verses:
        row = session.get(Verse, raw["verse_key"])
        if row is None:
            continue  # the QUL import creates verse rows; a bundle only adds to them
        if raw.get("text_uthmani") and not row.text_uthmani:
            row.text_uthmani = raw["text_uthmani"]
        if raw.get("words") and not row.words:
            row.words = raw["words"]
        if raw.get("audio_url") and not row.audio_url:
            row.audio_url = raw["audio_url"]


def verses_present(session: Session, bundle: dict) -> bool:
    """True when every verse the bundle carries extras for has its row.

    A bundle only adds to verse rows; the QUL import creates them. If that
    import has not run yet, the bundle's word data and audio links had
    nowhere to go, and the file should be read again at the next start.
    """
    return all(
        session.get(Verse, raw["verse_key"]) is not None for raw in bundle.get("verses") or []
    )


def _import_chapters(session: Session, raw_chapters: list[dict]) -> None:
    for raw in raw_chapters:
        row = session.get(Chapter, raw["number"])
        if row is None:
            session.add(Chapter(**{name: raw.get(name) for name in _CHAPTER_FIELDS}))
            continue
        for name in ("name_arabic", "name_simple", "revelation_place"):
            if raw.get(name) and not getattr(row, name):
                setattr(row, name, raw[name])
        missing = {k: v for k, v in (raw.get("meanings") or {}).items() if v and not (row.meanings or {}).get(k)}
        if missing:
            row.meanings = {**(row.meanings or {}), **missing}


def stored_passages(session: Session, content: dict) -> tuple[dict[str, list[str]], dict[str, str]]:
    """For the passages a primer quotes, as the ``passage`` table has them: sentences, and book ids.

    The stored row is what a page will show, so it is what the checks read
    (a stored passage is never rewritten by a bundle).
    """
    sentences: dict[str, list[str]] = {}
    books: dict[str, str] = {}
    for _, quote, _ in checks.iter_quotes(content):
        row = session.get(Passage, quote["passage_id"])
        if row is not None:
            sentences[quote["passage_id"]] = list(row.sentences)
            books[quote["passage_id"]] = str(row.book_id or "")
    return sentences, books


def import_bundle(session: Session, bundle: dict) -> bool:
    """Upsert one bundle, keyed by its primer key. True when the primer was added or changed.

    The primer is checked against the stored passages first (every sentence
    number must exist), so a seeded primer can always be rendered, and every
    quote must come from a book pinned for it in data/sources.json (the
    lesson and the themes from the tafsir books, the word from the
    dictionary, a report from the book of occasions). Raises ValueError for
    a bundle that cannot be used.
    """
    if bundle.get("format") != BUNDLE_FORMAT:
        raise ValueError(f"unknown bundle format {bundle.get('format')!r}")
    raw = bundle["primer"]
    content = raw["content"]
    _import_passages(session, bundle.get("passages") or [])
    _import_verses(session, bundle.get("verses") or [])
    _import_chapters(session, bundle.get("chapters") or [])
    session.flush()

    sentences, books = stored_passages(session, content)
    problems = checks.content_problems(content, sentences, language=raw["language"])
    if problems:
        raise ValueError("the primer fails its checks: " + "; ".join(problems[:3]))
    unpinned = checks.book_problems(content, books)
    if unpinned:
        raise ValueError("the primer quotes a book that is not pinned: " + "; ".join(unpinned[:3]))

    primer = session.scalar(select(Primer).where(Primer.primer_key == raw["primer_key"]))
    if primer is None:
        session.add(
            Primer(
                primer_key=raw["primer_key"],
                from_key=raw["from_key"],
                to_key=raw["to_key"],
                language=raw["language"],
                translation_id=raw["translation_id"],
                author_set=raw.get("author_set") or "",
                stage_versions=raw.get("stage_versions") or "",
                status=Primer.READY,
                content=content,
                model=raw.get("model") or "",
            )
        )
        session.flush()
        return True
    if primer.status == Primer.READY and primer.content == content:
        return False
    primer.content = content
    primer.status = Primer.READY
    primer.model = raw.get("model") or primer.model
    primer.error = None
    session.flush()
    return True
