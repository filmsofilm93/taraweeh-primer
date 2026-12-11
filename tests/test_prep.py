"""The imam's prep sheet: behind the PIN, tonight's cited passages on one page.

Every verse, translation and model string here is a placeholder in square
brackets (see ``helpers_reader``); nothing is scripture typed from memory.
"""

from __future__ import annotations

import html as html_lib
import re
from html.parser import HTMLParser

import pytest

import helpers_reader as h
from app import generation, schedule, viewmodel
from app.i18n import t
from app.models import Passage, Primer
from helpers_lead import OTHER_PIN, make_mosque, sign_in

SLUG = "test-masjid"
PREP = f"/m/{SLUG}/prep"
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


@pytest.fixture(autouse=True)
def _simple_find(monkeypatch):
    """These tests are about the page, not about how the generation queue finds a primer."""
    h.use_simple_find(monkeypatch)


# -- small tools ---------------------------------------------------------------


def page(client, path: str = PREP):
    """Fetch a page; return the response and its text with entities decoded."""
    response = client.get(path)
    return response, html_lib.unescape(response.get_data(as_text=True))


def words(text: str) -> str:
    """The page as a person reads it: no tags, single spaces."""
    return " ".join(re.sub(r"<[^>]+>", " ", text).split())


class _Outline(HTMLParser):
    """Records, for every piece of text, the attributes of the elements around it."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, dict]] = []
        self.texts: list[tuple[str, list[tuple[str, dict]]]] = []

    def handle_starttag(self, tag, attrs):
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


def marked_arabic(stack) -> bool:
    return any(
        attrs.get("lang") == "ar" and attrs.get("dir") == "rtl" and attrs.get("translate") == "no"
        for _, attrs in stack
    )


def on_paper(stack) -> bool:
    return any("paper" in (attrs.get("class") or "").split() for _, attrs in stack)


def night_one(session, *, languages=("en", "ur"), **fields):
    """A real mosque on its first night, with night 1 stored and ready."""
    mosque = make_mosque(session, SLUG, night=1, **fields)
    h.seed_night_one(session, languages=languages)
    return mosque


def lead(client, session, **fields):
    mosque = night_one(session, **fields)
    assert sign_in(client, SLUG).status_code == 303
    return mosque


# -- behind the PIN --------------------------------------------------------------


def test_the_prep_sheet_is_behind_the_pin(client, session):
    night_one(session)
    response = client.get(PREP)
    assert response.status_code == 303
    assert response.headers["Location"].endswith(f"/m/{SLUG}/pin?next={PREP}")
    assert "[en theme one]" not in response.get_data(as_text=True)

    # The PIN page sends the lead on to the sheet they asked for.
    response = client.post(
        f"/m/{SLUG}/pin", data={"pin": "482915", "next": PREP, "csrf_token": _token(client)}
    )
    assert response.status_code == 303 and response.headers["Location"].endswith(PREP)
    response, text = page(client)
    assert response.status_code == 200
    assert "[en theme one]" in text


def _token(client) -> str:
    with client.session_transaction() as cookie:
        cookie.setdefault("csrf", "test-csrf-token")
        return cookie["csrf"]


def test_another_mosques_pin_does_not_open_it(client, session):
    night_one(session)
    make_mosque(session, "other-masjid", pin=OTHER_PIN, night=1)
    assert sign_in(client, "other-masjid", OTHER_PIN).status_code == 303
    assert client.get("/m/other-masjid/prep").status_code == 200
    assert client.get(PREP).status_code == 303


def test_the_sheet_is_never_cached_and_never_indexed(client, session):
    lead(client, session)
    response, text = page(client)
    assert "no-store" in response.headers["Cache-Control"]
    assert '<meta name="robots" content="noindex">' in text


def test_an_unknown_mosque_has_no_prep_sheet(client, session):
    assert client.get("/m/no-such-masjid/prep").status_code == 404


def test_the_edit_page_links_to_the_sheet(client, session):
    lead(client, session)
    assert f'href="{PREP}"' in client.get(f"/m/{SLUG}/edit").get_data(as_text=True)


# -- what is on it ---------------------------------------------------------------


def test_it_opens_with_the_line_from_the_brief_and_tonights_range(client, session):
    lead(client, session)
    response, text = page(client)
    read = words(text)
    assert "Passages for tonight's short talk. Check each against its source before quoting." in read
    assert t("en", "lead_prep_intro") in read
    assert "Test Masjid · Edmonton" in read
    assert "Night 1" in read and "Juz 1 of 30" in read
    assert "Al-Fatihah 1:1 to Al-Baqarah 2:141" in read
    assert "148 verses" in read
    assert 'data-state="tonight"' in text


@pytest.mark.parametrize(
    "language, line, whole",
    [("en", "In juz 1 of 30", "Juz 1 of 30"), ("ur", "پارہ 1 کا حصہ، کل 30", "پارہ 1، کل 30")],
)
def test_a_range_the_lead_set_never_claims_a_whole_juz_on_the_sheet(client, session, language, line, whole):
    span = ("2:92", "2:141")
    mosque = lead(client, session)
    schedule.set_tonight_range(session, mosque, *span)
    session.commit()
    # With no primer for the new range yet the head of the sheet still stands, and says the same.
    _, text = page(client, f"{PREP}?lang={language}")
    assert f'<span class="prep-juz">· {line}</span>' in text and whole not in text
    h.add_primer(session, {"range": {"from": span[0], "to": span[1]}, "summary": "[only a summary]"},
                 language=language, span=span)
    _, text = page(client, f"{PREP}?lang={language}")
    assert 'data-state="tonight"' in text
    assert f'<span class="prep-juz">· {line}</span>' in text and whole not in text


def test_every_theme_is_there_with_its_quotes_in_full(client, session):
    lead(client, session)
    _, text = page(client)
    read = words(text)
    for n in ("one", "two", "three"):
        assert f"[en theme {n}]" in read and f"[en gist {n}]" in read
    # Theme one has two quotes: the Arabic as stored, the app's translation, the citation.
    sentences = h.placeholder_sentences()
    assert sentences[0].strip() in text  # deeper-1a quotes sentence 1
    assert sentences[3].strip() in text and sentences[4].strip() in text  # deeper-1b: 4 and 5
    assert "[en translation of quote deeper-1a]" in text
    assert "[en translation of quote deeper-1b]" in text
    assert t("en", "reader_app_translation") in read
    assert read.count("[Book] — [Author], vol. 2, pp. 429–430") == 3  # the citation, built from the stored pages
    assert "https://qaf.ai/passages/placeholder-passage" in text
    # The lead-in is built by code from the stored names.
    assert "[Author] writes in [Book]:" in read
    # Themes two and three have none, and the sheet says so instead of leaving a gap.
    assert read.count(t("en", "lead_prep_no_quote")) == 2


def test_listen_for_verses_duas_and_the_lesson_are_there(client, session):
    lead(client, session)
    _, text = page(client)
    read = words(text)
    for key in h.LISTEN_KEYS:
        assert f"[w1-{key}]" in text  # the verse's Arabic, from the verse table
        assert f"[en translation of {key}]" in text
        assert f"[en why {key}]" in read
    assert "translator's note on 2:2" in read  # footnotes are printed, not folded away
    assert "Translation: Saheeh International" in read
    # Three verses, two du'as: 2:127 and 2:128 follow one another and are one entry.
    assert t("en", "lead_prep_duas_many", n=2) in read
    for key in ("1:6", "2:127", "2:128"):
        assert f"[w1-{key}]" in text
    assert t("en", "lead_prep_lesson") in read
    assert "[en translation of quote lesson-1]" in text
    assert t("en", "reader_not_a_ruling") in read


def test_every_dua_is_listed_where_the_readers_page_stops_at_seven(client, session):
    mosque = make_mosque(session, SLUG, night=1)
    keys = [f"2:{n}" for n in range(101, 118, 2)]  # nine keys inside night 1, no two neighbours: nine du'as
    h.add_verses(session, [*h.LISTEN_KEYS, *keys])
    h.add_translations(session, [*h.LISTEN_KEYS, *keys])
    h.add_chapters(session)
    h.add_passage(session)
    content = h.full_content("en")
    content["duas"] = keys
    h.add_primer(session, content)
    sign_in(client, mosque.slug)

    _, sheet = page(client)
    assert all(f"[w1-{key}]" in sheet for key in keys)
    assert t("en", "lead_prep_duas_many", n=9) in words(sheet)

    _, cards = page(client, f"/m/{SLUG}/tonight")
    shown = [key for key in keys if f"[w1-{key}]" in cards]
    assert len(shown) == viewmodel.MAX_DUAS_SHOWN == 7


def test_each_quote_has_copy_with_citation_and_the_parts_it_copies(client, session):
    lead(client, session)
    response, text = page(client)
    quotes = re.findall(r"<figure class=\"prep-quote\" data-quote>.*?</figure>", text, flags=re.S)
    assert len(quotes) == 3  # two under theme one, and the lesson
    for block in quotes:
        assert "data-copy-quote" in block and t("en", "lead_prep_copy") in block
        for part in ("arabic", "label", "translation", "citation", "link"):
            assert f'data-part="{part}"' in block
        assert 'data-copied="Copied"' in block
    # The button is hidden until the script that makes it work has loaded.
    assert re.search(r"<button[^>]*\bhidden\b[^>]*data-copy-quote", text)
    assert "js/lead.js" in text


def test_quran_and_book_text_are_marked_as_arabic_and_sit_on_paper(client, session):
    lead(client, session)
    parsed = outline(client.get(PREP))
    verses = [stack for data, stack in parsed.texts if re.search(r"\[w\d-\d+:\d+\]", data)]
    book = [stack for data, stack in parsed.texts if "of the placeholder passage" in data]
    assert len(verses) >= 6 and len(book) >= 3
    for stack in [*verses, *book]:
        assert marked_arabic(stack) and on_paper(stack)


def test_the_word_and_the_occasion_reports_are_left_off_the_sheet(client, session, monkeypatch):
    lead(client, session, show_occasions=True)
    h.approve(monkeypatch, "word-1", "occasion-1")
    _, text = page(client)
    assert "[en translation of quote word-1]" not in text
    assert "[en translation of quote occasion-1]" not in text
    # The reader's page, with the same approvals, does show them.
    _, cards = page(client, f"/m/{SLUG}/tonight")
    assert "[en translation of quote word-1]" in cards


def test_the_in_depth_summary_and_the_quiz_are_left_off_the_sheet(client, session):
    """They are the reader's; the sheet stays what the brief names (round four changed nothing here)."""
    mosque = make_mosque(session, SLUG, night=1)
    h.seed_night_one(session, extras=True)
    assert sign_in(client, SLUG).status_code == 303
    response, text = page(client)
    assert response.status_code == 200
    for absent in ("detail heading", "question 1]", "option 1a]", "sheet-quiz", "sheet-detail", "extras.css", "quiz.js"):
        assert absent not in text
    # The reader's page for the same night does carry them.
    _, cards = page(client, f"/m/{SLUG}/tonight")
    assert "[en detail heading 1]" in cards and "[en question 1]" in cards
    assert mosque.slug == SLUG


