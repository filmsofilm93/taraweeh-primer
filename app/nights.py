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

Added on 10 Dec 2026, because masjids differ (Qasim): the lead may also set
where a night **starts**, at any verse of the Quran.

- A night with a start of its own begins there instead of one ayah after the
  night before. Its end is the lead's end ayah, or else the preset's end for
  a night starting there, under the same 12-quarter cap.
- The nights after it follow from its end as before, each with its own
  quarter count. So a start that jumps back makes the month longer and a
  start that jumps forward makes it shorter.
- The nights still stop at the night that ends on the last verse. A start
  set for a night after that one has nothing to attach to and is left out.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from .quran_meta import QUARTER_COUNT, QUARTERS_PER_JUZ, QuranMeta, get_meta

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


def default_end(preset: str, night: int, start_key: str, meta: QuranMeta | None = None) -> str:
    """Where night ``night`` of a preset ends when it starts at ``start_key``."""
    return preset_end(start_key, quarters_for_night(preset, night), meta)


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


def start_problem(start_key: str, meta: QuranMeta | None = None) -> str | None:
    """Why a night cannot start at ``start_key``, or None if it can.

    Any real verse may start a night, so the only answer is "invalid_start".
    """
    meta = meta or get_meta()
    return None if meta.is_valid(start_key) else "invalid_start"


def range_problem(start_key: str, end_key: str, meta: QuranMeta | None = None) -> str | None:
    """Why a night cannot run from ``start_key`` to ``end_key``, or None if it can.

    Returns "invalid_start", or one of ``override_problem``'s reasons.
    """
    meta = meta or get_meta()
    return start_problem(start_key, meta) or override_problem(start_key, end_key, meta)


def juz_start(juz: int, meta: QuranMeta | None = None) -> str:
    """The first verse of a juz (1 to 30), read from the quarters file."""
    meta = meta or get_meta()
    if not 1 <= juz <= QUARTER_COUNT // QUARTERS_PER_JUZ:
        raise ValueError(f"no such juz: {juz!r}")
    return meta.quarter_start((juz - 1) * QUARTERS_PER_JUZ + 1)


def quarters_covered(from_key: str, to_key: str, meta: QuranMeta | None = None) -> float:
    """How many quarters of a hizb a range holds; a part-quarter counts its share of verses."""
    meta = meta or get_meta()
    before = meta.prev_key(from_key)
    return meta.quarters_done(to_key) - (meta.quarters_done(before) if before else 0.0)


def compute_nights(
    preset: str,
    overrides: Mapping[int, str] | None = None,
    frozen: Mapping[int, tuple[str, str]] | None = None,
    meta: QuranMeta | None = None,
    *,
    starts: Mapping[int, str] | None = None,
) -> list[Night]:
    """Every night from night 1 to the khatm.

    ``overrides`` maps a night number to the end ayah its lead set.
    ``starts`` maps a night number to the ayah its lead said it starts at; a
    night without one starts one ayah after the night before (night 1 at 1:1).
    ``frozen`` maps a night number to a (from_key, to_key) range that must be
    kept exactly as it is (a night already recited).

    What is always true of the answer, whatever is passed in:

    - the nights are numbered 1, 2, 3 and so on with none left out;
    - every night that is not frozen holds at least one verse, runs forwards,
      is no longer than 12 quarters and ends no later than the last verse;
    - a night with no start of its own begins one ayah after the night before;
    - the list ends with the first night that ends on the last verse, and it
      is never longer than ``MAX_NIGHTS``.

    A start or an end that no longer fits its night is handled without
    failing: a start that is not a real verse is ignored; an end that is not
    a real verse or falls before the night starts is ignored (the night gets
    the preset's end); an end that runs too long is cut back to the longest
    night allowed. A start for a night after the khatm is never reached.
    """
    if preset not in PRESETS:
        raise ValueError(f"unknown preset: {preset!r}")
    meta = meta or get_meta()
    overrides = overrides or {}
    starts = starts or {}
    frozen = frozen or {}

    nights: list[Night] = []
    follows: str | None = "1:1"  # where the next night starts unless its lead said otherwise
    number = 1
    # The loop ends: every pass adds one night, and it stops at the first
    # night that ends on the last verse or at MAX_NIGHTS, whichever is first.
    while follows is not None and number <= MAX_NIGHTS:
        if number in frozen:
            from_key, to_key = frozen[number]
            night = Night(number, meta.normalize(from_key), meta.normalize(to_key), "frozen")
        else:
            start, source = follows, "preset"
            own_start = starts.get(number)
            if own_start is not None and start_problem(own_start, meta) is None:
                start = meta.normalize(own_start)
                if start != follows:
                    source = "override"
            end = default_end(preset, number, start, meta)
            wanted = overrides.get(number)
            if wanted is not None:
                problem = override_problem(start, wanted, meta)
                if problem is None:
                    end, source = meta.normalize(wanted), "override"
                elif problem == "too_long":
                    end, source = max_end(start, meta), "override"
            night = Night(number, start, end, source)
        nights.append(night)
        follows = meta.next_key(night.to_key)
        number += 1
    return nights
