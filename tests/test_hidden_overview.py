"""The hide list reaches the overview: one sentence of the short summary, one theme's gist.

The rules under test are written in ``app/hidden.py``:

1. a line ``brief-<night's range>-<8 hex>`` leaves that one sentence out of the
   short summary; a paragraph with no sentence left is not shown; a summary
   with nothing left gives no Summary card;
2. a line ``gist-<theme's range>-<8 hex>`` leaves that theme without its gist
   line; the theme keeps its title, its verses and its quotes;
3. both ids are built from the words in one language, so the English and the
   Urdu wording have ids of their own and a line hides in one language only;
4. a summary and a gist that no line names are exactly what is stored.

Each is gone from every place a person could meet it: the cards, a past
night, the large-print sheet and its plan, the imam's prep sheet.

Every string here is a placeholder in square brackets; nothing is scripture
typed from memory.
"""

from __future__ import annotations

import html
import re

import pytest

from app import hidden, viewmodel
from app.i18n import t
from app.nights import Night
from app.quran_meta import get_meta
from app.schedule import ACTIVE, Schedule
from app.viewmodel import build_night
from tests import helpers_reader as h
from tests.helpers_lead import make_mosque as make_lead_mosque
from tests.helpers_lead import sign_in

LANGUAGES = ("en", "ur")
RANGE = h.NIGHT_1
PREP_SLUG = "test-masjid"
#: The mark each language ends a sentence with: a full stop, and the Urdu full stop.
STOP = {"en": ".", "ur": "۔"}
#: How many sentences each of the two paragraphs has.
SHAPE = (3, 2)


def hide(monkeypatch, *ids: str) -> None:
    """Pretend these ids are in data/hidden.txt."""
    monkeypatch.setattr(hidden, "hidden_ids", lambda: frozenset(ids))


@pytest.fixture(autouse=True)
def nothing_hidden(monkeypatch):
    """Each test starts with an empty list, whatever the real file holds."""
    hide(monkeypatch)


def sentence(language: str, number: int) -> str:
    """Placeholder sentence ``number`` (from 1) of the short summary, with its closing mark."""
    return f"[{language} brief sentence {number}]{STOP[language]}"


def stored_summary(language: str) -> str:
    """Two paragraphs with a blank line between them: three sentences, then two."""
    numbers = iter(range(1, sum(SHAPE) + 1))
    return "\n\n".join(" ".join(sentence(language, next(numbers)) for _ in range(count)) for count in SHAPE)


def brief(language: str, number: int) -> str:
    """The id of sentence ``number`` of the night-1 summary in ``language``."""
    return hidden.brief_id(*RANGE, sentence(language, number))


def gist(language: str, theme: int) -> str:
    """The id of the gist of theme ``theme`` (from 1) in ``language``."""
    stored = h.full_content(language)["themes"][theme - 1]
    return hidden.gist_id(stored["from_key"], stored["to_key"], stored["gist"])


def seed(session, change=None, *, extras: bool = False, **mosque_fields):
    """Night 1 in both languages with a five-sentence summary; ``change(content, language)`` may alter it."""
    mosque = h.make_mosque(session, **mosque_fields)
    h.seed_night_one(session, languages=())
    for language in LANGUAGES:
        content = h.full_content(language)
        content["summary"] = stored_summary(language)
        if extras:
            content = h.with_extras(content, language)
        if change is not None:
            change(content, language)
        h.add_primer(session, content, language=language)
    return mosque


def night_one(session, mosque, language="en", **kwargs):
    return build_night(session, mosque, h.make_schedule(mosque), None, language, **kwargs)


def raw_page(client, path: str) -> str:
    response = client.get(path)
    assert response.status_code == 200, path
    return response.get_data(as_text=True)


def page(client, path: str) -> str:
    return html.unescape(raw_page(client, path))


def words(text: str) -> str:
    """The page as a person reads it: no tags, single spaces."""
    return " ".join(re.sub(r"<[^>]+>", " ", text).split())


# -- sentences ------------------------------------------------------------------------------


def test_a_paragraph_is_read_as_its_sentences_in_english_and_in_urdu():
    for language in LANGUAGES:
        paragraphs = hidden.brief_paragraphs(stored_summary(language))
        assert len(paragraphs) == 2
        assert [hidden.brief_sentences(p) for p in paragraphs] == [
            [sentence(language, 1), sentence(language, 2), sentence(language, 3)],
            [sentence(language, 4), sentence(language, 5)],
        ]
        # A paragraph is its sentences with one space between them, so taking one out loses nothing else.
        assert all(" ".join(hidden.brief_sentences(p)) == p for p in paragraphs)


