"""The hide list reaches the older parts: the lesson, the scholars' quotes, the du'a list.

The rules under test are written in ``app/hidden.py``:

1. a line ``lesson-...`` leaves the night without a lesson, exactly as a
   night whose lesson could not be made;
2. a line ``deeper-...`` takes that quote "From the scholars" away; its theme
   shows the quotes that are left, and one with none left shows none;
3. a line ``dua-<surah>-<ayah>`` takes that verse off the du'a list, on
   every range that holds it; the list and its count are made from what is
   left, and a night with none left has no du'a list. The verse stays
   everywhere else;
4. a line that names an occasion report or the dictionary quote keeps it
   hidden even when ``data/approved.txt`` approves it.

Each is gone from every place a person could meet it, in English and in
Urdu: the cards, the sheets, "Read on in Arabic", the large-print sheet and
the imam's prep sheet.

Every verse, translation and model string here is a placeholder in square
brackets (see ``helpers_reader``); nothing is scripture typed from memory.
"""

from __future__ import annotations

import html
import re

import pytest

from app import hidden, viewmodel
from app.i18n import t
from app.nights import Night
from app.schedule import ACTIVE, Schedule
from app.viewmodel import build_night
from tests import helpers_reader as h
from tests.helpers_lead import make_mosque as make_lead_mosque
from tests.helpers_lead import sign_in

LANGUAGES = ("en", "ur")
PREP_SLUG = "test-masjid"


def hide(monkeypatch, *ids: str) -> None:
    """Pretend these ids are in data/hidden.txt."""
    monkeypatch.setattr(hidden, "hidden_ids", lambda: frozenset(ids))


@pytest.fixture(autouse=True)
def nothing_hidden(monkeypatch):
    """Each test starts with an empty list, whatever the real file holds."""
    hide(monkeypatch)


def night_one(session, mosque, language="en", **kwargs):
    return build_night(session, mosque, h.make_schedule(mosque), None, language, **kwargs)


def seed(session, change=None, *, extras: bool = False, **mosque_fields):
    """Night 1 in both languages; ``change(content, language)`` may alter each primer first."""
    mosque = h.make_mosque(session, **mosque_fields)
    h.seed_night_one(session, languages=())
    for language in LANGUAGES:
        content = h.full_content(language)
        if extras:
            content = h.with_extras(content, language)
        if change is not None:
            change(content, language)
        h.add_primer(session, content, language=language)
    return mosque


def page(client, path: str) -> str:
    response = client.get(path)
    assert response.status_code == 200, path
    return html.unescape(response.get_data(as_text=True))


def words(text: str) -> str:
    """The page as a person reads it: no tags, single spaces."""
    return " ".join(re.sub(r"<[^>]+>", " ", text).split())


def section(text: str, element_id: str) -> str:
    """One sheet of a reader page, from its opening tag to the next sheet (or the end)."""
    start = text.index(f'id="{element_id}"')
    end = text.find('<section class="sheet', start)
    return text[start : end if end > 0 else len(text)]


# -- the rules (app/hidden.py) ----------------------------------------------------------


def test_a_dua_line_is_built_from_the_verse_key():
    assert hidden.dua_id("20:45") == "dua-20-45"
    assert hidden.dua_id(" 9:59 ") == "dua-9-59"


def test_something_that_is_not_an_id_is_never_hidden(monkeypatch):
    hide(monkeypatch, "lesson-1", "5")
    for not_an_id in (None, "", "   ", 5, ["lesson-1"], {"id": "lesson-1"}):
        assert not hidden.is_hidden(not_an_id)
    assert hidden.is_hidden("lesson-1") and hidden.is_hidden(" lesson-1 ")


