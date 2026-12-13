"""The Ramadan plan: a mosque's month (``/m/<slug>/plan``) and a plan of one's own (``/plan``).

No scripture here: the pages show no verse text. Surah names come from the
saved API responses in tests/fixtures (``helpers_reader.add_chapters``), and
every range and size is checked against ``nights.compute_nights`` and
``quran_meta``, never against a typed number.
"""

from __future__ import annotations

import html as html_lib
import re
import string
from datetime import date, timedelta
from pathlib import Path

import helpers_reader as h
import pytest
from helpers_lead import make_mosque as make_lead_mosque
from helpers_lead import sign_in

from app import nights, plan, schedule, viewmodel
from app.i18n import t
from app.models import Mosque, NightSnapshot, Primer
from app.quran_meta import QUARTERS_PER_JUZ, get_meta
from app.strings import plan as plan_strings

META = get_meta()
APP = Path(__file__).resolve().parent.parent / "app"
START = date(2027, 2, 17)


def get(client, path: str):
    response = client.get(path)
    return response, html_lib.unescape(response.get_data(as_text=True))


def rows(text: str) -> dict[int, str]:
    """Each night's row on the page, by its number."""
    found = {}
    if 'class="plan-nights"' not in text:
        return found
    listed = text.split('class="plan-nights"', 1)[1].split("</ol>", 1)[0]
    for part in listed.split('<li class="plan-night')[1:]:
        number = re.match(r'[^"]*" id="night-(\d+)"', part)
        found[int(number.group(1))] = '<li class="plan-night' + part
    return found


def row_range(row: str) -> tuple[str, str]:
    keys = re.findall(r'<bdi class="ref-key">([^<]+)</bdi>', row.split('class="plan-night-range"', 1)[1])
    return keys[0], keys[1]


def links(row: str) -> list[str]:
    return re.findall(r'<a class="quiet-button" href="([^"]+)"', row)


def free(page: str, night) -> str:
    return f"/{page}?from={night.from_key}&to={night.to_key}"


def own(**query) -> str:
    """A /plan address; ``stop`` may be a list."""
    parts = []
    for name, value in query.items():
        for one in value if isinstance(value, list) else [value]:
            parts.append(f"{name}={one}")
    return "/plan?" + "&".join(parts)


def tag(row: str, state: str) -> bool:
    return f'plan-tag plan-tag--{state}"' in row


# -- a mosque's month ------------------------------------------------------------------


@pytest.mark.parametrize("preset", sorted(nights.PRESETS))
def test_the_mosque_page_lists_every_night_of_each_preset(client, session, preset):
    h.add_chapters(session)
    mosque = make_lead_mosque(session, "masjid", preset=preset, night=3)
    response, text = get(client, "/m/masjid/plan")
    assert response.status_code == 200
    planned = nights.compute_nights(preset)
    shown = rows(text)
    assert sorted(shown) == [n.number for n in planned]
    for night in planned:
        row = shown[night.number]
        assert row_range(row) == (night.from_key, night.to_key)
        assert plan.size_text(night.from_key, night.to_key, "en") in row
    assert t("en", "plan_pace", pace=t("en", f"plan_pace_{preset}")) in text
    last = planned[-1].number
    assert tag(shown[last], "khatm") and sum(tag(row, "khatm") for row in shown.values()) == 1
    khatm = viewmodel.format_date(mosque.first_night + timedelta(days=last - 1), "en")
    assert t("en", "plan_khatm_date", night=f"Night {last}", date=khatm) in text
    assert t("en", "plan_follow") in text
    # The surah names come from the stored chapters.
    assert "Al-Baqarah" in shown[2]