def test_a_sentence_keeps_its_closing_marks_and_a_small_letter_does_not_start_one():
    assert hidden.brief_sentences("[one]. [two]! [three]? [four]") == ["[one].", "[two]!", "[three]?", "[four]"]
    # A closing quotation mark or bracket after the stop stays with its sentence.
    assert hidden.brief_sentences('[He said] "[one]." [Two].') == ['[He said] "[one]."', "[Two]."]
    assert hidden.brief_sentences("[one] ([aside].) [Two].") == ["[one] ([aside].)", "[Two]."]
    assert hidden.brief_sentences("[one] (1:1-1:7). [Two] (2:1).") == ["[one] (1:1-1:7).", "[Two] (2:1)."]
    assert hidden.brief_sentences("[one], e.g. the [rest]. [Two].") == ["[one], e.g. the [rest].", "[Two]."]
    assert hidden.brief_sentences("[one].  \n [two].  ") == ["[one].", "[two]."]
    assert hidden.brief_sentences("[ur one]۔ [ur two]؟ [ur three]") == [
        "[ur one]۔", "[ur two]؟", "[ur three]",
    ]
    assert hidden.brief_sentences("[no closing mark]") == ["[no closing mark]"]
    for nothing in ("", "   ", None, 5):
        assert hidden.brief_sentences(nothing) == []


def test_a_stored_summary_is_split_into_paragraphs_at_the_blank_line():
    assert hidden.brief_paragraphs("[one]\n\n[two]") == ("[one]", "[two]")
    assert hidden.brief_paragraphs("  [one]\n \n\n[two]\n") == ("[one]", "[two]")
    assert hidden.brief_paragraphs("[one]\n[still one]") == ("[one]\n[still one]",)
    for nothing in ("", "  \n\n ", None, 5, ["[one]"]):
        assert hidden.brief_paragraphs(nothing) == ()


# -- the ids ---------------------------------------------------------------------------------


def test_a_brief_id_names_the_nights_range_and_ends_in_a_hash_of_the_words():
    own = hidden.brief_id("23:1", "25:20", "[a sentence].")
    assert re.fullmatch(r"brief-23-1-25-20-[0-9a-f]{8}", own)
    # Spacing and letter case aside, the same words give the same id.
    assert hidden.brief_id(" 23:1 ", "25:20", "  [A   Sentence]. ") == own
    # One changed word, another night, or the gist of the same words: another id.
    assert hidden.brief_id("23:1", "25:20", "[a sentences].") != own
    assert hidden.brief_id("23:1", "25:21", "[a sentence].")[-8:] != own[-8:]
    assert hidden.gist_id("23:1", "25:20", "[a sentence].")[-8:] != own[-8:]


def test_a_gist_id_names_the_themes_own_verses():
    own = hidden.gist_id("30:1", "30:60", "[a gist]")
    assert re.fullmatch(r"gist-30-1-30-60-[0-9a-f]{8}", own)
    assert hidden.gist_id("30:1", "30:60", " [A  gist] ") == own
    assert hidden.gist_id("30:1", "30:60", "[another gist]") != own
    assert hidden.gist_id("31:1", "31:34", "[a gist]")[-8:] != own[-8:]


def test_the_english_and_the_urdu_wording_have_ids_of_their_own():
    english = [brief("en", n) for n in range(1, 6)] + [gist("en", n) for n in (1, 2, 3)]
    urdu = [brief("ur", n) for n in range(1, 6)] + [gist("ur", n) for n in (1, 2, 3)]
    assert len(set(english + urdu)) == 16
    # The range is the same in both, so only the hash tells them apart.
    assert [own[:-8] for own in english] == [own[:-8] for own in urdu]


# -- the rules (app/hidden.py) ---------------------------------------------------------------------


def test_a_summary_no_line_names_is_the_very_same_paragraphs(monkeypatch):
    paragraphs = hidden.brief_paragraphs(stored_summary("en"))
    assert hidden.shown_brief(paragraphs, *RANGE) is paragraphs
    # Lines of other kinds, of the other language and of another night do not touch it.
    hide(monkeypatch, brief("ur", 2), gist("en", 1), "dua-1-6", hidden.brief_id("2:142", "2:252", sentence("en", 2)))
    assert hidden.shown_brief(paragraphs, *RANGE) is paragraphs
    assert hidden.hidden_brief(paragraphs, *RANGE) == []
    assert hidden.shown_brief((), *RANGE) == () and hidden.shown_brief(None, *RANGE) is None