def test_a_lesson_is_hidden_by_its_id_and_any_other_is_left_as_it_is(monkeypatch):
    lesson = {"id": "lesson-2-21-0000aaaa", "verse_key": "2:21"}
    assert hidden.shown_lesson(lesson) is lesson
    hide(monkeypatch, "lesson-2-22-0000aaaa", "deeper-2-21-2-21-0000aaaa", "dua-2-21")
    assert hidden.shown_lesson(lesson) is lesson  # none of those lines is its id
    hide(monkeypatch, "lesson-2-21-0000aaaa")
    assert hidden.shown_lesson(lesson) is None
    # A night without a lesson has nothing to hide.
    assert hidden.shown_lesson(None) is None and hidden.shown_lesson({}) is None
    assert hidden.shown_lesson("not a lesson") is None


def test_a_themes_quotes_lose_the_listed_ones_and_keep_their_order(monkeypatch):
    quotes = [{"id": f"deeper-1-1-1-7-0000000{n}"} for n in (1, 2, 3)]
    hide(monkeypatch, "deeper-9-9-9-9-99999999")
    assert hidden.shown_quotes(quotes) is quotes
    hide(monkeypatch, quotes[1]["id"])
    assert hidden.shown_quotes(quotes) == [quotes[0], quotes[2]]
    hide(monkeypatch, *(quote["id"] for quote in quotes))
    assert hidden.shown_quotes(quotes) == []
    assert hidden.shown_quotes(None) == [] and hidden.shown_quotes([]) == []


def test_a_dua_list_loses_the_listed_verses_and_keeps_its_order(monkeypatch):
    keys = ["2:127", "2:128", "2:129", "2:136"]
    hide(monkeypatch, "dua-3-8", "quiz-2-127-00000001")
    assert hidden.shown_duas(keys) is keys
    hide(monkeypatch, "dua-2-128", "dua-2-136")
    assert hidden.shown_duas(keys) == ["2:127", "2:129"]
    hide(monkeypatch, *(hidden.dua_id(key) for key in keys))
    assert hidden.shown_duas(keys) == []
    assert hidden.shown_duas(None) == [] and hidden.shown_duas([]) == []


# -- the lesson ---------------------------------------------------------------------------


def _without_lesson(content, language):
    content.pop("lesson")


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_hidden_lesson_leaves_the_night_as_one_whose_lesson_could_not_be_made(session, monkeypatch, language):
    mosque = seed(session)
    shown = night_one(session, mosque, language)
    assert shown.lesson is not None and "lesson" in shown.cards
    assert any(quote.id == "lesson-1" for quote in shown.quotes)

    hide(monkeypatch, "lesson-1")
    view = night_one(session, mosque, language)
    assert view.lesson is None
    assert view.cards == ("cover", "summary", "themes", "listen", "share")
    # No "Read on in Arabic" sheet is made for it, and the other quotes keep theirs.
    assert [quote.id for quote in view.quotes] == ["deeper-1a", "deeper-1b"]
    assert [quote.dom_id for quote in view.quotes] == ["q1", "q2"]
    # The large-print sheet plans for no lesson.
    assert viewmodel.estimate_print(view)["lesson"] == 0
    # Everything else is as it was.
    assert view.summary == shown.summary and len(view.themes) == len(shown.themes)
    assert [v.ref.key for v in view.listen_for] == [v.ref.key for v in shown.listen_for]
    assert view.duas.total == shown.duas.total


def test_a_hidden_lesson_and_a_missing_lesson_give_the_same_night(session, monkeypatch):
    mosque = seed(session)
    hide(monkeypatch, "lesson-1")
    hidden_view = night_one(session, mosque)
    for primer in session.query(viewmodel.Primer).all():
        content = dict(primer.content)
        content.pop("lesson")
        primer.content = content
    session.commit()
    hide(monkeypatch)
    missing_view = night_one(session, mosque)
    for field in ("cards", "lesson", "summary", "has_audio"):
        assert getattr(hidden_view, field) == getattr(missing_view, field)
    assert [q.id for q in hidden_view.quotes] == [q.id for q in missing_view.quotes]
    assert [q.dom_id for q in hidden_view.quotes] == [q.dom_id for q in missing_view.quotes]


