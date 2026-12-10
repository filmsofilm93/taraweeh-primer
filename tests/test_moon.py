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


# -- The moon's page pieces (app/templates/reader/_moon.html) -----------------


def moon_macros(app):
    """The macros of reader/_moon.html, callable from a test."""
    return app.jinja_env.get_template("reader/_moon.html").module


def moon_turn_table() -> list[float]:
    """The MOON_TURN list as it is written in the template."""
    import re
    from pathlib import Path

    source = (Path(moon.__file__).parent / "templates" / "reader" / "_moon.html").read_text("utf-8")
    block = re.search(r"\{% set MOON_TURN = \[(.*?)\] %\}", source, re.S)
    assert block, "MOON_TURN is missing from reader/_moon.html"
    return [float(number) for number in block.group(1).replace("\n", " ").split(",")]


def test_the_small_moons_table_agrees_with_the_lit_fraction_for_every_night():
    table = moon_turn_table()
    assert len(table) == 30
    for night, turn in enumerate(table, start=1):
        assert turn == pytest.approx(1 - 2 * moon.lit_fraction(night), abs=0.0006), night


def test_a_small_moon_is_lit_on_the_right_side_and_by_the_right_amount(app):
    import re

    macros = moon_macros(app)
    arc = re.compile(
        r'd="M16 3\.5A12\.5 12\.5 0 0 ([01]) 16 28\.5A([\d.]+) 12\.5 0 0 ([01]) 16 3\.5Z"'
    )
    for night in range(1, 31):
        html = str(macros.moon_mini(night))
        assert html.count("<svg") == 1 and 'aria-hidden="true"' in html
        edge, width, back = arc.search(html).groups()
        waxing = moon.is_waxing(night)
        # The lit edge: the right half of the disc while waxing, the left half after.
        assert edge == ("1" if waxing else "0"), night
        # The terminator: half an ellipse this wide. Drawn back up the same way
        # round as the edge, it bulges into the dark half (more than half lit);
        # drawn the other way round, it cuts into the lit half (a crescent).
        fraction = moon.lit_fraction(night)
        assert float(width) == pytest.approx(abs(1 - 2 * fraction) * 12.5, abs=0.01), night
        gibbous = fraction > 0.5
        assert (back == edge) == gibbous, night


def test_a_night_past_thirty_gets_no_small_moon(app):
    macros = moon_macros(app)
    assert str(macros.moon_mini(31)).strip() == ""
    assert str(macros.moon_mini(0)).strip() == ""


def test_the_moon_on_its_stage_is_one_named_picture_with_the_rings_true_shapes(app):
    import re

    ring = moon.moon_ring(23, 176, 184, show_dots=True)
    html = str(moon_macros(app).moon_stage(ring, "Night 23, 77 percent"))
    # One picture with a name; every other drawing is hidden decoration.
    named = re.findall(r'<svg[^>]*role="img"[^>]*aria-label="([^"]*)"', html)
    assert named == ["Night 23, 77 percent"]
    for other in re.findall(r"<svg[^>]*>", html):
        assert 'role="img"' in other or 'aria-hidden="true"' in other
    # The ring is drawn from app/moon.py: 30 segments, the recited ones filled,
    # one of them tonight's, a dot for each odd night of the last ten.
    assert html.count('class="seg"') == 30
    assert len(re.findall(r'class="seg-fill[ "]', html)) == sum(1 for s in ring.shapes if s.fill_path)
    assert html.count("seg-fill--tonight") == sum(1 for s in ring.shapes if s.tonight and s.fill_path)
    assert html.count('class="seg-dot"') == 5
    assert ring.moon_path in html
    # Every id is used once, so two gradients never share a name.
    ids = re.findall(r'\bid="([^"]+)"', html)
    assert len(ids) == len(set(ids))
    # The picture holds no words of its own, and no night is given a name.
    text = re.sub(r"<[^>]+>", "", html)
    assert text.strip() == ""
    assert "qadr" not in html.lower()


def test_the_gold_sweep_runs_only_when_asked_and_only_when_something_is_recited(app):
    macros = moon_macros(app)
    recited = moon.moon_ring(8, 56, 64)
    nothing = moon.moon_ring(0, 0, 0)
    assert "ring-sweep" in str(macros.moon_ring(recited, "x"))
    assert "moonring--fill" in str(macros.moon_ring(recited, "x"))
    assert "ring-sweep" not in str(macros.moon_ring(recited, "x", animate=False))
    assert "moonring--fill" not in str(macros.moon_ring(recited, "x", animate=False))
    assert "ring-sweep" not in str(macros.moon_ring(nothing, "x"))


def test_the_waiting_moon_adds_a_travelling_light_and_a_decorative_moon_is_hidden(app):
    macros = moon_macros(app)
    ring = moon.moon_ring(9, 64, 72)
    assert "moon-orbit" not in str(macros.moon_stage(ring, "x"))
    waiting = str(macros.moon_stage(ring, "x", animate=False, waiting=True))
    assert "moon-orbit" in waiting and "ring-sweep" not in waiting
    hidden = str(macros.moon_stage(ring, "", decorative=True))
    assert '<div class="cover-moon" aria-hidden="true">' in hidden