def test_a_listed_sentence_is_left_out_of_its_paragraph_and_the_rest_keep_their_order(monkeypatch):
    paragraphs = hidden.brief_paragraphs(stored_summary("en"))
    hide(monkeypatch, brief("en", 2))
    left = hidden.shown_brief(paragraphs, *RANGE)
    assert left == (f"{sentence('en', 1)} {sentence('en', 3)}", paragraphs[1])
    assert left[1] is paragraphs[1]  # the paragraph no line names is not split and joined again
    assert hidden.hidden_brief(paragraphs, *RANGE) == [brief("en", 2)]

    hide(monkeypatch, brief("en", 1), brief("en", 5))
    assert hidden.shown_brief(paragraphs, *RANGE) == (
        f"{sentence('en', 2)} {sentence('en', 3)}", sentence("en", 4),
    )


def test_a_paragraph_with_no_sentence_left_is_not_shown_and_a_summary_with_none_is_empty(monkeypatch):
    paragraphs = hidden.brief_paragraphs(stored_summary("ur"))
    hide(monkeypatch, brief("ur", 4), brief("ur", 5))
    assert hidden.shown_brief(paragraphs, *RANGE) == (paragraphs[0],)
    # There is no floor: one sentence left is still shown.
    hide(monkeypatch, *(brief("ur", n) for n in (1, 2, 4, 5)))
    assert hidden.shown_brief(paragraphs, *RANGE) == (sentence("ur", 3),)
    hide(monkeypatch, *(brief("ur", n) for n in range(1, 6)))
    assert hidden.shown_brief(paragraphs, *RANGE) == ()


def test_the_same_words_twice_in_one_summary_go_together(monkeypatch):
    """An id is the range and the words: two sentences that are word for word the same share it."""
    twice = (f"{sentence('en', 1)} {sentence('en', 2)}", f"{sentence('en', 1)} {sentence('en', 3)}")
    hide(monkeypatch, brief("en", 1))
    assert hidden.shown_brief(twice, *RANGE) == (sentence("en", 2), sentence("en", 3))


def test_a_gist_is_hidden_by_its_id_and_any_other_is_left_as_it_is(monkeypatch):
    assert hidden.shown_gist("[en gist one]", "1:1", "1:7") == "[en gist one]"
    hide(monkeypatch, gist("en", 2), gist("ur", 1), hidden.gist_id("1:1", "1:6", "[en gist one]"))
    assert hidden.shown_gist("[en gist one]", "1:1", "1:7") == "[en gist one]"
    hide(monkeypatch, gist("en", 1))
    assert hidden.shown_gist("[en gist one]", "1:1", "1:7") == ""
    assert hidden.shown_gist(" [EN  gist one] ", "1:1", "1:7") == ""
    for nothing in ("", "  ", None, 5):
        assert hidden.shown_gist(nothing, "1:1", "1:7") == ""


# -- the view ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_hidden_sentence_is_out_of_the_summary_in_its_own_language_only(session, monkeypatch, language):
    other = "ur" if language == "en" else "en"
    mosque = seed(session)
    before = {lang: night_one(session, mosque, lang) for lang in LANGUAGES}
    assert before[language].summary == hidden.brief_paragraphs(stored_summary(language))

    hide(monkeypatch, brief(language, 2))
    view = night_one(session, mosque, language)
    assert view.summary == (
        f"{sentence(language, 1)} {sentence(language, 3)}", f"{sentence(language, 4)} {sentence(language, 5)}",
    )
    assert view.cards == before[language].cards and "summary" in view.cards
    # Nothing else on the night moves.
    assert [theme.gist for theme in view.themes] == [theme.gist for theme in before[language].themes]
    assert [quote.id for quote in view.quotes] == [quote.id for quote in before[language].quotes]
    # The other language is untouched: its sentence has an id of its own.
    assert night_one(session, mosque, other).summary == before[other].summary


