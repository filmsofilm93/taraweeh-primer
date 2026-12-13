"""Listen with meanings: the pages, the parts, the word blocks and the player's data.

No scripture is typed here. Every verse text is a placeholder in square
brackets, cut into as many "words" as the stored word data counts for that
verse; a verse's number is written in Arabic-Indic digits, which are not
scripture. Meanings, sounds, recordings and timings are read at test time from
the stored files (``app/words.py``), never written out here. The playing
itself runs in the browser and is not tested here.
"""

from __future__ import annotations

import html as html_lib
import json
import re
from datetime import date, timedelta
from itertools import pairwise

import pytest

import helpers_reader as h
from app import listen, recite, viewmodel, words
from app.i18n import t
from app.models import Verse
from app.quran_meta import get_meta
from app.strings import listen as listen_strings
from test_reader_pages import on_paper, outline, quran_marked

NBSP = "\u00a0"
END_SIGN = "\u06dd"  # the IndoPak end-of-verse sign, before the verse's number
#: Night 1 of the one-juz plan, as far as the first three parts (1:1-1:7, 2:1-2:25, 2:26-2:43).
STORED = get_meta().keys("1:1", "2:43")


def digits(number: int) -> str:
    """A verse number in Arabic-Indic digits, as the stored texts end."""
    return "".join(chr(0x0660 + int(d)) for d in str(number))


def store_verses(session, keys, *, indopak: bool = True, short=(), no_indopak=()) -> None:
    """Placeholder verses in both scripts, each cut into the word data's number of words.

    A key in ``short`` has one word too few in its QPC Hafs text (its cut does
    not match); a key in ``no_indopak`` has no IndoPak text.
    """
    meta = get_meta()
    for key in keys:
        chapter, number = meta.parse(key)
        count = words.word_count(key)
        hafs = [f"[h{p}-{key}]" for p in range(1, count + 1)]
        if key in short:
            hafs = hafs[:-1]
        indo = [f"[i{p}-{key}]" for p in range(1, count + 1)]
        session.merge(
            Verse(
                verse_key=key,
                chapter=chapter,
                number=number,
                idx=meta.index(key),
                text_uthmani="",
                text_simple=f"[simple {key}]",
                text_hafs=" ".join(hafs) + NBSP + digits(number),
                text_indopak=(" ".join(indo) + " " + END_SIGN + digits(number))
                if indopak and key not in no_indopak
                else None,
                audio_url=f"https://audio.example/{chapter:03d}{number:03d}.mp3",
                quarter=meta.quarter_of(key),
            )
        )
    session.commit()


def night_one(session, **fields):
    """The test mosque (a fixed night: every night opens, as on the demo) with stored verses."""
    mosque = h.make_mosque(session, **fields)
    h.add_chapters(session)
    store_verses(session, STORED, short={"2:3"}, no_indopak={"2:4"})
    return mosque


def page_text(response) -> str:
    return html_lib.unescape(response.get_data(as_text=True))


def plain(response) -> str:
    """The page's words without its tags."""
    return " ".join(re.sub(r"<[^>]+>", " ", page_text(response)).split())


def player(response) -> dict:
    found = re.search(r'<script type="application/json" id="listen-data">(.*?)</script>', response.get_data(as_text=True), re.DOTALL)
    assert found
    return json.loads(found.group(1))


def article(response, key: str) -> str:
    """The panel of one verse, as the server sends it."""
    text = response.get_data(as_text=True)
    start = text.rindex("<article", 0, text.index(f'id="v-{key.replace(":", "-")}"'))
    return text[start : text.index("</article>", start)]


# -- parts ---------------------------------------------------------------------------


def test_a_range_is_cut_at_every_surah_and_quarter():
    parts = listen.cut_parts("1:1", "2:43")
    assert [(p.number, p.from_key, p.to_key) for p in parts] == [(1, "1:1", "1:7"), (2, "2:1", "2:25"), (3, "2:26", "2:43")]


