"""Geometry for the moon and the 30-segment khatm ring.

Pure maths, shared by the page (SVG) and the link-preview image (Pillow), so
both always draw the same thing.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

SYNODIC_MONTH = 29.53
RING_SEGMENTS = 30
LAST_TEN_ODD_NIGHTS = (21, 23, 25, 27, 29)


def lit_fraction(night: int) -> float:
    """How much of the moon's disc is lit on a night of the month (0..1)."""
    return (1 - math.cos(2 * math.pi * night / SYNODIC_MONTH)) / 2


def is_waxing(night: int) -> bool:
    """Lit on the right before night 15, on the left after (northern hemisphere)."""
    return night < 15


def moon_points(
    night: int, cx: float, cy: float, r: float, steps: int = 48
) -> list[tuple[float, float]]:
    """The outline of the lit part of the moon, as a closed polygon.

    The lit part is bounded by half of the disc's edge and by the terminator,
    a half-ellipse whose width follows the lit fraction.
    """
    f = lit_fraction(night)
    side = 1 if is_waxing(night) else -1  # +1: lit on the right
    k = 1 - 2 * f  # terminator's x-radius as a share of r: +1 new moon, -1 full
    points: list[tuple[float, float]] = []
    for i in range(steps + 1):  # outer edge, top to bottom
        a = -math.pi / 2 + math.pi * i / steps
        points.append((cx + side * r * math.cos(a), cy + r * math.sin(a)))
    for i in range(steps + 1):  # terminator, bottom back to top
        a = math.pi / 2 - math.pi * i / steps
        points.append((cx + side * k * r * math.cos(a), cy + r * math.sin(a)))
    return points


def moon_path(night: int, cx: float, cy: float, r: float) -> str:
    """The same outline as an SVG path."""
    pts = moon_points(night, cx, cy, r)
    return "M" + " L".join(f"{x:.2f},{y:.2f}" for x, y in pts) + " Z"


@dataclass(frozen=True)
class RingSegment:
    index: int  # 0..29, clockwise from the top
    fill: float  # 0..1, share of this segment recited once tonight is done
    tonight: bool  # part of this segment is recited tonight
    start_angle: float  # degrees, 0 at the top, clockwise
    end_angle: float


def ring_segments(
    quarters_before: float, quarters_after: float, gap_degrees: float = 2.0
) -> list[RingSegment]:
    """The ring's 30 segments (one per juz: 8 quarters each).

    ``quarters_before`` is what the mosque had recited before tonight and
    ``quarters_after`` what it will have recited once tonight is done; both
    come from ``QuranMeta.quarters_done``.
    """
    before, after = quarters_before / 8, quarters_after / 8
    step = 360 / RING_SEGMENTS
    segments = []
    for i in range(RING_SEGMENTS):
        fill = min(max(after - i, 0.0), 1.0)
        tonight = after > i and before < i + 1 and after > before
        segments.append(
            RingSegment(
                index=i,
                fill=fill,
                tonight=tonight,
                start_angle=i * step + gap_degrees / 2,
                end_angle=(i + 1) * step - gap_degrees / 2,
            )
        )
    return segments


def is_last_ten_odd(night: int) -> bool:
    """Nights 21, 23, 25, 27 and 29. No night is ever labelled Laylat al-Qadr."""
    return night in LAST_TEN_ODD_NIGHTS
