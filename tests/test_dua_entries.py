"""Neighbouring du'a verses are one du'a.

The du'a stage stores verse keys, one for each verse that holds words of
supplication, and one supplication often runs over several verses. The pages
show the listed verses that follow one another in the same surah (ayah n,
n+1, ...) as one entry:

- the heading's count, "and N more" and the limit of seven count entries;
- an entry shows its verses in order, each verse's Arabic as its own element
  (``lang="ar" dir="rtl" translate="no"``, on the paper panel), each with its
  own stored translation, and one reference that gives the span;
- a verse that data/hidden.txt takes off the list splits a run in two;
- nothing stored changes: the grouping is made from the keys, each time.

Every verse and translation here is a placeholder in square brackets (see
``helpers_reader``); nothing is scripture typed from memory.
"""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser

import pytest

from app import hidden, viewmodel
from app.i18n import t
from app.quran_meta import get_meta
from app.sources import get_sources
from app.viewmodel import build_night, dua_runs
from tests import helpers_reader as h
from tests.helpers_lead import make_mosque as make_lead_mosque
from tests.helpers_lead import sign_in

LANGUAGES = ("en", "ur")
PREP_SLUG = "test-masjid"

#: A long supplication of eleven verses, one verse on its own, and a run of three.
LONG = [f"2:{n}" for n in range(30, 41)]
ALONE = ["2:50"]
SHORT = ["2:60", "2:61", "2:62"]
THREE_ENTRIES = LONG + ALONE + SHORT


def hide(monkeypatch, *ids: str) -> None:
    """Pretend these ids are in data/hidden.txt."""
    monkeypatch.setattr(hidden, "hidden_ids", lambda: frozenset(ids))


@pytest.fixture(autouse=True)
def nothing_hidden(monkeypatch):
    """Each test starts with an empty list, whatever the real file holds."""
    hide(monkeypatch)


def seed(session, duas, *, stored=None, audio: bool = True, mosque: bool = True):
    """Night 1 in both languages with this du'a list; every listed verse is stored unless ``stored`` says which."""
    made = h.make_mosque(session) if mosque else None
    h.seed_night_one(session, languages=())
    keys = [key for key in (duas if stored is None else stored) if get_meta().is_valid(key)]
    h.add_verses(session, keys, audio=audio)
    h.add_translations(session, keys)
    for language in LANGUAGES:
        content = h.full_content(language)
        content["duas"] = list(duas)
        h.add_primer(session, content, language=language)
    return made


def night_one(session, mosque, language="en", **kwargs):
    return build_night(session, mosque, h.make_schedule(mosque), None, language, **kwargs)


def shape(duas) -> list[list[str]]:
    return [[verse.ref.key for verse in entry.verses] for entry in duas.entries]


def page(client, path: str) -> str:
    response = client.get(path)
    assert response.status_code == 200, path
    return html.unescape(response.get_data(as_text=True))


def words(text: str) -> str:
    """The page as a person reads it: no tags, single spaces."""
    return " ".join(re.sub(r"<[^>]+>", " ", text).split())


def dua_sheet(text: str) -> str:
    """The du'a sheet of a reader page, from its opening tag to the next sheet."""
    start = text.index('id="sheet-duas"')
    end = text.find('<section class="sheet', start)
    return text[start : end if end > 0 else len(text)]


def articles(text: str, marker: str) -> list[str]:
    """Every ``<article>`` of a stretch of page whose class holds ``marker``."""
    return [block for block in re.findall(r"<article\b.*?</article>", text, flags=re.S) if marker in block.split(">", 1)[0]]


VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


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
            self.texts.append((data.strip(), list(self.stack)))


def outline(text: str) -> _Outline:
    parser = _Outline()
    parser.feed(text)
    return parser


# -- the rule ------------------------------------------------------------------------------


def test_verses_that_follow_one_another_in_one_surah_are_one_entry():
    meta = get_meta()
    assert dua_runs([], meta) == []
    assert dua_runs(["2:127"], meta) == [["2:127"]]
    assert dua_runs(["2:127", "2:128", "2:129"], meta) == [["2:127", "2:128", "2:129"]]
    assert dua_runs(THREE_ENTRIES, meta) == [LONG, ALONE, SHORT]
    # One verse between two listed ones is enough to part them.
    assert dua_runs(["2:127", "2:129"], meta) == [["2:127"], ["2:129"]]


def test_two_surahs_are_never_one_entry_even_where_one_ends_and_the_next_begins():
    meta = get_meta()
    assert dua_runs(["1:6", "1:7", "2:1", "2:2"], meta) == [["1:6", "1:7"], ["2:1", "2:2"]]
    # The same ayah number in another surah is not "the next verse".
    assert dua_runs(["2:5", "3:6"], meta) == [["2:5"], ["3:6"]]


