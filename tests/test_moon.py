"""The moon's phase and the khatm ring (build brief, "Moon, ring and last ten nights")."""

from __future__ import annotations

import math

import pytest

from app import moon


# -- The moon ----------------------------------------------------------------


def test_lit_fraction_follows_the_briefs_formula():
    for night in (1, 7, 14, 15, 22, 29, 30):
        expected = (1 - math.cos(2 * math.pi * night / 29.53)) / 2
        assert moon.lit_fraction(night) == pytest.approx(expected)


def test_lit_fraction_grows_to_the_middle_of_the_month_then_shrinks():
    fractions = [moon.lit_fraction(n) for n in range(1, 31)]
    assert all(0.0 <= f <= 1.0 for f in fractions)
    assert fractions[0] < 0.05  # a thin crescent on night 1
    assert max(fractions) > 0.99  # close to full
    assert fractions.index(max(fractions)) + 1 in (14, 15, 16)
    assert fractions[0:14] == sorted(fractions[0:14])  # waxing
    assert fractions[15:29] == sorted(fractions[15:29], reverse=True)  # waning


def test_the_moon_is_lit_on_the_right_before_night_15_and_on_the_left_after():
    assert all(moon.is_waxing(n) for n in range(1, 15))
    assert not any(moon.is_waxing(n) for n in range(15, 31))


@pytest.mark.parametrize("night, side", [(3, 1), (10, 1), (20, -1), (27, -1)])
def test_the_lit_outline_sits_on_the_lit_side(night, side):
    cx, cy, r = 100.0, 100.0, 40.0
    points = moon.moon_points(night, cx, cy, r)
    xs = [x for x, _ in points]
    ys = [y for _, y in points]
    # The outline touches the disc's edge on the lit side and stays inside the disc.
    edge = max(xs) if side == 1 else min(xs)
    assert edge == pytest.approx(cx + side * r)
    assert all(math.hypot(x - cx, y - cy) <= r + 1e-6 for x, y in points)
    assert min(ys) == pytest.approx(cy - r) and max(ys) == pytest.approx(cy + r)
    # More of the outline lies on the lit side than on the dark side.
    centre_of_mass = sum(xs) / len(xs)
    assert (centre_of_mass - cx) * side > 0


def test_a_crescent_stays_on_its_half_and_a_gibbous_moon_crosses_the_middle():
    cx, cy, r = 0.0, 0.0, 10.0
    crescent = [x for x, _ in moon.moon_points(3, cx, cy, r)]
    gibbous = [x for x, _ in moon.moon_points(12, cx, cy, r)]
    assert min(crescent) >= -1e-9  # night 3: only the right half
    assert min(gibbous) < 0  # night 12: the lit part passes the middle


def test_moon_path_is_a_closed_svg_path():
    path = moon.moon_path(9, 120, 120, 60)
    assert path.startswith("M") and path.endswith("Z")
    assert "nan" not in path.lower()


# -- The ring ----------------------------------------------------------------


def test_the_ring_has_thirty_segments_that_go_once_round():
    segments = moon.ring_segments(0, 8)
    assert len(segments) == 30
    assert [s.index for s in segments] == list(range(30))
    assert segments[0].start_angle >= 0 and segments[-1].end_angle <= 360
    for a, b in zip(segments, segments[1:]):
        assert a.start_angle < a.end_angle < b.start_angle  # a small gap between


def test_one_juz_fills_one_segment_and_marks_it_as_tonight():
    segments = moon.ring_segments(0, 8)
    assert segments[0].fill == 1.0 and segments[0].tonight
    assert all(s.fill == 0.0 and not s.tonight for s in segments[1:])


def test_a_part_recited_juz_gives_a_part_filled_segment():
    # 20 quarters before tonight, 29 after: two and a half juz, then 3 and 5/8.
    segments = moon.ring_segments(20, 29)
    assert [s.fill for s in segments[:5]] == [1.0, 1.0, 1.0, pytest.approx(5 / 8), 0.0]
    assert [s.tonight for s in segments[:5]] == [False, False, True, True, False]


def test_nothing_is_tonight_when_the_range_adds_nothing():
    assert not any(s.tonight for s in moon.ring_segments(16, 16))


def test_a_finished_quran_fills_the_whole_ring():
    segments = moon.ring_segments(232, 240)
    assert all(s.fill == 1.0 for s in segments)
    assert [s.index for s in segments if s.tonight] == [29]


def test_odd_nights_of_the_last_ten():
    assert [n for n in range(1, 31) if moon.is_last_ten_odd(n)] == [21, 23, 25, 27, 29]


# -- Shapes for the page -----------------------------------------------------


def test_polar_puts_zero_at_the_top_and_goes_clockwise():
    assert moon.polar(0, 0, 10, 0) == pytest.approx((0, -10))
    assert moon.polar(0, 0, 10, 90) == pytest.approx((10, 0))
    assert moon.polar(0, 0, 10, 180) == pytest.approx((0, 10))


def test_moon_ring_carries_the_night_and_thirty_shapes():
    ring = moon.moon_ring(4, 24, 32)
    assert ring.night == 4
    assert ring.lit_fraction == pytest.approx(moon.lit_fraction(4))
    assert ring.waxing is True
    assert ring.centre == ring.size / 2
    assert len(ring.shapes) == 30
    assert ring.filled == pytest.approx(4.0)
    assert [s.tonight for s in ring.shapes[:5]] == [False, False, False, True, False]
    # Recited segments have a filled shape; the rest only their track.
    assert all(s.fill_path for s in ring.shapes[:4])
    assert all(s.fill_path is None for s in ring.shapes[4:])
    assert all(s.track_path.startswith("M") and s.track_path.endswith("Z") for s in ring.shapes)


def test_a_part_filled_shape_is_shorter_than_its_track():
    ring = moon.moon_ring(3, 16, 20)  # the third juz half recited
    half = ring.shapes[2]
    assert half.fill == pytest.approx(0.5)
    assert half.fill_path and half.fill_path != half.track_path


def test_dots_for_the_odd_nights_only_when_asked():
    plain = moon.moon_ring(21, 160, 168)
    dotted = moon.moon_ring(21, 160, 168, show_dots=True)
    assert all(s.dot is None for s in plain.shapes)
    assert [s.index + 1 for s in dotted.shapes if s.dot] == [21, 23, 25, 27, 29]
    # The dots sit outside the ring but inside the drawing.
    c = dotted.centre
    for shape in dotted.shapes:
        if shape.dot:
            distance = math.hypot(shape.dot[0] - c, shape.dot[1] - c)
            assert dotted.size * 0.455 < distance < dotted.size / 2


def test_everything_stays_inside_the_square():
    ring = moon.moon_ring(29, 224, 232, show_dots=True, size=200)
    assert ring.moon_radius < ring.size / 2
    numbers = []
    for shape in ring.shapes:
        for token in shape.track_path.replace(",", " ").split():
            text = token.lstrip("MLAZ")
            if text and text not in ("0", "1"):
                numbers.append(float(text))
    assert min(numbers) >= 0 and max(numbers) <= ring.size