def test_model_written_text_is_shown_as_text_never_as_markup(client, session):
    mosque = make_mosque(session, SLUG, night=1)
    h.seed_night_one(session, languages=())
    content = h.full_content("en")
    content["themes"][0]["title"] = "<b>[bold title]</b>"
    content["themes"][0]["deeper"][0]["quote_translation"] = '<script>alert("x")</script>[quote]'
    h.add_primer(session, content)
    sign_in(client, mosque.slug)
    raw = client.get(PREP).get_data(as_text=True)
    assert "<b>[bold title]" not in raw and '<script>alert("x")' not in raw
    assert "&lt;b&gt;[bold title]" in raw


# -- it follows the page's language -------------------------------------------------


def test_the_sheet_in_urdu(client, session):
    lead(client, session)
    response, text = page(client, PREP + "?lang=ur")
    assert response.status_code == 200
    assert '<html lang="ur" dir="rtl"' in text
    read = words(text)
    assert t("ur", "lead_prep_title") in read and t("ur", "lead_prep_intro") in read
    assert "[ur theme one]" in read and "[ur translation of quote deeper-1a]" in text
    assert "[ur translation of 2:2]" in text and "Bayan-ul-Quran" in read
    assert "[en theme one]" not in read
    # The Arabic is the same stored text in both languages.
    assert h.placeholder_sentences()[0].strip() in text
    # The choice is remembered, and the way back to English is one link.
    assert "lang=ur" in response.headers.get("Set-Cookie", "")
    assert f'href="{PREP}?lang=en"' in text
    _, again = page(client)
    assert '<html lang="ur" dir="rtl"' in again


