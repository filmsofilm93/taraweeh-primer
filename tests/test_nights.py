"""The night rules (app/nights.py) and the verse arithmetic under them (app/quran_meta.py).

No verse text appears here: only verse keys, checked against data/quarters.json.
"""

from __future__ import annotations

import random

import pytest

from app import nights
from app.nights import (
    MAX_NIGHTS,
    MAX_QUARTERS_PER_NIGHT,
    PRESETS,
    Night,
    compute_nights,
    default_end,
    juz_start,
    max_end,
    override_problem,
    preset_end,
    quarters_covered,
    quarters_for_night,
    range_problem,
    start_problem,
)
from app.quran_meta import QUARTER_COUNT, QUARTERS_PER_JUZ, get_meta

META = get_meta()
FIRST = "1:1"
LAST = "114:6"
NIGHT_COUNTS = {"juz": 30, "finish27": 27, "finish29": 29}


def quarters_spanned(night: Night) -> int:
    """Quarters a night touches, counting the part-quarter it starts in as the first."""
    return META.quarter_of(night.to_key) - META.quarter_of(night.from_key) + 1


def assert_tiles_the_quran(night_list: list[Night]) -> None:
    """Night 1 starts at 1:1, each night starts one ayah after the last, the khatm ends at 114:6."""
    assert [n.number for n in night_list] == list(range(1, len(night_list) + 1))
    assert night_list[0].from_key == FIRST
    assert night_list[-1].to_key == LAST
    for night in night_list:
        assert META.index(night.from_key) <= META.index(night.to_key), night
    for earlier, later in zip(night_list, night_list[1:]):
        assert later.from_key == META.next_key(earlier.to_key), (earlier, later)
    # No gap and no overlap means every verse is recited exactly once.
    assert sum(META.count(n.from_key, n.to_key) for n in night_list) == META.total_verses


# -- verse arithmetic ---------------------------------------------------------


def test_the_data_file_has_the_whole_quran():
    assert len(META.verse_counts) == 114
    assert META.total_verses == 6236
    assert META.last_key == LAST
    assert len(META.quarters) == QUARTER_COUNT == 240


def test_index_and_key_are_inverse_for_every_verse():
    assert META.index(FIRST) == 1
    assert META.index(LAST) == META.total_verses
    position = 0
    for chapter, count in enumerate(META.verse_counts, start=1):
        for verse in (1, count):
            key = f"{chapter}:{verse}"
            assert META.key(META.index(key)) == key
        position += count
        assert META.index(f"{chapter}:{count}") == position
    assert [META.key(i) for i in range(1, 9)] == [f"1:{v}" for v in range(1, 8)] + ["2:1"]


def test_key_rejects_positions_outside_the_quran():
    for position in (0, -1, META.total_verses + 1):
        with pytest.raises(ValueError):
            META.key(position)


def test_next_and_previous_cross_surah_boundaries():
    end_of_first = f"1:{META.verse_counts[0]}"
    assert META.next_key(end_of_first) == "2:1"
    assert META.prev_key("2:1") == end_of_first
    assert META.next_key("2:255") == "2:256"
    assert META.prev_key("114:1") == f"113:{META.verse_counts[112]}"
    assert META.next_key(LAST) is None
    assert META.prev_key(FIRST) is None


@pytest.mark.parametrize(
    "bad",
    ["", "abc", "2", "2:", ":5", "0:1", "115:1", "2:0", "2:287", "1:8", "2:255:1", "2.5:1",
     "2:-1", "2-255", None, 255],
)
def test_keys_that_are_not_real_verses_are_rejected(bad):
    assert META.is_valid(bad) is False
    with pytest.raises(ValueError):
        META.parse(bad)


def test_normalize_gives_the_plain_form():
    assert META.normalize(" 2:255 ") == "2:255"
    assert META.normalize("02:0255") == "2:255"
    assert META.parse("114:6") == (114, 6)


def test_in_range_count_and_keys():
    assert META.in_range("2:141", "1:1", "2:141")
    assert META.in_range("1:1", "1:1", "2:141")
    assert not META.in_range("2:142", "1:1", "2:141")
    assert not META.in_range("nonsense", "1:1", "2:141")
    assert META.count("1:1", "1:1") == 1
    assert META.count("1:1", "2:1") == META.verse_counts[0] + 1
    assert META.count(FIRST, LAST) == META.total_verses
    assert META.keys("1:6", "2:2") == ["1:6", "1:7", "2:1", "2:2"]


