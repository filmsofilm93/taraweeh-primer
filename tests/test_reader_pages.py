"""The pages a reader opens: tonight's cards, past nights, the print sheet, both languages.

Every verse, translation and model string here is a placeholder in square
brackets (see ``helpers_reader``); nothing is scripture typed from memory.
"""

from __future__ import annotations

import html as html_lib
import re
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

import pytest

import helpers_reader as h
from app import db, hidden, schedule, security, viewmodel
from app.i18n import t
from app.models import Chapter, Mosque, Passage, Primer, Verse
from app.quran_meta import get_meta
from app.routes import reader as reader_routes
from app.sources import get_sources

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


@pytest.fixture(autouse=True)
def _simple_find(monkeypatch):
    """These tests are about pages, not about how the generation queue finds a primer."""
    h.use_simple_find(monkeypatch)


# -- small tools ---------------------------------------------------------------


def get(client, path: str, **kwargs):
    """Fetch a page; return the response and its text with entities decoded."""
    response = client.get(path, **kwargs)
    return response, html_lib.unescape(response.get_data(as_text=True))


class _Outline(HTMLParser):
    """Records, for every piece of text, the attributes of the elements around it."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, dict]] = []
        self.texts: list[tuple[str, list[tuple[str, dict]]]] = []
        self.root: dict = {}

    def handle_starttag(self, tag, attrs):
        if tag == "html":
            self.root = dict(attrs)
        if tag not in VOID:
            self.stack.append((tag, dict(attrs)))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        if data.strip():
            self.texts.append((data, list(self.stack)))


def outline(response) -> _Outline:
    parser = _Outline()
    parser.feed(response.get_data(as_text=True))
    return parser


def quran_marked(stack) -> bool:
    """True when an element around the text carries all three attributes rule 4 asks for."""
    return any(
        attrs.get("lang") == "ar" and attrs.get("dir") == "rtl" and attrs.get("translate") == "no"
        for _, attrs in stack
    )


def on_paper(stack) -> bool:
    return any("paper" in (attrs.get("class") or "").split() for _, attrs in stack) or any(
        cls.endswith("-paper") for _, attrs in stack for cls in (attrs.get("class") or "").split()
    )


def card_ids(text: str) -> list[str]:
    return re.findall(r'<section class="card card--(\w+)"', text)


def ordinary_mosque(session, slug: str, *, days_ago: int, **fields) -> Mosque:
    """A real (not demo) mosque whose first night was ``days_ago`` days ago."""
    return h.make_mosque(
        session, slug, fixed_night=None, first_night=date.today() - timedelta(days=days_ago), **fields
    )


def tonight_of(mosque: Mosque) -> tuple[int, tuple[str, str]]:
    """Tonight's number and range for a real mosque, as the app itself works them out."""
    now = schedule.get_schedule(db.session, mosque)
    db.session.commit()
    assert now.state == schedule.ACTIVE
    night = now.night(now.tonight)
    return now.tonight, (night.from_key, night.to_key)


def failed_tonight(session, slug: str = "real") -> int:
    """A real mosque, a few nights in, whose primer for tonight failed. Returns tonight's number."""
    mosque = ordinary_mosque(session, slug, days_ago=3)
    h.add_chapters(session)
    number, span = tonight_of(mosque)
    h.add_primer(session, None, status=Primer.FAILED, span=span)
    return number


# -- every route answers -------------------------------------------------------


@pytest.mark.parametrize("language", ["en", "ur"])
@pytest.mark.parametrize("path", ["/m/test/tonight", "/m/test/night/1", "/m/test/nights", "/m/test/tonight/print"])
def test_every_reader_route_answers(client, session, path, language):
    h.make_mosque(session)
    h.seed_night_one(session)
    response, text = get(client, f"{path}?lang={language}")
    assert response.status_code == 200
    assert response.mimetype == "text/html"
    assert "Test Masjid" in text
    assert f'<html lang="{language}"' in text


def test_tonight_shows_the_six_cards_in_the_briefs_order(client, session):
    h.make_mosque(session)
    h.seed_night_one(session)
    response, text = get(client, "/m/test/tonight")
    assert card_ids(text) == ["cover", "summary", "themes", "listen", "lesson", "share"]
    assert [f'id="card-{n}"' in text for n in range(1, 7)] == [True] * 6
    assert "Night 1" in text
    assert "[en summary paragraph one]" in text and "[en summary paragraph two]" in text
    assert "[en theme one]" in text and "[en gist one]" in text
    assert "[en why 2:2]" in text
    assert "[en translation of quote lesson-1]" in text
    assert t("en", "reader_not_a_ruling") in text
    assert t("en", "reader_two_minutes") in text
    # The trust line and the AI label both open "How this was made".
    assert text.count('href="#sheet-how"') >= 3
    assert 'id="sheet-how"' in text


def test_a_page_is_never_stored_by_the_browser_for_later(client, session):
    h.make_mosque(session)
    h.seed_night_one(session)
    response = client.get("/m/test/tonight")
    assert response.headers["Cache-Control"] == "no-cache"


def test_opening_a_page_changes_nothing_and_starts_no_generation(client, session):
    h.make_mosque(session)  # no primer at all
    before = session.query(Primer).count()
    for path in ("/m/test/tonight", "/m/test/night/1", "/m/test/nights", "/m/test/tonight/print"):
        assert client.get(path).status_code == 200
    session.expire_all()
    assert session.query(Primer).count() == before == 0


# -- Quran text and direction ----------------------------------------------------


@pytest.mark.parametrize("language", ["en", "ur"])
@pytest.mark.parametrize("path", ["/m/test/tonight", "/m/test/tonight/print"])
def test_quran_text_always_carries_lang_dir_and_translate(client, session, monkeypatch, path, language):
    h.make_mosque(session, show_occasions=True)
    h.seed_night_one(session)
    h.approve(monkeypatch, "word-1", "occasion-1")
    page = outline(client.get(f"{path}?lang={language}"))
    verse_texts = [(data, stack) for data, stack in page.texts if re.search(r"\[w\d-\d+:\d+\]", data)]
    assert len(verse_texts) >= 3  # the listen-for verses at least
    for data, stack in verse_texts:
        assert quran_marked(stack), f"verse text without lang/dir/translate: {data!r}"


def test_quran_text_and_book_quotes_sit_on_paper_panels(client, session):
    h.make_mosque(session)
    h.seed_night_one(session)
    page = outline(client.get("/m/test/tonight"))
    verses = [stack for data, stack in page.texts if re.search(r"\[w\d-\d+:\d+\]", data)]
    quotes = [stack for data, stack in page.texts if "of the placeholder passage" in data]
    assert verses and quotes
    assert all(on_paper(stack) for stack in verses)
    # Book text is Arabic too: marked the same way wherever it appears.
    assert all(quran_marked(stack) for stack in quotes)


def test_the_translation_beside_a_verse_is_named_and_keeps_its_footnotes(client, session):
    h.make_mosque(session)
    h.seed_night_one(session)
    _, text = get(client, "/m/test/tonight")
    assert "[en translation of 2:2]," in text
    assert "translator's note on 2:2" in text
    assert "Saheeh International" in text


@pytest.mark.parametrize("path", ["/m/test/tonight", "/m/test/nights", "/m/test/tonight/print", "/m/nobody/tonight"])
def test_urdu_pages_are_right_to_left_and_english_left_to_right(client, session, path):
    h.make_mosque(session)
    h.seed_night_one(session)
    urdu = outline(client.get(f"{path}?lang=ur"))
    english = outline(client.get(f"{path}?lang=en"))
    assert (urdu.root.get("lang"), urdu.root.get("dir")) == ("ur", "rtl")
    assert (english.root.get("lang"), english.root.get("dir")) == ("en", "ltr")


def test_urdu_page_reads_in_urdu_and_says_how_it_was_made(client, session):
    h.make_mosque(session)
    h.seed_night_one(session)
    _, text = get(client, "/m/test/tonight?lang=ur")
    assert "[ur summary paragraph one]" in text
    assert "[ur translation of 2:2]" in text
    assert t("ur", "reader_listen_heading") in text
    assert "[en summary paragraph one]" not in text


# -- thin primers ----------------------------------------------------------------


def test_a_primer_with_no_lesson_no_word_and_no_occasions_still_renders(client, session):
    h.make_mosque(session, show_occasions=True)
    h.seed_night_one(session, languages=())
    content = h.full_content("en")
    content["lesson"] = None
    content["word"] = None
    content["occasions"] = []
    h.add_primer(session, content)
    response, text = get(client, "/m/test/tonight")
    assert response.status_code == 200
    assert card_ids(text) == ["cover", "summary", "themes", "listen", "share"]
    assert t("en", "reader_word_heading") not in text
    assert 'class="occasion"' not in text
    assert t("en", "reader_not_a_ruling") not in text
    assert client.get("/m/test/tonight/print").status_code == 200


def test_a_primer_with_only_a_summary_still_renders(client, session):
    h.make_mosque(session)
    h.add_chapters(session)
    h.add_primer(session, {"range": {"from": "1:1", "to": "2:141"}, "summary": "[only a summary]"})
    response, text = get(client, "/m/test/tonight")
    assert response.status_code == 200
    assert card_ids(text) == ["cover", "summary", "share"]
    assert "[only a summary]" in text
    assert client.get("/m/test/tonight/print").status_code == 200


def test_a_verse_that_is_not_stored_is_left_out_rather_than_breaking_the_page(client, session):
    h.make_mosque(session)
    h.add_chapters(session)
    h.add_primer(session, h.full_content("en"))  # no verses, no passage in the database
    response, text = get(client, "/m/test/tonight")
    assert response.status_code == 200
    assert "[en summary paragraph one]" in text


def test_model_written_text_is_shown_as_text_never_as_markup(client, session):
    h.make_mosque(session)
    h.seed_night_one(session, languages=())
    content = h.full_content("en")
    content["summary"] = '<script>alert("x")</script> [summary] <img src=x onerror=1>'
    content["themes"][0]["title"] = "<b>[bold title]</b>"
    h.add_primer(session, content)
    raw = client.get("/m/test/tonight").get_data(as_text=True)
    assert '<script>alert("x")' not in raw and "<img src=x" not in raw and "<b>[bold title]" not in raw
    assert "&lt;script&gt;" in raw and "&lt;b&gt;[bold title]" in raw


# -- states ----------------------------------------------------------------------


def test_before_the_first_night_the_page_says_when_it_starts(client, session):
    mosque = ordinary_mosque(session, "soon", days_ago=-9)
    response, text = get(client, "/m/soon/tonight")
    assert response.status_code == 200
    assert 'data-state="before"' in text
    assert t("en", "reader_before_heading") in text
    assert str(mosque.first_night.year) in text
    assert card_ids(text) == []
    # No night can be opened yet, and the print sheet says so plainly.
    assert client.get("/m/soon/night/1").status_code == 404
    print_response, print_text = get(client, "/m/soon/tonight/print")
    assert print_response.status_code == 200
    assert t("en", "reader_print_unavailable") in print_text


