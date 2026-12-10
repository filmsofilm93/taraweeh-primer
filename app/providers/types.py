"""The shapes the providers hand to the rest of the app.

These are the contract between the provider modules and the pipeline. A
provider returns text exactly as the outside service sent it; nothing here is
ever written by the model or typed by hand.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

# --------------------------------------------------------------------------
# Quran data


@dataclass(frozen=True)
class WordData:
    """One word of a verse, from the Quran API's word-by-word data."""

    position: int  # counted from 1, as the API numbers them
    text: str  # the Arabic word, Uthmani script
    char_type: str  # "word" for a real word; "end" for the verse-end mark
    translation: str = ""  # short English meaning
    transliteration: str = ""

    @property
    def is_word(self) -> bool:
        return self.char_type == "word"


@dataclass(frozen=True)
class VerseData:
    verse_key: str  # "2:255"
    chapter: int
    number: int
    text_uthmani: str  # for display
    text_simple: str  # plain Arabic for Qaf searches
    words: tuple[WordData, ...] = ()
    audio_url: str | None = None  # absolute URL of this verse's recitation
    quarter: int | None = None  # rub el hizb number, 1..240
    translations: dict[int, str] = field(default_factory=dict)  # translation id -> text


@dataclass(frozen=True)
class ChapterData:
    number: int
    name_arabic: str
    name_simple: str  # transliterated, e.g. "Al-A'raf"
    meanings: dict[str, str]  # {"en": "The Heights", "ur": "..."}
    revelation_place: str  # "makkah" or "madinah"
    verses_count: int


@dataclass(frozen=True)
class TranslationInfo:
    id: int
    name: str  # the published name shown on screen
    author_name: str
    language: str  # as the API names it, lower case: "english", "urdu"
    slug: str = ""


@dataclass(frozen=True)
class RecitationInfo:
    id: int
    reciter_name: str
    style: str = ""


@dataclass(frozen=True)
class TafsirEntry:
    """A verse's entry in a Quran API tafsir (the fallback source for lessons)."""

    verse_key: str
    tafsir_id: int
    tafsir_name: str
    text: str  # plain text, markup removed
    language: str = ""


class QuranProvider(Protocol):
    """Where Quran text, translations, words, audio and chapter data come from."""

    name: str  # "quran_foundation" or "open_dataset"
    supports_words: bool  # word-by-word data (word of the night)
    supports_audio: bool  # verse audio (hear how it starts)

    def get_verses(
        self, from_key: str, to_key: str, translation_ids: list[int]
    ) -> list[VerseData]:
        """Every verse of the range, in order, both ends included, reading all pages."""
        ...

    def get_chapters(self, languages: tuple[str, ...] = ("en", "ur")) -> list[ChapterData]:
        """All 114 surahs, with the meaning of each name in the given languages."""
        ...

    def list_translations(self, language: str) -> list[TranslationInfo]:
        """The translations the API offers in a language ("english", "urdu")."""
        ...

    def list_recitations(self) -> list[RecitationInfo]:
        ...

    def get_tafsir(self, verse_key: str, tafsir_id: int) -> TafsirEntry | None:
        ...


# --------------------------------------------------------------------------
# Qaf


@dataclass(frozen=True)
class QafNeighbour:
    id: str
    text: str


@dataclass(frozen=True)
class QafPassage:
    """A passage from a classical book, as Qaf returned it."""

    id: str
    text: str  # Arabic, exactly as returned
    title_en: str = ""  # ready citation line, English
    title_ar: str = ""  # ready citation line, Arabic
    url: str = ""  # the passage on Qaf
    turath_url: str = ""  # the printed page
    book_id: str = ""
    book_title: str = ""
    book_title_ar: str = ""
    author_id: int | None = None
    author_name: str = ""
    author_name_ar: str = ""
    pages: tuple[dict, ...] = ()  # ({"vol": "4", "page": 233}, ...)
    footnotes: tuple = ()
    before: tuple[QafNeighbour, ...] = ()  # reading order
    after: tuple[QafNeighbour, ...] = ()


@dataclass(frozen=True)
class CatalogCandidate:
    type: str  # "author" or "book"
    id: int | str
    label: str
    death_year_ah: int | None = None
    match_score: float = 0.0


class QafBudgetReached(RuntimeError):
    """The local stop at 2,000 searches in a week (Qaf allows 2,500)."""


class QafClient(Protocol):
    def search(
        self,
        query: str,
        *,
        author_ids: list[int] | None = None,
        book_ids: list[str] | None = None,
        genres: list[str] | None = None,
        limit: int = 5,
    ) -> list[QafPassage]:
        """Find passages. Counts one search unless the answer comes from the cache.

        Raises QafBudgetReached instead of sending search number 2,001 of a week.
        """
        ...

    def get_passage(self, passage_id: str, radius: int = 0) -> QafPassage:
        """One passage with its footnotes and up to ``radius`` neighbours each side."""
        ...

    def catalog_lookup(self, query: str, type: str = "author") -> list[CatalogCandidate]:
        ...

    def searches_this_week(self) -> int:
        ...


# --------------------------------------------------------------------------
# Model


class LLMError(RuntimeError):
    """The model call failed, or its reply did not match the schema."""


class LLM(Protocol):
    model: str

    def call_json(
        self,
        *,
        stage: str,
        prompt: str,
        schema: dict,
        system: str | None = None,
        max_tokens: int = 4096,
        label: str = "",
    ) -> dict | list:
        """Ask for a JSON reply that matches ``schema`` and return it parsed.

        ``stage`` is a key of versions.STAGE_VERSIONS. Replies are cached on a
        hash of the stage version, the model name and the input, and every real
        call logs its input and output tokens under ``label`` (such as the
        range) so cost_report.py can price a night.
        """
        ...