def test_the_listed_order_is_kept_and_only_the_next_ayah_joins():
    meta = get_meta()
    # The du'a stage stores its keys in reading order; a list that is not in order is not rearranged.
    assert dua_runs(["2:128", "2:127"], meta) == [["2:128"], ["2:127"]]
    assert dua_runs(["2:127", "2:127"], meta) == [["2:127"], ["2:127"]]


# -- the view --------------------------------------------------------------------------------


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_count_is_of_entries_and_every_verse_keeps_its_own_text(session, language):
    mosque = seed(session, THREE_ENTRIES)
    duas = night_one(session, mosque, language).duas

    assert shape(duas) == [LONG, ALONE, SHORT]
    assert duas.total == 3 and duas.more == 0
    assert [entry.is_run for entry in duas.entries] == [True, False, True]
    assert [(entry.start.key, entry.end.key) for entry in duas.entries] == [
        ("2:30", "2:40"), ("2:50", "2:50"), ("2:60", "2:62"),
    ]
    # Fifteen verses, each one its own: its own Arabic, its own stored translation, its own recording.
    assert [verse.ref.key for verse in duas.verses] == THREE_ENTRIES
    for verse in duas.verses:
        key = verse.ref.key
        assert verse.arabic == f"[w1-{key}] [w2-{key}] [w3-{key}]"
        assert verse.translation.plain.startswith(f"[{language} translation of {key}]")
        assert key not in "".join(other.arabic for other in duas.verses if other is not verse)
        chapter, number = key.split(":")
        assert verse.audio_url == f"https://audio.example/{int(chapter):03d}{int(number):03d}.mp3"


def test_the_stored_primer_is_not_changed_by_the_grouping(session):
    mosque = seed(session, THREE_ENTRIES)
    night_one(session, mosque)
    stored = [primer.content["duas"] for primer in session.query(viewmodel.Primer).all()]
    assert stored == [THREE_ENTRIES, THREE_ENTRIES]


def test_seven_entries_are_listed_then_and_n_more_however_many_verses_they_hold(session):
    # Nine entries: the long one of eleven verses, then eight single verses.
    singles = [f"2:{n}" for n in range(50, 66, 2)]
    mosque = seed(session, LONG + singles)

    duas = night_one(session, mosque).duas
    assert viewmodel.MAX_DUAS_SHOWN == 7
    assert len(duas.entries) == 7 and duas.total == 9 and duas.more == 2
    assert shape(duas) == [LONG] + [[key] for key in singles[:6]]
    assert len(duas.verses) == 17  # seven entries, seventeen verses: the limit counts entries

    every = night_one(session, mosque, max_duas=None).duas  # the prep sheet
    assert len(every.entries) == every.total == 9 and every.more == 0

    two = night_one(session, mosque, max_duas=2).duas
    assert shape(two) == [LONG, [singles[0]]] and two.total == 9 and two.more == 7

    assert night_one(session, mosque, max_duas=0).duas is None
    assert night_one(session, mosque, max_duas=-3).duas is None  # a careless caller cannot slice from the end


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_hidden_verse_in_the_middle_of_a_run_leaves_two_entries(session, monkeypatch, language):
    mosque = seed(session, THREE_ENTRIES)
    hide(monkeypatch, "dua-2-35")
    duas = night_one(session, mosque, language).duas
    assert shape(duas) == [LONG[:5], LONG[6:], ALONE, SHORT]
    assert duas.total == 4 and duas.more == 0

    # At an end of a run it only shortens it; a whole entry hidden is an entry fewer.
    hide(monkeypatch, "dua-2-30", "dua-2-40", "dua-2-50")
    duas = night_one(session, mosque, language).duas
    assert shape(duas) == [LONG[1:-1], SHORT] and duas.total == 2

    hide(monkeypatch, "dua-2-61")
    assert shape(night_one(session, mosque, language).duas) == [LONG, ALONE, ["2:60"], ["2:62"]]


def test_a_verse_that_is_not_stored_is_left_off_like_a_hidden_one(session):
    """It cannot be shown, so it is not counted, and its neighbours are not joined across it."""
    stored = [key for key in THREE_ENTRIES if key not in ("2:33", "2:50")]
    mosque = seed(session, THREE_ENTRIES, stored=stored)
    duas = night_one(session, mosque).duas
    assert shape(duas) == [LONG[:3], LONG[4:], SHORT]
    assert duas.total == 3 and duas.more == 0