def test_a_nights_size_counts_quarters_and_names_the_share_of_a_juz(client, session):
    one_juz = nights.compute_nights("juz")[0]
    assert plan.size_text(one_juz.from_key, one_juz.to_key, "en") == t(
        "en", "plan_size_many", n=QUARTERS_PER_JUZ, juz="1"
    )
    first = nights.compute_nights("finish27")[0]
    quarters = nights.quarters_for_night("finish27", 1)
    assert plan.size_text(first.from_key, first.to_key, "en") == t(
        "en", "plan_size_many", n=quarters, juz=f"{quarters // QUARTERS_PER_JUZ} {quarters % QUARTERS_PER_JUZ}/8"
    )
    # On a right-to-left page "1 1/8" stays one left-to-right number.
    urdu = plan.size_text(first.from_key, first.to_key, "ur")
    assert f"\u20661\u2002{quarters % QUARTERS_PER_JUZ}/8\u2069" in urdu
    one_verse = META.quarter_start(3)
    assert plan.size_text(one_verse, one_verse, "en") == t("en", "plan_size_small")
    second = META.quarter_end(2)
    assert plan.size_text(META.quarter_start(1), second, "en") == t("en", "plan_size_two")
    assert plan.size_text(META.quarter_start(1), META.quarter_end(1), "ar") == t("ar", "plan_size_one")


def test_tonight_past_and_planned_nights_are_marked(client, session):
    h.add_chapters(session)
    mosque = make_lead_mosque(session, "masjid", night=5)
    _, text = get(client, "/m/masjid/plan")
    shown = rows(text)
    for number, row in shown.items():
        state = "past" if number < 5 else "tonight" if number == 5 else "planned"
        assert f'class="plan-night plan-night--{state}' in row, number
        assert tag(row, state), number
        assert ('<details class="plan-night-box" open>' in row) == (state == "tonight")
    assert t("en", "plan_state_past") in shown[1] and t("en", "plan_state_planned") in shown[6]
    assert 'href="#night-5"' in text and t("en", "plan_jump_tonight", night="Night 5") in text
    # Each night with a date carries it.
    fifth = mosque.first_night + timedelta(days=4)
    assert plan.short_date(fifth, "en") in shown[5]
    assert f'data-date="{fifth.isoformat()}"' in shown[5]


def test_before_the_first_night_and_after_the_khatm(client, session):
    h.add_chapters(session)
    soon = make_lead_mosque(session, "soon", night=-4)
    _, text = get(client, "/m/soon/plan")
    assert all(tag(row, "planned") for row in rows(text).values())
    assert t("en", "plan_starts", date=viewmodel.format_date(soon.first_night, "en")) in text
    assert "#night-" not in text.split('class="plan-nights"')[0]  # no tonight to jump to

    make_lead_mosque(session, "done", night=40)
    _, text = get(client, "/m/done/plan")
    shown = rows(text)
    assert all(tag(row, "past") for row in shown.values())
    assert t("en", "reader_complete_heading") in text
    assert all(f'href="/m/done/night/{n}"' in row for n, row in shown.items())
    assert 'class="button button--gold" href="/m/done/nights"' in text


def test_a_night_the_lead_changed_is_marked_and_the_nights_after_it_follow(client, session):
    h.add_chapters(session)
    mosque = make_lead_mosque(session, "masjid", night=2)
    planned = nights.compute_nights("juz")
    early = META.prev_key(META.prev_key(planned[1].to_key))
    schedule.set_tonight_end(session, mosque, early)
    _, text = get(client, "/m/masjid/plan")
    shown = rows(text)
    assert tag(shown[2], "changed") and row_range(shown[2]) == (planned[1].from_key, early)
    assert not tag(shown[1], "changed") and not tag(shown[3], "changed")
    assert row_range(shown[3])[0] == META.next_key(early)  # night 3 starts one ayah after it

    # A day later, night 2 is a frozen past night that differs from the preset: still marked.
    mosque = session.query(Mosque).filter_by(slug="masjid").one()
    mosque.first_night -= timedelta(days=1)
    session.commit()
    _, text = get(client, "/m/masjid/plan")
    shown = rows(text)
    assert tag(shown[2], "past") and tag(shown[2], "changed")
    assert tag(shown[3], "tonight") and not tag(shown[3], "changed")
    assert session.query(NightSnapshot).filter_by(mosque_id=mosque.id, night=2).one().to_key == early


