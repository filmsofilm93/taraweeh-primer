"""The Quran's two scripts (Qasim, 12 Dec 2026): Uthmani (QPC Hafs) first, IndoPak a tap away.

No scripture is typed here. The real QUL files are compared with what is
stored; every other verse text is a placeholder in square brackets, and a
verse's number is written in Arabic-Indic digits, which are not scripture.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from sqlalchemy import select

import helpers_reader as h
from app import i18n, quran_store, viewmodel
from app.models import Verse
from app.viewmodel import build_night
from helpers_quran import load_local_files
from test_quran_store import make_qul, placeholder_files, SURAH_1

QUL = quran_store.qul_dir()
NBSP = " "


def _manifest_entry(script: str) -> dict:
    return next(e for e in quran_store.read_manifest() if e.get("script") == script)


# -- importing the files -------------------------------------------------------------


def test_both_scripts_load_from_the_real_files_exactly_and_leave_the_uthmani_alone(session):
    load_local_files(session)
    hafs = json.loads((QUL / _manifest_entry("qpc_hafs")["file"]).read_text(encoding="utf-8"))
    indopak = json.loads((QUL / _manifest_entry("indopak")["file"]).read_text(encoding="utf-8"))
    verses = list(session.scalars(select(Verse)))
    assert len(verses) == 6236
    for verse in verses:
        assert verse.text_hafs == hafs[verse.verse_key]["text"]
        assert verse.text_indopak == indopak[verse.verse_key]["text"]
        assert verse.indopak_words is None  # the IndoPak file is ayah by ayah
        # Shown only: the pipeline's text is untouched.
        assert verse.text_uthmani == "" and verse.display_text == verse.text_simple


def test_the_manifest_names_each_script_and_its_font():
    for script, font in (("qpc_hafs", "kfgqpc-hafs-uthmanic-v22.woff2"), ("indopak", "digitalkhatt-indopak.woff2")):
        entry = _manifest_entry(script)
        assert font in entry["font"] and (Path("app/static/fonts") / font).is_file()
        assert "Not confirmed" in entry["licence"]
    assert quran_store.script_columns() >= {"text_simple", "text_hafs", "text_indopak"}
    # QPC Hafs is shown, never sent to the pipeline as the Uthmani text.
    assert quran_store.SCRIPT_COLUMNS["qpc_hafs"] == "text_hafs"


def test_a_script_given_word_by_word_is_joined_without_the_verse_number(session, tmp_path, monkeypatch):
    folder = tmp_path / "qul"
    files = placeholder_files()
    files["words.json"] = (
        {"kind": "script", "script": "indopak", "by": "word"},
        {
            "1:1:2": {"surah": "1", "ayah": "1", "word": "2", "location": "1:1:2", "text": "[b ۖ]"},
            "1:1:1": {"surah": "1", "ayah": "1", "word": "1", "location": "1:1:1", "text": "[a]"},
            "1:1:3": {"surah": "1", "ayah": "1", "word": "3", "location": "1:1:3", "text": "١"},
            "1:2:1": {"location": "1:2:1", "text": "[c]"},
            "9:999:1": {"location": "9:999:1", "text": "[no such verse]"},
        },
    )
    files["hafs.json"] = (
        {"kind": "script", "script": "qpc-hafs"},
        {k: {"verse_key": k, "text": f"[hafs {k}]{NBSP}١"} for k in SURAH_1},
    )
    make_qul(folder, files)
    monkeypatch.setattr(quran_store, "qul_dir", lambda: folder)
    quran_store.load_local(session)

    first, second, third = (session.get(Verse, k) for k in ("1:1", "1:2", "1:3"))
    assert first.text_indopak == "[a] [b ۖ]" and first.indopak_words == ["[a]", "[b ۖ]"]
    assert second.text_indopak == "[c]" and third.text_indopak is None
    assert first.text_hafs == f"[hafs 1:1]{NBSP}١" and first.text_uthmani == ""
    assert quran_store.script_columns(folder) == {"text_simple", "text_hafs", "text_indopak"}


# -- marking the word of the night by its place ------------------------------------------

WORDS = [
    {"position": 1, "char_type": "word"},
    {"position": 2, "char_type": "word"},
    {"position": 3, "char_type": "word"},
    {"position": 4, "char_type": "end"},
]


def test_a_word_is_marked_by_its_place_and_the_verse_number_stays_outside_the_mark():
    mark = viewmodel._mark_at
    assert mark(f"[a] [b] [c]{NBSP}٣", WORDS, 2) == (("[a]", False), ("[b]", True), (f"[c]{NBSP}٣", False))
    assert mark(f"[a] [b] [c]{NBSP}٣", WORDS, 3) == (("[a] [b]", False), ("[c]", True), (f"{NBSP}٣", False))
    # A pause sign or a number standing alone stays with the word before it.
    assert mark("[a] ۚ [b] [c] ٣", WORDS, 1) == (("[a]", True), (" ۚ [b] [c] ٣", False))
    assert mark("[a] [b] [c] ۝٣", WORDS, 3) == (("[a] [b]", False), ("[c]", True), (" ۝٣", False))
    # The script's own words, when stored.
    assert mark("[a] [b x] [c]", WORDS, 2, ["[a]", "[b x]", "[c]"]) == (
        ("[a]", False), ("[b x]", True), ("[c]", False),
    )
    # A script with another count of words is shown whole, unmarked.
    assert mark("[a] [b]", WORDS, 2) == (("[a] [b]", False),)
    assert mark("[a] [b] [c]", WORDS, 4) == (("[a] [b] [c]", False),)


def _with_scripts(session, keys):
    for key in keys:
        verse = session.get(Verse, key)
        tokens = verse.text_uthmani.split(" ")
        verse.text_hafs = " ".join(t.replace("[w", "[h") for t in tokens) + f"{NBSP}٣"
        verse.text_indopak = " ".join(t.replace("[w", "[i") for t in tokens) + " ۝٣"
    session.commit()


def test_a_night_shows_the_hafs_text_first_and_keeps_the_indopak_beside_it(session):
    mosque = h.make_mosque(session)
    h.seed_night_one(session)
    view = build_night(session, mosque, h.make_schedule(mosque), None, "en")
    before = view.listen_for[0]
    assert before.arabic == "[w1-1:5] [w2-1:5] [w3-1:5]" and not before.hafs and before.indopak == ""

    _with_scripts(session, h.LISTEN_KEYS + ("2:2",))
    view = build_night(session, mosque, h.make_schedule(mosque), None, "en")
    verse = view.listen_for[0]
    assert verse.hafs and verse.arabic == f"[h1-1:5] [h2-1:5] [h3-1:5]{NBSP}٣"
    assert verse.indopak == "[i1-1:5] [i2-1:5] [i3-1:5] ۝٣"
    word = view.word
    assert word.hafs and word.verse_parts == (("[h1-2:2]", False), ("[h2-2:2]", True), (f"[h3-2:2]{NBSP}٣", False))
    assert word.indopak_parts == (("[i1-2:2]", False), ("[i2-2:2]", True), ("[i3-2:2] ۝٣", False))


def test_the_print_sheet_plans_for_the_longer_script():
    ref = viewmodel.VerseRef("1:1", 1, 1, "", "en")
    short = viewmodel.VerseView(ref=ref, arabic="[a]", hafs=True)
    assert viewmodel._quran_lines(short) == 1
    long_indopak = viewmodel.VerseView(ref=ref, arabic="[a]", hafs=True, indopak="[" + "x" * 200 + "]")
    assert viewmodel._quran_lines(long_indopak) == -(-202 // viewmodel._INDOPAK_CHARS)


# -- the pages ---------------------------------------------------------------------------


def _paragraphs(html: str, cls: str) -> list[str]:
    return re.findall(rf'<p class="{cls}[^"]*"[^>]*>', html)


def test_pages_carry_both_scripts_and_the_menu_offers_the_choice(client, session):
    mosque = h.make_mosque(session)
    h.seed_night_one(session, languages=("en", "ur", "ar"))
    _with_scripts(session, h.LISTEN_KEYS + ("2:2",))
    for language in i18n.LANGUAGES:
        html = client.get(f"/m/{mosque.slug}/tonight?lang={language}").get_data(as_text=True)
        first = [p for p in _paragraphs(html, "quran") if "q-has-alt" in p]
        second = [p for p in _paragraphs(html, "quran") if "q-indopak" in p]
        assert first and len(first) == len(second), language
        assert all("q-hafs" in p and "hidden" not in p for p in first)
        assert all(p.endswith(" hidden>") and 'translate="no"' in p and 'dir="rtl"' in p for p in second)
        assert "[i2-2:2]" in html and "<mark>[h2-2:2]</mark>" in html and "<mark>[i2-2:2]</mark>" in html
        # The menu's choice, in the page's own language, and the first script of the page.
        assert 'data-quran-script="uthmani" aria-pressed="true"' in html
        assert 'data-quran-script="indopak" aria-pressed="false"' in html
        assert i18n.t(language, "script_indopak") in html and i18n.t(language, "script_menu") in html
        assert "localStorage.getItem('tp-script') === 'indopak'" in html.split("</head>")[0]


def test_print_and_prep_sheets_carry_both_scripts(client, session):
    mosque = h.make_mosque(session)
    h.seed_night_one(session)
    _with_scripts(session, h.LISTEN_KEYS + ("2:2",))
    printed = client.get(f"/m/{mosque.slug}/tonight/print").get_data(as_text=True)
    assert _paragraphs(printed, "p-quran q-indopak") and "[i1-1:5]" in printed


def test_the_script_rules_and_fonts_are_in_the_stylesheets():
    tokens = Path("app/static/css/tokens.css").read_text(encoding="utf-8")
    fonts = Path("app/static/css/fonts.css").read_text(encoding="utf-8")
    assert '.q-hafs { --font-quran: var(--font-quran-hafs); }' in tokens
    assert 'html[data-script="indopak"] .q-has-alt { display: none; }' in tokens
    assert 'html[data-script="indopak"] .q-indopak[hidden] { display: block; }' in tokens
    assert "kfgqpc-hafs-uthmanic-v22.woff2" in fonts and "digitalkhatt-indopak.woff2" in fonts
    for licence in ("kfgqpc-hafs-uthmanic-LICENCE.txt", "digitalkhatt-indopak-OFL.txt"):
        assert (Path("app/static/fonts/licences") / licence).is_file()
    script = Path("app/static/js/story.js").read_text(encoding="utf-8")
    assert "localStorage.setItem('tp-script', choice)" in script


def test_every_language_names_the_scripts():
    for language in i18n.LANGUAGES:
        for key in ("script_menu", "script_uthmani", "script_indopak"):
            assert i18n.has_text(language, key), (language, key)