@pytest.mark.parametrize("language", LANGUAGES)
def test_no_reader_page_carries_a_hidden_lesson(client, session, monkeypatch, language):
    seed(session)
    tonight = page(client, f"/m/test/tonight?lang={language}")
    sheet = page(client, f"/m/test/tonight/print?lang={language}")
    lesson_words = f"[{language} translation of quote lesson-1]"
    assert lesson_words in tonight and lesson_words in sheet
    assert "card--lesson" in tonight and len(re.findall(r'id="sheet-readon-q\d+"', tonight)) == 3

    hide(monkeypatch, "lesson-1")
    tonight = page(client, f"/m/test/tonight?lang={language}")
    sheet = page(client, f"/m/test/tonight/print?lang={language}")
    for text in (tonight, sheet):
        assert lesson_words not in text and "lesson-1" not in text
        assert t(language, "reader_lesson_heading") not in words(text)
        assert t(language, "reader_not_a_ruling") not in words(text)
    assert "card--lesson" not in tonight
    # Five cards now, and every "Read on" sheet still belongs to a quote on the page.
    assert tonight.count('<section class="card ') == 5
    assert len(re.findall(r'id="sheet-readon-q\d+"', tonight)) == tonight.count('<figure class="quote"') == 2
    assert h.a11y_problems(tonight) == []
    # The large-print sheet does not say a lesson was left out for want of room: there is none.
    assert 'data-lesson="shown"' in sheet  # nothing was cut to fit
    assert t(language, "reader_print_lesson") not in words(sheet)


def test_a_past_nights_page_carries_no_hidden_lesson_either(client, session, monkeypatch):
    seed(session, fixed_night=2)
    assert "[en translation of quote lesson-1]" in page(client, "/m/test/night/1")
    hide(monkeypatch, "lesson-1")
    text = page(client, "/m/test/night/1")
    assert "[en translation of quote lesson-1]" not in text and "card--lesson" not in text


# -- the quotes "From the scholars" ----------------------------------------------------------


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_hidden_quote_leaves_its_theme_the_quotes_that_are_left(session, monkeypatch, language):
    mosque = seed(session)
    hide(monkeypatch, "deeper-1a")
    view = night_one(session, mosque, language)
    assert [[quote.id for quote in theme.quotes] for theme in view.themes] == [["deeper-1b"], [], []]
    # It never reached the builder: no sheet, no sources entry, and the numbering has no gap.
    assert [quote.id for quote in view.quotes] == ["deeper-1b", "lesson-1"]
    assert [quote.dom_id for quote in view.quotes] == ["q1", "q2"]
    assert view.themes[0].quotes[0].translation == f"[{language} translation of quote deeper-1b]"


def test_a_theme_left_with_no_quote_shows_none_and_the_themes_stay(session, monkeypatch):
    mosque = seed(session)
    hide(monkeypatch, "deeper-1a", "deeper-1b")
    view = night_one(session, mosque)
    assert [theme.title for theme in view.themes] == ["[en theme one]", "[en theme two]", "[en theme three]"]
    assert all(theme.quotes == () for theme in view.themes)
    assert [quote.id for quote in view.quotes] == ["lesson-1"]
    assert "themes" in view.cards


def test_a_hidden_first_quote_makes_room_for_a_third(session, monkeypatch):
    """A theme shows up to two quotes; with one hidden, the next one stored takes its place."""

    def three(content, language):
        content["themes"][0]["deeper"].append(h.quote("deeper-1c", sentences=(3,), language=language))

    mosque = seed(session, three)
    assert [q.id for q in night_one(session, mosque).themes[0].quotes] == ["deeper-1a", "deeper-1b"]
    hide(monkeypatch, "deeper-1a")
    assert [q.id for q in night_one(session, mosque).themes[0].quotes] == ["deeper-1b", "deeper-1c"]