def test_urdu_missing_but_english_ready_offers_the_english_sheet(client, session):
    lead(client, session, languages=("en",))
    _, text = page(client, PREP + "?lang=ur")
    read = words(text)
    assert t("ur", "lead_prep_empty_language") in read
    assert f'href="{PREP}?lang=en"' in text
    assert "[en theme one]" not in read


# -- when there is nothing to show -----------------------------------------------


def test_no_primer_yet_is_said_plainly(client, session):
    mosque = make_mosque(session, SLUG, night=1)
    h.add_chapters(session)
    sign_in(client, mosque.slug)
    response, text = page(client)
    assert response.status_code == 200
    read = words(text)
    assert t("en", "lead_prep_intro") in read  # the head of the sheet is still there
    assert t("en", "lead_prep_empty_failed") in read
    assert f'href="/m/{SLUG}/edit"' in text
    assert "data-copy-quote" not in text


def test_a_queued_primer_says_it_is_being_written(client, session):
    mosque = make_mosque(session, SLUG, night=1)
    h.add_chapters(session)
    h.add_primer(session, None, status=Primer.QUEUED)
    sign_in(client, mosque.slug)
    _, text = page(client)
    assert 'data-state="preparing"' in text
    assert t("en", "lead_prep_empty_preparing") in words(text)