def test_after_the_khatm_tonight_shows_khatm_complete_and_the_nights(client, session):
    ordinary_mosque(session, "done", days_ago=45)
    h.add_chapters(session)
    response, text = get(client, "/m/done/tonight")
    assert response.status_code == 200
    assert t("en", "reader_complete_heading") in text
    assert 'href="/m/done/night/1"' in text and 'href="/m/done/night/30"' in text
    assert card_ids(text) == []
    assert client.get("/m/done/night/30").status_code == 200
    assert client.get("/m/done/night/31").status_code == 404
    # There is no tonight to print: the sheet says why and points to the nights.
    for language in ("en", "ur"):
        print_response, print_text = get(client, f"/m/done/tonight/print?lang={language}")
        assert print_response.status_code == 200
        assert t(language, "reader_print_complete") in print_text
        assert t(language, "reader_print_unavailable") not in print_text
        assert 'href="/m/done/nights"' in print_text
        assert "print-bar-button" not in print_text  # nothing to print, so no print button


@pytest.mark.parametrize("status", [Primer.QUEUED, Primer.GENERATING])
def test_a_queued_or_generating_primer_shows_preparing(client, session, status):
    h.make_mosque(session)
    h.add_chapters(session)
    h.add_primer(session, None, status=status)
    response, text = get(client, "/m/test/tonight")
    assert response.status_code == 200
    assert 'data-state="preparing"' in text
    assert 'data-refresh="15"' in text  # the page looks again by itself
    assert t("en", "reader_preparing_heading") in text
    assert "<form" not in text


def test_a_failed_primer_says_not_ready_and_readers_get_no_retry_button(client, session):
    failed_tonight(session)
    response, text = get(client, "/m/real/tonight")
    assert response.status_code == 200
    assert 'data-state="failed"' in text
    assert t("en", "reader_failed_heading") in text
    assert "<form" not in text and t("en", "reader_retry") not in text


def test_the_lead_gets_a_retry_button_on_a_failed_primer(client, session, monkeypatch):
    number = failed_tonight(session)
    monkeypatch.setattr(security, "is_lead", lambda slug: slug == "real")
    _, text = get(client, "/m/real/tonight")
    assert 'action="/m/real/retry"' in text and 'method="post"' in text
    assert 'name="csrf_token"' in text and f'name="night" value="{number}"' in text
    assert t("en", "reader_retry") in text


def test_no_retry_button_on_the_demo_or_when_nothing_was_ever_queued(client, session, monkeypatch):
    monkeypatch.setattr(security, "is_lead", lambda slug: True)
    h.make_mosque(session, "demo")  # fixed night: the demo starts no generation
    h.add_primer(session, None, status=Primer.FAILED)
    ordinary_mosque(session, "empty", days_ago=3, preset="finish27")  # no primer row at all
    for slug in ("demo", "empty"):
        response, text = get(client, f"/m/{slug}/tonight")
        assert response.status_code == 200
        assert 'data-state="failed"' in text
        assert "<form" not in text


@pytest.mark.parametrize("language", ["en", "ur"])
def test_a_demo_night_with_no_primer_points_to_the_nearest_night_that_has_one(client, session, language):
    h.make_mosque(session, "demo", fixed_night=8)
    h.seed_night_one(session)  # night 1 is the only one written
    for path in ("/m/demo/tonight", "/m/demo/night/5"):
        response, text = get(client, f"{path}?lang={language}")
        assert response.status_code == 200
        assert 'data-state="failed"' in text
        assert t(language, "reader_demo_missing_heading") in text
        assert t(language, "reader_demo_missing_note") in text
        assert 'href="/m/demo/night/1"' in text
        # Nothing on the page suggests waiting: the demo never starts a generation.
        assert "data-refresh" not in text and "<form" not in text
        assert t(language, "reader_failed_note") not in text
        assert t(language, "reader_preparing_heading") not in text


def test_a_demo_with_no_primer_at_all_still_says_something_true(client, session):
    h.make_mosque(session, "demo", fixed_night=8)
    h.add_chapters(session)
    response, text = get(client, "/m/demo/tonight")
    assert response.status_code == 200
    assert t("en", "reader_demo_missing_heading") in text
    assert "/m/demo/night/" not in text.split('class="single-links"')[0]  # no night to offer


def test_the_demo_offers_the_nearer_night_and_the_earlier_one_on_a_tie(client, session):
    h.make_mosque(session, "demo", fixed_night=8)
    h.add_chapters(session)
    now = schedule.get_schedule(db.session, db.session.query(Mosque).one())
    for number in (2, 6, 10):
        night = now.night(number)
        h.add_primer(session, h.full_content("en"), span=(night.from_key, night.to_key))
    _, text = get(client, "/m/demo/tonight")  # night 8: 6 and 10 are equally near
    assert 'href="/m/demo/night/6"' in text
    _, text = get(client, "/m/demo/night/3")
    assert 'href="/m/demo/night/2"' in text
    _, text = get(client, "/m/demo/night/30")
    assert 'href="/m/demo/night/10"' in text


def test_when_nothing_was_queued_the_lead_gets_a_link_to_set_the_range(client, session, monkeypatch):
    ordinary_mosque(session, "empty", days_ago=3, preset="finish27")  # no primer row at all
    h.add_chapters(session)
    _, as_reader = get(client, "/m/empty/tonight")
    assert 'href="/m/empty/edit"' not in as_reader
    assert t("en", "reader_set_range") not in as_reader
    assert t("en", "reader_check_again") in as_reader

    monkeypatch.setattr(security, "is_lead", lambda slug: slug == "empty")
    _, as_lead = get(client, "/m/empty/tonight")
    assert 'href="/m/empty/edit"' in as_lead
    assert t("en", "reader_set_range") in as_lead and t("en", "reader_set_range_note") in as_lead
    assert "<form" not in as_lead  # the edit page's save is the only thing that queues a primer
    # A past night is not tonight's range to set.
    _, past = get(client, "/m/empty/night/1")
    assert 'href="/m/empty/edit"' not in past


@pytest.mark.parametrize("language", ["en", "ur"])
def test_a_past_night_that_never_had_a_primer_does_not_ask_the_reader_to_look_again(client, session, language):
    ordinary_mosque(session, "empty", days_ago=3, preset="finish27")
    h.add_chapters(session)
    response, text = get(client, f"/m/empty/night/1?lang={language}")
    assert response.status_code == 200
    assert t(language, "reader_failed_heading_past") in text
    assert t(language, "reader_missing_note_past") in text
    assert t(language, "reader_failed_note") not in text
    assert t(language, "reader_check_again") not in text
    assert 'href="/m/empty/tonight"' in text and 'href="/m/empty/nights"' in text


def test_a_lead_check_that_breaks_never_breaks_the_readers_page(client, session, monkeypatch):
    def broken(slug):
        raise RuntimeError("session store is down")

    monkeypatch.setattr(security, "is_lead", broken)
    failed_tonight(session)
    response, text = get(client, "/m/real/tonight")
    assert response.status_code == 200
    assert 'data-state="failed"' in text and "<form" not in text


def test_urdu_not_ready_offers_the_english_primer(client, session):
    h.make_mosque(session)
    h.seed_night_one(session, languages=("en",))
    response, text = get(client, "/m/test/tonight?lang=ur")
    assert response.status_code == 200
    assert t("ur", "reader_offer_heading") in text
    assert 'href="/m/test/tonight?lang=en"' in text
    assert "data-refresh" not in text
    assert card_ids(text) == []


# -- occasions and the word quote ------------------------------------------------


@pytest.mark.parametrize(
    "switched_on, approved, shown",
    [(False, False, False), (True, False, False), (False, True, False), (True, True, True)],
)
def test_occasions_show_only_when_switched_on_and_approved(
    client, session, monkeypatch, switched_on, approved, shown
):
    h.make_mosque(session, show_occasions=switched_on)
    h.seed_night_one(session)
    h.approve(monkeypatch, *(["occasion-1"] if approved else []))
    for language in ("en", "ur"):
        _, text = get(client, f"/m/test/tonight?lang={language}")
        assert ('class="occasion"' in text) is shown
        assert (t(language, "reader_occasion") in text) is shown
        assert (f"[{language} translation of quote occasion-1]" in text) is shown
        assert (t(language, "reader_occasion_caution") in text) is shown


def test_the_word_quote_is_hidden_until_approved(client, session, monkeypatch):
    h.make_mosque(session)
    h.seed_night_one(session)
    h.approve(monkeypatch)
    _, text = get(client, "/m/test/tonight")
    assert t("en", "reader_word_heading") in text  # the word itself still shows
    assert "[w2-2:2]" in text and "[en why this word]" in text
    assert "[en translation of quote word-1]" not in text

    h.approve(monkeypatch, "word-1")
    _, text = get(client, "/m/test/tonight")
    assert "[en translation of quote word-1]" in text


def test_the_word_of_the_night_is_marked_inside_its_verse(client, session):
    h.make_mosque(session)
    h.seed_night_one(session)
    _, text = get(client, "/m/test/tonight")
    assert "<mark>[w2-2:2]</mark>" in text
    assert "[sound 2]" in text and "[meaning 2]" in text


# -- the feature panels ----------------------------------------------------------


def test_duas_new_surahs_and_scholar_quotes_open_from_their_cards(client, session):
    h.make_mosque(session)
    h.seed_night_one(session)
    _, text = get(client, "/m/test/tonight")
    for sheet in ("sheet-how", "sheet-surahs", "sheet-duas", "sheet-theme-1"):
        assert f'id="{sheet}"' in text and f'href="#{sheet}"' in text
    assert 'id="sheet-theme-2"' not in text  # that theme has no quotes
    assert "[en translation of quote deeper-1a]" in text
    assert "[w1-2:127]" in text  # a du'a verse, in the du'as sheet
    # Every quote has a "read on" sheet and its two ways out.
    assert len(re.findall(r'id="sheet-readon-q\d+"', text)) == text.count('<figure class="quote"') == 3
    assert "https://qaf.ai/passages/placeholder-passage" in text
    assert "[passage 1 before]" in text and "[passage 1 after]" in text


def test_verse_audio_has_a_play_control_only_where_a_recording_exists(client, session):
    h.make_mosque(session)
    h.seed_night_one(session)
    _, text = get(client, "/m/test/tonight")
    assert text.count("data-audio") >= 3
    assert 'href="https://audio.example/002002.mp3"' in text
    # The reciter is named on the Credits page, never under the verses (Qasim, 13 Dec 2026).
    assert get_sources().reciter.name not in text

    h.add_verses(session, [*h.LISTEN_KEYS, "1:6", "2:127", "2:128"], audio=False)  # no recordings now
    _, text = get(client, "/m/test/tonight")
    listen = text.split('card card--listen"')[1].split("</section>")[0]
    assert "data-audio" not in listen