@pytest.mark.parametrize("language", LANGUAGES)
def test_no_reader_page_carries_a_hidden_quote(client, session, monkeypatch, language):
    seed(session)
    gone, kept = f"[{language} translation of quote deeper-1a]", f"[{language} translation of quote deeper-1b]"
    assert gone in page(client, f"/m/test/tonight?lang={language}")

    hide(monkeypatch, "deeper-1a")
    text = page(client, f"/m/test/tonight?lang={language}")
    assert gone not in text and "deeper-1a" not in text
    assert kept in text and 'id="sheet-theme-1"' in text and 'href="#sheet-theme-1"' in text
    # Two quotes on the page now (one under the theme, and the lesson), and two "Read on" sheets.
    assert len(re.findall(r'id="sheet-readon-q\d+"', text)) == text.count('<figure class="quote"') == 2
    assert h.a11y_problems(text) == []

    hide(monkeypatch, "deeper-1a", "deeper-1b")
    text = page(client, f"/m/test/tonight?lang={language}")
    assert gone not in text and kept not in text
    # The theme is still on its card, without the button to a sheet that is not there.
    assert f"[{language} theme one]" in text
    assert 'id="sheet-theme-1"' not in text and 'href="#sheet-theme-1"' not in text
    assert t(language, "reader_scholars") not in words(text)
    assert len(re.findall(r'id="sheet-readon-q\d+"', text)) == text.count('<figure class="quote"') == 1
    assert h.a11y_problems(text) == []


# -- the du'a list ---------------------------------------------------------------------------------


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_hidden_verse_is_off_the_dua_list_and_the_count_follows(session, monkeypatch, language):
    mosque = seed(session)
    assert [v.ref.key for v in night_one(session, mosque, language).duas.verses] == ["1:6", "2:127", "2:128"]

    hide(monkeypatch, "dua-2-127")
    duas = night_one(session, mosque, language).duas
    assert [v.ref.key for v in duas.verses] == ["1:6", "2:128"]
    assert duas.total == 2 and duas.more == 0 and len(duas.entries) == 2

    hide(monkeypatch, "dua-1-6", "dua-2-128")
    duas = night_one(session, mosque, language).duas
    assert [v.ref.key for v in duas.verses] == ["2:127"] and duas.total == 1


def _without_duas(content, language):
    content.pop("duas")


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_night_with_every_dua_verse_hidden_has_no_dua_list(session, monkeypatch, language):
    mosque = seed(session)
    hide(monkeypatch, "dua-1-6", "dua-2-127", "dua-2-128")
    view = night_one(session, mosque, language)
    assert view.duas is None
    assert "listen" in view.cards  # the listen-for verses are still there


def test_a_night_whose_only_listen_card_content_was_a_hidden_dua_has_no_listen_card(session, monkeypatch):
    def only_duas(content, language):
        content["listen_for"] = []
        content["occasions"] = []

    mosque = seed(session, only_duas)
    view = night_one(session, mosque)
    assert view.duas is not None and "listen" in view.cards and view.has_audio
    hide(monkeypatch, "dua-1-6", "dua-2-127", "dua-2-128")
    view = night_one(session, mosque)
    assert view.duas is None and "listen" not in view.cards
    # Nothing on the page can be played now, so the reciter is not credited for it.
    assert not view.has_audio


def test_only_the_place_on_the_dua_list_goes(session, monkeypatch):
    """The same verse as a listen-for verse and behind a quiz answer stays where it is."""

    def shared(content, language):
        content["duas"] = ["2:2", "2:127", "2:128"]  # 2:2 is a listen-for verse; the quiz asks on 2:2 and 2:127-128

    mosque = seed(session, shared, extras=True)
    hide(monkeypatch, "dua-2-2", "dua-2-127")
    view = night_one(session, mosque)
    assert [v.ref.key for v in view.duas.verses] == ["2:128"]
    assert "2:2" in [v.ref.key for v in view.listen_for]
    asked = [[v.ref.key for v in question.verses] for question in view.quiz.questions]
    assert ["2:2"] in asked and ["2:127", "2:128"] in asked
    assert any("2:2" in [v.ref.key for v in part.verses] for part in view.detail.sections)