def test_keys_outside_the_range_and_repeats_are_dropped_before_the_grouping(session):
    mosque = seed(session, ["2:60", "2:61", "3:8", "not a key", "2:60", "2:62", 5])
    duas = night_one(session, mosque).duas
    assert shape(duas) == [SHORT] and duas.total == 1


def test_has_audio_reads_every_verse_of_the_listed_entries(session):
    mosque = seed(session, SHORT, audio=False)
    h.add_verses(session, list(h.LISTEN_KEYS), audio=False)
    assert not night_one(session, mosque).has_audio
    h.add_verses(session, ["2:62"])  # only the last verse of the one entry has a recording
    assert night_one(session, mosque).has_audio


# -- the reader's page -----------------------------------------------------------------------


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_sheet_shows_a_run_as_one_entry_with_each_verse_on_its_own(client, session, language):
    seed(session, THREE_ENTRIES)
    text = page(client, f"/m/test/tonight?lang={language}")
    sheet = dua_sheet(text)
    read = words(sheet)

    # Three du'as, said on the card and in the sheet's heading; nothing says "and N more".
    assert words(text).count(t(language, "reader_duas_many", n=3)) == 2
    assert 'class="more-count"' not in sheet
    entries = articles(sheet, "listen--dua")
    assert len(entries) == 3
    long, alone, short = entries
    assert "dua-run" in long.split(">", 1)[0] and "dua-run" in short.split(">", 1)[0]
    assert "dua-run" not in alone.split(">", 1)[0]

    # One reference for the entry, giving its span in the form the app uses for a span.
    to = t(language, "reader_range_to")
    heading = words(re.search(r'<h3 class="listen-ref">(.*?)</h3>', long, flags=re.S)[1])
    assert heading.startswith(("Al-Baqarah", "البقرة")) and heading.endswith("2:40")
    assert re.search(rf"2:30 {re.escape(to)} .*2:40$", heading)
    assert t(language, "reader_verses_many", n=11) in words(long)
    assert words(re.search(r'<h3 class="listen-ref">(.*?)</h3>', alone, flags=re.S)[1]).endswith("2:50")
    assert len(re.findall(r'<h3 class="listen-ref">', sheet)) == 3  # one heading an entry, not one a verse

    # Each verse's Arabic is its own element, marked as Quran text, in order.
    arabic = re.findall(r'<p class="quran" lang="ar" dir="rtl" translate="no">(.*?)</p>', long, flags=re.S)
    assert arabic == [f"[w1-{key}] [w2-{key}] [w3-{key}]" for key in LONG]
    # Each verse has its own translation element, exactly as stored: never two verses in one string.
    translations = re.findall(r'<p class="translation-text">(.*?)</p>', long, flags=re.S)
    assert len(translations) == 11
    for key, shown in zip(LONG, translations):
        plain = words(shown)
        assert f"[{language} translation of {key}]" in plain
        assert sum(f"translation of {other}]" in plain for other in LONG) == 1
    # The key of each verse stands over it, and the translation is named once for the panel.
    assert re.findall(r'<p class="dua-verse-key"><bdi>(.*?)</bdi></p>', long) == LONG
    assert long.count(t(language, "reader_translation_by", name="").strip()) == 1
    # One panel for the entry.
    assert long.count('class="paper ') == 1 and long.count("<li class=\"dua-verse\">") == 11
    # A recording stays with its verse: one play control a verse, each to that verse's own recording.
    assert re.findall(r'href="https://audio\.example/(\d{6})\.mp3" data-audio', long) == [
        f"002{int(key.split(':')[1]):03d}" for key in LONG
    ]
    # The reciter is named on the Credits page only (Qasim, 13 Dec 2026), not under the du'as.
    assert get_sources().reciter.name not in read


@pytest.mark.parametrize("language", LANGUAGES)
def test_every_piece_of_quran_text_on_the_sheet_is_marked_and_on_paper(client, session, language):
    seed(session, THREE_ENTRIES)
    sheet = dua_sheet(page(client, f"/m/test/tonight?lang={language}"))
    found = 0
    for text, stack in outline(sheet).texts:
        if not text.startswith("[w1-"):
            continue
        found += 1
        assert any(
            attrs.get("lang") == "ar" and attrs.get("dir") == "rtl" and attrs.get("translate") == "no"
            for _, attrs in stack
        ), text
        assert any("paper" in (attrs.get("class") or "").split() for _, attrs in stack), text
    assert found == len(THREE_ENTRIES)


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_heading_count_is_what_is_listed_plus_and_n_more(client, session, language):
    singles = [f"2:{n}" for n in range(50, 66, 2)]
    seed(session, LONG + singles)  # nine entries
    text = page(client, f"/m/test/tonight?lang={language}")
    sheet = dua_sheet(text)
    assert words(text).count(t(language, "reader_duas_many", n=9)) == 2
    assert len(articles(sheet, "listen--dua")) == 7
    assert t(language, "reader_duas_more", n=2) in words(sheet)
    # The eighth and ninth entries are not on the page at all.
    assert "[w1-2:62]" not in text and "[w1-2:64]" not in text and "[w1-2:60]" in text