def test_how_this_was_made_has_four_steps_and_a_report_link_when_an_address_is_set(
    client, session, monkeypatch
):
    h.make_mosque(session)
    h.seed_night_one(session)
    _, text = get(client, "/m/test/tonight")
    how = text.split('id="sheet-how"')[1].split("</section>")[0]
    assert how.count("<li") == 4
    assert "mailto:" not in how

    monkeypatch.setattr(reader_routes, "_report_link", lambda mosque, night: "mailto:someone@example.org?subject=x")
    _, text = get(client, "/m/test/tonight")
    how = text.split('id="sheet-how"')[1].split("</section>")[0]
    assert 'href="mailto:someone@example.org?subject=x"' in how
    assert t("en", "reader_report") in how


def test_the_last_ten_marker_shows_on_odd_nights_only(client, session):
    h.make_mosque(session, "odd", fixed_night=23)
    h.make_mosque(session, "even", fixed_night=22)
    h.add_chapters(session)
    for slug, night in (("odd", 23), ("even", 22)):
        mosque_nights = h.make_schedule(session.query(Mosque).filter_by(slug=slug).one(), night).nights
        this = mosque_nights[night - 1]
        h.add_primer(
            session,
            {"range": {"from": this.from_key, "to": this.to_key}, "summary": f"[night {night}]"},
            span=(this.from_key, this.to_key),
        )
    _, odd = get(client, "/m/odd/tonight")
    _, even = get(client, "/m/even/tonight")
    assert t("en", "reader_last_ten") in odd
    assert t("en", "reader_last_ten") not in even
    assert "Qadr" not in odd and "Qadr" not in even


# -- sharing and link previews ---------------------------------------------------


def test_share_button_and_link_preview_tags(client, session):
    h.make_mosque(session)
    h.seed_night_one(session)
    _, text = get(client, "/m/test/tonight")
    assert "data-share" in text
    assert 'data-url="http://localhost/m/test/tonight"' in text
    assert f'<meta property="og:title" content="{t("en", "reader_title")}">' in text
    assert '<meta property="og:url" content="http://localhost/m/test/tonight">' in text
    # The picture's address ends in a mark that changes when the picture does (tests/test_og.py).
    assert re.search(r'<meta property="og:image" content="http://localhost/og/test/1\.png\?v=[0-9a-f]{24}">', text)
    assert '<meta name="twitter:card" content="summary_large_image">' in text
    description = re.search(r'<meta property="og:description" content="([^"]*)"', text).group(1)
    assert "Test Masjid" in description and "Night 1" in description
    assert "[w" not in description  # never verse text in a preview


def test_past_nights_are_listed_and_open_as_past_nights(client, session):
    mosque = ordinary_mosque(session, "real", days_ago=3)
    h.add_chapters(session)
    tonight, _ = tonight_of(mosque)
    _, text = get(client, "/m/real/nights")
    links = [int(n) for n in re.findall(r'href="/m/real/night/(\d+)"', text)]
    assert sorted(links) == list(range(1, tonight))  # every night before tonight, and no other
    assert 'href="/m/real/tonight"' in text
    # Nights not reached yet cannot be opened; a reached one can (here: no primer yet).
    assert client.get(f"/m/real/night/{tonight + 1}").status_code == 404
    response, past = get(client, "/m/real/night/1")
    assert response.status_code == 200
    assert t("en", "reader_failed_heading_past") in past


def test_a_past_night_reads_as_a_past_night_and_points_back_to_tonight(client, session):
    ordinary_mosque(session, "real", days_ago=3)
    h.seed_night_one(session)
    response, text = get(client, "/m/real/night/1")
    assert response.status_code == 200
    assert card_ids(text) == ["cover", "summary", "themes", "listen", "lesson", "share"]
    assert t("en", "reader_past_night_tag") in text
    assert 'href="/m/real/tonight"' in text
    assert 'data-url="http://localhost/m/real/night/1"' in text
    assert 'href="/m/real/tonight/print"' not in text  # the print sheet is tonight's


# -- the juz line under "Night N" ---------------------------------------------------


@pytest.mark.parametrize(
    "language, line, whole",
    [("en", "In juz 1 of 30", "Juz 1 of 30"), ("ur", "پارہ 1 کا حصہ، کل 30", "پارہ 1، کل 30")],
)
def test_a_range_the_lead_set_never_claims_a_whole_juz_on_any_page(client, session, language, line, whole):
    """A lead set tonight to 2:92 to 2:141, and the cover said "Juz 1 of 30"."""
    span = ("2:92", "2:141")
    mosque = ordinary_mosque(session, "real", days_ago=3)
    h.add_chapters(session)
    tonight, _ = tonight_of(mosque)
    schedule.set_tonight_range(session, mosque, *span)
    session.commit()

    def read(path: str) -> str:
        response, text = get(client, f"{path}?lang={language}")
        assert response.status_code == 200
        assert whole not in text
        return text

    # While the primer is being written, and when there is none.
    assert f'<p class="cover-juz">{line}</p>' in read("/m/real/tonight")
    # Ready: the cover and the large-print sheet.
    h.add_primer(session, {"range": {"from": span[0], "to": span[1]}, "summary": "[only a summary]"},
                 language=language, span=span)
    cover = read("/m/real/tonight")
    assert card_ids(cover)[0] == "cover" and f'<p class="cover-juz">{line}</p>' in cover
    assert f'<span class="page-juz">· {line}</span>' in read("/m/real/tonight/print")
    # The next evening it is a past night: its own page and its row in the list say the same.
    mosque = session.query(Mosque).filter_by(slug="real").one()  # a fresh row: a request ended the last session
    mosque.first_night = mosque.first_night - timedelta(days=1)
    session.commit()
    past = get(client, f"/m/real/night/{tonight}?lang={language}")[1]
    assert t(language, "reader_past_night_tag") in past and f'<p class="cover-juz">{line}</p>' in past
    _, listed = get(client, f"/m/real/nights?lang={language}")
    rows = [row.strip() for row in re.findall(r'<span class="nights-juz">([^<]*)', listed)]
    assert len(rows) == tonight and rows[0] == line  # newest first
    # The nights before it were the plan's whole juz and still say so, each with its note.
    assert rows[1:] == [t(language, "reader_juz_one", n=n, total=30) for n in range(tonight - 1, 0, -1)]
    note = f'<span class="nights-note">· {t(language, "reader_nights_not_ready")}</span>'
    assert listed.count(note) == tonight - 1  # tonight's range has its primer; the nights before have none


@pytest.mark.parametrize("language, line", [("en", "Juz 2 of 30"), ("ur", "پارہ 2، کل 30")])
def test_a_range_the_lead_set_that_is_exactly_one_juz_keeps_the_words_it_had(client, session, language, line):
    meta = get_meta()
    first, last = meta.quarter_start(9), meta.quarter_end(16)  # juz 2, edge to edge
    mosque = ordinary_mosque(session, "real", days_ago=5)
    h.add_chapters(session)
    tonight, planned = tonight_of(mosque)
    assert tonight in (5, 6) and planned != (first, last)  # the night turns at noon by the mosque's clock
    schedule.set_tonight_range(session, mosque, first, last)
    session.commit()
    _, text = get(client, f"/m/real/tonight?lang={language}")
    assert f'<p class="cover-juz">{line}</p>' in text


# -- language --------------------------------------------------------------------


def test_a_chosen_language_is_remembered(client, session):
    h.make_mosque(session)
    h.seed_night_one(session)
    first = client.get("/m/test/tonight?lang=ur")
    cookie = first.headers.get("Set-Cookie", "")
    assert "lang=ur" in cookie and "HttpOnly" in cookie and "SameSite=Lax" in cookie
    again = outline(client.get("/m/test/tonight"))  # no ?lang this time
    assert again.root.get("lang") == "ur"
    assert outline(client.get("/m/test/nights")).root.get("lang") == "ur"
    back = outline(client.get("/m/test/tonight?lang=en"))
    assert back.root.get("lang") == "en"
    assert outline(client.get("/m/test/tonight")).root.get("lang") == "en"


def test_language_falls_back_to_the_browser_then_english(client, session):
    h.make_mosque(session)
    h.seed_night_one(session)
    urdu_browser = outline(client.get("/m/test/tonight", headers={"Accept-Language": "ur-PK,ur;q=0.9,en;q=0.5"}))
    assert urdu_browser.root.get("lang") == "ur"
    french_browser = outline(client.get("/m/test/tonight", headers={"Accept-Language": "fr-FR,fr;q=0.9"}))
    assert french_browser.root.get("lang") == "en"
    unknown = client.get("/m/test/tonight?lang=xx")
    assert outline(unknown).root.get("lang") == "en"
    assert "Set-Cookie" not in unknown.headers


def test_each_page_offers_the_other_language(client, session):
    h.make_mosque(session)
    h.seed_night_one(session)
    _, english = get(client, "/m/test/tonight?lang=en")
    _, urdu = get(client, "/m/test/tonight?lang=ur")
    assert 'href="/m/test/tonight?lang=ur"' in english
    assert 'href="/m/test/tonight?lang=en"' in urdu


# -- not found -------------------------------------------------------------------


@pytest.mark.parametrize("language", ["en", "ur"])
def test_an_unknown_mosque_gets_a_plain_page_not_an_error(client, session, language):
    response, text = get(client, f"/m/no-such-mosque/tonight?lang={language}")
    assert response.status_code == 404
    assert t(language, "reader_not_found_heading") in text
    assert "Traceback" not in text


def test_a_night_outside_the_plan_is_not_found(client, session):
    h.make_mosque(session)
    h.seed_night_one(session)
    for path in ("/m/test/night/0", "/m/test/night/31", "/m/test/night/abc"):
        assert client.get(path).status_code == 404
    response, text = get(client, "/m/test/night/31")
    assert "Test Masjid" in text  # the page still knows the mosque and links back to it
    assert 'href="/m/test/tonight"' in text


@pytest.mark.parametrize("language", ["en", "ur"])
def test_a_night_that_does_not_exist_and_a_night_not_open_yet_say_different_things(client, session, language):
    ordinary_mosque(session, "real", days_ago=3)  # tonight is night 4 of 30
    h.add_chapters(session)
    for number in (0, 31, 99):
        response, text = get(client, f"/m/real/night/{number}?lang={language}")
        assert response.status_code == 404
        assert t(language, "reader_no_such_night_heading") in text
        assert t(language, "reader_no_such_night_note", n=30) in text
        assert t(language, "reader_no_night_heading") not in text
        assert 'href="/m/real/tonight"' in text
    response, text = get(client, f"/m/real/night/9?lang={language}")
    assert response.status_code == 404
    assert t(language, "reader_no_night_heading") in text and t(language, "reader_no_night_note") in text
    assert t(language, "reader_no_such_night_heading") not in text
    assert 'href="/m/real/tonight"' in text