def test_a_dua_line_reaches_a_mosques_own_range_that_holds_the_verse(session, monkeypatch):
    """The line names the verse, not a night: any range that lists it loses it."""
    mosque = h.make_mosque(session)
    h.add_verses(session, ["2:127", "2:128", "2:201"])
    h.add_translations(session, ["2:127", "2:128", "2:201"])
    own = ("2:120", "2:210")
    h.add_primer(
        session,
        {"range": {"from": own[0], "to": own[1]}, "summary": "[en summary]", "themes": [],
         "listen_for": [], "duas": ["2:127", "2:128", "2:201"]},
        span=own,
    )
    schedule = Schedule(mosque_id=mosque.id, tonight=1, state=ACTIVE, nights=(Night(1, own[0], own[1], "override"),))
    view = build_night(session, mosque, schedule, None, "en")
    assert [v.ref.key for v in view.duas.verses] == ["2:127", "2:128", "2:201"]
    hide(monkeypatch, "dua-2-128")
    view = build_night(session, mosque, schedule, None, "en")
    assert [v.ref.key for v in view.duas.verses] == ["2:127", "2:201"] and view.duas.total == 2


@pytest.mark.parametrize("language", LANGUAGES)
def test_no_reader_page_lists_a_hidden_dua_verse(client, session, monkeypatch, language):
    seed(session)
    text = page(client, f"/m/test/tonight?lang={language}")
    assert "[w1-2:127]" in text
    assert t(language, "reader_duas_many", n=2) in words(text)  # 1:6, and 2:127 with 2:128 as one

    hide(monkeypatch, "dua-2-127")
    text = page(client, f"/m/test/tonight?lang={language}")
    assert "[w1-2:127]" not in text and f"[{language} translation of 2:127]" not in text
    assert "[w1-2:128]" in text and "[w1-1:6]" in text
    # Its neighbour stands alone now: still two du'as, on the card and on the sheet's heading.
    assert words(text).count(t(language, "reader_duas_many", n=2)) == 2
    assert h.a11y_problems(text) == []

    hide(monkeypatch, "dua-2-127", "dua-2-128")
    text = page(client, f"/m/test/tonight?lang={language}")
    assert words(text).count(t(language, "reader_duas_one")) == 2
    assert "[w1-2:128]" not in text

    hide(monkeypatch, "dua-1-6", "dua-2-127", "dua-2-128")
    text = page(client, f"/m/test/tonight?lang={language}")
    assert 'id="sheet-duas"' not in text and 'href="#sheet-duas"' not in text
    for key in ("1:6", "2:127", "2:128"):
        assert f"[w1-{key}]" not in text
    assert t(language, "reader_duas_one") not in words(text)
    assert h.a11y_problems(text) == []


def test_a_hidden_dua_verse_stays_on_the_page_where_it_is_something_else(client, session, monkeypatch):
    seed(session, extras=True)  # the quiz asks on 2:127 to 2:128
    hide(monkeypatch, "dua-2-127", "dua-2-128")
    text = page(client, "/m/test/tonight")
    assert "[w1-2:127]" not in section(text, "sheet-duas")
    assert "[w1-2:128]" not in section(text, "sheet-duas")
    assert "[w1-2:127]" in section(text, "sheet-quiz") and "[w1-2:128]" in section(text, "sheet-quiz")


