"""Verse-key arithmetic, driven by data/quarters.json.

A verse key is "surah:ayah", such as "2:255". Nothing here is typed from
memory: surah lengths and quarter boundaries come from data/quarters.json,
which scripts/build_quarters.py builds from a published metadata file.
"""

from __future__ import annotations

import json
from bisect import bisect_right
from functools import lru_cache
from pathlib import Path

from .config import DATA_DIR

QUARTERS_PER_JUZ = 8
QUARTER_COUNT = 240


class QuranMeta:
    def __init__(self, verse_counts: list[int], quarters: list[str]):
        self.verse_counts = tuple(verse_counts)
        self.quarters = tuple(quarters)
        # offsets[c-1] = number of verses before surah c
        offsets, total = [], 0
        for count in self.verse_counts:
            offsets.append(total)
            total += count
        self._offsets = tuple(offsets)
        self.total_verses = total
        self.last_key = f"{len(self.verse_counts)}:{self.verse_counts[-1]}"
        self._quarter_idx = tuple(self.index(k) for k in self.quarters)

    # -- keys ---------------------------------------------------------------

    def parse(self, key: str) -> tuple[int, int]:
        """Split "2:255" into (2, 255). Raises ValueError for anything not a real verse."""
        try:
            chapter_s, verse_s = str(key).strip().split(":")
            chapter, verse = int(chapter_s), int(verse_s)
        except (ValueError, AttributeError):
            raise ValueError(f"not a verse key: {key!r}") from None
        if not 1 <= chapter <= len(self.verse_counts):
            raise ValueError(f"no such surah in {key!r}")
        if not 1 <= verse <= self.verse_counts[chapter - 1]:
            raise ValueError(f"no such verse: {key!r}")
        return chapter, verse

    def is_valid(self, key: str) -> bool:
        try:
            self.parse(key)
            return True
        except ValueError:
            return False

    def normalize(self, key: str) -> str:
        chapter, verse = self.parse(key)
        return f"{chapter}:{verse}"

    def index(self, key: str) -> int:
        """Position in reading order: "1:1" is 1, the last verse is 6236."""
        chapter, verse = self.parse(key)
        return self._offsets[chapter - 1] + verse

    def key(self, index: int) -> str:
        if not 1 <= index <= self.total_verses:
            raise ValueError(f"no verse at position {index}")
        chapter = bisect_right(self._offsets, index - 1)
        return f"{chapter}:{index - self._offsets[chapter - 1]}"

    def next_key(self, key: str) -> str | None:
        """The verse after ``key``, or None after the last verse."""
        i = self.index(key)
        return None if i >= self.total_verses else self.key(i + 1)

    def prev_key(self, key: str) -> str | None:
        i = self.index(key)
        return None if i <= 1 else self.key(i - 1)

    def in_range(self, key: str, from_key: str, to_key: str) -> bool:
        """True when ``key`` is a real verse between the two ends, both included."""
        if not self.is_valid(key):
            return False
        return self.index(from_key) <= self.index(key) <= self.index(to_key)

    def count(self, from_key: str, to_key: str) -> int:
        """How many verses a range holds, both ends included."""
        return self.index(to_key) - self.index(from_key) + 1

    def keys(self, from_key: str, to_key: str) -> list[str]:
        return [self.key(i) for i in range(self.index(from_key), self.index(to_key) + 1)]

    # -- quarters and juz ---------------------------------------------------

    def quarter_of(self, key: str) -> int:
        """Which quarter of a hizb (1..240) holds this verse."""
        return bisect_right(self._quarter_idx, self.index(key))

    def quarter_start(self, quarter: int) -> str:
        return self.quarters[quarter - 1]

    def quarter_end(self, quarter: int) -> str:
        """The last verse of a quarter."""
        if quarter >= len(self.quarters):
            return self.last_key
        return self.key(self._quarter_idx[quarter] - 1)

    def juz_of(self, key: str) -> int:
        return (self.quarter_of(key) - 1) // QUARTERS_PER_JUZ + 1

    def quarters_done(self, to_key: str) -> float:
        """Quarters recited once everything up to ``to_key`` is done.

        Whole quarters count 1 each; a part-recited quarter counts its fraction
        of verses. Divide by 8 for the 30-segment khatm ring.
        """
        q = self.quarter_of(to_key)
        start = self._quarter_idx[q - 1]
        end = self.index(self.quarter_end(q))
        return (q - 1) + (self.index(to_key) - start + 1) / (end - start + 1)

    def surahs_starting_in(self, from_key: str, to_key: str) -> list[int]:
        """Surahs whose first verse falls inside the range."""
        lo, hi = self.index(from_key), self.index(to_key)
        return [c + 1 for c, off in enumerate(self._offsets) if lo <= off + 1 <= hi]


@lru_cache(maxsize=1)
def get_meta(path: Path | None = None) -> QuranMeta:
    data = json.loads((path or DATA_DIR / "quarters.json").read_text(encoding="utf-8"))
    return QuranMeta(data["verse_counts"], data["quarters"])
