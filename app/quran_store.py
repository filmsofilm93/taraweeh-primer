"""The app's stored Quran: verses, translations and surahs.

Where the text comes from (Qasim's decision, 10 Dec 2026):

- The whole Quran is imported from files Qasim downloaded from the Quranic
  Universal Library (QUL): data/qul/, described by data/qul/manifest.json.
  That gives every verse's Arabic, the two named translations, quarter
  numbers and word-by-word meanings without any network call.
- The Quran Foundation API adds what the files lack (verse audio links, and
  word data or surah details until their QUL files arrive) and is used to
  cross-check the text. With pre-live credentials it only reaches surahs 1
  and 2; everything here must keep working without it.

Nothing in these tables is ever typed by hand or written by a model. Pages
and the pipeline read verses through this module or straight from the
``verse``, ``verse_translation`` and ``chapter`` tables.

Two rules decide who wins when both sources have a value:

- A value from a QUL file replaces what is stored (the files are the stored
  Quran). An empty value never replaces anything.
- A value from the API only fills a blank.

What each kind of file in the manifest does (``"kind"``):

- ``script``: Arabic ayah by ayah, ``{"<verse key>": {"verse_key", "text"}}``.
  ``"script": "imlaei_simple"`` fills ``text_simple``; an Uthmani script
  (``"uthmani"``, or any entry that says ``"column": "text_uthmani"``) fills
  ``text_uthmani``. The two scripts a reader chooses between are shown only
  and never reach the pipeline: ``"qpc_hafs"`` fills ``text_hafs`` and
  ``"indopak"`` fills ``text_indopak``. An entry that says ``"by": "word"``
  gives its script word by word (``{"<s>:<a>:<w>": {"location", "text"}}``):
  the words of each verse are joined by spaces in order, and a "word" with no
  letter in it (the verse's number) is left out. Such an entry for IndoPak
  also keeps the words themselves in ``indopak_words``. A script this module
  does not know is skipped, never guessed: QUL also offers glyph-code scripts
  that are not readable text.
- ``rub``: quarter numbers.
- ``translation``: one verse_translation row per verse, id = ``qul_id``, the
  text byte for byte as the file has it.
- ``word_translation``: the English meaning of each word by
  ``surah:ayah:position``. On its own it stores nothing: a word needs its
  Arabic text first, from a ``word_script`` file or from the API.
- ``word_script``: Arabic word by word. Not in data/qul/ yet. QUL's docs
  describe it two ways and both are read: ``{"1:1:1": {"text": ...}}`` and
  verse records holding ``"words": [{"position", "text", "location"}]``.
- ``surah_names``: surah records with ``name_arabic``, ``name_simple`` (or
  ``name``), ``revelation_place`` and ``verses_count``. Not in data/qul/ yet;
  written from the docs' description.
"""

from __future__ import annotations

import hashlib
import json
import logging
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Iterator

from sqlalchemy import bindparam, insert, select, update
from sqlalchemy.orm import Session

from .config import get_settings
from .models import Chapter, Meta, Verse, VerseTranslation
from .providers.types import ChapterData, VerseData
from .quran_meta import QuranMeta, get_meta

log = logging.getLogger(__name__)

#: Raise this to make every instance import the files again at its next start.
LOADER_VERSION = 2  # 2: the QPC Hafs and IndoPak scripts (12 Dec 2026)
LOCAL_META_KEY = "quran_store.local_files"  # which files are loaded, by hash
API_META_KEY = "quran_store.api_asked"  # what the API was asked for and still lacks
CHUNK = 1000  # rows per bulk statement
#: How long a verse or surah the API had nothing for is left alone.
ASK_AGAIN_AFTER = timedelta(days=1)
CHAPTER_LANGUAGES = ("en", "ur")