def test_the_reciter_is_not_credited_for_a_hidden_dua_alone(client, session, monkeypatch):
    seed(session)
    h.add_verses(session, list(h.LISTEN_KEYS), audio=False)  # only the du'a verses have a recording
    text = page(client, "/m/test/tonight")
    assert "data-audio" in section(text, "sheet-duas")
    assert t("en", "reader_reciter", name="").strip() in words(text)
    hide(monkeypatch, "dua-1-6", "dua-2-127", "dua-2-128")
    text = page(client, "/m/test/tonight")
    assert "data-audio" not in text
    assert t("en", "reader_reciter", name="").strip() not in words(text)


# -- hidden wins over approved -------------------------------------------------------------------------


def test_a_hidden_occasion_report_stays_hidden_even_when_approved(client, session, monkeypatch):
    mosque = seed(session, show_occasions=True)
    h.approve(monkeypatch, "word-1", "occasion-1")
    view = night_one(session, mosque)
    assert view.listen_for[2].occasion is not None and view.word.quote is not None
    assert "[en translation of quote occasion-1]" in page(client, "/m/test/tonight")

    hide(monkeypatch, "occasion-1")
    view = night_one(session, mosque)
    assert all(verse.occasion is None for verse in view.listen_for)
    assert "occasion-1" not in [quote.id for quote in view.quotes]
    assert view.word.quote is not None  # the other approved quote is not touched
    text = page(client, "/m/test/tonight")
    assert "[en translation of quote occasion-1]" not in text
    assert t("en", "reader_occasion") not in words(text)


def test_a_hidden_dictionary_quote_stays_hidden_even_when_approved_and_the_word_stays(client, session, monkeypatch):
    mosque = seed(session, show_occasions=True)
    h.approve(monkeypatch, "word-1", "occasion-1")
    hide(monkeypatch, "word-1")
    view = night_one(session, mosque)
    assert view.word is not None and view.word.text == "[w2-2:2]" and view.word.quote is None
    assert "word-1" not in [quote.id for quote in view.quotes]
    assert view.listen_for[2].occasion is not None
    text = page(client, "/m/test/tonight")
    assert "[en translation of quote word-1]" not in text
    assert "<mark>[w2-2:2]</mark>" in text  # the word of the night itself is still marked in its verse


# -- the imam's prep sheet --------------------------------------------------------------------------------


def lead_night_one(client, session):
    mosque = make_lead_mosque(session, PREP_SLUG, night=1)
    h.seed_night_one(session)
    assert sign_in(client, PREP_SLUG).status_code == 303
    return mosque


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_prep_sheet_carries_nothing_that_is_hidden(client, session, monkeypatch, language):
    h.use_simple_find(monkeypatch)
    lead_night_one(client, session)
    path = f"/m/{PREP_SLUG}/prep?lang={language}"
    text = page(client, path)
    for quote_id in ("lesson-1", "deeper-1a", "deeper-1b"):
        assert f"[{language} translation of quote {quote_id}]" in text
    assert "[w1-2:127]" in text and t(language, "lead_prep_duas_many", n=2) in words(text)
    assert words(text).count(t(language, "lead_prep_no_quote")) == 2  # themes two and three never had one

    hide(monkeypatch, "lesson-1", "deeper-1a", "dua-2-127")
    text = page(client, path)
    for quote_id in ("lesson-1", "deeper-1a"):
        assert f"[{language} translation of quote {quote_id}]" not in text and quote_id not in text
    assert f"[{language} translation of quote deeper-1b]" in text
    assert 'id="prep-lesson"' not in text and t(language, "reader_not_a_ruling") not in words(text)
    assert "[w1-2:127]" not in text and "[w1-2:128]" in text and "[w1-1:6]" in text
    assert t(language, "lead_prep_duas_many", n=2) in words(text)  # 1:6 and 2:128, each on its own
    assert len(re.findall(r'<figure class="prep-quote" data-quote>', text)) == 1
    assert h.a11y_problems(text) == []

    hide(monkeypatch, "deeper-1a", "deeper-1b", "dua-1-6", "dua-2-127", "dua-2-128")
    text = page(client, path)
    # Theme one now says, like the other two, that no passage is quoted for it.
    assert words(text).count(t(language, "lead_prep_no_quote")) == 3
    assert 'id="prep-duas"' not in text
    assert h.a11y_problems(text) == []


