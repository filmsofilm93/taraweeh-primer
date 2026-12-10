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
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from .models import Chapter, Verse


def load_local(session: Session) -> int:
    """Import the files in data/qul/ into the tables. Runs at start-up.

    Idempotent: it records what it loaded (file hashes from the manifest) in
    ``meta`` and does nothing when that has not changed, so a restart or a
    second instance costs one query. Never overwrites a field with an empty
    value (API-filled audio links and word data survive a re-import).
    Returns the number of rows written.
    """
    raise NotImplementedError


def ensure_range(session: Session, from_key: str, to_key: str) -> list[Verse]:
    """Every verse of the range, in order, with everything the app can get for it.

    Makes sure the rows exist (calling ``load_local`` if the tables are
    empty), then fills what is still missing for these verses and their
    surahs from the Quran Foundation API when it is configured and reachable:
    Uthmani text, word data, audio links, surah details. A failed or
    unavailable API is not an error: the verses come back with what there is.
    """
    raise NotImplementedError


def get_verses(session: Session, from_key: str, to_key: str) -> list[Verse]:
    """The stored verses of a range, in order, both ends included. No network."""
    raise NotImplementedError


def get_translations(session: Session, verse_keys: list[str], translation_id: int) -> dict[str, str]:
    """Stored translation text by verse key, exactly as the source has it (footnotes included)."""
    raise NotImplementedError


def get_chapters(session: Session, numbers: list[int] | None = None) -> dict[int, Chapter]:
    """Stored surahs by number (all of them when ``numbers`` is None)."""
    raise NotImplementedError


def cross_check(session: Session, from_key: str, to_key: str) -> list[str]:
    """Compare stored text with the Quran Foundation API for a range.

    Returns one plain line per difference found (an empty list means the two
    sources agree). Used by a script, never by a page.
    """
    raise NotImplementedError