def test_every_part_lies_in_one_surah_and_one_quarter_and_together_they_cover_the_range():
    meta = get_meta()
    for start, end in (("1:1", "2:141"), ("2:142", "2:252"), ("2:253", "3:92"), ("77:1", "114:6")):
        parts = listen.cut_parts(start, end)
        assert parts[0].from_key == start and parts[-1].to_key == end
        covered = [key for part in parts for key in meta.keys(part.from_key, part.to_key)]
        assert covered == meta.keys(start, end)
        for part in parts:
            assert meta.parse(part.from_key)[0] == meta.parse(part.to_key)[0]
            assert meta.quarter_of(part.from_key) == meta.quarter_of(part.to_key)
        for before, after in pairwise(parts):
            # A new part begins exactly where a surah or a quarter does.
            first = after.from_key
            assert meta.parse(first)[1] == 1 or meta.quarter_start(meta.quarter_of(first)) == first
            assert meta.next_key(before.to_key) == first
    # Surah 3 begins inside the range: a part begins with it.
    assert "3:1" in [p.from_key for p in listen.cut_parts("2:253", "3:92")]


def test_the_parts_are_the_stretches_recite_cuts(session):
    store_verses(session, get_meta().keys(*h.NIGHT_1))
    meta = get_meta()
    builder = viewmodel._Builder(session, "en", meta)
    stretches = recite.stretches_for(session, *h.NIGHT_1, builder, meta)
    ours = listen.cut_parts(*h.NIGHT_1)
    assert [(f"{s.surah}:{s.from_ayah}", f"{s.surah}:{s.to_ayah}") for s in stretches] == [
        (p.from_key, p.to_key) for p in ours
    ]


def test_a_part_number_is_a_whole_number_from_one():
    assert listen.part_number(None) == 1 and listen.part_number("") == 1
    assert listen.part_number("3") == 3
    for wrong in ("0", "-1", "x", "1.5", "٢", " "):
        assert listen.part_number(wrong) is None, wrong


# -- the routes ----------------------------------------------------------------------


def test_tonight_an_open_night_and_a_range_without_a_mosque_answer(client, session):
    night_one(session)
    for path in ("/m/test/listen", "/m/test/night/1/listen", "/m/test/night/2/listen", "/listen?from=2:1&to=2:30"):
        assert client.get(path).status_code == 200, path


def test_a_bad_or_too_long_range_is_not_found(client, session):
    night_one(session)
    for path in (
        "/listen",
        "/listen?from=2:1",
        "/listen?from=2:300&to=2:301",
        "/listen?from=2:10&to=2:1",
        "/listen?from=nonsense&to=2:5",
        "/listen?from=2:1&to=5:1",  # more than a night may hold
    ):
        assert client.get(path).status_code == 404, path


def test_a_part_that_does_not_exist_is_not_found(client, session):
    night_one(session)
    assert client.get("/m/test/listen?part=3").status_code == 200
    for path in (
        "/m/test/listen?part=0",
        "/m/test/listen?part=99",
        "/m/test/listen?part=two",
        "/m/test/night/1/listen?part=99",
        "/listen?from=2:1&to=2:30&part=3",
    ):
        assert client.get(path).status_code == 404, path
    assert client.get("/listen?from=2:1&to=2:30&part=2").status_code == 200


def test_a_night_not_open_or_not_planned_has_no_listen_page(client, session):
    night_one(session, fixed_night=None, first_night=date.today() - timedelta(days=1))
    assert client.get("/m/test/night/1/listen").status_code == 200
    assert client.get("/m/test/night/25/listen").status_code == 404
    assert client.get("/m/test/night/99/listen").status_code == 404
    assert client.get("/m/nowhere/listen").status_code == 404


def test_before_the_first_night_tonight_says_so(client, session):
    night_one(session, fixed_night=None, first_night=date.today() + timedelta(days=20))
    response = client.get("/m/test/listen")
    assert response.status_code == 200
    assert t("en", "listen_no_night") in page_text(response)
    assert "listen-data" not in page_text(response)
    assert h.a11y_problems(response.get_data(as_text=True)) == []


def test_opening_a_page_asks_no_outside_service(client, session, monkeypatch):
    from app import quran_store

    night_one(session)

    def refuse(*args, **kwargs):
        raise AssertionError("the listen page must not reach the API")

    monkeypatch.setattr(quran_store, "ensure_range", refuse)
    assert client.get("/m/test/listen?part=2").status_code == 200
    assert client.get("/listen?from=2:1&to=2:30").status_code == 200


# -- the page ------------------------------------------------------------------------


def test_the_page_names_its_part_its_verses_and_the_parts_beside_it(client, session):
    night_one(session)
    meta = get_meta()
    total = len(listen.cut_parts(*h.NIGHT_1))
    response = client.get("/m/test/listen?part=2")
    text = plain(response)
    assert t("en", "listen_part", n=2, total=total) in text
    assert "2:1" in text and "2:25" in text
    raw = response.get_data(as_text=True)
    assert 'rel="prev" href="/m/test/listen"' in raw
    assert 'rel="next" href="/m/test/listen?part=3"' in raw
    # One part only: the verses of part 2 and no other.
    shown = re.findall(r'<article class="paper lv[^"]*" id="v-(\d+-\d+)"', raw)
    assert shown == [k.replace(":", "-") for k in meta.keys("2:1", "2:25")]