def test_a_night_with_every_sentence_hidden_has_no_summary_card(session, monkeypatch):
    mosque = seed(session, extras=True)
    hide(monkeypatch, *(brief("en", n) for n in range(1, 6)))
    view = night_one(session, mosque)
    assert view.summary == ()
    assert view.cards == ("cover", "themes", "listen", "lesson", "share")
    assert viewmodel.estimate_print(view)["summary"] == 0
    # The in-depth summary is its own part with its own ids: it is still built.
    assert view.detail is not None
    # The Urdu summary has other ids and is whole.
    urdu = night_one(session, mosque, "ur")
    assert len(urdu.summary) == 2 and "summary" in urdu.cards


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_hidden_gist_leaves_its_theme_with_title_verses_and_quotes(session, monkeypatch, language):
    other = "ur" if language == "en" else "en"
    mosque = seed(session)
    before = night_one(session, mosque, language)
    assert [theme.gist for theme in before.themes] == [f"[{language} gist {n}]" for n in ("one", "two", "three")]

    hide(monkeypatch, gist(language, 1))
    view = night_one(session, mosque, language)
    assert [theme.gist for theme in view.themes] == ["", f"[{language} gist two]", f"[{language} gist three]"]
    first = view.themes[0]
    assert first.title == f"[{language} theme one]" and (first.start.key, first.end.key) == ("1:1", "1:7")
    assert [quote.id for quote in first.quotes] == ["deeper-1a", "deeper-1b"]
    assert view.cards == before.cards and view.summary == before.summary
    assert all(theme.gist for theme in night_one(session, mosque, other).themes)


def test_the_large_print_plan_measures_what_is_shown(session, monkeypatch):
    mosque = seed(session)
    whole = viewmodel.estimate_print(night_one(session, mosque))

    def long_sentence(content, language):
        content["summary"] = content["summary"].replace(
            sentence(language, 2), sentence(language, 2)[:-2] + " [filler]" * 60 + "]" + STOP[language]
        )

    for primer in session.query(viewmodel.Primer).all():
        content = dict(primer.content)
        long_sentence(content, primer.language)
        primer.content = content
    session.commit()
    long_view = night_one(session, mosque)
    longer = viewmodel.estimate_print(long_view)
    assert longer["summary"] > whole["summary"]
    long_id = hidden.brief_id(*RANGE, hidden.brief_sentences(long_view.summary[0])[1])
    hide(monkeypatch, long_id)
    without = viewmodel.estimate_print(night_one(session, mosque))
    assert without["summary"] < longer["summary"]

    # The gists: a hidden one takes no room, and with every gist hidden the sheet has none to leave out.
    hide(monkeypatch)
    with_gists = viewmodel.estimate_print(night_one(session, mosque))["themes"]
    hide(monkeypatch, gist("en", 1))
    assert viewmodel.estimate_print(night_one(session, mosque))["themes"] < with_gists
    hide(monkeypatch, *(gist("en", n) for n in (1, 2, 3)))
    view = night_one(session, mosque)
    assert not any(theme.gist for theme in view.themes)
    assert viewmodel.plan_print(view, budget=1).show_gists is True  # nothing to leave out, so it is never "left out"


def test_a_brief_line_is_for_one_range_and_reaches_a_mosques_own_range_by_its_own_id(session, monkeypatch):
    mosque = h.make_mosque(session)
    own = ("2:120", "2:210")
    h.add_primer(
        session,
        {"range": {"from": own[0], "to": own[1]}, "summary": stored_summary("en"),
         "themes": [{"title": "[en theme]", "from_key": own[0], "to_key": own[1], "gist": "[en gist one]"}],
         "listen_for": []},
        span=own,
    )
    schedule = Schedule(mosque_id=mosque.id, tonight=1, state=ACTIVE, nights=(Night(1, own[0], own[1], "override"),))
    # The night-1 ids are built from another range: they hide nothing here.
    hide(monkeypatch, brief("en", 2), gist("en", 1))
    view = build_night(session, mosque, schedule, None, "en")
    assert view.summary == hidden.brief_paragraphs(stored_summary("en")) and view.themes[0].gist == "[en gist one]"
    hide(monkeypatch, hidden.brief_id(*own, sentence("en", 2)), hidden.gist_id(*own, "[en gist one]"))
    view = build_night(session, mosque, schedule, None, "en")
    assert sentence("en", 2) not in " ".join(view.summary) and view.themes[0].gist == ""


def test_the_page_and_the_bundle_check_spell_a_themes_verses_the_same_way():
    meta = get_meta()
    assert viewmodel.theme_id_keys({"from_key": " 30:1", "to_key": "30:60 "}, meta) == ("30:1", "30:60")
    assert viewmodel.theme_id_keys({"from_key": "030:001", "to_key": "30:60"}, meta) == ("30:1", "30:60")
    # Not a verse of the Quran: spelled as written, so an id can still be built and matched.
    assert viewmodel.theme_id_keys({"from_key": "999:1", "to_key": None}, meta) == ("999:1", "")