@pytest.mark.parametrize("language", ["en", "ur"])
def test_any_other_unknown_address_gets_the_apps_own_page(client, session, language):
    h.make_mosque(session)
    for path, way_out in (
        ("/nothing-here", 'href="/"'),
        ("/m/test/night/abc", 'href="/m/test/tonight"'),
        ("/m/test/nothing", 'href="/m/test/tonight"'),
    ):
        response, text = get(client, f"{path}?lang={language}")
        assert response.status_code == 404
        assert t(language, "reader_no_page_heading") in text and t(language, "reader_no_page_note") in text
        assert way_out in text
        assert "css/reader.css" in text  # the app's own page, not the server's bare one
        assert f'<html lang="{language}"' in text
    # Pages outside the reader's own (the lead's, the preview image) get it too.
    for path in ("/m/no-such-mosque/edit", "/m/no-such-mosque/prep", "/og/no-such-mosque/1.png"):
        response, text = get(client, f"{path}?lang={language}")
        assert response.status_code == 404
        assert t(language, "reader_not_found_heading") in text


def test_a_page_that_breaks_says_so_plainly_and_shows_no_detail(app, client, session, monkeypatch):
    app.config["PROPAGATE_EXCEPTIONS"] = False  # as in production: the error page, not a traceback

    def broken(*args, **kwargs):
        raise RuntimeError("an inner detail nobody should see")

    monkeypatch.setattr(reader_routes.viewmodel, "build_night", broken)
    h.make_mosque(session)
    for language in ("en", "ur"):
        response, text = get(client, f"/m/test/tonight?lang={language}")
        assert response.status_code == 500
        assert t(language, "reader_error_heading") in text and t(language, "reader_error_note") in text
        assert "inner detail" not in text and "Traceback" not in text and "RuntimeError" not in text
        assert 'href="/"' in text
    # The rest of the app is unharmed.
    assert client.get("/healthz").status_code == 200


def test_the_demo_opens_any_night_of_the_plan(client, session):
    h.make_mosque(session)  # fixed night 1
    h.add_chapters(session)
    assert client.get("/m/test/night/25").status_code == 200


# -- the large-print sheet -------------------------------------------------------


@pytest.mark.parametrize("language", ["en", "ur"])
def test_the_print_sheet_has_the_whole_night_on_it(client, session, language):
    h.make_mosque(session)
    h.seed_night_one(session)
    response, text = get(client, f"/m/test/tonight/print?lang={language}")
    assert response.status_code == 200
    assert "css/print.css" in text and "css/reader.css" not in text
    assert f"[{language} summary paragraph one]" in text
    assert f"[{language} theme one]" in text
    assert f"[{language} why 2:2]" in text
    assert "[w1-2:2]" in text and f"[{language} translation of 2:2]" in text
    assert f"[{language} translation of quote lesson-1]" in text
    assert t(language, "reader_not_a_ruling") in text
    assert "http://localhost/m/test/tonight" in text
    assert "print-bar-button" in text and t(language, "reader_print_button") in text
    # No play buttons, sheets or scripts that need a network on paper.
    assert "data-audio" not in text and "data-sheet" not in text


@pytest.mark.parametrize("language", ["en", "ur"])
def test_a_night_too_long_for_two_sides_prints_without_its_lesson_and_says_so(client, session, language):
    h.make_mosque(session)
    h.seed_night_one(session, languages=())
    content = h.full_content(language)
    content["lesson"]["quote_translation"] = "[a very long translation] " * 120
    h.add_primer(session, content, language=language)
    response, text = get(client, f"/m/test/tonight/print?lang={language}")
    assert response.status_code == 200
    assert 'data-lesson="left-out"' in text
    assert "[a very long translation]" not in text
    assert "of the placeholder passage" not in text  # the lesson's Arabic goes with its translation
    left_out = t(language, "reader_print_left_out", what="").split(":")[0]
    assert left_out in text  # the sheet says what it leaves out,
    assert t(language, "reader_print_what_lesson", ref="").strip() in text
    assert "http://localhost/m/test/tonight" in text  # and where the rest is
    # The cards themselves still show the whole lesson.
    _, cards = get(client, f"/m/test/tonight?lang={language}")
    assert "[a very long translation]" in cards


def test_the_print_sheet_says_what_it_shows(client, session):
    h.make_mosque(session)
    h.seed_night_one(session)
    _, text = get(client, "/m/test/tonight/print")
    assert 'data-notes="shown" data-lesson="shown" data-gists="shown"' in text
    assert "[en gist one]" in text and "translator's note on 2:2" in text
    assert 'data-verses="all"' in text
    assert t("en", "reader_print_what_notes") not in text
    assert t("en", "reader_print_left_out", what="").split(":")[0] not in text


def test_a_night_with_very_long_verses_prints_the_text_of_those_that_fit(client, session):
    h.make_mosque(session)
    h.seed_night_one(session, languages=())
    content = h.full_content("en")
    content["lesson"] = None
    h.add_primer(session, content)
    # Make the second listen-for verse far longer than a side of paper.
    long_text = " ".join(f"[w{i % 3 + 1}-2:2]" for i in range(900))
    verse = session.get(Verse, "2:2")
    verse.text_uthmani = long_text
    session.commit()
    response, text = get(client, "/m/test/tonight/print")
    assert response.status_code == 200
    assert 'data-verses="2"' in text
    assert "[w1-1:5]" in text and "[w1-2:21]" in text  # the first and third print in full
    assert "[w1-2:2]" not in text and "[en translation of 2:2]" not in text
    assert "[en why 2:2]" in text  # its reference and reason stay
    assert t("en", "reader_print_what_verses") in text


# -- Arabic kept inside a quote's translation --------------------------------------


@pytest.mark.parametrize("path", ["/m/test/tonight", "/m/test/tonight/print"])
def test_arabic_inside_a_quote_translation_is_marked_as_arabic(client, session, path):
    h.make_mosque(session)
    h.seed_night_one(session, languages=())
    h.add_passage(session, "arabic-passage", text=h.NEUTRAL_ARABIC)
    content = h.full_content("en")
    content["lesson"] = {
        "verse_key": "2:21",
        "id": "lesson-ar",
        "passage_id": "arabic-passage",
        "sentences": [1],
        "quote_translation": f"[the first sentence, with] ﴿{h.NEUTRAL_ARABIC_WORDS}﴾ [kept in Arabic]",
    }
    h.add_primer(session, content)
    page = outline(client.get(path))
    kept = [(data, stack) for data, stack in page.texts if h.NEUTRAL_ARABIC_WORDS in data]
    assert len(kept) >= 2  # in the Arabic quote itself, and inside its translation
    assert all(quran_marked(stack) for _, stack in kept)
    inline = [stack for data, stack in kept if data.strip() == f"﴿{h.NEUTRAL_ARABIC_WORDS}﴾"]
    assert inline and all(stack[-1][1].get("class") == "in-arabic" for stack in inline)
    # The words around it stay in the page's language.
    around = [stack for data, stack in page.texts if "[kept in Arabic]" in data]
    assert around and not any(quran_marked(stack) for stack in around)



# -- review fixes: attribution, Arabic names, edition marks, the word's meaning ------


def _nameless_passage(session, passage_id: str = "nameless-passage") -> None:
    """A passage with no author and no book: a report from it has no attribution."""
    h.add_passage(session, passage_id)
    passage = session.get(Passage, passage_id)
    for field in ("title_en", "title_ar", "book_title", "book_title_ar", "author_name", "author_name_ar"):
        setattr(passage, field, "")
    session.commit()


@pytest.mark.parametrize("language", ["en", "ur"])
def test_an_occasion_report_without_its_attribution_never_shows(client, session, monkeypatch, language):
    h.make_mosque(session, show_occasions=True)
    h.seed_night_one(session, languages=())
    _nameless_passage(session)
    content = h.full_content(language)
    content["occasions"] = [{"verse_key": "2:21", **h.quote("occasion-1", "nameless-passage", (3, 4, 5), language)}]
    h.add_primer(session, content, language=language)
    h.approve(monkeypatch, "occasion-1")
    _, text = get(client, f"/m/test/tonight?lang={language}")
    assert len(card_ids(text)) == 6  # the night still reads in full
    assert 'class="occasion"' not in text
    assert t(language, "reader_occasion") not in text
    assert f"[{language} translation of quote occasion-1]" not in text
    assert t(language, "reader_occasion_caution") not in text
    # With its attribution the same report does show (so the test above is about the attribution).
    primer = session.query(Primer).filter_by(language=language).one()
    content["occasions"] = [{"verse_key": "2:21", **h.quote("occasion-1", h.PLACEHOLDER_PASSAGE, (3, 4, 5), language)}]
    primer.content = content
    session.commit()
    _, text = get(client, f"/m/test/tonight?lang={language}")
    assert 'class="occasion"' in text
    assert t(language, "reader_reported_by", author="[مؤلف]" if language == "ur" else "[Author]",
             book="[كتاب]" if language == "ur" else "[Book]") in text


@pytest.mark.parametrize(
    "path", ["/m/test/tonight", "/m/test/night/1", "/m/test/nights", "/m/test/tonight/print", "/m/later/tonight"]
)
@pytest.mark.parametrize("language", ["en", "ur"])
def test_an_arabic_surah_name_is_always_marked_as_arabic(client, session, path, language):
    h.make_mosque(session, fixed_night=2)  # night 1 is a past night, so it is listed and opens
    h.make_mosque(session, "later", fixed_night=2)  # tonight has no primer: the waiting page
    h.seed_night_one(session)
    h.add_primer(session, h.full_content(language), language=language, span=("2:142", "2:252"))
    names = [session.get(Chapter, n).name_arabic for n in (1, 2)]
    assert all(names)
    if path == "/m/later/tonight":
        session.query(Primer).filter_by(from_key="2:142").delete()
        session.commit()
    page = outline(client.get(f"{path}?lang={language}"))
    held = [(data, stack) for data, stack in page.texts if any(name in data for name in names)]
    if language == "ur":
        assert held  # an Urdu page names the surahs in Arabic
    for data, stack in held:
        assert quran_marked(stack), data
        assert data.strip() in names  # the name stands alone in its own marked element


def test_the_new_surah_chip_marks_the_arabic_name_inside_its_line(client, session):
    h.make_mosque(session)
    h.seed_night_one(session)
    name = session.get(Chapter, 1).name_arabic
    _, text = get(client, "/m/test/tonight?lang=ur")
    chip = text.split('class="chip"')[1].split("</a>")[0]
    assert f'<span class="chip-name" lang="ar" dir="rtl" translate="no">{name}</span>' in chip
    before, after = t("ur", "reader_new_surah_more", name="\x00", n=1).split("\x00")
    assert before in chip and after.strip() in chip
    assert "{name}" not in text