def test_the_first_part_has_no_way_back_and_the_last_no_way_on(client, session):
    night_one(session)
    first = client.get("/listen?from=2:1&to=2:30").get_data(as_text=True)
    assert 'rel="prev"' not in first and 'rel="next" href="/listen?from=2:1&amp;to=2:30&amp;part=2"' in first
    last = client.get("/listen?from=2:1&to=2:30&part=2").get_data(as_text=True)
    assert 'rel="next"' not in last and 'rel="prev" href="/listen?from=2:1&amp;to=2:30"' in last


def test_each_word_is_a_block_with_its_quran_text_marked_and_on_paper(client, session):
    night_one(session)
    response = client.get("/m/test/listen?part=2")
    found = [stack for data, stack in outline(response).texts if re.match(r"\[[hi]\d+-\d+:\d+\]", data.strip())]
    expected = sum(words.word_count(k) for k in get_meta().keys("2:1", "2:25") if k != "2:3")
    assert len([s for s in found if any("lw" == (a.get("class") or "") for _, a in s)]) >= expected
    for stack in found:
        assert quran_marked(stack)
        assert on_paper(stack)
    raw = response.get_data(as_text=True)
    assert raw.count('<span class="lw" data-p=') == expected


def test_each_word_carries_its_meaning(client, session):
    night_one(session)
    response = client.get("/m/test/listen?part=2")
    block = article(response, "2:2")
    for p in range(1, words.word_count("2:2") + 1):
        meaning, lang = words.meaning(f"2:2:{p}", "en")
        assert lang == "en" and meaning
        assert f'lang="en" dir="ltr">{html_lib.escape(meaning, quote=True)}</span>' in block
    # The sounds are there, for "Show sounds".
    assert html_lib.escape(words.sound("2:2:1"), quote=True) in block


def test_the_indopak_word_is_there_when_the_verse_has_indopak(client, session):
    night_one(session)
    response = client.get("/m/test/listen?part=2")
    with_indopak = article(response, "2:2")
    assert '<span class="lw-indopak" hidden>[i1-2:2]</span>' in with_indopak
    assert with_indopak.count('class="lw-ar q-swap"') == words.word_count("2:2")
    without = article(response, "2:4")
    assert "lw-indopak" not in without and "q-swap" not in without
    assert '<span class="lw-hafs">[h1-2:4]</span>' in without


def test_each_verse_shows_its_number_after_it_and_links_to_its_recording(client, session):
    night_one(session)
    response = client.get("/m/test/listen?part=2")
    block = article(response, "2:5")
    audio, _ = words.timings("2:5")
    assert audio
    assert f'<span class="lw-hafs">{digits(5)}</span>' in block  # the stored number, after the words
    assert block.index("[h1-2:5]") < block.index(digits(5))
    assert '<bdi class="lv-key">2:5</bdi>' in block
    assert f'href="{audio}" data-from-verse' in block


def test_the_timings_reach_the_page(client, session):
    night_one(session)
    response = client.get("/m/test/listen?part=2")
    data = player(response)
    keys = get_meta().keys("2:1", "2:25")
    assert [v["key"] for v in data["verses"]] == keys
    for verse in data["verses"]:
        audio, segments = words.timings(verse["key"])
        assert verse["audio"] == audio
        assert verse["segments"] == [list(s) for s in segments]
        assert verse["cut"] == (verse["key"] != "2:3")
    assert data["next"] == "/m/test/listen?part=3"
    assert data["strings"]["play"] == t("en", "listen_play")
    assert data["strings"]["error"] == t("en", "reader_audio_error")
    assert "/static/js/listen.js" in page_text(response)
    # The last part offers nothing after it.
    assert player(client.get("/listen?from=2:1&to=2:30&part=2"))["next"] == ""