# -- the pages ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("language", LANGUAGES)
def test_with_no_matching_line_every_page_is_byte_for_byte_what_it_was(client, session, monkeypatch, language):
    other = "ur" if language == "en" else "en"
    seed(session, extras=True)
    paths = [f"/m/test/tonight?lang={language}", f"/m/test/tonight/print?lang={language}"]
    before = [raw_page(client, path) for path in paths]
    # Lines for the other language, for another night and of other kinds: none of them is this page's.
    hide(
        monkeypatch, brief(other, 2), gist(other, 1), "dua-9-9", "quiz-9-9-00000000",
        hidden.brief_id("2:142", "2:252", sentence(language, 2)), hidden.gist_id("1:1", "1:6", f"[{language} gist one]"),
    )
    assert [raw_page(client, path) for path in paths] == before


@pytest.mark.parametrize("language", LANGUAGES)
def test_no_reader_page_carries_a_hidden_sentence(client, session, monkeypatch, language):
    seed(session, extras=True)
    gone = sentence(language, 2)
    paths = [f"/m/test/tonight?lang={language}", f"/m/test/tonight/print?lang={language}"]
    for path in paths:
        assert gone in page(client, path)

    hide(monkeypatch, brief(language, 2))
    for path in paths:
        text = page(client, path)
        assert gone not in text and brief(language, 2) not in text
        # The sentence before it and the one after now stand side by side in one paragraph.
        assert f"<p>{sentence(language, 1)} {sentence(language, 3)}</p>" in text
        assert f"<p>{sentence(language, 4)} {sentence(language, 5)}</p>" in text
    tonight = page(client, paths[0])
    assert "card--summary" in tonight and tonight.count('<section class="card ') == 6
    assert 'href="#sheet-detail"' in tonight
    assert h.a11y_problems(tonight) == []


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_summary_with_nothing_left_is_on_no_page(client, session, monkeypatch, language):
    seed(session, extras=True)
    hide(monkeypatch, *(brief(language, n) for n in range(1, 6)))
    tonight = page(client, f"/m/test/tonight?lang={language}")
    sheet = page(client, f"/m/test/tonight/print?lang={language}")
    for text in (tonight, sheet):
        assert "brief sentence" not in text
    assert "card--summary" not in tonight and tonight.count('<section class="card ') == 5
    assert t(language, "reader_summary_heading") not in words(tonight)
    assert t(language, "reader_print_summary") not in re.findall(r"<h2>([^<]*)</h2>", sheet)
    # The way in to the in-depth summary stood on that card, so it goes with it (app/hidden.py says so).
    assert 'href="#sheet-detail"' not in tonight
    assert h.a11y_problems(tonight) == []


def test_a_past_nights_page_carries_no_hidden_sentence_either(client, session, monkeypatch):
    seed(session, fixed_night=2)
    assert sentence("en", 2) in page(client, "/m/test/night/1")
    hide(monkeypatch, brief("en", 2), gist("en", 1))
    text = page(client, "/m/test/night/1")
    assert sentence("en", 2) not in text and "[en gist one]" not in text
    assert sentence("en", 1) in text and "[en gist two]" in text


@pytest.mark.parametrize("language", LANGUAGES)
def test_no_reader_page_carries_a_hidden_gist(client, session, monkeypatch, language):
    seed(session)
    gone, kept = f"[{language} gist one]", f"[{language} gist two]"
    paths = [f"/m/test/tonight?lang={language}", f"/m/test/tonight/print?lang={language}"]
    for path in paths:
        assert gone in page(client, path)
    gists_before = page(client, paths[0]).count('class="theme-gist"')

    hide(monkeypatch, gist(language, 1))
    for path in paths:
        text = page(client, path)
        assert gone not in text and gist(language, 1) not in text
        assert kept in text and f"[{language} theme one]" in text
    tonight = page(client, paths[0])
    assert tonight.count('class="theme-gist"') == gists_before - 1
    # The theme still opens its quotes "From the scholars".
    assert 'href="#sheet-theme-1"' in tonight and 'id="sheet-theme-1"' in tonight
    assert h.a11y_problems(tonight) == []
    # The large-print sheet does not say a line on each theme was left out for want of room.
    sheet = page(client, paths[1])
    assert 'data-gists="shown"' in sheet
    assert t(language, "reader_print_what_gists") not in words(sheet)