EDITION_PASSAGE = (
    "[opening sentence of the placeholder passage, long enough] [¬١].\n"
    "# [a heading line of the placeholder passage]\n"
    "[closing sentence of the placeholder passage, long enough] [¬٢] [and a little more]."
)


def _edition_night(session, language: str = "en") -> dict:
    """Night 1 with a lesson quoted from a passage that carries the edition's marks."""
    h.seed_night_one(session, languages=())
    h.add_passage(session, "edition-passage", text=EDITION_PASSAGE)
    stored = session.get(Passage, "edition-passage")
    assert len(stored.sentences) == 3
    content = h.full_content(language)
    content["lesson"] = {"verse_key": "2:21", **h.quote("lesson-1", "edition-passage", (1, 2, 3), language)}
    h.add_primer(session, content, language=language)
    return content


@pytest.mark.parametrize("path", ["/m/test/tonight", "/m/test/tonight/print"])
@pytest.mark.parametrize("language", ["en", "ur"])
def test_the_printed_editions_marks_are_not_shown_and_the_stored_passage_is_untouched(
    client, session, path, language
):
    h.make_mosque(session)
    _edition_night(session, language)
    _, text = get(client, f"{path}?lang={language}")
    assert "¬" not in text and "# [a heading" not in text
    # The Urdu large-print sheet may leave the lesson out to fit two sides; everywhere else it is there.
    if not (path.endswith("/print") and 'data-lesson="left-out"' in text):
        assert "[opening sentence of the placeholder passage, long enough]." in text
        assert "[closing sentence of the placeholder passage, long enough] [and a little more]." in text
        assert '<b class="book-heading">[a heading line of the placeholder passage]</b>' in text
    else:
        assert language == "ur"
    # Display only: what is stored is what it was.
    stored = session.get(Passage, "edition-passage")
    assert stored.text == EDITION_PASSAGE and "".join(stored.sentences) == EDITION_PASSAGE


def test_read_on_hides_the_marks_and_keeps_the_quoted_sentences_marked(client, session):
    h.make_mosque(session)
    _edition_night(session)
    _, text = get(client, "/m/test/tonight")
    sheets = re.findall(r'<section class="sheet sheet--readon".*?</section>', text, flags=re.S)
    mine = [sheet for sheet in sheets if "[a heading line of the placeholder passage]" in sheet]
    assert len(mine) == 1
    assert "¬" not in mine[0] and "# [" not in mine[0]
    assert mine[0].count("<mark>") == 3  # the three quoted sentences
    assert '<mark><b class="book-heading">[a heading line of the placeholder passage]</b>' in mine[0]
    assert t("en", "reader_edition_marks_note") in mine[0]


def test_with_the_switch_off_the_passage_shows_exactly_as_stored(client, session, monkeypatch):
    monkeypatch.setattr(viewmodel, "HIDE_EDITION_MARKS", False)
    h.make_mosque(session)
    _edition_night(session)
    _, text = get(client, "/m/test/tonight")
    assert "[¬١]" in text and "[¬٢]" in text and "# [a heading line of the placeholder passage]" in text
    assert "book-heading" not in text
    assert t("en", "reader_edition_marks_note") not in text


def test_the_real_saved_passage_shows_without_its_footnote_marks(client, session):
    h.make_mosque(session)
    h.seed_night_one(session, languages=())
    passage = h.add_fixture_passage(session)
    assert "¬" in passage.text  # the saved passage does carry the edition's marks
    count = len(passage.sentences)
    content = h.full_content("en")
    content["lesson"] = {"verse_key": "2:21", **h.quote("lesson-1", passage.passage_id, tuple(range(1, count + 1)))}
    h.add_primer(session, content)
    for path in ("/m/test/tonight", "/m/test/tonight/print"):
        _, text = get(client, path)
        assert "¬" not in text
    assert session.get(Passage, passage.passage_id).text == h.fixture_json("qaf/passage_radius2.json")["text"]


@pytest.mark.parametrize("language", ["en", "ur"])
def test_the_words_short_meaning_is_marked_as_english_and_the_line_says_so(client, session, language):
    h.make_mosque(session)
    h.seed_night_one(session)
    page = outline(client.get(f"/m/test/tonight?lang={language}"))
    meaning = [stack for data, stack in page.texts if data.strip() == "[meaning 2]"]
    assert len(meaning) == 1
    tag, attrs = meaning[0][-1]
    assert attrs.get("class") == "word-meaning" and attrs.get("lang") == "en" and attrs.get("dir") == "ltr"
    sound = [stack for data, stack in page.texts if data.strip() == "[sound 2]"]
    assert sound and sound[0][-1][1].get("dir") == "ltr" and sound[0][-1][1].get("translate") == "no"
    label = [data for data, _ in page.texts if data.strip() == t("ur", "reader_word_meaning_in_en")]
    assert len(label) == (1 if language == "ur" else 0)  # only where the page is not in English
    assert not [data for data, _ in page.texts if data.strip() == t("en", "reader_word_meaning_in_en")]


@pytest.mark.parametrize("language", ["en", "ur"])
def test_how_this_was_made_says_what_is_true_today_and_ends_with_trust_and_report(
    client, session, monkeypatch, language
):
    monkeypatch.setattr(reader_routes, "_report_link", lambda mosque, night: "mailto:someone@example.org?subject=x")
    mosque = h.make_mosque(session)
    h.seed_night_one(session)
    _, text = get(client, f"/m/test/tonight?lang={language}")
    how = text.split('id="sheet-how"')[1].split("</section>")[0]
    plain = " ".join(re.sub(r"<[^>]+>", " ", how).split())
    sources = get_sources()
    named = sources.translations[language]
    # 1. Quran text: the library it is imported from, and what the API adds.
    assert t(language, "reader_how_1_body") in plain
    assert "QUL" in t(language, "reader_how_1_body")
    # 2. The translation, by name, and where its text comes from.
    assert named.source == "qul"
    assert t(language, "reader_how_2_body_from", translation=named.name,
             source=t(language, "reader_source_qul")) in plain
    # 3. Book quotes, and that the edition's marks are left out.
    assert t(language, "reader_how_3_body") + " " + t(language, "reader_edition_marks_note") in plain
    # 4. The summary: written by AI from the English translation, checked, (translated).
    english = sources.translations["en"].name
    key = "reader_how_4_body" if language == "en" else "reader_how_4_body_translated"
    assert t(language, key, translation=english) in plain
    # It ends with the trust line, then "Report a problem".
    trust = viewmodel.trust_line(mosque, language)
    assert trust in plain and plain.index(trust) > plain.index(t(language, key, translation=english))
    assert plain.index(t(language, "reader_report")) > plain.index(trust)
    assert how.index("mailto:someone@example.org") > how.index('class="trust trust--sheet"')


def test_the_range_set_today_line_closes_how_this_was_made(client, session):
    mosque = h.make_mosque(session)
    mosque.range_set_at = datetime.now(timezone.utc)
    session.commit()
    h.seed_night_one(session)
    _, text = get(client, "/m/test/tonight")
    how = text.split('id="sheet-how"')[1].split("</section>")[0]
    start = t("en", "reader_trust_today", time="").strip()
    assert start == "Range set by the mosque today,"
    assert start in how


@pytest.mark.parametrize("language", ["en", "ur"])
def test_a_citation_marks_each_name_in_the_language_it_is_written_in(client, session, language):
    h.make_mosque(session)
    h.seed_night_one(session)
    for path in ("/m/test/tonight", "/m/test/tonight/print"):
        page = outline(client.get(f"{path}?lang={language}"))
        arabic = [stack for data, stack in page.texts if data.strip() in ("[كتاب]", "[مؤلف]")]
        latin = [stack for data, stack in page.texts if "[Book] — [Author]" in data]
        if language == "ur":
            assert arabic and not latin
            assert all(quran_marked(stack) and stack[-1][1].get("class") == "cite-name" for stack in arabic)
        else:
            assert latin and not arabic  # English names on an English page need no mark


# -- fonts -------------------------------------------------------------------------

STATIC = Path(__file__).resolve().parents[1] / "app" / "static"


def test_every_font_file_the_styles_name_is_shipped_with_the_app():
    css = (STATIC / "css" / "fonts.css").read_text(encoding="utf-8")
    urls = re.findall(r"url\(([^)]+)\)", css)
    assert urls
    for url in urls:
        assert url.startswith("../fonts/"), url  # nothing is fetched from another site
        assert (STATIC / "css" / url).resolve().is_file(), url


def test_the_basmala_sign_is_drawn_smaller_so_it_fits_a_small_phone():
    """As one sign (U+FDFD) it is over eleven letters wide: at full size it made "Read on" scroll sideways."""
    css = (STATIC / "css" / "fonts.css").read_text(encoding="utf-8")
    faces = re.findall(r"@font-face\s*\{([^}]*)\}", css)
    amiri = [face for face in faces if "'Amiri'" in face]
    for_the_sign = [face for face in amiri if re.search(r"unicode-range:\s*U\+FDFD\s*;", face)]
    assert len(for_the_sign) == 2  # regular and bold
    assert all(re.search(r"size-adjust:\s*76%", face) for face in for_the_sign)
    # The later rule is the one a browser uses, so these two must come after the whole faces.
    assert amiri[-2:] == for_the_sign


def test_an_arabic_sign_inside_english_text_is_drawn_by_a_shipped_face():
    tokens = (STATIC / "css" / "tokens.css").read_text(encoding="utf-8")
    stack = re.search(r"--font-text:\s*([^;]+);", tokens).group(1)
    names = [name.strip().strip("'\"") for name in stack.split(",")]
    assert names[:2] == ["Instrument Sans", "Noto Sans Arabic"]


# -- accessibility that needs no browser ---------------------------------------------


def test_the_checker_itself_catches_what_it_is_for():
    bad = (
        '<html lang="ur" dir="ltr"><body><h1>one</h1><h1>two</h1><h3>skipped</h3>'
        '<button></button><a href="/x"><svg></svg></a><img src="x.png"><p lang="ar">x</p>'
        '<a href="/y" tabindex="2">y</a><i id="twice"></i><i id="twice"></i>'
        '<section aria-labelledby="nowhere"></section></body></html>'
    )
    found = " | ".join(h.a11y_problems(bad))
    for expected in (
        "html dir is 'ltr'", "2 h1 headings", "h3 'skipped' follows an h1", "<button class=None> has no accessible name",
        "<a class=None> has no accessible name", "<svg class=None> has neither a name nor aria-hidden", "<img> without alt",
        "<p lang='ar'> has no dir", "lacks translate", "positive tabindex 2", "id 'twice' is used twice",
        "aria-labelledby names 'nowhere'",
    ):
        assert expected in found, expected
    good = (
        '<html lang="en" dir="ltr"><body><h1>one</h1><h2>two</h2><button aria-label="Close"><svg aria-hidden="true"></svg></button>'
        '<a href="/x">x</a><p lang="ar" dir="rtl" translate="no">x</p></body></html>'
    )
    assert h.a11y_problems(good) == []


