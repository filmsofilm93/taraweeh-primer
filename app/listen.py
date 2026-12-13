"""Listen with meanings (Qasim, 12 Dec 2026): the recitation, each word lit as it is
recited, and each word's meaning under it.

Everything a page shows comes from stored files and rows (``app/words.py``):
the verse text is the stored verse (``verse.text_hafs``, ``verse.text_indopak``)
cut into the Quran Foundation's words, each word's meaning is QUL's English word
by word (the Quran Foundation's Urdu on an Urdu page), its sound is the Quran
Foundation's transliteration, and the recording and each word's start and end
in it are the Quran Foundation's (``words.timings``, the reciter in
``words.recitation()``). Nothing here is typed or written by a model.

A night is about a juz, some 4,000 words: never one page. The range is cut into
parts at every surah start and every quarter (rub'), as Recite cuts its
stretches, and a page shows one part.

A verse whose script has a different number of words than the word data is
shown whole, its meanings listed after it, and is not lit word by word.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import viewmodel, words
from .i18n import pick_language
from .models import Verse
from .quran_meta import QuranMeta, get_meta

#: The sources the page credits, as they are named on every page (in Latin letters).
SOURCES = {"qul": "QUL", "quran_foundation": "Quran Foundation"}


@dataclass(frozen=True)
class Part:
    """One piece of a range: inside one surah and one quarter. Numbered from 1."""

    number: int
    from_key: str
    to_key: str


@dataclass(frozen=True)
class ListenWord:
    position: int  # from 1, as the word data numbers words
    hafs: str  # the word in the QPC Hafs text ("" in a verse shown whole)
    indopak: str  # the word in the IndoPak text, "" when that script was not cut
    meaning: str  # "" when the source has none
    meaning_lang: str  # "en" or "ur"
    sound: str  # its transliteration, "" when none


@dataclass(frozen=True)
class ListenVerse:
    key: str
    ayah: int
    ref: viewmodel.VerseRef
    #: The verse cut into its words; empty when it is shown whole.
    words: tuple[ListenWord, ...]
    #: A verse shown whole: its stored text (``arabic``, the QPC Hafs text when
    #: ``hafs``), its IndoPak text, and each word's meaning and sound in order.
    arabic: str = ""
    hafs: bool = False
    indopak: str = ""
    meanings: tuple[ListenWord, ...] = ()
    #: The verse's number as the stored text ends with it (a word-by-word verse shows it after its words).
    end_hafs: str = ""
    end_indopak: str = ""
    audio: str = ""  # the verse's recording: the one the timings are for
    segments: tuple[tuple[int, int, int], ...] = ()  # (word position, start ms, end ms)

    @property
    def whole(self) -> bool:
        return not self.words

    @property
    def has_indopak(self) -> bool:
        return any(w.indopak for w in self.words)


@dataclass
class ListenPage:
    language: str
    range: viewmodel.RangeView | None = None
    parts: tuple[Part, ...] = ()
    part: Part | None = None
    part_range: viewmodel.RangeView | None = None
    verses: tuple[ListenVerse, ...] = ()
    reciter: str = ""
    #: The languages the shown meanings are in ("en", "ur").
    meaning_langs: frozenset[str] = field(default_factory=frozenset)

    @property
    def previous(self) -> Part | None:
        if self.part is None or self.part.number <= 1:
            return None
        return self.parts[self.part.number - 2]

    @property
    def next(self) -> Part | None:
        if self.part is None or self.part.number >= len(self.parts):
            return None
        return self.parts[self.part.number]


def cut_parts(from_key: str, to_key: str, meta: QuranMeta | None = None) -> tuple[Part, ...]:
    """The range cut at every surah start and every quarter start, as ``recite.stretches_for`` cuts it."""
    meta = meta or get_meta()
    groups: list[list[str]] = []
    last: tuple[int, int] | None = None
    for key in meta.keys(from_key, to_key):
        place = (meta.parse(key)[0], meta.quarter_of(key))
        if place != last:
            groups.append([])
            last = place
        groups[-1].append(key)
    return tuple(Part(i, group[0], group[-1]) for i, group in enumerate(groups, start=1))


def _has_letter(token: str) -> bool:
    return any(unicodedata.category(c).startswith("L") for c in token)


def end_mark(text: str | None) -> str:
    """The verse's number as the stored text ends with it, or "".

    The QPC Hafs text ends with the number (its font draws the end-of-verse
    ornament round it); the IndoPak text ends with its end sign and the number.
    ``words.units`` leaves these off the words, so a word-by-word verse shows
    them after its last word.
    """
    if not text:
        return ""
    tokens = [token for token in text.replace("\u00a0", " ").split(" ") if token.strip()]
    tail: list[str] = []
    while tokens and not _has_letter(tokens[-1]) and (tail or any(c.isdigit() for c in tokens[-1])):
        tail.insert(0, tokens.pop())
    return "\u00a0".join(tail) if any(c.isdigit() for c in "".join(tail)) else ""


def _word(loc: str, position: int, language: str, hafs: str = "", indopak: str = "") -> ListenWord:
    text, text_lang = words.meaning(loc, language)
    return ListenWord(position, hafs, indopak, text, text_lang if text else "", words.sound(loc))


def verse_view(row: Verse, ref: viewmodel.VerseRef, language: str) -> ListenVerse:
    """One stored verse, cut into its words when its script allows, with its recording and timings."""
    key = row.verse_key
    count = words.word_count(key)
    hafs = words.units(row.text_hafs, count) if row.text_hafs else None
    indopak = (
        words.units(row.text_indopak, count, row.indopak_words)
        if (row.text_indopak or row.indopak_words)
        else None
    )
    audio, segments = words.timings(key)
    audio = audio or (row.audio_url or "")
    if hafs:
        cut = tuple(
            _word(f"{key}:{p}", p, language, hafs[p - 1], indopak[p - 1] if indopak else "")
            for p in range(1, count + 1)
        )
        return ListenVerse(
            key=key,
            ayah=row.number,
            ref=ref,
            words=cut,
            end_hafs=end_mark(row.text_hafs),
            end_indopak=end_mark(row.text_indopak) if indopak else "",
            audio=audio,
            segments=segments,
        )
    # Shown whole: the script counts its words differently (or the QPC Hafs text is not stored).
    return ListenVerse(
        key=key,
        ayah=row.number,
        ref=ref,
        words=(),
        arabic=row.text_hafs or row.display_text,
        hafs=bool(row.text_hafs),
        indopak=row.text_indopak or "",
        meanings=tuple(_word(f"{key}:{p}", p, language) for p in range(1, count + 1)),
        audio=audio,
        segments=segments,
    )


def part_number(raw: str | None) -> int | None:
    """``?part=``: 1 when absent, the number when it is a whole number from 1, else None."""
    if raw is None or raw == "":
        return 1
    raw = raw.strip()
    if not raw.isdigit() or not raw.isascii():
        return None
    number = int(raw)
    return number if number >= 1 else None


def build_page(session: Session, from_key: str, to_key: str, number: int, language: str) -> ListenPage | None:
    """Everything one part of a range needs, or None when the range has no such part."""
    language = pick_language(language)
    meta = get_meta()
    parts = cut_parts(from_key, to_key, meta)
    if not 1 <= number <= len(parts):
        return None
    part = parts[number - 1]
    builder = viewmodel._Builder(session, language, meta)
    rows = {
        v.verse_key: v
        for v in session.scalars(
            select(Verse).where(Verse.idx.between(meta.index(part.from_key), meta.index(part.to_key)))
        )
    }
    verses = []
    for key in meta.keys(part.from_key, part.to_key):
        row = rows.get(key)
        if row is None or not (row.text_hafs or row.display_text):
            continue
        verses.append(verse_view(row, builder.ref(key), language))
    langs = {w.meaning_lang for v in verses for w in (v.words or v.meanings) if w.meaning}
    return ListenPage(
        language=language,
        range=builder.range(from_key, to_key),
        parts=parts,
        part=part,
        part_range=builder.range(part.from_key, part.to_key),
        verses=tuple(verses),
        reciter=str(words.recitation().get("name") or ""),
        meaning_langs=frozenset(langs),
    )


def player_data(page: ListenPage) -> list[dict]:
    """What listen.js plays: each verse's recording and its words' start and end, in order."""
    return [
        {
            "key": v.key,
            "audio": v.audio,
            "segments": [list(s) for s in v.segments],
            "cut": not v.whole,
        }
        for v in page.verses
    ]