def lead_night_one(client, session):
    mosque = make_lead_mosque(session, PREP_SLUG, night=1)
    h.seed_night_one(session)
    assert sign_in(client, PREP_SLUG).status_code == 303
    return mosque


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_prep_sheet_carries_no_hidden_gist(client, session, monkeypatch, language):
    h.use_simple_find(monkeypatch)
    lead_night_one(client, session)
    path = f"/m/{PREP_SLUG}/prep?lang={language}"
    before = raw_page(client, path)
    assert f"[{language} gist one]" in html.unescape(before)
    assert before.count('class="prep-gist"') == 3

    hide(monkeypatch, gist(language, 1))
    text = page(client, path)
    assert f"[{language} gist one]" not in text and gist(language, 1) not in text
    assert text.count('class="prep-gist"') == 2
    assert f"[{language} theme one]" in text and f"[{language} translation of quote deeper-1a]" in text
    assert h.a11y_problems(text) == []


# -- scripts/check_bundles.py ---------------------------------------------------------------------------------


def _checked(language: str = "en"):
    from scripts import check_bundles

    result = check_bundles.Checked(name=f"x.{language}.json", from_key="1:1", to_key="2:141", language=language)
    content = h.full_content(language)
    result.summary = stored_summary(language)
    result.themes = content["themes"]
    return check_bundles, result


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_bundle_check_lists_every_sentence_and_every_gist_with_its_id(language):
    check_bundles, result = _checked(language)
    assert check_bundles.overview_summary(result) == "short summary: 5 sentence(s); theme gists: 3"
    lines = check_bundles.overview_part_lines(result)
    assert len(lines) == 8 and not any("HIDDEN" in line for line in lines)
    assert lines[0] == (
        f"brief    1:1 to 2:141, paragraph 1, sentence 1 [{brief(language, 1)}]: {sentence(language, 1)}"
    )
    assert lines[3].startswith(f"brief    1:1 to 2:141, paragraph 2, sentence 1 [{brief(language, 4)}]: ")
    assert lines[5] == (
        f"gist     theme 1, 1:1 to 1:7 ([{language} theme one]) [{gist(language, 1)}]: [{language} gist one]"
    )
    # The ids the script prints are the ones the page asks about.
    assert [own_id for _, _, own_id, _ in check_bundles.brief_parts(result)] == [brief(language, n) for n in range(1, 6)]
    assert [part[3] for part in check_bundles.gist_parts(result)] == [gist(language, n) for n in (1, 2, 3)]


def test_the_bundle_check_marks_what_is_hidden_and_counts_what_is_left(monkeypatch):
    check_bundles, result = _checked()
    hide(monkeypatch, brief("en", 2), gist("en", 3), brief("ur", 1), gist("ur", 1))
    assert check_bundles.brief_hidden(result) == [brief("en", 2)]
    assert check_bundles.gists_hidden(result) == [gist("en", 3)]
    assert check_bundles.overview_summary(result) == (
        "short summary: 5 sentence(s) (1 hidden; 4 shown in 2 paragraph(s)); theme gists: 3 (1 hidden, 2 shown)"
    )
    marked = [line for line in check_bundles.overview_part_lines(result) if "HIDDEN by data/hidden.txt" in line]
    assert [re.search(r"\[((?:brief|gist)-[^\]]+)\]", line).group(1) for line in marked] == [
        brief("en", 2), gist("en", 3),
    ]

    hide(monkeypatch, *(brief("en", n) for n in range(1, 6)))
    assert check_bundles.brief_shown(result) == ()
    assert check_bundles.overview_summary(result).startswith(
        "short summary: 5 sentence(s) (5 hidden; none left, so readers get NO short summary)"
    )


def test_a_bundle_without_a_summary_or_gists_has_nothing_to_list():
    from scripts import check_bundles

    result = check_bundles.Checked(name="x.en.json", from_key="1:1", to_key="2:141", language="en")
    result.themes = [{"title": "[en theme]", "from_key": "1:1", "to_key": "1:7"}, "not a theme"]
    assert check_bundles.overview_summary(result) == "short summary: none; theme gists: 0"
    assert check_bundles.overview_part_lines(result) == []
    assert check_bundles.brief_hidden(result) == [] and check_bundles.gists_hidden(result) == []