def _states(session) -> None:
    """Mosques in every state a reader can meet, beside the ready night of ``test``."""
    h.make_mosque(session, fixed_night=2)  # night 1 past and ready, night 2 tonight
    h.seed_night_one(session, extras=True)  # night 1 with its in-depth summary and its quiz
    for language in ("en", "ur"):
        h.add_primer(session, h.full_content(language), language=language, span=("2:142", "2:252"))
    h.make_mosque(session, "queued", fixed_night=3)
    h.make_mosque(session, "failed", fixed_night=4)
    h.make_mosque(session, "none", fixed_night=5)
    h.make_mosque(session, "english-only", fixed_night=6)
    spans = {m.slug: tonight_of(m)[1] for m in session.query(Mosque).all() if m.slug != "test"}
    for language in ("en", "ur"):
        h.add_primer(session, None, language=language, span=spans["queued"], status=Primer.QUEUED)
        h.add_primer(session, None, language=language, span=spans["failed"], status=Primer.FAILED)
    h.add_primer(session, {"summary": "[en summary only]"}, span=spans["english-only"])
    ordinary_mosque(session, "before", days_ago=-5)
    ordinary_mosque(session, "done", days_ago=45)


READER_PAGES = [
    "/m/test/tonight", "/m/test/night/1", "/m/test/nights", "/m/test/tonight/print",
    "/m/queued/tonight", "/m/failed/tonight", "/m/none/tonight", "/m/english-only/tonight",
    "/m/english-only/tonight/print", "/m/none/tonight/print", "/m/before/tonight", "/m/before/nights",
    "/m/done/tonight", "/m/done/nights", "/m/done/tonight/print", "/m/done/night/3",
    "/m/nobody/tonight", "/m/test/night/99", "/m/test/night/20", "/no-such-page",
]


@pytest.mark.parametrize("language", ["en", "ur"])
@pytest.mark.parametrize("path", READER_PAGES)
def test_every_reader_page_passes_the_checks_that_need_no_browser(client, session, monkeypatch, path, language):
    _states(session)
    for slug in ("test", "queued"):
        session.query(Mosque).filter_by(slug=slug).one().show_occasions = True
    session.commit()
    h.approve(monkeypatch, "occasion-1", "word-1")  # the parts hidden today are checked too
    response = client.get(f"{path}?lang={language}")
    assert response.status_code in (200, 404)
    html = response.get_data(as_text=True)
    assert f'<html lang="{language}"' in html
    assert h.a11y_problems(html) == []


@pytest.mark.parametrize("language", ["en", "ur"])
def test_a_sheet_is_a_named_section_with_a_named_close_button(client, session, language):
    h.make_mosque(session)
    h.seed_night_one(session)
    _, text = get(client, f"/m/test/tonight?lang={language}")
    sheets = re.findall(r'<section class="sheet[^"]*" id="([^"]+)" aria-labelledby="([^"]+)" tabindex="-1">', text)
    assert len(sheets) >= 6
    for sheet_id, title_id in sheets:
        assert title_id == f"{sheet_id}-title" and f'<h2 class="sheet-title" id="{title_id}">' in text
    close = t(language, "reader_close")
    assert text.count(f'data-sheet-close aria-label="{close}"') == len(sheets)
    # Every link that opens a sheet names a sheet that is on the page.
    for target in set(re.findall(r'href="#(sheet-[a-z0-9-]+)"', text)):
        assert f'id="{target}"' in text


@pytest.mark.parametrize("language", ["en", "ur"])
def test_the_skip_link_sits_inside_the_page_frame_and_leads_to_the_cards(client, session, language):
    """Inside the frame it goes quiet with the rest of the page while a sheet is open."""
    _states(session)
    for path in ("/m/test/tonight", "/m/test/nights", "/m/queued/tonight"):
        _, text = get(client, f"{path}?lang={language}")
        frame = text.split('<div class="app" id="app">')[1]
        first_link = re.search(r"<a\b[^>]*>", frame).group(0)
        assert 'class="skip"' in first_link and 'href="#cards"' in first_link
        assert 'id="cards"' in frame and t(language, "reader_skip") in frame


def test_play_buttons_and_the_text_size_button_say_what_they_do(client, session):
    h.make_mosque(session)
    h.seed_night_one(session)
    for language in ("en", "ur"):
        _, text = get(client, f"/m/test/tonight?lang={language}")
        plays = re.findall(r'<a class="play"[^>]*aria-label="([^"]+)"', text)
        assert len(plays) >= 3 and all("2:" in label or "1:" in label for label in plays)
        assert len(set(plays)) == len(set(re.findall(r'<a class="play" href="([^"]+)"', text)))  # one name per verse
        size = re.search(r'<button type="button" class="tool tool--size"[^>]*>', text).group(0)
        assert f'aria-label="{t(language, "reader_text_size")}"' in size
        assert "{step}" in re.search(r'data-label="([^"]+)"', size).group(1)


# -- the in-depth summary and the quiz ----------------------------------------------
#
# Two optional parts of a primer. The pages show a way in only when the part is
# there, and what arrives without scripts must already be useful: the summary
# is a plain section, and the quiz lists every question with its answer, its
# explanation and the cited verse inside a fold-out.

STATIC = Path(__file__).resolve().parent.parent / "app" / "static"


def sheet_of(text: str, sheet_id: str) -> str:
    """One sheet's markup (the two new sheets hold no section inside them)."""
    return text.split(f'id="{sheet_id}"')[1].split("</section>")[0]


def card_of(text: str, name: str) -> str:
    return text.split(f'<section class="card card--{name}"')[1].split('<nav class="card-nav"')[0]


def extras_night(session, **mosque_fields) -> None:
    h.make_mosque(session, **mosque_fields)
    h.seed_night_one(session, extras=True)


@pytest.mark.parametrize("language", ["en", "ur"])
def test_the_summary_card_opens_the_in_depth_summary_only_when_there_is_one(client, session, language):
    extras_night(session)
    _, text = get(client, f"/m/test/tonight?lang={language}")
    card = card_of(text, "summary")
    assert 'href="#sheet-detail" data-sheet' in card and t(language, "reader_detail_open") in card
    assert t(language, "reader_detail_minutes_one") in card
    # Under the two paragraphs, above the AI label.
    assert card.index("summary paragraph two]") < card.index("#sheet-detail") < card.index('class="ai-label"')
    assert 'id="sheet-detail"' in text and "css/extras.css" in text


def test_a_primer_without_the_two_parts_shows_no_button_no_panel_and_no_sheet(client, session):
    h.make_mosque(session)
    h.seed_night_one(session)
    _, text = get(client, "/m/test/tonight")
    for absent in ("sheet-detail", "sheet-quiz", "detail-open", "quiz-invite", "extras.css", "quiz.js"):
        assert absent not in text
    assert t("en", "reader_detail_open") not in text and t("en", "reader_quiz_invite") not in text
    assert sheet_of(text, "sheet-how").count("<li") == 4


@pytest.mark.parametrize("part", ["detail", "quiz"])
def test_each_part_shows_alone_when_the_other_is_missing_or_malformed(client, session, part):
    h.make_mosque(session)
    h.seed_night_one(session, languages=())
    content = h.with_extras(h.full_content())
    other = "quiz" if part == "detail" else "detail"
    content[other] = {"sections": [{"heading": "[half a part]"}]} if other == "detail" else [{"question": "[half]"}]
    h.add_primer(session, content)
    _, text = get(client, "/m/test/tonight")
    assert f'id="sheet-{part}"' in text and f'href="#sheet-{part}"' in text
    assert f"sheet-{other}" not in text and "[half" not in text
    assert ("quiz.js" in text) == (part == "quiz") and "extras.css" in text
    # "How this was made" speaks of the part that is there, and only of it.
    how = sheet_of(text, "sheet-how")
    assert how.count("<li") == 5
    assert (t("en", "reader_how_5_title") in how) == (part == "detail")
    assert (t("en", "reader_how_6_title") in how) == (part == "quiz")


@pytest.mark.parametrize("language", ["en", "ur"])
def test_the_in_depth_summary_sheet_has_its_range_ai_label_and_every_part(client, session, language):
    extras_night(session)
    response, text = get(client, f"/m/test/tonight?lang={language}")
    sheet = sheet_of(text, "sheet-detail")
    assert t(language, "reader_detail_title") in sheet
    # The night's range, then the AI label with its link to "How this was made", then the parts.
    assert sheet.index('class="card-range detail-range"') < sheet.index('class="ai-label"') < sheet.index("detail heading 1]")
    label = "reader_ai_label" if language == "en" else "reader_ai_label_translated"
    assert t(language, label, translation="Saheeh International") in sheet
    assert 'href="#sheet-how" data-sheet' in sheet
    for number in (1, 2, 3):
        assert f"[{language} detail heading {number}]" in sheet
        assert f"[{language} detail {number} paragraph one]" in sheet and f"[{language} detail {number} paragraph two]" in sheet
    assert sheet.count('<h3 class="detail-heading" id="detail-part-') == 3
    # Each part's span is built by code from its two keys, in order.
    keys = re.findall(r'<bdi class="ref-key">([\d:]+)</bdi>', sheet.split('class="detail-part"', 1)[1])
    spans = [key for key in keys if key not in ("1:5", "2:2", "2:21")]
    assert spans == ["1:1", "1:7", "2:1", "2:74", "2:75", "2:141"]
    # The verses a reader can open from a part are the night's own listen-for verses, on paper, marked as Arabic.
    page = outline(response)
    inside = [(data, stack) for data, stack in page.texts
              if any(attrs.get("id") == "sheet-detail" for _, attrs in stack) and re.search(r"\[w\d-\d+:\d+\]", data)]
    assert len(inside) == 3
    assert all(quran_marked(stack) and on_paper(stack) for _, stack in inside)
    assert all(any(tag == "details" for tag, _ in stack) for _, stack in inside)


@pytest.mark.parametrize("language", ["en", "ur"])
def test_the_share_card_invites_to_the_quiz_and_share_stays_the_main_action(client, session, language):
    extras_night(session)
    _, text = get(client, f"/m/test/tonight?lang={language}")
    card = card_of(text, "share")
    assert 'href="#sheet-quiz" data-sheet' in card
    assert t(language, "reader_quiz_invite") in card and t(language, "reader_quiz_invite_many", n=3) in card
    # The gold Share button first, then the invitation, then the word of the night and the links.
    order = [card.index(mark) for mark in ("data-share", "quiz-invite", 'class="word"', 'class="links')]
    assert order == sorted(order)
    assert card.count("button--gold") == 1
    assert 'id="sheet-quiz"' in text and "js/quiz.js" in text