def test_a_verse_whose_words_do_not_match_is_shown_whole_with_its_meanings_listed(client, session):
    night_one(session)
    response = client.get("/m/test/listen?part=2")
    block = article(response, "2:3")
    assert 'class="paper lv lv--whole"' in block
    assert "data-p=" not in block  # not lit word by word
    hafs = session.get(Verse, "2:3").text_hafs
    assert f'lang="ar" dir="rtl" translate="no">{hafs}</p>' in block
    assert t("en", "listen_whole") in html_lib.unescape(block)
    listed = re.findall(r'<li value="(\d+)">', block)
    assert listed == [str(p) for p in range(1, words.word_count("2:3") + 1)]
    for p in range(1, words.word_count("2:3") + 1):
        assert html_lib.escape(words.meaning(f"2:3:{p}", "en")[0], quote=True) in block
    # The page around it is still marked as Quran text on paper.
    for data, stack in outline(response).texts:
        if data.strip().startswith("[h1-2:3] "):
            assert quran_marked(stack) and on_paper(stack)


def test_a_verse_without_the_qpc_hafs_text_is_shown_whole(client, session):
    night_one(session)
    row = session.get(Verse, "2:6")
    row.text_hafs = None
    session.commit()
    block = article(client.get("/m/test/listen?part=2"), "2:6")
    assert "lv--whole" in block and "[simple 2:6]" in block and "q-hafs" not in block


@pytest.mark.parametrize("language", ["en", "ar", "ur"])
def test_the_page_reads_in_each_language(client, session, language):
    night_one(session)
    response = client.get(f"/m/test/listen?part=2&lang={language}")
    assert response.status_code == 200
    text = page_text(response)
    assert f'<html lang="{language}" dir="{"ltr" if language == "en" else "rtl"}"' in text
    assert t(language, "listen_title") in text
    assert h.a11y_problems(response.get_data(as_text=True)) == []
    words_plain = plain(response)
    reciter = words.recitation()["name"]
    assert t(language, "listen_credit_reciter", name=reciter) in words_plain
    assert t(language, "listen_credit_timings", source="Quran Foundation") in words_plain
    if language == "ur":
        assert t("ur", "listen_credit_meanings_ur", source="Quran Foundation") in words_plain
    else:
        assert t(language, "listen_credit_meanings_en", source="QUL") in words_plain


def test_the_credits_read_as_asked_in_english():
    assert t("en", "listen_credit_meanings_en", source="QUL") == "Word meanings: QUL English word by word"
    assert t("en", "listen_credit_meanings_ur", source="Quran Foundation") == "Word meanings: Quran Foundation (Urdu)"
    assert t("en", "listen_credit_timings", source="Quran Foundation") == "Word timings: Quran Foundation"


def test_an_arabic_page_says_once_that_the_meanings_are_english(client, session):
    night_one(session)
    response = client.get("/m/test/listen?part=2&lang=ar")
    text = page_text(response)
    assert text.count(t("ar", "listen_meanings_in_en")) == 1
    block = article(response, "2:2")
    meaning = words.meaning("2:2:1", "ar")[0]
    assert f'<span class="lw-mean" lang="en" dir="ltr">{html_lib.escape(meaning, quote=True)}</span>' in block
    assert t("en", "listen_meanings_in_en") not in page_text(client.get("/m/test/listen?part=2&lang=en"))


def test_an_urdu_page_shows_urdu_meanings_and_marks_an_english_one(client, session):
    night_one(session)
    response = client.get("/m/test/listen?part=2&lang=ur")
    block = article(response, "2:2")
    seen = set()
    for p in range(1, words.word_count("2:2") + 1):
        meaning, lang = words.meaning(f"2:2:{p}", "ur")
        seen.add(lang)
        direction = "rtl" if lang == "ur" else "ltr"
        assert f'<span class="lw-mean" lang="{lang}" dir="{direction}">{html_lib.escape(meaning, quote=True)}</span>' in block
    assert "ur" in seen


def test_the_language_links_keep_the_range_and_the_part(client, session):
    night_one(session)
    raw = client.get("/listen?from=2:1&to=2:30&part=2").get_data(as_text=True)
    links = set(re.findall(r'data-lang-link="([^"]+)"', raw))
    assert links == {f"/listen?from=2:1&amp;to=2:30&amp;part=2&amp;lang={code}" for code in ("en", "ar", "ur")}
    raw = client.get("/m/test/listen?part=3").get_data(as_text=True)
    assert set(re.findall(r'data-lang-link="([^"]+)"', raw)) == {
        f"/m/test/listen?part=3&amp;lang={code}" for code in ("en", "ar", "ur")
    }
    raw = client.get("/m/test/night/1/listen").get_data(as_text=True)
    assert 'data-lang-link="/m/test/night/1/listen?lang=ar"' in raw