def test_before_the_first_night_and_after_the_last(client, session):
    make_mosque(session, "soon", night=-5)  # first night is six days away
    make_mosque(session, "done", night=40)  # one juz a night ended ten nights ago
    for slug, key in (("soon", "lead_prep_empty_before"), ("done", "lead_prep_empty_complete")):
        assert sign_in(client, slug).status_code == 303
        response, text = page(client, f"/m/{slug}/prep")
        assert response.status_code == 200
        assert t("en", key) in words(text)
        assert "data-copy-quote" not in text


def test_opening_the_sheet_changes_nothing_and_starts_no_generation(client, session, monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the prep sheet must never queue a primer")

    monkeypatch.setattr(generation, "enqueue_for_mosque", refuse)
    monkeypatch.setattr(generation, "enqueue_range", refuse)
    mosque = make_mosque(session, SLUG, night=1, preset="finish27")  # a range nobody has a primer for
    h.add_chapters(session)
    sign_in(client, mosque.slug)
    before = session.query(Primer).count()
    for path in (PREP, PREP + "?lang=ur", PREP + "?night=2"):
        assert client.get(path).status_code == 200
    session.expire_all()
    assert session.query(Primer).count() == before == 0


# -- the demo mosque -------------------------------------------------------------------


def demo(client, session):
    mosque = make_mosque(session, "demo", name="Demo Masjid", night=8, fixed_night=8)
    h.seed_night_one(session)
    assert sign_in(client, "demo").status_code == 303
    return mosque


def test_the_demos_sheet_points_to_a_night_that_has_a_primer(client, session):
    demo(client, session)
    response, text = page(client, "/m/demo/prep")
    assert response.status_code == 200
    read = words(text)
    assert "Night 8" in read
    assert t("en", "reader_demo_missing_heading") in read
    assert 'href="/m/demo/prep?night=1"' in text
    assert "Preparing" not in read


def test_the_demo_opens_the_sheet_of_any_night_by_number(client, session):
    demo(client, session)
    response, text = page(client, "/m/demo/prep?night=1")
    assert response.status_code == 200
    read = words(text)
    assert "Night 1" in read and "[en theme one]" in read
    assert 'href="/m/demo/prep?night=1&lang=ur"' in text or 'href="/m/demo/prep?lang=ur&night=1"' in text
    for bad in ("0", "31", "abc", "-1"):
        assert client.get(f"/m/demo/prep?night={bad}").status_code == 404


def test_an_ordinary_mosque_always_gets_tonights_sheet(client, session):
    lead(client, session)
    _, text = page(client, PREP + "?night=2")
    read = words(text)
    assert "Night 1" in read and "[en theme one]" in read


# -- review fixes: the edition's marks, citations, and checks that need no browser ----

EDITION_PASSAGE = (
    "[opening sentence of the placeholder passage, long enough] [¬١].\n"
    "# [a heading line of the placeholder passage]\n"
    "[closing sentence of the placeholder passage, long enough] [¬٢] [and a little more]."
)


def test_the_editions_marks_are_left_out_of_what_is_shown_and_of_what_is_copied(client, session):
    mosque = make_mosque(session, SLUG, night=1)
    h.seed_night_one(session, languages=())
    h.add_passage(session, "edition-passage", text=EDITION_PASSAGE)
    content = h.full_content("en")
    content["lesson"] = {"verse_key": "2:21", **h.quote("lesson-1", "edition-passage", (1, 2, 3))}
    h.add_primer(session, content)
    assert sign_in(client, mosque.slug).status_code == 303
    _, text = page(client)
    assert "¬" not in text and "# [a heading" not in text
    # "Copy with citation" copies the text of this element, so it copies no mark either.
    blocks = re.findall(r'<blockquote class="prep-arabic"[^>]*data-part="arabic"[^>]*>(.*?)</blockquote>', text, flags=re.S)
    mine = [block for block in blocks if "a heading line" in block]
    assert len(mine) == 1
    assert '<b class="book-heading">[a heading line of the placeholder passage]</b>' in mine[0]
    assert re.sub(r"<[^>]+>", "", mine[0]) == (
        "[opening sentence of the placeholder passage, long enough].\n"
        "[a heading line of the placeholder passage]\n"
        "[closing sentence of the placeholder passage, long enough] [and a little more]."
    )
    assert t("en", "reader_edition_marks_note") in words(text)
    # Display only: the stored passage is what it was.
    stored = session.get(Passage, "edition-passage")
    assert stored.text == EDITION_PASSAGE and "".join(stored.sentences) == EDITION_PASSAGE


def test_with_the_switch_off_the_sheet_shows_the_passage_as_stored(client, session, monkeypatch):
    monkeypatch.setattr(viewmodel, "HIDE_EDITION_MARKS", False)
    mosque = make_mosque(session, SLUG, night=1)
    h.seed_night_one(session, languages=())
    h.add_passage(session, "edition-passage", text=EDITION_PASSAGE)
    content = h.full_content("en")
    content["lesson"] = {"verse_key": "2:21", **h.quote("lesson-1", "edition-passage", (1, 2, 3))}
    h.add_primer(session, content)
    sign_in(client, mosque.slug)
    _, text = page(client)
    assert "[¬١]" in text and "# [a heading line of the placeholder passage]" in text
    assert t("en", "reader_edition_marks_note") not in words(text)


def test_an_occasion_report_without_attribution_is_not_on_the_sheet_either(client, session, monkeypatch):
    mosque = make_mosque(session, SLUG, night=1, show_occasions=True)
    h.seed_night_one(session, languages=())
    h.add_passage(session, "nameless-passage")
    nameless = session.get(Passage, "nameless-passage")
    for field in ("title_en", "title_ar", "book_title", "book_title_ar", "author_name", "author_name_ar"):
        setattr(nameless, field, "")
    session.commit()
    content = h.full_content("en")
    content["occasions"] = [{"verse_key": "2:21", **h.quote("occasion-1", "nameless-passage", (3, 4, 5))}]
    h.add_primer(session, content)
    h.approve(monkeypatch, "occasion-1")
    sign_in(client, mosque.slug)
    response, text = page(client)
    assert response.status_code == 200
    assert "[en translation of quote occasion-1]" not in text
    assert t("en", "reader_occasion") not in words(text)
    # The view the sheet is drawn from holds no such report at all.
    built = viewmodel.build_night(session, mosque, h.make_schedule(mosque), None, "en", max_duas=None)
    assert built.is_ready and built.listen_for
    assert all(verse.occasion is None for verse in built.listen_for)


@pytest.mark.parametrize("language", ["en", "ur"])
def test_a_citation_on_the_sheet_marks_arabic_names_and_copies_the_same_line(client, session, language):
    lead(client, session)
    _, text = page(client, f"{PREP}?lang={language}")
    cites = re.findall(r'<cite data-part="citation">(.*?)</cite>', text, flags=re.S)
    assert len(cites) == 3
    for cite in cites:
        plain = re.sub(r"<[^>]+>", "", cite)
        if language == "ur":
            assert '<span class="cite-name" lang="ar" dir="rtl" translate="no">[كتاب]</span>' in cite
            assert '<span class="cite-name" lang="ar" dir="rtl" translate="no">[مؤلف]</span>' in cite
            assert plain.startswith("[كتاب] — [مؤلف]، ")
        else:
            assert cite == plain and plain.startswith("[Book] — [Author], ")


@pytest.mark.parametrize("language", ["en", "ur"])
def test_the_sheet_passes_the_checks_that_need_no_browser(client, session, language):
    lead(client, session)
    response = client.get(f"{PREP}?lang={language}")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert f'<html lang="{language}"' in html
    assert h.a11y_problems(html) == []


def test_the_sheets_empty_states_pass_them_too(client, session):
    make_mosque(session, SLUG, night=1)
    make_mosque(session, "soon", night=-5)
    make_mosque(session, "done", night=40)
    h.add_chapters(session)
    for slug in (SLUG, "soon", "done"):
        assert sign_in(client, slug).status_code == 303
        for language in ("en", "ur"):
            html = client.get(f"/m/{slug}/prep?lang={language}").get_data(as_text=True)
            assert 'class="prep-empty"' in html
            assert h.a11y_problems(html) == []
