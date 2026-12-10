"""The quotes Qasim has approved.

Occasion reports and dictionary entries are saved hidden. ``generate.py``
lists each one in data/review.md, and only the IDs Qasim adds to
data/approved.txt are shown. One ID per line; blank lines and lines starting
with "#" are ignored.
"""

from __future__ import annotations

from functools import lru_cache

from .config import DATA_DIR

APPROVED_FILE = DATA_DIR / "approved.txt"


@lru_cache(maxsize=1)
def approved_ids() -> frozenset[str]:
    if not APPROVED_FILE.exists():
        return frozenset()
    lines = APPROVED_FILE.read_text(encoding="utf-8").splitlines()
    return frozenset(
        line.split("#", 1)[0].strip() for line in lines if line.split("#", 1)[0].strip()
    )


def is_approved(quote_id: str | None) -> bool:
    return bool(quote_id) and quote_id in approved_ids()


def reset_approvals() -> None:
    approved_ids.cache_clear()