def test_the_page_without_a_mosque_leads_back_to_the_plan(client, session):
    night_one(session)
    raw = client.get("/listen?from=2:1&to=2:30").get_data(as_text=True)
    assert '<a class="top-back" href="/plan">' in raw
    tonight = client.get("/m/test/listen").get_data(as_text=True)
    assert '<a class="top-back" href="/m/test/tonight">' in tonight


def test_without_scripts_the_player_is_hidden_and_nothing_is_fetched():
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent / "app"
    page = (root / "templates" / "reader" / "listen.html").read_text(encoding="utf-8")
    assert '<div class="lp-player" data-player hidden>' in page
    script = (root / "static" / "js" / "listen.js").read_text(encoding="utf-8")
    assert "fetch(" not in script and "XMLHttpRequest" not in script
    assert "tp-listen-sounds" in script and "tp-listen-sounds" in page
    assert "prefers-reduced-motion" in script
    # The status line speaks only of an error or the end of the part, never of a word.
    said = set(re.findall(r"\bsay\(([^)]*)\)", script))
    assert said == {"text", "''", "strings.error", "data.next ? strings.end : strings.end_last"}
    styles = (root / "static" / "css" / "listen.css").read_text(encoding="utf-8")
    lit = re.search(r"\.lw\.is-lit[^{]*\{([^}]*)\}", styles).group(1)
    assert "background" in lit and "box-shadow" in lit  # a tint and a bar: not colour alone


# -- the strings ---------------------------------------------------------------------


def test_every_listen_line_is_in_three_languages_with_the_same_placeholders():
    from test_arabic_strings import placeholders

    english = listen_strings.STRINGS["en"]
    for language in ("ar", "ur"):
        assert list(listen_strings.STRINGS[language]) == list(english), language
        for key, value in listen_strings.STRINGS[language].items():
            assert value.strip(), (language, key)
            assert placeholders(value) == placeholders(english[key]), (language, key)
    assert all(key.startswith("listen_") for key in english)


def test_the_arabic_lines_keep_the_arabic_rules():
    from test_arabic_strings import ARABIC_INDIC_DIGITS, TASHKEEL, without_placeholders

    for key, value in listen_strings.STRINGS["ar"].items():
        text = without_placeholders(value)
        assert not re.search(r"[A-Za-z]", text), key  # names come in as placeholders
        assert not any(mark in text for mark in (",", ";", "?")), key
        assert not ARABIC_INDIC_DIGITS.search(value), key
        assert all(len(TASHKEEL.findall(word)) < 2 for word in value.split()), key
        assert re.search("[ء-ي]", value), key


# -- the real stored Quran ---------------------------------------------------------------


def test_the_real_verses_of_a_night_are_cut_into_their_words_and_nothing_is_lost(client, session):
    """Night 2 of the one-juz plan from the real QUL files: every verse whose QPC Hafs
    text cuts into the word data's words is shown word by word, with its words in
    order and nothing left out; the others are shown whole."""
    from helpers_quran import load_local_files

    load_local_files(session)
    h.add_chapters(session)
    meta = get_meta()
    start, end = "2:142", "2:252"
    whole, cut = [], 0
    for part in listen.cut_parts(start, end):
        page = listen.build_page(session, start, end, part.number, "en")
        assert [v.key for v in page.verses] == meta.keys(part.from_key, part.to_key)
        for verse in page.verses:
            row = session.get(Verse, verse.key)
            if verse.whole:
                whole.append(verse.key)
                assert verse.arabic == row.text_hafs and verse.hafs
                continue
            cut += 1
            assert len(verse.words) == words.word_count(verse.key)
            joined = " ".join([w.hafs for w in verse.words] + [verse.end_hafs])
            assert " ".join(joined.replace(NBSP, " ").split()) == " ".join(row.text_hafs.replace(NBSP, " ").split())
            if verse.has_indopak:
                joined = " ".join([w.indopak for w in verse.words] + [verse.end_indopak])
                assert " ".join(joined.replace(NBSP, " ").split()) == " ".join(row.text_indopak.replace(NBSP, " ").split())
            assert verse.end_hafs and any(c.isdigit() for c in verse.end_hafs)
    # The one verse of this night whose QPC Hafs text counts its words differently.
    assert whole == ["2:181"]
    assert cut == meta.count(start, end) - 1
    for language in ("en", "ar", "ur"):
        response = client.get(f"/listen?from={start}&to={end}&part=3&lang={language}")
        assert response.status_code == 200