def test_changed_nights_compares_each_frozen_night_with_the_preset_where_it_stands():
    planned = nights.compute_nights("juz")
    frozen = [nights.Night(n.number, n.from_key, n.to_key, "frozen") for n in planned]
    assert plan.changed_nights(frozen, "juz", META) == set()
    # Night 2 ends early; night 3 follows from it with the preset's own end.
    early = META.prev_key(planned[1].to_key)
    later = nights.compute_nights("juz", {2: early})
    frozen = [nights.Night(n.number, n.from_key, n.to_key, "frozen") for n in later]
    assert plan.changed_nights(frozen, "juz", META) == {2}
    # An override is marked whatever it holds.
    assert plan.changed_nights([nights.Night(1, "1:1", planned[0].to_key, "override")], "juz", META) == {1}


def test_links_for_open_and_not_yet_open_nights(client, session):
    h.add_chapters(session)
    make_lead_mosque(session, "masjid", night=4)
    _, text = get(client, "/m/masjid/plan")
    shown = rows(text)
    planned = nights.compute_nights("juz")
    for night in planned:
        found = links(shown[night.number])
        n = night.number
        if n < 4:
            assert found == [f"/m/masjid/night/{n}", f"/m/masjid/night/{n}/words", f"/m/masjid/night/{n}/listen"]
        elif n == 4:
            assert found == ["/m/masjid/tonight", "/m/masjid/night/4/words", "/m/masjid/night/4/listen"]
        else:
            assert found == [free("words", night), free("listen", night)]
    assert 'href="/plan"' in text  # a plan of one's own


def test_the_demo_opens_every_night(client, session):
    h.add_chapters(session)
    h.make_mosque(session, "demo", name="Demo Masjid", fixed_night=8)
    _, text = get(client, "/m/demo/plan")
    shown = rows(text)
    assert len(shown) == len(nights.compute_nights("juz"))
    for n, row in shown.items():
        found = links(row)
        assert f"/m/demo/night/{n}/words" in found and f"/m/demo/night/{n}/listen" in found
        assert ("/m/demo/night/" + str(n) in found) == (n < 8)
    assert "/m/demo/tonight" in links(shown[8])
    assert "data-date=" not in text  # the demo's night is fixed: no dates


def test_the_lead_sees_a_link_to_the_edit_page(client, session):
    make_lead_mosque(session, "masjid", night=3)
    _, text = get(client, "/m/masjid/plan")
    assert "/m/masjid/edit" not in text
    sign_in(client, "masjid")
    _, text = get(client, "/m/masjid/plan")
    assert 'href="/m/masjid/edit"' in text and t("en", "plan_lead_edit") in text


def test_an_unknown_mosque_and_no_writing(client, session):
    response, _ = get(client, "/m/nowhere/plan")
    assert response.status_code == 404
    make_lead_mosque(session, "masjid", night=3)
    response = client.get("/m/masjid/plan")
    assert response.headers["Cache-Control"] == "no-cache"
    session.expire_all()
    assert session.query(Primer).count() == 0


# -- a plan of one's own ------------------------------------------------------------------


def test_the_bare_page_offers_the_three_paces_and_no_list(client, session):
    response, text = get(client, "/plan")
    assert response.status_code == 200
    assert rows(text) == {}
    assert [m for m in re.findall(r'name="pace" value="([a-z0-9]+)"', text)] == list(plan.PACES)
    assert set(plan.PACES) <= set(nights.PRESETS)
    for pace in plan.PACES:
        assert t("en", "plan_pace_nights", n=len(nights.compute_nights(pace))) in text
    assert "data-plan-saved hidden" in text  # plan.js shows it when the phone remembers a plan
    assert 'method="get" action="/plan"' in text
    assert "js/plan.js" in text
    session.expire_all()
    assert session.query(Mosque).count() == 0  # nothing is stored