@pytest.mark.parametrize("language", LANGUAGES)
def test_one_entry_is_one_dua_in_the_headings_words(client, session, language):
    seed(session, LONG)
    text = page(client, f"/m/test/tonight?lang={language}")
    assert words(text).count(t(language, "reader_duas_one")) == 2  # the card's row and the sheet's heading
    assert len(articles(dua_sheet(text), "listen--dua")) == 1


def test_a_past_night_counts_entries_too(client, session):
    seed(session, THREE_ENTRIES, mosque=False)
    h.make_mosque(session, fixed_night=2)
    text = page(client, "/m/test/night/1")
    assert words(text).count(t("en", "reader_duas_many_past", n=3)) == 2


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_hidden_verse_splits_the_entry_on_the_page(client, session, monkeypatch, language):
    seed(session, THREE_ENTRIES)
    hide(monkeypatch, "dua-2-35")
    text = page(client, f"/m/test/tonight?lang={language}")
    sheet = dua_sheet(text)
    assert words(text).count(t(language, "reader_duas_many", n=4)) == 2
    assert len(articles(sheet, "listen--dua")) == 4
    assert "[w1-2:35]" not in text and "[w1-2:34]" in sheet and "[w1-2:36]" in sheet


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_page_with_long_and_short_entries_passes_the_checks_that_need_no_browser(client, session, language):
    seed(session, THREE_ENTRIES)
    text = client.get(f"/m/test/tonight?lang={language}").get_data(as_text=True)
    assert h.a11y_problems(text) == []


# -- the imam's prep sheet ---------------------------------------------------------------------


def lead(client, session, duas):
    make_lead_mosque(session, PREP_SLUG, night=1)
    seed(session, duas, mosque=False)
    assert sign_in(client, PREP_SLUG).status_code == 303


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_prep_sheet_lists_every_entry_and_counts_entries(client, session, monkeypatch, language):
    h.use_simple_find(monkeypatch)
    singles = [f"2:{n}" for n in range(50, 66, 2)]
    lead(client, session, LONG + singles)  # nine entries, nineteen verses
    text = page(client, f"/m/{PREP_SLUG}/prep?lang={language}")
    read = words(text)

    assert t(language, "lead_prep_duas_many", n=9) in read
    duas = text[text.index('id="prep-duas"') :]
    duas = duas[: duas.index("</section>")]
    entries = articles(duas, "prep-verse")
    assert len(entries) == 9  # all of them: the reader's sheet stops at seven
    long = entries[0]
    assert "prep-dua" in long.split(">", 1)[0]
    assert all("prep-dua" not in block.split(">", 1)[0] for block in entries[1:])

    to = t(language, "reader_range_to")
    heading = words(re.search(r'<h3 class="prep-verse__ref">(.*?)</h3>', long, flags=re.S)[1])
    assert re.search(rf"2:30 {re.escape(to)} .*2:40\b", heading)
    assert t(language, "reader_verses_many", n=11) in heading

    arabic = re.findall(r'<p class="prep-quran" lang="ar" dir="rtl" translate="no">(.*?)</p>', long, flags=re.S)
    assert arabic == [f"[w1-{key}] [w2-{key}] [w3-{key}]" for key in LONG]
    translations = re.findall(r'<p class="prep-text">(.*?)</p>', long, flags=re.S)
    assert len(translations) == 11
    for key, shown in zip(LONG, translations):
        plain = words(shown)
        assert f"[{language} translation of {key}]" in plain
        assert sum(f"translation of {other}]" in plain for other in LONG) == 1
    assert re.findall(r'<p class="prep-dua__key"><bdi>(.*?)</bdi></p>', long) == LONG
    assert long.count('<div class="paper">') == 1
    assert long.count(t(language, "reader_translation_by", name="").strip()) == 1
    assert h.a11y_problems(client.get(f"/m/{PREP_SLUG}/prep?lang={language}").get_data(as_text=True)) == []


def test_the_prep_sheet_says_one_dua_for_one_entry(client, session, monkeypatch):
    h.use_simple_find(monkeypatch)
    lead(client, session, SHORT)
    read = words(page(client, f"/m/{PREP_SLUG}/prep"))
    assert t("en", "lead_prep_duas_one") in read
    assert t("en", "lead_prep_duas_many", n=3) not in read