# -- scripts/check_bundles.py ---------------------------------------------------------------------------------


def _checked():
    from scripts import check_bundles

    def line(kind, quote_id, where):
        return check_bundles.QuoteLine(
            kind=kind, id=quote_id, book="[Book]", pinned=True, chars=100, limit=700, hidden=None,
            where=where, translation=f"[en translation of quote {quote_id}]",
        )

    result = check_bundles.Checked(name="x.en.json", from_key="1:1", to_key="2:141", language="en")
    result.quotes = [
        line("deeper", "deeper-1-1-1-7-0000000a", "1:1 to 1:7"),
        line("deeper", "deeper-1-1-1-7-0000000b", "1:1 to 1:7"),
        line("lesson", "lesson-2-21-0000000c", "2:21"),
    ]
    result.duas = ["1:6", "2:126", "2:127", "2:128", "2:136"]
    return check_bundles, result


def test_the_bundle_check_lists_the_older_parts_with_their_ids(monkeypatch):
    check_bundles, result = _checked()
    assert check_bundles.older_summary(result) == (
        "lesson: shown; quotes from the scholars: 2; du'a list: 5 verse(s), shown as 3 du'a(s)"
    )
    lines = check_bundles.older_part_lines(result)
    assert lines[0] == "lesson   2:21 [lesson-2-21-0000000c]: [en translation of quote lesson-2-21-0000000c]"
    assert lines[1].startswith("scholars 1:1 to 1:7 [deeper-1-1-1-7-0000000a]: ")
    assert lines[3] == (
        "du'as    5 verse(s) listed, 0 hidden; shown as 3 du'a(s): 1:6; 2:126 to 2:128 (3 verses); 2:136"
    )
    assert lines[4:] == [f"  du'a verse {key} [{hidden.dua_id(key)}]" for key in result.duas]
    assert not any("HIDDEN" in text for text in lines)


def test_the_bundle_check_marks_what_is_hidden_and_counts_what_is_left(monkeypatch):
    check_bundles, result = _checked()
    hide(monkeypatch, "lesson-2-21-0000000c", "deeper-1-1-1-7-0000000b", "dua-2-127")
    assert check_bundles.lesson_hidden(result)
    assert check_bundles.duas_hidden(result) == ["2:127"]
    # The hidden verse was in the middle of a run of three: two entries are left of it.
    assert check_bundles.dua_entries(result) == [["1:6"], ["2:126"], ["2:128"], ["2:136"]]
    assert check_bundles.older_summary(result) == (
        "lesson: HIDDEN, so readers get no lesson card; quotes from the scholars: 2 (1 hidden, 1 shown); "
        "du'a list: 5 verse(s), 1 hidden, shown as 4 du'a(s)"
    )
    marked = [text for text in check_bundles.older_part_lines(result) if "HIDDEN by data/hidden.txt" in text]
    assert len(marked) == 3
    assert [text.split("[")[1].split("]")[0] for text in marked] == [
        "lesson-2-21-0000000c", "deeper-1-1-1-7-0000000b", "dua-2-127",
    ]

    hide(monkeypatch, *(hidden.dua_id(key) for key in result.duas))
    assert check_bundles.dua_entries(result) == []
    assert check_bundles.older_summary(result).endswith(
        "du'a list: 5 verse(s), 5 hidden, none left, so readers get NO du'a list"
    )


def test_a_bundle_without_the_older_parts_has_nothing_to_list():
    from scripts import check_bundles

    result = check_bundles.Checked(name="x.en.json", from_key="1:1", to_key="2:141", language="en")
    assert check_bundles.older_summary(result) == "lesson: none; quotes from the scholars: 0; du'a list: none"
    assert check_bundles.older_part_lines(result) == []
    assert not check_bundles.lesson_hidden(result)
