"""The last ten nights' du'a and dhikr, as data/last_ten.json holds them.

``scripts/build_last_ten.py`` writes the file (``app/pipeline/last_ten.py``
says how each quote is chosen). A page asks ``shown(language)`` for the
quotes it may show: only those whose id is in data/approved.txt and that
data/hidden.txt does not hide (an ``ar:`` line hides in Arabic only), each
with the translation for its language. The passages they are cut from come
with the file, so nothing is fetched when a page opens.
"""

from __future__ import annotations

import json
from functools import lru_cache
from types import SimpleNamespace

from . import approvals, hidden
from .config import DATA_DIR

LAST_TEN_FILE = DATA_DIR / "last_ten.json"
FORMAT = 1

#: The fields a passage carries in the file, as in a primer bundle.
PASSAGE_FIELDS = (
    "passage_id", "text", "sentences", "title_en", "title_ar", "url", "turath_url",
    "book_id", "book_title", "book_title_ar", "author_id", "author_name", "author_name_ar",
    "pages", "footnotes", "neighbours",
)

#: The most a night's sheet lists, in the file's order.
MAX_SHOWN = 6


@lru_cache(maxsize=1)
def _load() -> dict:
    """The file, or an empty one when it is missing or cannot be used."""
    try:
        raw = json.loads(LAST_TEN_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"passages": {}, "quotes": []}
    if not isinstance(raw, dict) or raw.get("format") != FORMAT:
        return {"passages": {}, "quotes": []}
    passages = {}
    for item in raw.get("passages") or []:
        if not isinstance(item, dict) or not item.get("passage_id"):
            continue
        # A stored passage's sentences always join back into its text:
        # sentence numbers refer to exactly that text.
        if "".join(item.get("sentences") or []) != (item.get("text") or ""):
            continue
        passages[str(item["passage_id"])] = SimpleNamespace(
            **{name: item.get(name) for name in PASSAGE_FIELDS}
        )
    quotes = [q for q in raw.get("quotes") or [] if isinstance(q, dict) and q.get("id")]
    return {"passages": passages, "quotes": quotes}


def reset() -> None:
    _load.cache_clear()


def passages() -> dict:
    """Every passage the file quotes from, by id (plain objects, never database rows)."""
    return dict(_load()["passages"])


def all_quotes() -> list[dict]:
    """Every quote in the file, approved or not (for the review list and the tests)."""
    return list(_load()["quotes"])


def shown(language: str) -> list[dict]:
    """The quotes a page in ``language`` may show, as ``builder.quote`` takes them.

    Approved, not hidden, and with a translation in ``language`` (an Arabic
    page shows the quote as the book writes it and needs none).
    """
    out = []
    with hidden.scoped(language):
        for quote in _load()["quotes"]:
            quote_id = str(quote["id"])
            if not approvals.is_approved(quote_id) or hidden.is_hidden(quote_id):
                continue
            translation = (quote.get("translations") or {}).get(language) or ""
            if language != "ar" and not translation.strip():
                continue
            out.append(
                {
                    "id": quote_id,
                    "passage_id": quote.get("passage_id"),
                    "sentences": list(quote.get("sentences") or []),
                    "quote_translation": translation,
                }
            )
            if len(out) == MAX_SHOWN:
                break
    return out