@pytest.mark.parametrize("pace", plan.PACES)
def test_each_pace_lists_its_nights_with_dates(client, session, pace):
    h.add_chapters(session)
    response, text = get(client, own(pace=pace, start=START.isoformat()))
    assert response.status_code == 200
    planned = nights.compute_nights(pace)
    shown = rows(text)
    assert sorted(shown) == [n.number for n in planned]
    for night in planned:
        row = shown[night.number]
        day = START + timedelta(days=night.number - 1)
        assert row_range(row) == (night.from_key, night.to_key)
        assert f'data-date="{day.isoformat()}"' in row and plan.short_date(day, "en") in row
        assert links(row) == [free("words", night), free("listen", night)]
        assert not tag(row, "changed")
    last = START + timedelta(days=len(planned) - 1)
    assert t("en", "plan_khatm_date", night=f"Night {len(planned)}", date=viewmodel.format_date(last, "en")) in text
    assert f'data-plan-address="{own(pace=pace, start=START.isoformat())}"' in text
    # Tonight is the phone's to pick: the server marks none.
    assert "data-tonight-tag hidden" in shown[1] and "is-tonight" not in text


def test_without_a_date_the_nights_have_none(client, session):
    _, text = get(client, own(pace="juz"))
    assert len(rows(text)) == len(nights.compute_nights("juz")) and "data-date=" not in text
    assert t("en", "plan_khatm", night="Night 30") in text


def test_a_stop_moves_that_nights_end_and_the_nights_after_follow(client, session):
    planned = nights.compute_nights("finish29")
    stop = META.prev_key(planned[2].to_key)  # night 3 ended a verse early
    expected = nights.compute_nights("finish29", {3: stop})
    later_stop = META.next_key(META.next_key(expected[6].to_key))  # night 7 ran two verses on
    expected = nights.compute_nights("finish29", {3: stop, 7: later_stop})
    address = own(pace="finish29", stop=[f"7:{later_stop}", f"3:{stop}"])
    response, text = get(client, address)
    assert response.status_code == 200
    shown = rows(text)
    assert sorted(shown) == [n.number for n in expected]
    for night in expected:
        assert row_range(shown[night.number]) == (night.from_key, night.to_key)
    # Each later night starts one ayah after the night before and keeps its own size.
    assert row_range(shown[4])[0] == META.next_key(stop)
    assert row_range(shown[4])[1] == nights.default_end("finish29", 4, META.next_key(stop))
    assert {n for n, row in shown.items() if tag(row, "changed")} == {3, 7}
    assert t("en", "plan_own_stopped_plan", verse=stop, plan=planned[2].to_key) in shown[3]
    # The plan's own address holds the stops in night order; undo drops one.
    canonical = own(pace="finish29", stop=[f"3:{stop}", f"7:{later_stop}"])
    assert f'data-plan-address="{canonical}"' in text
    assert f'href="{own(pace="finish29", stop=[f"7:{later_stop}"])}#night-3"' in shown[3]
    # The stop form of night 5 carries the other stops, and night 5's current end.
    form = shown[5].split("<form", 1)[1]
    assert 'value="3:' in form and 'value="7:' in form and 'name="night" value="5"' in form
    surah, ayah = META.parse(expected[4].to_key)
    assert f'name="surah" value="{surah}"' in form and f'name="ayah" value="{ayah}"' in form


