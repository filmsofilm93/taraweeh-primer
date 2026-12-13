"""The named sources in use: translations, reciter, and the pinned Qaf authors.

They live in data/sources.json so every choice is written down and versioned.
Qasim confirms each one. The model never picks a source.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import lru_cache

from .config import DATA_DIR

SOURCES_FILE = DATA_DIR / "sources.json"

#: A translation id that names no translation: the verse is shown alone.
#: Code treats it as "none", never as an id to load or fetch; Qasim may name a
#: real translation for that language later, and then its entry gets a real id.
NO_TRANSLATION = 0


@dataclass(frozen=True)
class NamedSource:
    id: int | None
    name: str = ""  # exactly as the service that lists it shows it
    name_ar: str = ""
    confirmed: bool = False  # False: a default Qasim has not confirmed yet
    source: str = ""  # "qul" or "quran_foundation": whose id this is
    file: str = ""  # for a QUL translation, its file in data/qul/
    book_id: str = ""  # for a Qaf author, the one book quotes may come from
    book_name: str = ""


@dataclass(frozen=True)
class Sources:
    quran_provider: str  # "qul" (files in data/qul/) or "quran_foundation"
    translations: dict[str, NamedSource]  # by language: "en", "ur", "ar" (id 0: none)
    reciter: NamedSource
    tafsir_genre: str
    tafsir_authors: tuple[NamedSource, ...]
    dictionary_author: NamedSource | None
    occasions_author: NamedSource | None
    tafsir_fallback: NamedSource
    #: The books the last ten nights' du'a and dhikr are quoted from (13 Dec 2026).
    last_ten_books: tuple[NamedSource, ...] = ()
    raw: dict = field(default_factory=dict, compare=False)

    def translation_id(self, language: str) -> int | None:
        """The id a primer's key carries for this language (0: no translation beside the verse)."""
        source = self.translations.get(language)
        return source.id if source else None

    def verse_translation(self, language: str) -> NamedSource | None:
        """The named translation shown beside a verse in this language, or None.

        None when the language names none, or names id 0 (``NO_TRANSLATION``):
        then a verse stands alone on its page, and nothing is loaded, fetched
        or cited for it. Arabic is such a language since 12 Dec 2026.
        """
        source = self.translations.get(language)
        if source is None or source.id is None or source.id == NO_TRANSLATION:
            return None
        return source

    @property
    def tafsir_author_ids(self) -> list[int]:
        return [a.id for a in self.tafsir_authors if a.id is not None]


def _named(raw: dict | None) -> NamedSource | None:
    if not raw:
        return None
    return NamedSource(
        id=raw.get("id"),
        name=raw.get("name") or "",
        name_ar=raw.get("name_ar") or "",
        confirmed=bool(raw.get("confirmed")),
        source=raw.get("source") or "",
        file=raw.get("file") or "",
        book_id=raw.get("book_id") or "",
        book_name=raw.get("book_name") or "",
    )


@lru_cache(maxsize=1)
def get_sources() -> Sources:
    raw = json.loads(SOURCES_FILE.read_text(encoding="utf-8"))
    qaf = raw.get("qaf") or {}
    return Sources(
        quran_provider=raw.get("quran_provider") or "qul",
        translations={
            lang: _named(value) or NamedSource(None)
            for lang, value in (raw.get("translations") or {}).items()
        },
        reciter=_named(raw.get("reciter")) or NamedSource(None),
        tafsir_genre=qaf.get("tafsir_genre") or "quran-commentary",
        tafsir_authors=tuple(a for a in (_named(x) for x in qaf.get("tafsir_authors") or []) if a),
        dictionary_author=_named(qaf.get("dictionary_author")),
        occasions_author=_named(qaf.get("occasions_author")),
        tafsir_fallback=_named(raw.get("tafsir_fallback")) or NamedSource(None),
        last_ten_books=tuple(b for b in (_named(x) for x in qaf.get("last_ten_books") or []) if b),
        raw=raw,
    )


def reset_sources() -> None:
    get_sources.cache_clear()