def test_quarters_meet_end_to_start():
    for quarter in range(1, QUARTER_COUNT + 1):
        start, end = META.quarter_start(quarter), META.quarter_end(quarter)
        assert META.quarter_of(start) == quarter
        assert META.quarter_of(end) == quarter
        assert META.index(start) <= META.index(end)
        if quarter < QUARTER_COUNT:
            assert META.next_key(end) == META.quarter_start(quarter + 1)
    assert META.quarter_start(1) == FIRST
    assert META.quarter_end(QUARTER_COUNT) == LAST


def test_juz_is_eight_quarters():
    assert QUARTERS_PER_JUZ == 8
    assert META.juz_of(FIRST) == 1
    assert META.juz_of(LAST) == 30
    for juz in range(1, 31):
        first_quarter = (juz - 1) * 8 + 1
        assert META.juz_of(META.quarter_start(first_quarter)) == juz
        assert META.juz_of(META.quarter_end(first_quarter + 7)) == juz


def test_quarters_done_counts_whole_and_part_quarters():
    for quarter in (1, 8, 100, 240):
        assert META.quarters_done(META.quarter_end(quarter)) == quarter
    assert META.quarters_done(LAST) == 240
    assert 0 < META.quarters_done(FIRST) < 1
    # It only ever grows along the Quran.
    sample = [META.key(i) for i in range(1, META.total_verses + 1, 37)] + [LAST]
    done = [META.quarters_done(key) for key in sample]
    assert done == sorted(done)
    assert len(set(done)) == len(done)
    # Half-way through a quarter by verses is half a quarter.
    start, end = META.index(META.quarter_start(9)), META.index(META.quarter_end(9))
    assert (end - start + 1) % 2 == 0, "pick a quarter with an even number of verses"
    middle = META.key(start + (end - start + 1) // 2 - 1)
    assert META.quarters_done(middle) == 8.5


def test_surahs_starting_in_a_range():
    assert META.surahs_starting_in(FIRST, LAST) == list(range(1, 115))
    assert META.surahs_starting_in("1:1", "2:141") == [1, 2]
    assert META.surahs_starting_in("2:142", "2:252") == []
    assert META.surahs_starting_in("1:2", "2:1") == [2]
    assert META.surahs_starting_in("113:1", LAST) == [113, 114]


# -- presets --------------------------------------------------------------------


def test_preset_counts_add_up_to_the_whole_quran():
    assert set(PRESETS) == set(NIGHT_COUNTS)
    assert nights.DEFAULT_PRESET in PRESETS
    for name, preset in PRESETS.items():
        assert sum(preset["counts"]) == QUARTER_COUNT, name
        assert len(preset["counts"]) == NIGHT_COUNTS[name]
    assert PRESETS["juz"]["counts"] == [8] * 30
    assert PRESETS["finish27"]["counts"] == [9] * 24 + [8] * 3
    assert PRESETS["finish29"]["counts"] == [9] * 8 + [8] * 21


@pytest.mark.parametrize("preset", sorted(PRESETS))
def test_each_preset_runs_from_night_1_to_the_khatm(preset):
    night_list = compute_nights(preset)
    assert len(night_list) == NIGHT_COUNTS[preset]
    assert_tiles_the_quran(night_list)
    for night in night_list:
        assert night.source == "preset"
        # A preset night starts on a quarter, covers its own count and ends on a quarter.
        assert night.from_key == META.quarter_start(META.quarter_of(night.from_key))
        assert night.to_key == META.quarter_end(META.quarter_of(night.to_key))
        assert quarters_spanned(night) == quarters_for_night(preset, night.number)


def test_one_juz_a_night_is_one_juz_each_night():
    for night in compute_nights("juz"):
        assert META.juz_of(night.from_key) == night.number
        assert META.juz_of(night.to_key) == night.number
    first, second = compute_nights("juz")[:2]
    # The first two nights sit inside surahs 1 and 2 (the pre-live API data).
    assert (first.from_key, first.to_key) == ("1:1", "2:141")
    assert (second.from_key, second.to_key) == ("2:142", "2:252")


def test_a_night_past_the_end_of_the_list_keeps_the_last_count():
    assert quarters_for_night("juz", 1) == 8
    assert quarters_for_night("finish27", 24) == 9
    assert quarters_for_night("finish27", 25) == 8
    assert quarters_for_night("finish27", 40) == 8
    assert quarters_for_night("finish29", 8) == 9
    assert quarters_for_night("finish29", 9) == 8
    assert quarters_for_night("finish29", 99) == 8


def test_an_unknown_preset_is_refused():
    with pytest.raises(ValueError):
        compute_nights("weekly")


def test_preset_end_counts_the_part_quarter_as_the_first():
    assert preset_end(FIRST, 8) == META.quarter_end(8)
    part_way = META.next_key(META.quarter_start(12))  # second verse of quarter 12
    assert preset_end(part_way, 1) == META.quarter_end(12)
    assert preset_end(part_way, 8) == META.quarter_end(19)
    last_of_quarter = META.quarter_end(12)  # a one-verse part-quarter still counts
    assert preset_end(last_of_quarter, 8) == META.quarter_end(19)


# -- overrides ------------------------------------------------------------------


@pytest.mark.parametrize("preset", sorted(PRESETS))
@pytest.mark.parametrize("night_number", [1, 2, 5, 20])
def test_an_override_shifts_only_later_nights(preset, night_number):
    plain = compute_nights(preset)
    target = plain[night_number - 1]
    # End three verses early: part-way through the night's last quarter.
    end = META.key(META.index(target.to_key) - 3)
    assert META.quarter_of(end) == META.quarter_of(target.to_key)
    changed = compute_nights(preset, {night_number: end})

    assert changed[: night_number - 1] == plain[: night_number - 1]
    assert changed[night_number - 1] == Night(night_number, target.from_key, end, "override")
    assert_tiles_the_quran(changed)
    for night in changed[night_number:]:
        assert night.source == "preset"
        if night.number <= len(plain):
            assert night != plain[night.number - 1]
        # Every later night ends on a quarter and keeps its own count, the
        # part-quarter it starts in counting as the first. Only the last
        # night may be shorter: nothing is left to recite.
        assert night.to_key == META.quarter_end(META.quarter_of(night.to_key))
        if night.number < len(changed):
            assert quarters_spanned(night) == quarters_for_night(preset, night.number)
        else:
            assert quarters_spanned(night) <= quarters_for_night(preset, night.number)
    # The three verses left over each night push the khatm one night later.
    assert len(changed) == len(plain) + 1


def test_the_night_after_an_override_counts_its_part_quarter():
    # Night 2 of one-juz-a-night is quarters 9 to 16. End it inside quarter 12.
    assert META.quarter_of("2:200") == 12 and META.quarter_end(12) != "2:200"
    changed = compute_nights("juz", {2: "2:200"})
    assert changed[0] == compute_nights("juz")[0]
    assert changed[1] == Night(2, "2:142", "2:200", "override")
    third = changed[2]
    assert third.from_key == "2:201"
    # The rest of quarter 12 is the first of its 8 quarters, so it ends with quarter 19.
    assert third.to_key == META.quarter_end(12 + 7)
    assert quarters_spanned(third) == 8
    assert changed[3].from_key == META.quarter_start(20)
    assert_tiles_the_quran(changed)


def test_an_override_on_a_quarter_boundary_keeps_later_nights_on_whole_quarters():
    end = META.quarter_end(12)
    changed = compute_nights("juz", {2: end})
    third = changed[2]
    assert third.from_key == META.quarter_start(13)
    assert third.to_key == META.quarter_end(20)
    assert_tiles_the_quran(changed)


def test_an_override_can_lengthen_a_night_and_bring_the_khatm_earlier():
    plain = compute_nights("juz")
    end = META.quarter_end(8 + 12)  # night 2 starts with quarter 9: the longest allowed
    changed = compute_nights("juz", {2: end})
    assert changed[1].to_key == end and changed[1].source == "override"
    assert changed[0] == plain[0]
    assert_tiles_the_quran(changed)
    assert len(changed) == len(plain)  # 4 quarters ahead: the last night is a short one
    assert quarters_spanned(changed[-1]) == 4


def test_several_overrides_each_apply_to_their_own_night():
    once = compute_nights("finish27", {3: "3:100"})
    assert once[2].to_key == "3:100" and once[2].source == "override"
    # A second override, a few verses into night 10 as it stands after the first.
    tenth_end = META.key(META.index(once[9].from_key) + 40)
    changed = compute_nights("finish27", {3: "3:100", 10: tenth_end})
    assert changed[:9] == once[:9]
    assert changed[9] == Night(10, once[9].from_key, tenth_end, "override")
    assert changed[10].from_key == META.next_key(tenth_end)
    assert [n.source for n in changed].count("override") == 2
    assert_tiles_the_quran(changed)


def test_the_twelve_quarter_cap():
    assert MAX_QUARTERS_PER_NIGHT == 12
    assert max_end(FIRST) == META.quarter_end(12)
    assert override_problem(FIRST, max_end(FIRST)) is None
    assert override_problem(FIRST, META.next_key(max_end(FIRST))) == "too_long"
    # A night that starts part-way through a quarter counts that part as the first of 12.
    part_way = "2:201"
    assert max_end(part_way) == META.quarter_end(META.quarter_of(part_way) + 11)
    assert override_problem(part_way, max_end(part_way)) is None
    assert override_problem(part_way, META.next_key(max_end(part_way))) == "too_long"


def test_an_override_that_runs_too_long_is_cut_back_to_the_cap():
    changed = compute_nights("juz", {1: "3:200"})
    assert changed[0] == Night(1, FIRST, max_end(FIRST), "override")
    assert quarters_spanned(changed[0]) == 12
    assert changed[1].from_key == META.next_key(max_end(FIRST))
    assert_tiles_the_quran(changed)
    for night in changed:
        assert quarters_spanned(night) <= MAX_QUARTERS_PER_NIGHT


def test_an_override_before_the_nights_start_is_rejected():
    plain = compute_nights("juz")
    third = plain[2]
    before = META.prev_key(third.from_key)
    assert override_problem(third.from_key, before) == "before_start"
    assert override_problem(third.from_key, FIRST) == "before_start"
    # compute_nights leaves such an override out instead of failing.
    assert compute_nights("juz", {3: before}) == plain
    assert compute_nights("juz", {3: FIRST}) == plain


def test_a_one_verse_night_is_allowed():
    third = compute_nights("juz")[2]
    assert override_problem(third.from_key, third.from_key) is None
    changed = compute_nights("juz", {3: third.from_key})
    assert changed[2] == Night(3, third.from_key, third.from_key, "override")
    assert changed[3].from_key == META.next_key(third.from_key)
    assert_tiles_the_quran(changed)


@pytest.mark.parametrize("bad", ["", "abc", "2:287", "115:1", "114:7", "0:0", None])
def test_an_override_that_is_not_a_real_verse_is_rejected(bad):
    assert override_problem("2:142", bad) == "invalid"
    assert compute_nights("juz", {2: bad}) == compute_nights("juz")


def test_an_override_is_stored_in_its_plain_form():
    changed = compute_nights("juz", {2: " 2:0200 "})
    assert changed[1].to_key == "2:200"


# -- nothing runs past 114:6 ------------------------------------------------------


def test_nothing_runs_past_the_last_verse():
    for key in ("78:1", "100:9", "114:1", LAST):
        assert max_end(key) == LAST
        assert preset_end(key, 8) == LAST
        assert preset_end(key, 12) == LAST
    assert override_problem("78:1", LAST) is None
    assert override_problem("78:1", "114:7") == "invalid"
    assert override_problem("78:1", "115:1") == "invalid"
    assert override_problem(LAST, LAST) is None


def test_ending_the_last_night_early_adds_a_night_that_finishes_the_quran():
    plain = compute_nights("juz")
    changed = compute_nights("juz", {30: "100:1"})
    assert len(changed) == 31
    assert changed[:29] == plain[:29]
    assert changed[29] == Night(30, plain[29].from_key, "100:1", "override")
    assert changed[30] == Night(31, "100:2", LAST, "preset")
    assert_tiles_the_quran(changed)


def test_an_imam_who_falls_behind_still_reaches_the_khatm():
    # One short night after another for the whole month, then the preset's
    # last count carries on until the end.
    overrides = {}
    start = FIRST
    for number in range(1, 31):
        end = META.quarter_end(META.quarter_of(start) + 3)  # 4 quarters a night
        overrides[number] = end
        start = META.next_key(end)
    changed = compute_nights("juz", overrides)
    assert_tiles_the_quran(changed)
    assert len(changed) == 30 + 15  # 120 quarters left, 8 a night
    assert all(n.source == "preset" for n in changed[30:])
    assert all(quarters_spanned(n) == 8 for n in changed[30:])


def test_random_overrides_never_break_the_rules():
    rng = random.Random(20261210)
    for _ in range(150):
        preset = rng.choice(sorted(PRESETS))
        overrides = {
            rng.randint(1, 35): META.key(rng.randint(1, META.total_verses))
            for _ in range(rng.randint(0, 6))
        }
        night_list = compute_nights(preset, overrides)
        assert_tiles_the_quran(night_list)
        for night in night_list:
            assert quarters_spanned(night) <= MAX_QUARTERS_PER_NIGHT
            if night.source == "override":
                assert night.number in overrides
            elif night.number < len(night_list):
                assert quarters_spanned(night) == quarters_for_night(preset, night.number)


# -- frozen nights ----------------------------------------------------------------


def test_frozen_nights_are_kept_exactly_and_later_nights_follow_them():
    frozen = {1: ("1:1", "2:100"), 2: ("2:101", "2:210")}
    night_list = compute_nights("finish27", frozen=frozen)
    assert night_list[0] == Night(1, "1:1", "2:100", "frozen")
    assert night_list[1] == Night(2, "2:101", "2:210", "frozen")
    third = night_list[2]
    assert third.from_key == "2:211" and third.source == "preset"
    assert third.to_key == META.quarter_end(META.quarter_of("2:211") + 8)  # 9 quarters
    assert_tiles_the_quran(night_list)


def test_an_override_cannot_change_a_frozen_night():
    frozen = {1: ("1:1", "2:141"), 2: ("2:142", "2:252")}
    with_override = compute_nights("juz", {2: "2:200", 3: "3:50"}, frozen)
    assert with_override[1] == Night(2, "2:142", "2:252", "frozen")
    assert with_override[2] == Night(3, "2:253", "3:50", "override")
    assert_tiles_the_quran(with_override)


def test_a_frozen_khatm_stays_as_long_as_it_was():
    plain = compute_nights("finish27")
    frozen = {n.number: (n.from_key, n.to_key) for n in plain}
    # The preset changed afterwards: every night is frozen, so nothing moves.
    again = compute_nights("juz", {5: "4:100"}, frozen)
    assert [(n.from_key, n.to_key) for n in again] == [(n.from_key, n.to_key) for n in plain]
    assert all(n.source == "frozen" for n in again)


# -- a night with a start of its own (10 Dec 2026: masjids differ) -----------------------
#
# The lead may say where a night starts as well as where it ends. The helpers
# below state what must hold of any list of nights, whatever was passed in.


def moved(key: str, verses: int) -> str:
    """The verse ``verses`` after ``key`` (before it when negative), kept inside the Quran."""
    return META.key(max(1, min(META.total_verses, META.index(key) + verses)))


def assert_nights_are_sound(night_list: list[Night], starts=None, frozen=None) -> None:
    """No night is empty, backwards, too long or past the end, and the list is whole.

    ``starts`` and ``frozen`` are what ``compute_nights`` was given: a night
    named in neither must begin one ayah after the night before it.
    """
    starts, frozen = starts or {}, frozen or {}
    assert 1 <= len(night_list) <= MAX_NIGHTS
    assert [n.number for n in night_list] == list(range(1, len(night_list) + 1))
    for night in night_list:
        assert META.is_valid(night.from_key) and META.is_valid(night.to_key), night
        assert 1 <= META.index(night.from_key) <= META.index(night.to_key) <= META.total_verses, night
        if night.source != "frozen":
            assert quarters_spanned(night) <= MAX_QUARTERS_PER_NIGHT, night
    for earlier, later in zip(night_list, night_list[1:]):
        # Only the last night ends on the last verse.
        assert earlier.to_key != LAST, (earlier, later)
        if later.number not in starts and later.number not in frozen:
            assert later.from_key == META.next_key(earlier.to_key), (earlier, later)
    if night_list[0].number not in starts and 1 not in frozen:
        assert night_list[0].from_key == FIRST
    if len(night_list) < MAX_NIGHTS:
        assert night_list[-1].to_key == LAST


def test_any_real_verse_may_start_a_night():
    for key in (FIRST, "2:142", moved(FIRST, 1), META.prev_key(LAST), LAST):
        assert start_problem(key) is None
        assert range_problem(key, key) is None  # a one-verse night anywhere


@pytest.mark.parametrize("bad", ["", "abc", "2:0", "0:1", "115:1", "114:7", "1:1:1", None])
def test_a_start_that_is_not_a_real_verse_is_refused_and_left_out(bad):
    assert start_problem(bad) == "invalid_start"
    assert range_problem(bad, "2:10") == "invalid_start"
    for preset in sorted(PRESETS):
        assert compute_nights(preset, starts={3: bad}) == compute_nights(preset)


def _cap_cases() -> list[tuple[str, str, str | None]]:
    """(start, end, why not) at every edge: the two ends of the Quran and the 12-quarter cap."""
    cases: list[tuple[str, str, str | None]] = [
        (FIRST, FIRST, None),
        (LAST, LAST, None),
        (moved(FIRST, 1), FIRST, "before_start"),
        (LAST, META.prev_key(LAST), "before_start"),
        (LAST, FIRST, "before_start"),
        (FIRST, LAST, "too_long"),
        (LAST, "114:7", "invalid"),  # one past the last verse
        (LAST, "115:1", "invalid"),
        ("114:7", LAST, "invalid_start"),
        (META.prev_key(LAST), LAST, None),
    ]
    # Starts on a quarter, one verse into a quarter, and on a quarter's last verse.
    for quarter in (2, 9, 120, 228):
        on_boundary = META.quarter_start(quarter)
        for start in (on_boundary, META.next_key(on_boundary), META.quarter_end(quarter)):
            cap = max_end(start)
            assert cap == META.quarter_end(META.quarter_of(start) + MAX_QUARTERS_PER_NIGHT - 1)
            assert cap != LAST
            cases.append((start, cap, None))  # the cap exactly
            cases.append((start, META.next_key(cap), "too_long"))  # one verse over
            cases.append((start, start, None))
            cases.append((start, META.prev_key(start), "before_start"))
    # In the last 12 quarters the cap is the last verse itself, so nothing is ever too long.
    for quarter in (QUARTER_COUNT - MAX_QUARTERS_PER_NIGHT + 1, 235, QUARTER_COUNT):
        start = META.quarter_start(quarter)
        assert max_end(start) == LAST
        cases.append((start, LAST, None))
    return cases


@pytest.mark.parametrize("start, end, reason", _cap_cases())
def test_a_range_at_every_edge(start, end, reason):
    assert range_problem(start, end) == reason
    if reason != "invalid_start":
        assert override_problem(start, end) == reason  # the end's own check agrees


@pytest.mark.parametrize("preset", sorted(PRESETS))
@pytest.mark.parametrize(
    "night_number, shift",
    [
        (night_number, shift)
        for night_number in (1, 2, 5, 20, 26)
        for shift in (-900, -300, -37, -1, 1, 37, 300, 900)
        if night_number > 1 or shift > 0  # night 1 cannot start before the first verse
    ],
)
def test_a_start_moved_forward_or_back_shifts_everything_after_it(preset, night_number, shift):
    plain = compute_nights(preset)
    target = plain[night_number - 1]
    start = moved(target.from_key, shift)
    assert start != target.from_key
    changed = compute_nights(preset, starts={night_number: start})

    # The nights before it are untouched; the night itself starts where the lead said
    # and, its end left alone, ends where the preset ends a night starting there.
    assert changed[: night_number - 1] == plain[: night_number - 1]
    end = default_end(preset, night_number, start)
    assert end == preset_end(start, quarters_for_night(preset, night_number))
    assert changed[night_number - 1] == Night(night_number, start, end, "override")
    assert_nights_are_sound(changed, starts={night_number: start})

    # Every later night starts one ayah after the night before and keeps its own count.
    for earlier, later in zip(changed[night_number - 1 :], changed[night_number:]):
        assert later.from_key == META.next_key(earlier.to_key)
        assert later.source == "preset"
        assert later.to_key == default_end(preset, later.number, later.from_key)
        if later.number < len(changed):
            assert quarters_spanned(later) == quarters_for_night(preset, later.number)
    # Back makes the month longer, or leaves its length alone; forward never lengthens it.
    if shift < 0:
        assert len(changed) >= len(plain)
    else:
        assert len(changed) <= len(plain)
    # A big jump changes the number of nights outright.
    if shift <= -300 and night_number > 1:
        assert len(changed) > len(plain)
    if shift == 900:
        assert len(changed) < len(plain)


def test_a_start_and_an_end_together_are_one_range():
    # Night 5 of one juz a night, set to start mid-surah and end mid-quarter.
    start, end = "2:100", "2:180"
    assert range_problem(start, end) is None
    changed = compute_nights("juz", {5: end}, starts={5: start})
    plain = compute_nights("juz")
    assert changed[:4] == plain[:4]
    assert changed[4] == Night(5, start, end, "override")
    assert changed[5].from_key == META.next_key(end)
    assert_nights_are_sound(changed, starts={5: start})
    # Going back into surah 2 on night 5 makes the month longer: what is left is
    # recited 8 quarters a night, the part-quarter after the end counting as one.
    left = QUARTER_COUNT - META.quarter_of(changed[5].from_key) + 1
    assert len(changed) == 5 + -(-left // 8) > len(plain)


def test_a_start_at_the_first_verse_begins_the_quran_again():
    plain = compute_nights("juz")
    again = compute_nights("juz", starts={11: FIRST})
    assert again[:10] == plain[:10]
    assert again[10] == Night(11, FIRST, plain[0].to_key, "override")
    # From there the month is the whole plan once more, ten nights later.
    assert ranges_of(again[10:]) == ranges_of(plain)
    assert len(again) == 10 + len(plain)
    assert_nights_are_sound(again, starts={11: FIRST})


def ranges_of(night_list: list[Night]) -> list[tuple[str, str]]:
    return [(n.from_key, n.to_key) for n in night_list]


def test_a_start_at_the_last_verse_makes_that_night_the_last():
    for preset in sorted(PRESETS):
        plain = compute_nights(preset)
        changed = compute_nights(preset, starts={4: LAST})
        assert changed[:3] == plain[:3]
        assert changed[3] == Night(4, LAST, LAST, "override")
        assert len(changed) == 4  # nothing is left to recite, so no night follows
        assert_nights_are_sound(changed, starts={4: LAST})


def test_a_start_near_the_end_never_runs_past_the_last_verse():
    for start in ("78:1", META.quarter_start(240), META.prev_key(LAST)):
        changed = compute_nights("finish27", starts={2: start})
        assert changed[1] == Night(2, start, LAST, "override")
        assert len(changed) == 2
        # An end beyond the Quran is not a verse: it is left out, never followed.
        assert compute_nights("finish27", {2: "114:7"}, starts={2: start}) == changed
        assert compute_nights("finish27", {2: "115:1"}, starts={2: start}) == changed


def test_a_start_that_is_where_the_night_starts_anyway_changes_nothing():
    plain = compute_nights("finish29")
    for night in (plain[0], plain[6], plain[-1]):
        same = compute_nights("finish29", starts={night.number: night.from_key})
        assert same == plain
        assert same[night.number - 1].source == "preset"
        spelled = compute_nights("finish29", starts={night.number: f" {night.from_key} "})
        assert spelled == plain


def test_an_old_override_without_a_start_starts_as_planned():
    """A row saved before the start existed holds an end only: the night starts as before."""
    for preset in sorted(PRESETS):
        third = compute_nights(preset)[2]
        end = moved(third.from_key, 25)
        old = compute_nights(preset, {3: end})
        assert old[2] == Night(3, third.from_key, end, "override")
        assert compute_nights(preset, {3: end}, starts=None) == old
        assert compute_nights(preset, {3: end}, starts={}) == old
        assert compute_nights(preset, {3: end}, None, None) == old  # the call as it always was
        assert_tiles_the_quran(old)


def test_an_end_that_no_longer_fits_a_moved_start_is_left_out_or_cut_back():
    plain = compute_nights("juz")
    third = plain[2]
    # The end sits before the new start: the night gets the preset's end from its start.
    start = moved(third.to_key, 40)
    stale = compute_nights("juz", {3: third.to_key}, starts={3: start})
    assert stale[2] == Night(3, start, default_end("juz", 3, start), "override")
    # The end is further than 12 quarters from the new start: cut back to the cap.
    early = moved(third.from_key, -2000)
    cut = compute_nights("juz", {3: third.to_key}, starts={3: early})
    assert override_problem(early, third.to_key) == "too_long"
    assert cut[2] == Night(3, early, max_end(early), "override")
    for night_list, start_key in ((stale, start), (cut, early)):
        assert_nights_are_sound(night_list, starts={3: start_key})


def test_a_start_cannot_change_a_frozen_night_and_the_next_night_follows_the_record():
    frozen = {1: ("1:1", "2:141"), 2: ("4:1", "4:100")}  # night 2 was recited from a start of its own
    night_list = compute_nights("juz", starts={1: "9:1", 2: "10:1"}, frozen=frozen)
    assert night_list[0] == Night(1, "1:1", "2:141", "frozen")
    assert night_list[1] == Night(2, "4:1", "4:100", "frozen")
    assert night_list[2].from_key == "4:101" and night_list[2].source == "preset"
    assert_nights_are_sound(night_list, starts={1: "9:1", 2: "10:1"}, frozen=frozen)


def test_a_start_set_for_a_night_after_the_khatm_is_never_reached():
    plain = compute_nights("juz")
    after = len(plain) + 1
    assert compute_nights("juz", starts={after: "2:1", after + 5: FIRST}) == plain
    assert compute_nights("juz", {after: "2:50"}, starts={after: "2:1"}) == plain


def test_starts_on_several_nights_each_apply_to_their_own_night():
    starts = {2: "3:1", 4: "2:1", 9: "50:1"}
    night_list = compute_nights("finish29", {4: "2:20"}, starts=starts)
    assert night_list[1].from_key == "3:1"
    assert night_list[2].from_key == META.next_key(night_list[1].to_key)
    assert night_list[3] == Night(4, "2:1", "2:20", "override")
    assert night_list[4].from_key == "2:21"
    assert night_list[8].from_key == "50:1"
    assert [n.number for n in night_list if n.source == "override"] == [2, 4, 9]
    assert_nights_are_sound(night_list, starts=starts)


def test_the_helpers_for_the_leads_page():
    assert juz_start(1) == FIRST
    for juz in (2, 15, 30):
        assert juz_start(juz) == META.quarter_start((juz - 1) * QUARTERS_PER_JUZ + 1)
        assert META.juz_of(juz_start(juz)) == juz
        assert META.juz_of(META.prev_key(juz_start(juz))) == juz - 1
    for bad in (0, 31, -1):
        with pytest.raises(ValueError):
            juz_start(bad)
    # A whole juz is 8 quarters; a whole night of the plan is its own count.
    assert quarters_covered(juz_start(2), META.prev_key(juz_start(3))) == pytest.approx(8)
    assert quarters_covered(FIRST, LAST) == pytest.approx(QUARTER_COUNT)
    assert 0 < quarters_covered("2:255", "2:255") < 0.5  # one verse is a sliver of a quarter
    for night in compute_nights("finish27"):
        assert quarters_covered(night.from_key, night.to_key) == pytest.approx(
            quarters_for_night("finish27", night.number)
        )
    assert default_end("juz", 2, "2:142") == "2:252"


def test_random_starts_ends_and_frozen_nights_never_break_the_rules():
    """A sweep: whatever is passed in, no night is empty, backwards, too long or past the end."""
    rng = random.Random(1447)

    def any_key() -> str:
        return META.key(rng.randint(1, META.total_verses))

    longest = 0
    for _ in range(400):
        preset = rng.choice(sorted(PRESETS))
        ends = {rng.randint(1, 45): any_key() for _ in range(rng.randint(0, 8))}
        starts = {rng.randint(1, 45): any_key() for _ in range(rng.randint(0, 8))}
        # Now and then a key that is no verse at all, and the two ends of the Quran.
        for bucket in (ends, starts):
            if rng.random() < 0.2:
                bucket[rng.randint(1, 45)] = rng.choice(["", "0:0", "115:1", "2:999", FIRST, LAST])
        # The first few nights already recited, as an earlier calculation gave them.
        earlier = compute_nights(
            rng.choice(sorted(PRESETS)),
            {rng.randint(1, 10): any_key() for _ in range(rng.randint(0, 3))},
            starts={rng.randint(1, 10): any_key() for _ in range(rng.randint(0, 3))},
        )
        frozen = {n.number: (n.from_key, n.to_key) for n in earlier[: rng.randint(0, min(12, len(earlier)))]}

        night_list = compute_nights(preset, ends, frozen, starts=starts)
        assert_nights_are_sound(night_list, starts=starts, frozen=frozen)
        assert night_list[-1].to_key == LAST  # every month here reaches the khatm
        for night in night_list:
            if night.number in frozen:
                assert (night.from_key, night.to_key, night.source) == (*frozen[night.number], "frozen")
            elif night.source == "preset":
                assert night.to_key == default_end(preset, night.number, night.from_key)
            else:
                assert night.number in ends or night.number in starts
        longest = max(longest, len(night_list))
        # The same input gives the same answer: the function keeps nothing between calls.
        assert compute_nights(preset, dict(ends), dict(frozen), starts=dict(starts)) == night_list
    assert 30 < longest < MAX_NIGHTS


def test_the_calculation_always_ends_even_when_every_night_jumps_back():
    """Nothing the lead can save makes the list endless: it stops at MAX_NIGHTS at the latest."""
    always_back = {number: FIRST for number in range(1, 3 * MAX_NIGHTS)}
    night_list = compute_nights("juz", starts=always_back)
    assert len(night_list) == MAX_NIGHTS
    assert all((n.from_key, n.to_key) == (FIRST, "2:141") for n in night_list)
    assert_nights_are_sound(night_list, starts=always_back)

    one_verse_a_night = {number: FIRST for number in range(1, 3 * MAX_NIGHTS)}
    night_list = compute_nights("finish27", one_verse_a_night, starts=always_back)
    assert len(night_list) == MAX_NIGHTS
    assert all((n.from_key, n.to_key) == (FIRST, FIRST) for n in night_list)

    # Once the starts run out the month finishes by the preset, however far back the last one went.
    some = {number: FIRST for number in range(1, 200)}
    night_list = compute_nights("juz", starts=some)
    assert len(night_list) == 199 + NIGHT_COUNTS["juz"] - 1
    assert night_list[-1].to_key == LAST