def test_a_stop_past_the_cap_is_refused_and_says_why(client, session):
    planned = nights.compute_nights("juz")
    start = planned[1].from_key
    most = nights.max_end(start)
    too_far = META.next_key(most)
    _, text = get(client, own(pace="juz", stop=f"2:{too_far}"))
    shown = rows(text)
    message = t(
        "en", "plan_err_stop_too_long", n=2, verse=too_far, start=start, most=most,
        limit=nights.MAX_QUARTERS_PER_NIGHT,
    )
    assert message in shown[2] and '<details class="plan-night-box" open>' in shown[2]
    assert t("en", "plan_err_stops_marked") in text
    assert row_range(shown[2]) == (planned[1].from_key, planned[1].to_key)  # the plan is unchanged
    assert 'data-plan-address="/plan?pace=juz"' in text
    # The longest night allowed is taken.
    _, text = get(client, own(pace="juz", stop=f"2:{most}"))
    assert row_range(rows(text)[2]) == (start, most)
    assert nights.quarters_covered(start, most) <= nights.MAX_QUARTERS_PER_NIGHT


def test_the_stop_form_sends_the_reader_to_the_plans_address(client, session):
    planned = nights.compute_nights("juz")
    surah, ayah = META.parse(META.prev_key(planned[3].to_key))
    response = client.get(f"/plan?pace=juz&start=2027-02-17&stop=2:{planned[1].to_key}&night=4&surah={surah}&ayah={ayah}")
    assert response.status_code == 303
    assert response.headers["Location"].endswith(
        f"/plan?pace=juz&start=2027-02-17&stop=2:{planned[1].to_key}&stop=4:{surah}:{ayah}#night-4"
    )
    # A stop for a night that already had one takes its place.
    response = client.get(f"/plan?pace=juz&stop=4:{planned[3].to_key}&night=4&surah={surah}&ayah={ayah}")
    assert response.headers["Location"].endswith(f"/plan?pace=juz&stop=4:{surah}:{ayah}#night-4")


def test_a_refused_stop_form_keeps_what_was_typed(client, session):
    planned = nights.compute_nights("juz")
    before = META.prev_key(planned[3].from_key)
    surah, ayah = META.parse(before)
    response, text = get(client, f"/plan?pace=juz&night=4&surah={surah}&ayah={ayah}")
    assert response.status_code == 200
    row = rows(text)[4]
    assert t("en", "plan_err_stop_before", n=4, start=planned[3].from_key, verse=before) in row
    assert '<details class="plan-stop" open>' in row
    assert f'name="surah" value="{surah}"' in row and f'name="ayah" value="{ayah}"' in row
    assert 'data-plan-address="/plan?pace=juz"' in text


@pytest.mark.parametrize(
    "address, message",
    [
        ("/plan?pace=fast", t("en", "plan_err_pace")),
        ("/plan?pace=juz&start=2027-02-30", t("en", "plan_err_date")),
        ("/plan?pace=juz&start=17/02/2027", t("en", "plan_err_date")),
        ("/plan?pace=juz&start=9999-12-31", t("en", "plan_err_date")),
        ("/plan?pace=juz&stop=abc", t("en", "plan_err_stop_unread", stop="abc")),
        ("/plan?pace=juz&stop=0:1:1", t("en", "plan_err_stop_unread", stop="0:1:1")),
        ("/plan?pace=juz&stop=2:-3:1", t("en", "plan_err_stop_unread", stop="2:-3:1")),
        ("/plan?pace=juz&stop=2:115:1", t("en", "plan_err_stop_invalid", n=2, verse="115:1")),
        ("/plan?pace=juz&stop=99:1:1", t("en", "plan_err_stop_no_night", n=99)),
        ("/plan?pace=juz&night=x&surah=2&ayah=1", t("en", "plan_err_stop_unread", stop="x:2:1")),
    ],
)
def test_bad_input_is_answered_without_a_crash(client, session, address, message):
    response, text = get(client, address)
    assert response.status_code == 200
    assert message in text


def test_an_unknown_pace_shows_no_list_and_a_bad_date_shows_no_dates(client, session):
    _, text = get(client, "/plan?pace=fast&stop=2:2:200")
    assert rows(text) == {} and 'name="stop" value="2:2:200"' in text  # carried along to the pace form
    _, text = get(client, "/plan?pace=juz&start=nonsense")
    assert len(rows(text)) == len(nights.compute_nights("juz")) and "data-date=" not in text