def test_one_question_is_counted_as_one(client, session):
    h.make_mosque(session)
    h.seed_night_one(session, languages=())
    content = h.full_content()
    content["quiz"] = h.quiz_content(runs=(("1:5", "1:5"),))
    h.add_primer(session, content)
    _, text = get(client, "/m/test/tonight")
    assert t("en", "reader_quiz_invite_one") in card_of(text, "share")
    assert t("en", "reader_quiz_count", n=1, total=1) in sheet_of(text, "sheet-quiz")


@pytest.mark.parametrize("language", ["en", "ur"])
def test_without_scripts_the_quiz_lists_each_question_with_its_answer_explanation_and_verse(client, session, language):
    extras_night(session)
    response, text = get(client, f"/m/test/tonight?lang={language}")
    sheet = sheet_of(text, "sheet-quiz")
    assert t(language, "reader_quiz_title") in sheet
    items = sheet.split('data-quiz-item')[1:]
    assert len(items) == 3
    right = {1: "b", 2: "c", 3: "a"}
    for number, item in enumerate(items, start=1):
        assert t(language, "reader_quiz_count", n=number, total=3) in item
        assert f"[{language} question {number}]" in item
        # Three options, as a plain list in the stored order: no button that would do nothing without scripts.
        options = re.findall(r'<li class="quiz-choice" data-quiz-option="(\d)"><span class="quiz-option-text">([^<]+)</span></li>', item)
        assert options == [(str(i), f"[{language} option {number}{letter}]") for i, letter in enumerate("abc", start=1)]
        question, fold = item.split("<details", 1)
        assert "<button" not in question
        # The answer, the explanation and the verse wait inside the fold-out.
        assert f"explanation {number}]" not in question and "quiz-right" not in question
        assert f'<summary><span>{t(language, "reader_quiz_show_answer")}</span>' in fold
        assert t(language, "reader_quiz_answer") in fold
        assert f'<strong class="quiz-right-text">[{language} option {number}{right[number]}]</strong>' in fold
        assert f"[{language} explanation {number}]" in fold
        assert t(language, "reader_quiz_verse_many" if number == 3 else "reader_quiz_verse_one") in fold
        assert 'class="quiz-step" hidden' in fold  # "Next question" is the script's
    assert 'data-quiz-result hidden' in sheet
    # The cited verses: the stored Arabic, marked and on paper, and the named translation as stored, with its name.
    page = outline(response)
    in_quiz = [(data, stack) for data, stack in page.texts if any(attrs.get("id") == "sheet-quiz" for _, attrs in stack)]
    verses = [(data, stack) for data, stack in in_quiz if re.search(r"\[w\d-\d+:\d+\]", data)]
    assert [data.strip() for data, _ in verses] == [f"[w1-{k}] [w2-{k}] [w3-{k}]" for k in ("1:5", "2:2", "2:127", "2:128")]
    assert all(quran_marked(stack) and on_paper(stack) for _, stack in verses)
    assert all(any(tag == "details" for tag, _ in stack) for _, stack in verses)
    for key in ("1:5", "2:2", "2:127", "2:128"):
        assert f"[{language} translation of {key}]" in sheet
    name = get_sources().translations[language].name
    assert sheet.count(t(language, "reader_translation_by", name=name)) == 4
    assert re.findall(r'<bdi class="ref-key">([\d:]+)</bdi>', sheet) == ["1:5", "2:2", "2:127", "2:128"]


@pytest.mark.parametrize("language", ["en", "ur"])
def test_the_quiz_carries_its_own_ai_line_linking_to_how_this_was_made(client, session, language):
    extras_night(session)
    _, text = get(client, f"/m/test/tonight?lang={language}")
    sheet = sheet_of(text, "sheet-quiz")
    key = "reader_quiz_ai" if language == "en" else "reader_quiz_ai_translated"
    line = t(language, key, translation="Saheeh International")
    assert line in sheet
    label = sheet.split('class="ai-label"')[1]
    assert 'href="#sheet-how" data-sheet' in label and line in label and t(language, "reader_how_made") in label
    assert t(language, "reader_quiz_private") in sheet


@pytest.mark.parametrize("language", ["en", "ur"])
def test_how_this_was_made_says_what_is_true_of_the_two_parts(client, session, language):
    extras_night(session)
    _, text = get(client, f"/m/test/tonight?lang={language}")
    how = sheet_of(text, "sheet-how")
    assert how.count("<li") == 6
    suffix = "" if language == "en" else "_translated"
    for step in ("5", "6"):
        assert t(language, f"reader_how_{step}_title") in how
        assert t(language, f"reader_how_{step}_body{suffix}", translation="Saheeh International") in how
    # It still ends with the trust line.
    assert how.index(t(language, "reader_how_6_title")) < how.index('class="trust trust--sheet"')


@pytest.mark.parametrize("language", ["en", "ur"])
def test_a_past_night_shows_both_parts_the_same_way(client, session, language):
    extras_night(session, fixed_night=2)
    _, text = get(client, f"/m/test/night/1?lang={language}")
    assert t(language, "reader_detail_title_past") in sheet_of(text, "sheet-detail")
    assert t(language, "reader_detail_title") not in sheet_of(text, "sheet-detail")
    assert t(language, "reader_quiz_invite_many_past", n=3) in card_of(text, "share")
    assert len(sheet_of(text, "sheet-quiz").split("data-quiz-item")) == 4


@pytest.mark.parametrize("language", ["en", "ur"])
@pytest.mark.parametrize(
    "kept", [(), ("detail",), ("quiz",), ("detail", "quiz")], ids=["neither", "summary-only", "quiz-only", "both"]
)
@pytest.mark.parametrize("path", ["/m/test/tonight", "/m/test/night/1"])
def test_a_night_that_lost_a_part_to_the_hide_list_points_at_nothing_that_is_not_there(
    client, session, monkeypatch, path, kept, language
):
    """The stored primer holds both parts; the hide list (data/hidden.txt) takes one, or both."""
    extras_night(session, fixed_night=2 if path.endswith("/night/1") else 1)
    listed = set()
    if "detail" not in kept:
        listed.add(hidden.detail_id(*h.NIGHT_1))
    if "quiz" not in kept:
        listed.add(h.quiz_content()[0]["id"])  # one of three questions: two are left, too few for a quiz
    monkeypatch.setattr(hidden, "hidden_ids", lambda: frozenset(listed))

    response, text = get(client, f"{path}?lang={language}")
    assert response.status_code == 200
    assert card_ids(text) == ["cover", "summary", "themes", "listen", "lesson", "share"]
    has_detail, has_quiz = "detail" in kept, "quiz" in kept

    # Every link inside the page, and every name an element borrows, leads to something that is there.
    ids = set(re.findall(r'\bid="([^"]+)"', text))
    for target in re.findall(r'href="#([^"]+)"', text):
        assert target in ids, f"a link points at #{target}, which is not on the page"
    for names in re.findall(r'aria-(?:controls|labelledby|describedby)="([^"]+)"', text):
        assert set(names.split()) <= ids, f"{names} names something that is not on the page"

    # A part that is gone leaves no way in, no sheet, no words of its own and no file fetched for it.
    assert ('id="sheet-detail"' in text) == ("detail-open" in text) == has_detail
    assert ('id="sheet-quiz"' in text) == ("quiz-invite" in text) == ("js/quiz.js" in text) == has_quiz
    assert ("detail-next" in text) == (has_detail and has_quiz)  # the summary's own row to the quiz
    assert ("css/extras.css" in text) == (has_detail or has_quiz)
    assert (t(language, "reader_detail_open") in text) == has_detail
    assert (t(language, "reader_quiz_invite") in text) == has_quiz
    assert (f"[{language} detail" in text) == has_detail
    assert (f"[{language} question" in text) == (f"[{language} option" in text) == has_quiz
    # "How this was made" lists the part that is there, and only it.
    how = sheet_of(text, "sheet-how")
    assert how.count("<li") == 4 + len(kept)
    assert (t(language, "reader_how_5_title") in how) == has_detail
    assert (t(language, "reader_how_6_title") in how) == has_quiz
    # The cards that carried the two rows still end with what they always held.
    assert 'class="ai-label"' in card_of(text, "summary") and "data-share" in card_of(text, "share")


def test_the_new_parts_are_shown_as_text_never_as_markup(client, session):
    h.make_mosque(session)
    h.seed_night_one(session, languages=())
    content = h.with_extras(h.full_content())
    content["detail"]["sections"][0]["heading"] = "<script>alert(1)</script>[heading]"
    content["detail"]["sections"][0]["paragraphs"] = ["<b>[paragraph]</b>"]
    content["quiz"][0]["question"] = "<img src=x onerror=alert(1)>[question]"
    content["quiz"][0]["options"] = ["<i>[a]</i>", "[b]", "[c]"]
    content["quiz"][0]["explain"] = "<u>[explain]</u>"
    h.add_primer(session, content)
    raw = client.get("/m/test/tonight").get_data(as_text=True)
    for planted in ("<script>alert(1)", "<b>[paragraph]", "<img src=x", "<i>[a]", "<u>[explain]"):
        assert planted not in raw and html_lib.escape(planted) in raw


@pytest.mark.parametrize("language", ["en", "ur"])
def test_the_two_new_sheets_are_named_sections_that_close_like_the_others(client, session, language):
    extras_night(session)
    _, text = get(client, f"/m/test/tonight?lang={language}")
    # The long read is marked as one the script reopens where it was left; the quiz starts at its top.
    for sheet_id, kind, keep in (("sheet-detail", "detail", " data-keep-place"), ("sheet-quiz", "quiz", "")):
        assert f'<section class="sheet sheet--{kind}" id="{sheet_id}" aria-labelledby="{sheet_id}-title" tabindex="-1"{keep}>' in text
        sheet = sheet_of(text, sheet_id)
        assert f'<h2 class="sheet-title" id="{sheet_id}-title">' in sheet
        assert f'data-sheet-close aria-label="{t(language, "reader_close")}"' in sheet
        assert t(language, "reader_back_to_cards") in sheet  # the way back without scripts
    # Inside the app's frame nothing new: both sheets sit with the other sheets, outside it.
    assert text.index('id="sheets"') < text.index('id="sheet-detail"') < text.index('id="sheet-quiz"')


@pytest.mark.parametrize("language", ["en", "ur"])
@pytest.mark.parametrize("path", ["/m/test/tonight", "/m/test/night/1"])
def test_the_new_markup_passes_the_checks_that_need_no_browser(client, session, monkeypatch, path, language):
    extras_night(session, fixed_night=2 if path.endswith("/1") else 1, show_occasions=True)
    h.approve(monkeypatch, "occasion-1", "word-1")
    html = client.get(f"{path}?lang={language}").get_data(as_text=True)
    assert 'id="sheet-detail"' in html and 'id="sheet-quiz"' in html
    assert h.a11y_problems(html) == []


