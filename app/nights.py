"""Night ranges: which verses a mosque recites on each night of taraweeh.

This module is pure calculation. It reads no clock and no database; see
``schedule.py`` for "tonight", time zones and frozen past nights.

The rules, from the build brief:

- Night 1 starts at 1:1. Every later night starts one ayah after the previous
  night's end.
- A preset night covers a set number of quarters of a hizb and ends on the
  last verse of its final quarter. A night that starts part-way through a
  quarter counts that part-quarter as its first.
- An override sets one night's end ayah. It may not run past the end of the
  12th quarter from that night's start (about a juz and a half).
- Nothing runs past the last verse of the Quran, and the nights stop there.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from .quran_meta import QUARTER_COUNT, QuranMeta, get_meta

#: Quarters recited on each night of a preset. A night past the end of the
#: list (the imam fell behind) keeps the preset's last count.
PRESETS: dict[str, dict] = {
    "juz": {"label": "One juz a night", "counts": [8] * 30},
    "finish27": {"label": "Finish on the 27th", "counts": [9] * 24 + [8] * 3},
    "finish29": {"label": "Finish on the 29th", "counts": [9] * 8 + [8] * 21},
}
DEFAULT_PRESET = "juz"

#: The most quarters one night may cover, counting a part-quarter as one.
MAX_QUARTERS_PER_NIGHT = 12

#: A guard for the loop below; a real khatm never takes this many nights.
MAX_NIGHTS = 1000


@dataclass(frozen=True)
class Night:
    number: int
    from_key: str
    to_key: str
    source: str  # "preset", "override" or "frozen"


def quarters_for_night(preset: str, night: int) -> int:
    counts = PRESETS[preset]["counts"]
    return counts[min(night, len(counts)) - 1]


def preset_end(start_key: str, quarters: int, meta: QuranMeta | None = None) -> str:
    """Where a night ends when it covers ``quarters`` quarters from ``start_key``."""
    meta = meta or get_meta()
    last_quarter = min(meta.quarter_of(start_key) + quarters - 1, QUARTER_COUNT)
    return meta.quarter_end(last_quarter)


def max_end(start_key: str, meta: QuranMeta | None = None) -> str:
    """The latest end ayah an override may set for a night starting at ``start_key``."""
    return preset_end(start_key, MAX_QUARTERS_PER_NIGHT, meta)


def override_problem(start_key: str, end_key: str, meta: QuranMeta | None = None) -> str | None:
    """Why ``end_key`` cannot end a night that starts at ``start_key``, or None if it can.

    Returns one of "invalid" (not a real verse), "before_start" or "too_long".
    """
    meta = meta or get_meta()
    if not meta.is_valid(end_key):
        return "invalid"
    if meta.index(end_key) < meta.index(start_key):
        return "before_start"
    if meta.index(end_key) > meta.index(max_end(start_key, meta)):
        return "too_long"
    return None


def compute_nights(
    preset: str,
    overrides: Mapping[int, str] | None = None,
    frozen: Mapping[int, tuple[str, str]] | None = None,
    meta: QuranMeta | None = None,
) -> list[Night]:
    """Every night from night 1 to the khatm.

    ``overrides`` maps a night number to the end ayah its lead set.
    ``frozen`` maps a night number to a (from_key, to_key) range that must be
    kept exactly as it is (a night already recited).

    An override that no longer fits its night is handled without failing: one
    that ends before the night starts is ignored, and one that runs too long
    is cut back to the longest night allowed.
    """
    if preset not in PRESETS:
        raise ValueError(f"unknown preset: {preset!r}")
    meta = meta or get_meta()
    overrides = overrides or {}
    frozen = frozen or {}

    nights: list[Night] = []
    start: str | None = "1:1"
    number = 1
    while start is not None and number <= MAX_NIGHTS:
        if number in frozen:
            from_key, to_key = frozen[number]
            night = Night(number, meta.normalize(from_key), meta.normalize(to_key), "frozen")
        else:
            end, source = preset_end(start, quarters_for_night(preset, number), meta), "preset"
            wanted = overrides.get(number)
            if wanted is not None:
                problem = override_problem(start, wanted, meta)
                if problem is None:
                    end, source = meta.normalize(wanted), "override"
                elif problem == "too_long":
                    end, source = max_end(start, meta), "override"
            night = Night(number, start, end, source)
        nights.append(night)
        start = meta.next_key(night.to_key)
        number += 1
    return nights