def test_too_many_stops_are_cut_short(client, session):
    address = "/plan?pace=juz&" + "&".join(f"stop=1:1:{n}" for n in range(1, plan.MAX_STOPS + 20))
    response, text = get(client, address)
    assert response.status_code == 200
    assert t("en", "plan_err_too_many", n=plan.MAX_STOPS) in text


def test_read_stop_reads_only_its_shape():
    assert plan.read_stop("7:5:50") == (7, "5:50")
    assert plan.read_stop(" 7:5:50 ") == (7, "5:50")
    for bad in ("", "7:5", "7:5:50:1", "a:b:c", "7:5:5.0", "0:1:1", "1:1:" + "9" * 40, "²:1:1"):
        assert plan.read_stop(bad) is None, bad
    assert plan.read_start("2027-02-17") == START
    assert plan.read_start("1999-12-31") is None and plan.read_start("") is None


# -- three languages -----------------------------------------------------------------------


@pytest.mark.parametrize("language", ["en", "ar", "ur"])
def test_both_pages_render_in_each_language(client, session, language):
    h.add_chapters(session)
    make_lead_mosque(session, "masjid", night=3)
    direction = "rtl" if language in ("ar", "ur") else "ltr"
    for path in (f"/m/masjid/plan?lang={language}", f"/plan?lang={language}&pace=finish27&start=2027-02-17&stop=1:2:100"):
        response, text = get(client, path)
        assert response.status_code == 200
        assert f'<html lang="{language}" dir="{direction}">' in text
        assert t(language, "plan_link_words") in text and t(language, "plan_size_note") in text
        assert viewmodel.night_label(2, language) in text
        if language != "en":
            assert t("en", "plan_link_words") not in text
    _, text = get(client, f"/plan?lang={language}&pace=bad")
    assert t(language, "plan_err_pace") in text
    # Surah names on Arabic and Urdu pages are the stored Arabic names, marked as Arabic.
    if language != "en":
        _, text = get(client, f"/m/masjid/plan?lang={language}")
        assert 'class="ref-name" lang="ar" dir="rtl" translate="no"' in text


TASHKEEL = re.compile("[ً-ٰٟ]")


def placeholders(text: str) -> list[str]:
    return sorted(name for _, name, _, _ in string.Formatter().parse(text) if name is not None)


def test_the_strings_follow_the_rules_of_the_other_string_modules():
    english, urdu, arabic = (plan_strings.STRINGS[code] for code in ("en", "ur", "ar"))
    assert list(urdu) == list(english) and list(arabic) == list(english)
    assert all(key.startswith("plan_") for key in english)
    for key, value in english.items():
        for other in (urdu[key], arabic[key]):
            assert other.strip() and placeholders(other) == placeholders(value), key
    for key, value in arabic.items():
        bare = re.sub(r"\{[a-z_]*\}", " ", value)
        assert not re.search("[A-Za-z]", bare), key
        assert not re.search(r"[,;?]", bare), key
        assert not re.search("[٠-٩۰-۹]", value), key
        assert not TASHKEEL.search(value), key
        assert re.search("[ء-ي]", value), key
    for key, value in urdu.items():
        assert not re.search("[٠-٩۰-۹]", value), key
    # A count that can be 1 or 2 has its own line in each language.
    for key in ("plan_size_one", "plan_size_two", "plan_size_many"):
        assert all(key in plan_strings.STRINGS[code] for code in ("en", "ur", "ar"))


def test_the_script_keeps_the_plan_in_this_browser_only():
    script = (APP / "static" / "js" / "plan.js").read_text(encoding="utf-8")
    assert "'tp-plan'" in script
    assert "fetch(" not in script and "XMLHttpRequest" not in script  # nothing reaches the server
    css = (APP / "static" / "css" / "plan.css").read_text(encoding="utf-8")
    assert "!important" not in css
