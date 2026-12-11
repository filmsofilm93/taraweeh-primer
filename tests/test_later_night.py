"""A night after tonight is a later night, never "a past night" (11 Dec 2026).

The demo mosque is fixed on night 8 and opens every night up to the khatm, so
judges open nights it has not reached. Such a night used to carry the past
night's wording. Now:

* the cover's pill says "A later night";
* the trust line names the mosque's plan (nobody has set that night's range);
* the Share card says the night is still to come, and the last night
  "completes" the khatm where a past one "completed" it;
* everything else a night that is not tonight says ("This night in brief",
  "Share this night", "The night after") is true of a later night and stays.

Nights before tonight, tonight itself and every real mosque are untouched: a
real mosque still answers 404 for a night it has not reached.

Every string a primer carries here is a placeholder in square brackets.
"""

from __future__ import annotations

import html
import re

import pytest

from app import demo, viewmodel
from app.i18n import t
from app.schedule import BEFORE, COMPLETE
from app.viewmodel import build_night, night_label
from tests import helpers_reader as h
from tests.helpers_lead import make_mosque as make_real_mosque

LANGUAGES = ("en", "ur")
DEMO_PIN = "246813"  # made up for the tests
#: Nights of the one-juz plan that the tests give a primer: a past one, tonight, a later one, the last.
SPANS = {5: ("4:24", "4:147"), 8: ("6:111", "7:87"), 12: ("11:6", "12:52"), 30: ("78:1", "114:6")}


@pytest.fixture(autouse=True)
def _simple_find(monkeypatch):
    """These tests are about pages, not about how the generation queue finds a primer."""
    h.use_simple_find(monkeypatch)


def seed(session, numbers=tuple(SPANS)) -> None:
    """A small ready primer, in both languages, for each of these nights of the plan."""
    for number in numbers:
        span = SPANS[number]
        for language in LANGUAGES:
            h.add_primer(
                session,
                {"range": {"from": span[0], "to": span[1]}, "summary": f"[{language} summary of night {number}]"},
                language=language,
                span=span,
            )


def read(client, path: str, status: int = 200) -> str:
    response = client.get(path)
    assert response.status_code == status, path
    return html.unescape(response.get_data(as_text=True))


def words(text: str) -> str:
    """The page as a person reads it: no tags, single spaces."""
    return " ".join(re.sub(r"<[^>]+>", " ", text).split())


def plan_line(language: str) -> str:
    return t(language, "reader_trust_plan", plan=t(language, "reader_preset_juz"))


def pill(language: str, key: str) -> str:
    """The cover's quiet pill with this string in it.

    Looked for as an element: in Urdu the words of the past pill also begin the
    "Past nights" link, which every night's page carries.
    """
    return f'<p class="pill pill--quiet">{t(language, key)}</p>'


# -- the view ---------------------------------------------------------------------------------


def test_only_a_night_after_tonight_is_a_later_night(session):
    mosque = h.make_mosque(session, fixed_night=8)
    seed(session)
    schedule = h.make_schedule(mosque, tonight=8)
    past, tonight, later = (build_night(session, mosque, schedule, number, "en") for number in (5, 8, 12))
    assert (past.is_tonight, past.is_later) == (False, False)
    assert (tonight.is_tonight, tonight.is_later) == (True, False)
    assert (later.is_tonight, later.is_later) == (False, True)
    # A later night is read like any other night that is not tonight.
    assert later.state == viewmodel.PAST and later.is_ready and later.cards == past.cards

    assert past.trust_line == t("en", "reader_trust_past")
    assert later.trust_line == plan_line("en") == "Range from the mosque's plan: one juz a night"
    assert tonight.trust_line == plan_line("en")  # this mosque's range was never set by hand
    # Both close with the range of the night after.
    assert past.next_label == later.next_label == t("en", "reader_closing_next")
    assert tonight.next_label == t("en", "reader_closing_tomorrow")


def test_before_the_first_night_every_night_is_a_later_one_and_after_the_khatm_none_is(session):
    mosque = h.make_mosque(session, fixed_night=8)
    seed(session, (5, 30))
    before = h.make_schedule(mosque, tonight=0, state=BEFORE)
    assert build_night(session, mosque, before, 5, "en").is_later
    done = h.make_schedule(mosque, tonight=31, state=COMPLETE)
    last = build_night(session, mosque, done, 30, "en")
    assert not last.is_later and not last.is_tonight
    assert last.trust_line == t("en", "reader_trust_past")
    assert last.next_label == t("en", "reader_closing_last")


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_last_night_completes_the_khatm_until_it_has_completed_it(session, language):
    mosque = h.make_mosque(session, fixed_night=8)
    seed(session, (30,))
    closing = {
        tonight: build_night(session, mosque, h.make_schedule(mosque, tonight=tonight), 30, language).next_label
        for tonight in (8, 30)
    }
    done = h.make_schedule(mosque, tonight=31, state=COMPLETE)
    closing["done"] = build_night(session, mosque, done, 30, language).next_label
    assert closing[8] == t(language, "reader_closing_last_later")  # still ahead
    assert closing[30] == t(language, "reader_closing_last_tonight")
    assert closing["done"] == t(language, "reader_closing_last")
    assert len(set(closing.values())) == 3