@pytest.mark.parametrize("language", ["en", "ur"])
def test_the_print_sheet_does_not_change(client, session, language):
    extras_night(session)
    _, text = get(client, f"/m/test/tonight/print?lang={language}")
    for absent in ("detail heading", "question 1]", "option 1a]", "sheet-quiz", "sheet-detail", "extras.css", "quiz.js"):
        assert absent not in text


def test_the_quiz_script_sends_nothing_and_keeps_its_place_only_for_the_tab():
    script = (STATIC / "js" / "quiz.js").read_text(encoding="utf-8")
    code = re.sub(r"/\*.*?\*/", "", script, flags=re.DOTALL)
    code = "\n".join(line.split("//")[0] for line in code.splitlines())
    for sender in ("fetch(", "XMLHttpRequest", "sendBeacon", "WebSocket", "localStorage", "document.cookie", "<form", ".submit("):
        assert sender not in code, sender
    assert "sessionStorage" in code
    # It never opens or closes a sheet itself, and animates nothing.
    for other in ("pushState", "history.", "animate(", "requestAnimationFrame", "setInterval", "scrollIntoView", "behavior"):
        assert other not in code, other


def test_the_new_styles_move_only_for_readers_who_have_not_asked_for_less():
    css = (STATIC / "css" / "extras.css").read_text(encoding="utf-8")
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)
    # Everything that moves is declared inside the one block for readers who have not asked for less.
    assert css.count("@media (prefers-reduced-motion: no-preference)") == 1
    calm, moving = css.split("@media (prefers-reduced-motion: no-preference)")
    assert "transition" not in calm and "animation" not in calm
    block, after = moving.split("@keyframes", 1)
    assert "animation" in block and "transition" in block
    # Only transform and opacity are ever moved: by the one transition, and by every set of keyframes.
    assert set(re.findall(r"transition:\s*([a-z-]+)", block)) == {"transform"}
    frames = "@keyframes" + after
    assert "@media" not in frames  # nothing but keyframes follows the block
    moved = set(re.findall(r"([a-z-]+)\s*:", re.sub(r"@keyframes\s+[a-z-]+", "", frames)))
    assert moved <= {"opacity", "transform"}, moved
    # Their timing comes from the shared motion tokens, never a time of their own.
    assert not re.search(r"\d\s*m?s\b", css)
    for used in re.findall(r"(?:animation|transition)[a-z-]*:[^;}]*", block):
        assert "var(--t-" in used or "var(--i" in used, used
    # The movements it borrows are the cards' own two, defined in reader.css.
    reader = (STATIC / "css" / "reader.css").read_text(encoding="utf-8")
    own = set(re.findall(r"@keyframes\s+([a-z-]+)", frames))
    for name in set(re.findall(r"animation:\s*([a-z-]+)", block)) - own:
        assert f"@keyframes {name} " in reader, name
    # Built on the design tokens: no colour of its own at all.
    assert set(re.findall(r"#[0-9A-Fa-f]{3,8}\b", css)) == set()
    assert re.findall(r"rgba?\([^)]*\)", css) == []
    # Every token it names is one tokens.css defines.
    tokens = (STATIC / "css" / "tokens.css").read_text(encoding="utf-8")
    for name in set(re.findall(r"var\((--[a-z0-9-]+)\)", css)):
        assert f"{name}:" in tokens, name


# -- round five: the two parts made to belong to the rest of the app -----------------


@pytest.mark.parametrize("language", ["en", "ur"])
def test_both_ways_in_are_the_same_kind_of_row(client, session, language):
    extras_night(session)
    _, text = get(client, f"/m/test/tonight?lang={language}")
    summary, share = card_of(text, "summary"), card_of(text, "share")
    assert '<p class="row-link way-in detail-open">' in summary
    assert '<p class="row-link way-in quiz-invite">' in share
    for card, title in ((summary, "reader_detail_open"), (share, "reader_quiz_invite")):
        assert f'<span class="way-title">{t(language, title)}</span>' in card
        assert card.count('class="way-sub"') == 1


@pytest.mark.parametrize("language", ["en", "ur"])
def test_each_part_of_the_in_depth_summary_says_which_it_is(client, session, language):
    extras_night(session)
    _, text = get(client, f"/m/test/tonight?lang={language}")
    sheet = sheet_of(text, "sheet-detail")
    for number in (1, 2, 3):
        count = t(language, "reader_detail_part", n=number, total=3)
        # Inside the heading, so it is read with it.
        assert f'<h3 class="detail-heading" id="detail-part-{number}"><span class="detail-count">{count}</span>' in sheet
    assert t(language, "reader_detail_part", n=4, total=3) not in sheet


@pytest.mark.parametrize("language", ["en", "ur"])
def test_each_fold_out_of_verses_is_described_by_its_own_parts_heading(client, session, language):
    # Every part's fold-out carries the same words; a screen reader's list of
    # controls tells them apart by the heading each one points at.
    extras_night(session)
    _, text = get(client, f"/m/test/tonight?lang={language}")
    sheet = sheet_of(text, "sheet-detail")
    described = re.findall(r'<summary aria-describedby="(detail-part-\d+)">', sheet)
    assert described and len(described) == len(set(described)) == sheet.count('<details class="detail-verses">')
    for target in described:
        assert sheet.count(f'id="{target}"') == 1
        # The fold-out sits in the part whose heading it names.
        part = sheet.split(f'id="{target}"', 1)[1].split('<div class="detail-part">', 1)[0]
        assert f'aria-describedby="{target}"' in part


@pytest.mark.parametrize("language", ["en", "ur"])
def test_the_in_depth_summary_ends_with_the_quiz_and_a_way_out(client, session, language):
    extras_night(session)
    _, text = get(client, f"/m/test/tonight?lang={language}")
    sheet = sheet_of(text, "sheet-detail")
    foot = sheet.split('class="detail-end"')[1]
    assert sheet.index("detail 3 paragraph two]") < sheet.index('class="detail-end"')
    assert 'href="#sheet-quiz" data-sheet' in foot and t(language, "reader_quiz_invite_many", n=3) in foot
    assert f'data-sheet-close>{t(language, "reader_close")}</button>' in foot
    # The one gold button of the Share card is still the only one on the cards.
    assert card_of(text, "share").count("button--gold") == 1


def test_the_in_depth_summary_alone_ends_with_the_way_out_only(client, session):
    h.make_mosque(session)
    h.seed_night_one(session, languages=())
    content = h.with_extras(h.full_content())
    del content["quiz"]
    h.add_primer(session, content)
    _, text = get(client, "/m/test/tonight")
    foot = sheet_of(text, "sheet-detail").split('class="detail-end"')[1]
    assert "#sheet-quiz" not in foot and "data-sheet-close" in foot


@pytest.mark.parametrize("language", ["en", "ur"])
def test_the_quiz_has_a_mark_and_a_star_for_each_question_and_neither_is_read_out(client, session, language):
    extras_night(session)
    response, text = get(client, f"/m/test/tonight?lang={language}")
    sheet = sheet_of(text, "sheet-quiz")
    marks = sheet.split('class="progress quiz-progress" aria-hidden="true"')[1].split("</div>")[0]
    assert marks.count('class="progress-seg"') == 3
    stars = sheet.split('class="quiz-stars" aria-hidden="true"')[1].split("</p>")[0]
    assert stars.count("data-quiz-star") == 3
    # The stars sit inside the closing panel, which only the script shows, over the number.
    result = sheet.split("data-quiz-result hidden")[1]
    assert result.index("quiz-stars") < result.index("data-quiz-score")
    # No star carries words: the count beside them says it.
    assert not re.search(r"<svg class=\"quiz-star\"[^>]*aria-label", sheet)


def test_the_scripts_remember_a_long_reads_place_and_name_the_quizs_moments():
    story = (STATIC / "js" / "story.js").read_text(encoding="utf-8")
    assert "data-keep-place" in story and "places[" in story
    # The cards' progress marks are the ones in the header; the quiz's row is its own script's.
    assert "all('.top .progress-seg')" in story
    quiz = (STATIC / "js" / "quiz.js").read_text(encoding="utf-8")
    for name in ("is-arriving", "is-fresh", "is-lit", "is-done", "is-current"):
        assert f"'{name}'" in quiz, name
    css = (STATIC / "css" / "extras.css").read_text(encoding="utf-8")
    for name in ("is-arriving", "is-fresh", "is-lit"):
        assert f".{name}" in css, name


def test_the_covers_moon_gives_way_on_a_short_screen_and_never_resizes_mid_scroll():
    # A phone with the browser's bars showing is about 660 px tall: there the moon shrinks so
    # the night's range stays above the Begin button. The height it is sized by is the small
    # one (svh, with vh for a browser that lacks it), never the one that changes as the bars
    # slide away (dvh), so the moon cannot change size while a reader scrolls.
    css = (STATIC / "css" / "reader.css").read_text(encoding="utf-8")
    rules = re.findall(r"\.card--cover \.cover-moon \{([^}]*)\}", css)
    assert len(rules) == 2                           # one for every page, one for Urdu's taller lines
    for body in rules:
        widths = re.findall(r"width: (min\([^;]+);", body)
        assert len(widths) == 2 and "100vh" in widths[0] and "100svh" in widths[1]
        assert all("dvh" not in w and "max(" in w and "14rem" in w for w in widths)
    assert 'html[lang="ur"] .card--cover .cover-moon' in css


def test_the_keys_that_scroll_a_page_scroll_an_open_sheet():
    # A sheet opens with the focus on its Close button, outside the part that scrolls, so
    # without this a reader with a keyboard alone could not read to the end of a long one.
    story = (STATIC / "js" / "story.js").read_text(encoding="utf-8")
    block = story.split("var SCROLLS = ", 1)[1].split("\n  });", 1)[0]
    for key in ("ArrowDown", "ArrowUp", "PageDown", "PageUp", "Home", "End", "' '"):
        assert key in block.split("};", 1)[0]
    assert "if (!open.length || !SCROLLS[event.key] || event.defaultPrevented) return;" in block
    # Typing and choosing keep their keys, and the space bar still presses a control.
    assert "tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA'" in block
    assert "event.key === ' ' && (tag === 'BUTTON' || tag === 'A' || tag === 'SUMMARY')" in block
    assert "topSheet().el.querySelector('.sheet-body')" in block and "body.scrollTop" in block
    # It jumps; it does not glide: nothing here moves for a reader who asked for less motion.
    assert "smooth" not in block and "scrollIntoView" not in block and "animate(" not in block


def test_in_forced_colours_the_two_bars_keep_a_plain_backing():
    # Their veils are gradients, which forced colours (Windows high contrast) take away;
    # without a backing a card's text shows through the header and through Back and Next.
    css = (STATIC / "css" / "reader.css").read_text(encoding="utf-8")
    block = css.split("@media (forced-colors: active) {", 1)[1].split("\n}", 1)[0]
    assert ".top::before { inset: 0; background: Canvas; }" in block
    assert ".js .card-nav { background: Canvas; }" in block

