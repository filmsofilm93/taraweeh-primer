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
#: The last ten nights of Ramadan, 21 to 30 (Qasim, 13 Dec 2026: "the last 10
#: days should be glowing and have extra emphasis on them").
LAST_TEN_NIGHTS = range(21, 31)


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


def is_last_ten(night: int | None) -> bool:
    """Nights 21 to 30: the pages make them glow, and the odd ones more."""
    return night is not None and night in LAST_TEN_NIGHTS


# -- Shapes for the page's inline SVG ---------------------------------------
#
# The page draws the ring as 30 small arcs around the moon. These helpers turn
# the numbers above into SVG path strings, so the template holds no maths.


def polar(cx: float, cy: float, r: float, angle: float) -> tuple[float, float]:
    """A point on a circle; ``angle`` in degrees, 0 at the top, clockwise."""
    a = math.radians(angle - 90)
    return cx + r * math.cos(a), cy + r * math.sin(a)


def band_path(
    cx: float, cy: float, r_outer: float, r_inner: float, start_angle: float, end_angle: float
) -> str:
    """A slice of a ring (between two radii and two angles) as an SVG path."""
    x1, y1 = polar(cx, cy, r_outer, start_angle)
    x2, y2 = polar(cx, cy, r_outer, end_angle)
    x3, y3 = polar(cx, cy, r_inner, end_angle)
    x4, y4 = polar(cx, cy, r_inner, start_angle)
    large = 1 if end_angle - start_angle > 180 else 0
    return (
        f"M{x1:.2f},{y1:.2f} A{r_outer:.2f},{r_outer:.2f} 0 {large} 1 {x2:.2f},{y2:.2f} "
        f"L{x3:.2f},{y3:.2f} A{r_inner:.2f},{r_inner:.2f} 0 {large} 0 {x4:.2f},{y4:.2f} Z"
    )


@dataclass(frozen=True)
class RingShape:
    index: int  # 0..29, clockwise from the top
    fill: float  # 0..1
    tonight: bool
    track_path: str  # the whole segment
    fill_path: str | None  # the recited part of it; None when nothing is recited
    dot: tuple[float, float] | None  # where an odd-night marker sits, or None


@dataclass(frozen=True)
class MoonRing:
    """The moon inside the khatm ring, ready to draw in a square ``size`` wide."""

    size: float
    night: int
    lit_fraction: float
    waxing: bool
    moon_radius: float
    moon_path: str  # the lit part of the disc
    shapes: tuple[RingShape, ...]

    @property
    def centre(self) -> float:
        return self.size / 2

    @property
    def filled(self) -> float:
        """Segments recited once tonight is done (0..30, may hold a fraction)."""
        return sum(shape.fill for shape in self.shapes)


def moon_ring(
    night: int,
    quarters_before: float,
    quarters_after: float,
    *,
    show_dots: bool = False,
    size: float = 240.0,
) -> MoonRing:
    """Everything the page's SVG needs for one night.

    ``show_dots`` marks nights 21, 23, 25, 27 and 29 on the ring. The brief
    allows that only under the one-juz-a-night preset, where a segment equals
    a night; the caller decides.
    """
    c = size / 2
    r_outer, r_inner = size * 0.455, size * 0.405
    r_dot = size * 0.486
    moon_r = size * 0.27
    shapes = []
    for seg in ring_segments(quarters_before, quarters_after):
        fill_path = None
        if seg.fill > 0:
            end = seg.start_angle + (seg.end_angle - seg.start_angle) * seg.fill
            fill_path = band_path(c, c, r_outer, r_inner, seg.start_angle, end)
        dot = None
        if show_dots and (seg.index + 1) in LAST_TEN_ODD_NIGHTS:
            dot = polar(c, c, r_dot, (seg.start_angle + seg.end_angle) / 2)
        shapes.append(
            RingShape(
                index=seg.index,
                fill=seg.fill,
                tonight=seg.tonight,
                track_path=band_path(c, c, r_outer, r_inner, seg.start_angle, seg.end_angle),
                fill_path=fill_path,
                dot=dot,
            )
        )
    return MoonRing(
        size=size,
        night=night,
        lit_fraction=lit_fraction(night),
        waxing=is_waxing(night),
        moon_radius=moon_r,
        moon_path=moon_path(night, c, c, moon_r),
        shapes=tuple(shapes),
    )