def test_the_trust_line_of_a_later_night_names_the_plan_whatever_was_set_for_tonight(session):
    from datetime import datetime, timezone

    mosque = h.make_mosque(session, fixed_night=8, preset="finish27")
    mosque.range_set_at = datetime(2026, 12, 8, 20, 0, tzinfo=timezone.utc)
    for language in LANGUAGES:
        line = viewmodel.trust_line(mosque, language, is_tonight=False, is_later=True)
        assert line == t(language, "reader_trust_plan", plan=t(language, "reader_preset_finish27"))
        assert viewmodel.trust_line(mosque, language, is_tonight=False) == t(language, "reader_trust_past")


# -- the demo's pages -------------------------------------------------------------------------


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_later_night_of_the_demo_says_what_it_is(client, session, language):
    assert demo.ensure_demo(session, DEMO_PIN) is not None
    seed(session)
    text = read(client, f"/m/demo/night/12?lang={language}")
    said = words(text)
    label = night_label(12, language)

    # The pill, and no word of a past night.
    assert pill(language, "reader_later_night_tag") in text
    assert pill(language, "reader_past_night_tag") not in text and text.count('class="pill pill--quiet"') == 1
    # The range is the plan's: on the cover and again on "How this was made".
    assert said.count(plan_line(language)) == 2
    assert t(language, "reader_trust_past") not in said
    # The Share card: still to come, with the range of the night after it.
    assert t(language, "reader_share_heading_later", night=label) in said
    assert t(language, "reader_share_heading_past", night=label) not in said
    assert t(language, "reader_closing_next") in said
    # What is true of any night that is not tonight stays as it was.
    assert t(language, "reader_summary_heading_past") in said and t(language, "reader_share_past") in said
    assert 'href="/m/demo/tonight"' in text and 'href="/m/demo/tonight/print"' not in text
    assert f"[{language} summary of night 12]" in text
    assert h.a11y_problems(text) == []


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_demos_last_night_will_complete_the_khatm(client, session, language):
    assert demo.ensure_demo(session, DEMO_PIN) is not None
    seed(session, (30,))
    said_html = read(client, f"/m/demo/night/30?lang={language}")
    said = words(said_html)
    assert t(language, "reader_closing_last_later") in said
    assert t(language, "reader_closing_last") not in said
    assert t(language, "reader_closing_last_tonight") not in said
    assert pill(language, "reader_later_night_tag") in said_html


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_past_night_and_tonight_of_the_demo_keep_their_words(client, session, language):
    assert demo.ensure_demo(session, DEMO_PIN) is not None
    seed(session)
    later_words = [
        t(language, "reader_later_night_tag"),
        t(language, "reader_share_heading_later", night=night_label(5, language)),
        t(language, "reader_share_heading_later", night=night_label(8, language)),
        t(language, "reader_closing_last_later"),
    ]

    past = read(client, f"/m/demo/night/5?lang={language}")
    said = words(past)
    assert pill(language, "reader_past_night_tag") in past and past.count('class="pill pill--quiet"') == 1
    assert said.count(t(language, "reader_trust_past")) == 2 and plan_line(language) not in said
    assert t(language, "reader_share_heading_past", night=night_label(5, language)) in said
    assert not any(line in said for line in later_words)

    for path in ("/m/demo/tonight", "/m/demo/night/8"):
        tonight = read(client, f"{path}?lang={language}")
        said = words(tonight)
        assert 'class="pill pill--quiet"' not in tonight
        assert t(language, "reader_share_heading") in said and t(language, "reader_summary_heading") in said
        assert t(language, "reader_closing_tomorrow") in said
        assert not any(line in said for line in later_words)


def test_a_later_night_of_the_demo_without_a_primer_says_so_plainly(client, session):
    assert demo.ensure_demo(session, DEMO_PIN) is not None
    seed(session, (8,))
    text = read(client, "/m/demo/night/12")
    said = words(text)
    assert t("en", "reader_demo_missing_heading") in said
    assert 'class="pill pill--quiet"' not in text and t("en", "reader_trust_past") not in said
    assert 'href="/m/demo/night/8"' in text  # the nearest night that can be read


# -- a real mosque ----------------------------------------------------------------------------


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_real_mosque_still_answers_404_for_a_night_it_has_not_reached(client, session, language):
    """Even with that night's primer stored and ready: a night opens on its own evening."""
    make_real_mosque(session, "real", night=8)
    h.add_chapters(session)
    seed(session)
    for number in (9, 12, 30):
        text = read(client, f"/m/real/night/{number}?lang={language}", status=404)
        said = words(text)
        assert t(language, "reader_no_night_heading") in said and t(language, "reader_no_night_note") in said
        assert f"summary of night {number}]" not in text
        assert 'class="pill pill--quiet"' not in text and t(language, "reader_later_night_tag") not in said
        assert client.get(f"/og/real/{number}.png").status_code == 404
    # The nights it has reached open as before, with the words of a past night and of tonight.
    past_html = read(client, f"/m/real/night/5?lang={language}")
    past = words(past_html)
    assert pill(language, "reader_past_night_tag") in past_html and t(language, "reader_later_night_tag") not in past
    assert t(language, "reader_share_heading_past", night=night_label(5, language)) in past
    tonight = words(read(client, f"/m/real/tonight?lang={language}"))
    assert t(language, "reader_share_heading") in tonight and f"[{language} summary of night 8]" in tonight