#: A manifest entry's "script" name and the verse column it fills.
SCRIPT_COLUMNS = {
    "imlaei_simple": "text_simple",
    "uthmani": "text_uthmani",
    "uthmani_hafs": "text_uthmani",
    "text_uthmani": "text_uthmani",
    "qpc_hafs": "text_hafs",
    "text_qpc_hafs": "text_hafs",
    "indopak": "text_indopak",
    "indopak_nastaleeq": "text_indopak",
    "text_indopak": "text_indopak",
}
#: The verse columns a script file may fill.
SCRIPT_TEXT_COLUMNS = ("text_simple", "text_uthmani", "text_hafs", "text_indopak")
#: Columns that are only shown: a file may fill them on a verse that already has a row.
SHOWN_ONLY_COLUMNS = ("text_hafs", "text_indopak")
SURAH_KINDS = {"surah_names", "surah", "chapters"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def qul_dir() -> Path:
    return get_settings().data_dir / "qul"


def _chunks(rows: list, size: int = CHUNK) -> Iterator[list]:
    for start in range(0, len(rows), size):
        yield rows[start : start + size]


# --------------------------------------------------------------------------
# Reading the local files


@dataclass
class LocalFiles:
    """Everything read from data/qul/, before any of it is written."""

    scripts: dict[str, dict[str, str]] = field(default_factory=dict)  # column -> {verse key: text}
    indopak_words: dict[str, list[str]] = field(default_factory=dict)  # verse key -> words in order
    quarters: dict[str, int] = field(default_factory=dict)  # verse key -> 1..240
    translations: dict[int, dict[str, str]] = field(default_factory=dict)  # id -> {verse key: text}
    word_meanings: dict[str, str] = field(default_factory=dict)  # "s:a:p" -> English meaning
    word_texts: dict[str, dict[int, str]] = field(default_factory=dict)  # verse key -> {position: word}
    chapters: dict[int, dict] = field(default_factory=dict)  # surah number -> fields
    loaded: dict[str, str] = field(default_factory=dict)  # file -> sha256 (what the meta row records)
    notes: list[str] = field(default_factory=list)  # plain lines about anything skipped


class _Skip(Exception):
    """A file that is left out, with the reason in plain words."""


def read_manifest(directory: Path | None = None) -> list[dict]:
    """The files the manifest lists (an empty list without a manifest)."""
    path = (directory or qul_dir()) / "manifest.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as exc:
        log.error("the QUL manifest %s could not be read (%s)", path, type(exc).__name__)
        return []
    files = data.get("files") if isinstance(data, dict) else None
    return [e for e in files or [] if isinstance(e, dict) and e.get("file")]


def script_columns(directory: Path | None = None) -> set[str]:
    """The verse columns the manifest's script files fill (read from the manifest alone)."""
    columns = set()
    for entry in read_manifest(directory):
        if entry.get("kind") == "script":
            name = str(entry.get("script") or "").lower().replace("-", "_")
            column = entry.get("column") or SCRIPT_COLUMNS.get(name)
            if column in SCRIPT_TEXT_COLUMNS:
                columns.add(column)
    return columns


def _signature(entries: list[dict]) -> dict:
    return {
        "loader": LOADER_VERSION,
        "files": {str(e["file"]): str(e.get("sha256") or "") for e in entries},
    }


def _read_json(directory: Path, entry: dict) -> Any:
    """A manifest file's JSON, after checking it is the file the manifest describes."""
    try:
        raw = (directory / str(entry["file"])).read_bytes()
    except OSError as exc:
        raise _Skip(f"it could not be read ({type(exc).__name__})") from None
    expected = str(entry.get("sha256") or "")
    if expected and hashlib.sha256(raw).hexdigest() != expected:
        raise _Skip("it is not the file the manifest describes (its sha256 differs)")
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError:
        raise _Skip("it is not valid JSON") from None
    if not isinstance(data, (dict, list)):
        raise _Skip("it does not hold a JSON object")
    return data


def _records(data: Any) -> Iterator[tuple[str, Any]]:
    if isinstance(data, dict):
        yield from ((str(k), v) for k, v in data.items())
    else:
        yield from (("", v) for v in data)


def _has_letter(text: str) -> bool:
    """Whether a word holds an Arabic letter (a verse's number holds only digits)."""
    return any(unicodedata.category(c).startswith("L") for c in text)


def _read_words_of_script(local: LocalFiles, column: str, data: Any, meta: QuranMeta) -> None:
    """A script given word by word: each verse's words in order, joined by spaces."""
    by_verse: dict[str, dict[int, str]] = {}
    for key, record in _records(data):
        if not isinstance(record, dict):
            continue
        location, text = str(record.get("location") or key), record.get("text")
        try:
            surah, ayah, position = (int(part) for part in location.split(":"))
        except ValueError:
            continue
        verse_key = f"{surah}:{ayah}"
        if isinstance(text, str) and text.strip() and position >= 1 and meta.is_valid(verse_key):
            by_verse.setdefault(meta.normalize(verse_key), {})[position] = text
    if not by_verse:
        raise _Skip("no words were found in it in a shape this app knows")
    texts = local.scripts.setdefault(column, {})
    for verse_key, positions in by_verse.items():
        words = [positions[p] for p in sorted(positions) if _has_letter(positions[p])]
        if not words:
            continue
        texts[verse_key] = " ".join(words)
        if column == "text_indopak":
            local.indopak_words[verse_key] = words


def _read_script(local: LocalFiles, entry: dict, data: Any, meta: QuranMeta) -> None:
    name = str(entry.get("script") or "").lower().replace("-", "_")
    column = entry.get("column") or SCRIPT_COLUMNS.get(name)
    if column not in SCRIPT_TEXT_COLUMNS:
        raise _Skip(
            f'its script "{entry.get("script")}" is not one this app knows. If it is the '
            'script to display, add "column": "text_uthmani" to its manifest entry'
        )
    if str(entry.get("by") or "verse") == "word":
        _read_words_of_script(local, column, data, meta)
        return
    texts = local.scripts.setdefault(column, {})
    for key, record in _records(data):
        if isinstance(record, dict):
            key, text = str(record.get("verse_key") or key), record.get("text")
        else:
            text = record
        if isinstance(text, str) and text.strip() and meta.is_valid(key):
            texts[meta.normalize(key)] = text


def _read_rub(local: LocalFiles, entry: dict, data: Any, meta: QuranMeta) -> None:
    for _, record in _records(data):
        try:
            number = int(record["rub_number"])
            keys = meta.keys(record["first_verse_key"], record["last_verse_key"])
        except (KeyError, TypeError, ValueError):
            raise _Skip("a quarter in it has no number or no first and last verse") from None
        for key in keys:
            local.quarters[key] = number


def _read_translation(local: LocalFiles, entry: dict, data: Any, meta: QuranMeta) -> None:
    try:
        translation_id = int(entry["qul_id"])
    except (KeyError, TypeError, ValueError):
        raise _Skip('its manifest entry has no "qul_id"') from None
    texts = local.translations.setdefault(translation_id, {})
    other = 0
    for key, record in _records(data):
        text = record.get("t") if isinstance(record, dict) else record
        if isinstance(text, str) and meta.is_valid(key):
            texts[meta.normalize(key)] = text  # exactly as the file has it
        else:
            other += 1
    if other:
        local.notes.append(
            f'{entry["file"]}: {other} entries are not plain text under "t" and were left out'
        )


def _read_word_translation(local: LocalFiles, entry: dict, data: Any, meta: QuranMeta) -> None:
    if str(entry.get("language") or "en") != "en":
        raise _Skip("word meanings are shown in English only")
    for key, value in _records(data):
        if isinstance(value, str):
            local.word_meanings[key] = value


def _read_word_script(local: LocalFiles, entry: dict, data: Any, meta: QuranMeta) -> None:
    def take(location: Any, text: Any) -> None:
        try:
            surah, ayah, position = (int(part) for part in str(location).split(":"))
        except ValueError:
            return
        key = f"{surah}:{ayah}"
        if isinstance(text, str) and text.strip() and position >= 1 and meta.is_valid(key):
            local.word_texts.setdefault(key, {})[position] = text

    for key, record in _records(data):
        if isinstance(record, dict) and isinstance(record.get("words"), list):
            verse_key = record.get("verse_key") or key
            for word in record["words"]:
                if isinstance(word, dict):
                    take(word.get("location") or f"{verse_key}:{word.get('position')}", word.get("text"))
        elif isinstance(record, dict):
            take(record.get("location") or key, record.get("text"))
        else:
            take(key, record)
    if not local.word_texts:
        raise _Skip("no words were found in it in a shape this app knows")


def _read_surahs(local: LocalFiles, entry: dict, data: Any, meta: QuranMeta) -> None:
    for key, record in _records(data):
        if not isinstance(record, dict):
            continue
        try:
            number = int(
                record.get("id") or record.get("surah_number") or record.get("surah_id") or key
            )
        except (TypeError, ValueError):
            continue
        if not 1 <= number <= len(meta.verse_counts):
            continue
        local.chapters[number] = {
            "name_arabic": str(record.get("name_arabic") or ""),
            "name_simple": str(record.get("name_simple") or record.get("name") or ""),
            "revelation_place": str(record.get("revelation_place") or "").lower(),
            "verses_count": meta.verse_counts[number - 1],
        }
    if not local.chapters:
        raise _Skip("no surah records were found in it in a shape this app knows")


_READERS = {
    "script": _read_script,
    "rub": _read_rub,
    "translation": _read_translation,
    "word_translation": _read_word_translation,
    "word_script": _read_word_script,
    **{kind: _read_surahs for kind in SURAH_KINDS},
}


def read_local(directory: Path | None = None, kinds: set[str] | None = None) -> LocalFiles:
    """Read the files the manifest lists (only some kinds, if asked). Writes nothing."""
    directory = directory or qul_dir()
    meta = get_meta()
    local = LocalFiles()
    for entry in read_manifest(directory):
        name, kind = str(entry["file"]), str(entry.get("kind") or "")
        reader = _READERS.get(kind)
        if kinds is not None and kind not in kinds:
            continue
        if reader is None:
            local.notes.append(f'{name}: files of kind "{kind}" are not used by this app')
            local.loaded[name] = str(entry.get("sha256") or "")
            continue
        try:
            reader(local, entry, _read_json(directory, entry), meta)
        except _Skip as skip:
            local.notes.append(f"{name} was left out: {skip}")
            log.error("QUL file %s was left out: %s", name, skip)
            continue
        local.loaded[name] = str(entry.get("sha256") or "")
    return local


@lru_cache(maxsize=4)
def _word_meanings(directory: str, signature: str) -> dict[str, str]:
    return read_local(Path(directory), {"word_translation"}).word_meanings


def local_word_meanings(directory: Path | None = None) -> dict[str, str]:
    """The QUL word-by-word meanings by "surah:ayah:position" (read once per process)."""
    directory = directory or qul_dir()
    entries = [e for e in read_manifest(directory) if e.get("kind") == "word_translation"]
    if not entries:
        return {}
    return _word_meanings(str(directory), json.dumps(_signature(entries), sort_keys=True))


# --------------------------------------------------------------------------
# Writing in bulk


def _insert_ignore(session: Session, table: Any, rows: list[dict]) -> None:
    """Insert rows, leaving alone any that another instance inserted a moment ago."""
    if not rows:
        return
    dialect = session.get_bind().dialect.name
    if dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert as pg_insert

        statement = pg_insert(table).on_conflict_do_nothing()
    elif dialect == "sqlite":
        from sqlalchemy.dialects.sqlite import insert as sqlite_insert

        statement = sqlite_insert(table).on_conflict_do_nothing()
    else:
        statement = insert(table)
    groups: dict[tuple, list[dict]] = {}
    for row in rows:  # one statement per set of columns
        groups.setdefault(tuple(sorted(row)), []).append(row)
    for group in groups.values():
        for chunk in _chunks(group):
            session.execute(statement, chunk)


def _bulk_update(session: Session, table: Any, key_columns: tuple[str, ...], rows: list[dict]) -> None:
    """Update rows by key. Each row is its key columns plus the columns to change."""
    groups: dict[tuple, list[dict]] = {}
    for row in rows:
        groups.setdefault(tuple(sorted(c for c in row if c not in key_columns)), []).append(row)
    for columns, group in groups.items():
        statement = update(table)
        for column in key_columns:
            statement = statement.where(table.c[column] == bindparam(f"key_{column}"))
        statement = statement.values({column: bindparam(f"new_{column}") for column in columns})
        params = [
            {
                **{f"key_{column}": row[column] for column in key_columns},
                **{f"new_{column}": row[column] for column in columns},
            }
            for row in group
        ]
        for chunk in _chunks(params):
            session.execute(statement, chunk)


def _is_end_mark(text: str) -> bool:
    """True for a verse-end mark: nothing but digits, brackets and the end-of-ayah sign."""
    marks = [c for c in text if not c.isspace()]
    return bool(marks) and all(c.isdigit() or c in "۝()﴾﴿" for c in marks)


def _file_words(local: LocalFiles, key: str, previous: Any) -> list[dict]:
    """A verse's words from a word-script file, with the file's English meanings."""
    positions = local.word_texts[key]
    before = [w for w in previous or [] if isinstance(w, dict)]
    sounds = (
        {w.get("position"): w.get("transliteration") or "" for w in before}
        if len(before) == len(positions)
        else {}
    )
    return [
        {
            "position": position,
            "text": positions[position],
            "char_type": "end" if _is_end_mark(positions[position]) else "word",
            "translation": local.word_meanings.get(f"{key}:{position}", ""),
            "transliteration": sounds.get(position, ""),
        }
        for position in sorted(positions)
    ]


def _write_verses(session: Session, local: LocalFiles, meta: QuranMeta) -> int:
    table = Verse.__table__
    simple = local.scripts.get("text_simple", {})
    uthmani = local.scripts.get("text_uthmani", {})
    shown = {column: local.scripts.get(column, {}) for column in SHOWN_ONLY_COLUMNS}
    if not (simple or uthmani or any(shown.values()) or local.quarters or local.word_texts):
        return 0
    stored = {
        row.verse_key: row
        for row in session.execute(
            select(
                table.c.verse_key,
                table.c.text_simple,
                table.c.text_uthmani,
                table.c.quarter,
                *(table.c[column] for column in SHOWN_ONLY_COLUMNS),
                table.c.indopak_words,
            )
        )
    }
    stored_words: dict[str, Any] = {}
    if local.word_texts:
        stored_words = {key: words for key, words in session.execute(select(table.c.verse_key, table.c.words))}

    inserts: list[dict] = []
    updates: list[dict] = []
    for key in sorted(set(simple) | set(uthmani) | set(stored), key=meta.index):
        values: dict[str, Any] = {}
        if simple.get(key):
            values["text_simple"] = simple[key]
        if uthmani.get(key):
            values["text_uthmani"] = uthmani[key]
        for column, texts in shown.items():
            if texts.get(key):
                values[column] = texts[key]
        if local.indopak_words.get(key):
            values["indopak_words"] = local.indopak_words[key]
        if key in local.quarters:
            values["quarter"] = local.quarters[key]
        if key in local.word_texts:
            values["words"] = _file_words(local, key, stored_words.get(key))
        row = stored.get(key)
        if row is None:
            if "text_simple" not in values and "text_uthmani" not in values:
                continue  # no Arabic for it in the files: no row
            chapter, number = meta.parse(key)
            new = {
                "verse_key": key,
                "chapter": chapter,
                "number": number,
                "idx": meta.index(key),
                "text_simple": values.get("text_simple", ""),
                "text_uthmani": values.get("text_uthmani", ""),
                "quarter": values.get("quarter"),
            }
            # Left out otherwise, so each column stays NULL.
            for column in ("words", "indopak_words", *SHOWN_ONLY_COLUMNS):
                if column in values:
                    new[column] = values[column]
            inserts.append(new)
            continue
        changed = {c: v for c, v in values.items() if c != "words" and getattr(row, c) != v}
        if "words" in values and stored_words.get(key) != values["words"]:
            changed["words"] = values["words"]
        if changed:
            updates.append({"verse_key": key, **changed})

    _insert_ignore(session, table, inserts)
    _bulk_update(session, table, ("verse_key",), updates)
    return len(inserts) + len(updates)


def _write_translation(session: Session, translation_id: int, texts: dict[str, str]) -> int:
    table = VerseTranslation.__table__
    stored = {
        key: text
        for key, text in session.execute(
            select(table.c.verse_key, table.c.text).where(table.c.translation_id == translation_id)
        )
    }
    inserts, updates = [], []
    for key, text in texts.items():
        if not text.strip():
            continue  # an empty entry never creates or blanks a row
        row = {"verse_key": key, "translation_id": translation_id, "text": text}
        if key not in stored:
            inserts.append(row)
        elif stored[key] != text:
            updates.append(row)
    _insert_ignore(session, table, inserts)
    _bulk_update(session, table, ("verse_key", "translation_id"), updates)
    return len(inserts) + len(updates)


def _write_chapters(session: Session, chapters: dict[int, dict]) -> int:
    if not chapters:
        return 0
    stored = {c.number: c for c in session.scalars(select(Chapter))}
    inserts, written = [], 0
    for number, values in sorted(chapters.items()):
        row = stored.get(number)
        if row is None:
            if values["name_arabic"] or values["name_simple"]:
                inserts.append({"number": number, "meanings": {}, **values})
            continue
        changed = False
        for column in ("name_arabic", "name_simple", "revelation_place", "verses_count"):
            if values[column] and getattr(row, column) != values[column]:
                setattr(row, column, values[column])
                changed = True
        written += changed
    session.flush()
    _insert_ignore(session, Chapter.__table__, inserts)
    return written + len(inserts)


def _set_meta(session: Session, key: str, value: Any) -> None:
    record = session.get(Meta, key)
    if record is None:
        _insert_ignore(session, Meta.__table__, [{"key": key, "value": value}])
    else:
        record.value = value
        session.flush()


def load_local(session: Session, *, force: bool = False, directory: Path | None = None) -> int:
    """Import the files in data/qul/ into the tables. Runs at start-up.

    Idempotent: it records what it loaded (file hashes from the manifest) in
    ``meta`` and does nothing when that has not changed, so a restart or a
    second instance costs one query. Never overwrites a field with an empty
    value (API-filled audio links and word data survive a re-import).
    Returns the number of rows written.

    ``force`` reads the files even when the record says they are loaded
    (``ensure_range`` uses it when rows turn out to be missing). A file that
    cannot be read, or is not the file the manifest describes, is left out
    and logged; the rest still load, and the next start tries again.
    """
    directory = directory or qul_dir()
    entries = read_manifest(directory)
    if not entries:
        return 0
    record = session.get(Meta, LOCAL_META_KEY)
    if not force and record is not None and record.value == _signature(entries):
        return 0

    local = read_local(directory)
    meta = get_meta()
    written = _write_verses(session, local, meta)
    for translation_id, texts in sorted(local.translations.items()):
        written += _write_translation(session, translation_id, texts)
    written += _write_chapters(session, local.chapters)
    _set_meta(session, LOCAL_META_KEY, {"loader": LOADER_VERSION, "files": local.loaded})
    if written:
        session.expire_all()  # rows already in memory are read again
        log.info("imported %d rows from %s", written, directory)
    return written


# --------------------------------------------------------------------------
# Reading the store


def get_verses(session: Session, from_key: str, to_key: str) -> list[Verse]:
    """The stored verses of a range, in order, both ends included. No network."""
    meta = get_meta()
    low, high = meta.index(from_key), meta.index(to_key)
    if low > high:
        raise ValueError(f"the range runs backwards: {from_key} to {to_key}")
    return list(session.scalars(select(Verse).where(Verse.idx.between(low, high)).order_by(Verse.idx)))


def get_translations(session: Session, verse_keys: list[str], translation_id: int) -> dict[str, str]:
    """Stored translation text by verse key, exactly as the source has it (footnotes included)."""
    texts: dict[str, str] = {}
    for chunk in _chunks(list(dict.fromkeys(verse_keys)), 500):
        rows = session.execute(
            select(VerseTranslation.verse_key, VerseTranslation.text).where(
                VerseTranslation.translation_id == translation_id,
                VerseTranslation.verse_key.in_(chunk),
            )
        )
        texts.update({key: text for key, text in rows})
    return texts


def get_chapters(session: Session, numbers: list[int] | None = None) -> dict[int, Chapter]:
    """Stored surahs by number (all of them when ``numbers`` is None)."""
    query = select(Chapter).order_by(Chapter.number)
    if numbers is not None:
        if not numbers:
            return {}
        query = query.where(Chapter.number.in_(list(numbers)))
    return {chapter.number: chapter for chapter in session.scalars(query)}


# --------------------------------------------------------------------------
# Filling gaps from the Quran Foundation API


def _words_json(verse: VerseData, meanings: dict[str, str]) -> list[dict]:
    """A verse's API words, with each meaning from the QUL file where the two line up.

    The file's meanings are used only when it has exactly one entry for each
    of the API's words; otherwise the API's own meanings stay with its words,
    so a meaning can never slide onto the wrong word.
    """
    key = verse.verse_key
    lined_up = (
        bool(meanings)
        and all(f"{key}:{w.position}" in meanings for w in verse.words)
        and f"{key}:{len(verse.words) + 1}" not in meanings
        and [w.position for w in verse.words] == list(range(1, len(verse.words) + 1))
    )
    return [
        {
            "position": w.position,
            "text": w.text,
            "char_type": w.char_type,
            "translation": meanings[f"{key}:{w.position}"] if lined_up else w.translation,
            "transliteration": w.transliteration,
        }
        for w in verse.words
    ]


def store_api_verses(session: Session, verses: Iterable[VerseData]) -> int:
    """Store verses the Quran API returned: only blanks are filled, missing rows are made.

    Returns how many rows changed. Translations in the API data are not
    stored: the named translations come from the QUL files, whose ids differ.
    """
    meta = get_meta()
    data = {v.verse_key: v for v in verses if meta.is_valid(v.verse_key)}
    if not data:
        return 0
    rows: dict[str, Verse] = {}
    for chunk in _chunks(sorted(data, key=meta.index), 500):
        rows.update({r.verse_key: r for r in session.scalars(select(Verse).where(Verse.verse_key.in_(chunk)))})
    meanings = local_word_meanings()
    changed = 0
    for key, verse in data.items():
        row = rows.get(key)
        touched = False
        if row is None:
            chapter, number = meta.parse(key)
            row = Verse(
                verse_key=key, chapter=chapter, number=number, idx=meta.index(key),
                text_uthmani="", text_simple="",
            )
            session.add(row)
            touched = True
        if not row.text_uthmani and verse.text_uthmani:
            row.text_uthmani, touched = verse.text_uthmani, True
        if not row.text_simple and verse.text_simple:
            row.text_simple, touched = verse.text_simple, True
        if not row.words and verse.words and all(w.text for w in verse.words):
            row.words, touched = _words_json(verse, meanings), True
        if not row.audio_url and verse.audio_url and len(verse.audio_url) <= 500:
            row.audio_url, touched = verse.audio_url, True
        if row.quarter is None and verse.quarter:
            row.quarter, touched = int(verse.quarter), True
        changed += touched
    session.flush()
    return changed


def store_api_chapters(session: Session, chapters: Iterable[ChapterData]) -> int:
    """Store surah details the Quran API returned: only blanks are filled."""
    stored = {c.number: c for c in session.scalars(select(Chapter))}
    changed = 0
    for data in chapters:
        row = stored.get(data.number)
        if row is None:
            row = Chapter(
                number=data.number, name_arabic="", name_simple="", meanings={},
                revelation_place="", verses_count=data.verses_count,
            )
            session.add(row)
            stored[data.number] = row
            touched = True
        else:
            touched = False
        for column in ("name_arabic", "name_simple", "revelation_place"):
            if not getattr(row, column) and getattr(data, column):
                setattr(row, column, getattr(data, column))
                touched = True
        if not row.verses_count and data.verses_count:
            row.verses_count, touched = data.verses_count, True
        merged = {**{k: v for k, v in data.meanings.items() if v}, **(row.meanings or {})}
        if merged != (row.meanings or {}):
            row.meanings, touched = merged, True
        changed += touched
    session.flush()
    return changed


def _verse_needs(row: Verse | None) -> bool:
    return row is None or not row.text_uthmani or not row.words or not row.audio_url


def _chapter_needs(row: Chapter | None) -> bool:
    if row is None or not row.name_arabic or not row.name_simple:
        return True
    return any(not (row.meanings or {}).get(language) for language in CHAPTER_LANGUAGES)


def _fresh(stamp: Any, now: datetime) -> bool:
    """True when something was asked for less than ASK_AGAIN_AFTER ago."""
    try:
        asked = datetime.fromisoformat(str(stamp))
    except ValueError:
        return False
    if asked.tzinfo is None:
        asked = asked.replace(tzinfo=timezone.utc)
    return now - asked < ASK_AGAIN_AFTER


def _runs(indexes: list[int]) -> list[tuple[int, int]]:
    """Sorted positions as (first, last) runs of neighbours."""
    runs: list[tuple[int, int]] = []
    for i in indexes:
        if runs and i == runs[-1][1] + 1:
            runs[-1] = (runs[-1][0], i)
        else:
            runs.append((i, i))
    return runs


def _fill_from_api(session: Session, meta: QuranMeta, from_key: str, to_key: str) -> bool:
    """Ask the API for what the range still lacks. Returns True when a row changed.

    Every network call happens before anything is written, and a failed call
    is logged and skipped. What the API was asked for and still did not have
    is remembered per environment for a day, so pre-live credentials (surahs
    1 and 2 only) do not cause a call for the same verses on every run.
    """
    from .providers import get_quran_provider

    try:
        provider = get_quran_provider()
    except Exception:  # noqa: BLE001 - not configured, or not buildable: carry on without it
        return False
    env = str(getattr(provider, "env", "") or get_settings().qf_env)
    now = _now()

    record = session.get(Meta, API_META_KEY)
    memory = dict(record.value) if record is not None and isinstance(record.value, dict) else {}
    mine = memory.get(env) if isinstance(memory.get(env), dict) else {}
    spans = [s for s in mine.get("verses") or [] if len(s) == 3 and _fresh(s[2], now)]
    asked_chapters = {n: at for n, at in (mine.get("chapters") or {}).items() if _fresh(at, now)}

    low, high = meta.index(from_key), meta.index(to_key)
    stored = {v.idx: v for v in get_verses(session, from_key, to_key)}
    wanted = [
        i
        for i in range(low, high + 1)
        if _verse_needs(stored.get(i)) and not any(first <= i <= last for first, last, _ in spans)
    ]
    surahs = list(range(meta.parse(from_key)[0], meta.parse(to_key)[0] + 1))
    chapters = get_chapters(session, surahs)
    wanted_chapters = [
        n for n in surahs if _chapter_needs(chapters.get(n)) and str(n) not in asked_chapters
    ]
    if not wanted and not wanted_chapters:
        return False

    # Network first, with nothing written yet.
    got_verses: list[VerseData] | None = None
    got_chapters: list[ChapterData] | None = None
    if wanted:
        try:
            got_verses = provider.get_verses(meta.key(wanted[0]), meta.key(wanted[-1]), [])
        except Exception as exc:  # noqa: BLE001 - an API failure must never break the caller
            log.warning("the Quran API could not fill %s to %s (%s)", from_key, to_key, type(exc).__name__)
    if wanted_chapters:
        try:
            got_chapters = provider.get_chapters(CHAPTER_LANGUAGES)
        except Exception as exc:  # noqa: BLE001
            log.warning("the Quran API could not give surah details (%s)", type(exc).__name__)

    changed = False
    if got_verses is not None:
        changed = bool(store_api_verses(session, got_verses)) or changed
        stored = {v.idx: v for v in get_verses(session, from_key, to_key)}
        still = [i for i in wanted if _verse_needs(stored.get(i))]
        stamp = now.isoformat(timespec="seconds")
        spans = spans + [[first, last, stamp] for first, last in _runs(still)]
    if got_chapters is not None:
        changed = bool(store_api_chapters(session, got_chapters)) or changed
        chapters = get_chapters(session, wanted_chapters)
        for n in wanted_chapters:
            if _chapter_needs(chapters.get(n)):
                asked_chapters[str(n)] = now.isoformat(timespec="seconds")
    remembered = {"verses": sorted(spans), "chapters": asked_chapters}
    known = {"verses": sorted(mine.get("verses") or []), "chapters": mine.get("chapters") or {}}
    if (got_verses is not None or got_chapters is not None) and remembered != known:
        _set_meta(session, API_META_KEY, {**memory, env: remembered})
    return changed


def ensure_range(session: Session, from_key: str, to_key: str) -> list[Verse]:
    """Every verse of the range, in order, with everything the app can get for it.

    Makes sure the rows exist (calling ``load_local`` if the tables are
    empty), then fills what is still missing for these verses and their
    surahs from the Quran Foundation API when it is configured and reachable:
    Uthmani text, word data, audio links, surah details. A failed or
    unavailable API is not an error: the verses come back with what there is.

    Nothing is committed here: the caller commits. Call it before starting
    other writes, because the API is read while the session is open.
    """
    meta = get_meta()
    from_key, to_key = meta.normalize(from_key), meta.normalize(to_key)
    verses = get_verses(session, from_key, to_key)
    if len(verses) < meta.count(from_key, to_key):
        load_local(session, force=True)
    _fill_from_api(session, meta, from_key, to_key)
    return get_verses(session, from_key, to_key)


# --------------------------------------------------------------------------
# Cross-check


@dataclass
class CrossCheck:
    """What a comparison with the Quran Foundation API found."""

    compared: int = 0  # verses both sources hold
    differences: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # what could not be compared, and why

    @property
    def lines(self) -> list[str]:
        return self.differences + self.notes


def _same_letters(a: str, b: str) -> bool:
    """True when two texts differ only in spacing or in how characters are encoded."""

    def squash(text: str) -> str:
        return " ".join(unicodedata.normalize("NFC", text).split())

    return squash(a) == squash(b)


def _excerpt(stored: str, other: str) -> str:
    """Both texts around the first place they differ, for a person to compare."""
    at = next((i for i, (x, y) in enumerate(zip(stored, other)) if x != y), min(len(stored), len(other)))
    start = max(0, at - 20)
    return f"stored «{stored[start : at + 20]}» / API «{other[start : at + 20]}» (character {at + 1})"


def cross_check_report(session: Session, from_key: str, to_key: str) -> CrossCheck:
    """Compare the stored range with the Quran Foundation API, in detail.

    Compared per verse: the simple Arabic text, the Uthmani text (when one is
    stored), the quarter number, and the number of words against the QUL
    word-by-word file. Translations are not compared: the API's ids and
    editions differ from the QUL files'.
    """
    from .providers import get_quran_provider

    meta = get_meta()
    from_key, to_key = meta.normalize(from_key), meta.normalize(to_key)
    result = CrossCheck()
    try:
        provider = get_quran_provider()
        api = {v.verse_key: v for v in provider.get_verses(from_key, to_key, [])}
    except Exception as exc:  # noqa: BLE001 - whatever went wrong, nothing was compared
        result.notes.append(f"Nothing was compared: {exc}" if str(exc) else "Nothing was compared.")
        return result

    stored = {v.verse_key: v for v in get_verses(session, from_key, to_key)}
    meanings = local_word_meanings()
    counts: dict[str, int] = {}
    if meanings:
        for location in meanings:
            key = location.rsplit(":", 1)[0]
            if key in api:
                counts[key] = counts.get(key, 0) + 1

    absent: list[int] = []
    for key in meta.keys(from_key, to_key):
        theirs, mine = api.get(key), stored.get(key)
        if theirs is None:
            absent.append(meta.index(key))
            continue
        if mine is None:
            result.differences.append(f"{key}: the API has this verse but it is not stored.")
            continue
        result.compared += 1
        if theirs.text_simple and mine.text_simple != theirs.text_simple:
            kind = (
                "differs only in spacing or character encoding"
                if _same_letters(mine.text_simple, theirs.text_simple)
                else "differs"
            )
            result.differences.append(
                f"{key}: the simple Arabic text {kind}: {_excerpt(mine.text_simple, theirs.text_simple)}"
            )
        if mine.text_uthmani and theirs.text_uthmani and mine.text_uthmani != theirs.text_uthmani:
            kind = (
                "differs only in spacing or character encoding"
                if _same_letters(mine.text_uthmani, theirs.text_uthmani)
                else "differs"
            )
            result.differences.append(
                f"{key}: the Uthmani text {kind}: {_excerpt(mine.text_uthmani, theirs.text_uthmani)}"
            )
        if mine.quarter is not None and theirs.quarter and mine.quarter != theirs.quarter:
            result.differences.append(
                f"{key}: stored in quarter {mine.quarter}, the API says quarter {theirs.quarter}."
            )
        if key in counts and theirs.words and counts[key] != len(theirs.words):
            result.differences.append(
                f"{key}: the QUL word-by-word file has {counts[key]} entries, the API has {len(theirs.words)} words."
            )
    for first, last in _runs(absent):
        span = meta.key(first) if first == last else f"{meta.key(first)} to {meta.key(last)}"
        result.notes.append(
            f"Not compared: the API returned nothing for {span} ({last - first + 1} verses)."
        )
    return result


def cross_check(session: Session, from_key: str, to_key: str) -> list[str]:
    """Compare stored text with the Quran Foundation API for a range.

    Returns one plain line per difference found (an empty list means the two
    sources agree). Used by a script, never by a page. A part of the range
    that could not be compared also gets a line, so an empty list always
    means every verse was compared and matched.
    """
    return cross_check_report(session, from_key, to_key).lines
