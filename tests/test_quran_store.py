"""The stored Quran: importing the QUL files, filling gaps from the API, cross-checking.

No network. Real text comes only from the real files (data/qul/) and from the
saved API answers (tests/fixtures/qf/). Where a test only needs *some* text
it writes obvious placeholders in square brackets into a temporary folder.
"""

from __future__ import annotations

import hashlib
import json
from datetime import timedelta

import pytest
from sqlalchemy import event, func, select

from app import db, quran_store
from app.config import reset_settings
from app.models import Chapter, Meta, Verse, VerseTranslation
from app.providers import reset_providers, set_providers
from app.quran_meta import get_meta
from app.sources import get_sources
from helpers_providers import fixture
from helpers_quran import (
    FIXTURE_KEYS,
    api_calls,
    fixture_provider,
    fixture_verses,
    load_fixture_verses,
    load_local_files,
)

QUL = quran_store.qul_dir()
SURAH_1 = [f"1:{n}" for n in range(1, 8)]


@pytest.fixture(autouse=True)
def _clean_providers():
    reset_providers()
    yield
    reset_providers()
    reset_settings()


def count(session, model) -> int:
    return session.scalar(select(func.count()).select_from(model))


def make_qul(folder, files: dict) -> None:
    """Write a small data/qul-like folder: ``{file name: (manifest fields, JSON data)}``."""
    folder.mkdir(exist_ok=True)
    entries = []
    for name, (fields, data) in files.items():
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        (folder / name).write_bytes(raw)
        entries.append({"file": name, "sha256": hashlib.sha256(raw).hexdigest(), **fields})
    (folder / "manifest.json").write_text(json.dumps({"files": entries}), encoding="utf-8")


def placeholder_files(keys=SURAH_1, label: str = "simple") -> dict:
    return {
        "simple.json": (
            {"kind": "script", "script": "imlaei_simple"},
            {k: {"id": i, "verse_key": k, "text": f"[{label} {k}]"} for i, k in enumerate(keys, 1)},
        ),
        "en.json": (
            {"kind": "translation", "language": "en", "qul_id": 901},
            {k: {"t": f"[english {k}]"} for k in keys},
        ),
    }


@pytest.fixture()
def small_qul(tmp_path, monkeypatch):
    """A temporary folder that stands in for data/qul/, holding placeholders for surah 1."""
    folder = tmp_path / "qul"
    make_qul(folder, placeholder_files())
    monkeypatch.setattr(quran_store, "qul_dir", lambda: folder)
    return folder


# -- the real files ---------------------------------------------------------------


def test_the_whole_quran_loads_from_the_files_exactly(session):
    meta = get_meta()
    written = load_local_files(session)
    assert written == 6236 + 2 * 6236
    assert count(session, Verse) == 6236 and count(session, VerseTranslation) == 12472

    simple = json.loads((QUL / "imlaei-simple.json").read_text(encoding="utf-8"))
    verses = list(session.scalars(select(Verse).order_by(Verse.idx)))
    assert [v.verse_key for v in verses] == [meta.key(i) for i in range(1, 6237)]
    assert [v.idx for v in verses] == list(range(1, 6237))
    for verse in verses:
        assert verse.text_simple == simple[verse.verse_key]["text"]
        assert (verse.chapter, verse.number) == meta.parse(verse.verse_key)
        assert verse.quarter == meta.quarter_of(verse.verse_key)
        # Not in the files: these wait for the API (or for more files).
        assert verse.text_uthmani == "" and verse.words is None and verse.audio_url is None
        assert verse.display_text == verse.text_simple
    assert verses[0].quarter == 1 and verses[-1].quarter == 240
    assert count(session, Chapter) == 0  # no surah-names file yet

    # Both named translations, byte for byte, under the ids data/sources.json names.
    sources = get_sources()
    for language in ("en", "ur"):
        named = sources.translations[language]
        in_file = json.loads((QUL / named.file).read_text(encoding="utf-8"))
        stored = quran_store.get_translations(session, [v.verse_key for v in verses], named.id)
        assert len(stored) == 6236
        for key, record in in_file.items():
            assert stored[key].encode("utf-8") == record["t"].encode("utf-8")
    english = quran_store.get_translations(session, [v.verse_key for v in verses], sources.translations["en"].id)
    assert sum("[[" in text for text in english.values()) > 1000  # the translator's footnotes are kept inline
    assert set(quran_store.get_translations(session, ["2:255", "1:1", "1:1"], 193)) == {"2:255", "1:1"}


def test_loading_twice_changes_nothing_and_costs_one_query(session):
    load_local_files(session)
    session.commit()
    before = [(v.verse_key, v.text_simple, v.quarter) for v in session.scalars(select(Verse).order_by(Verse.idx))]
    session.expunge_all()

    statements = []

    def record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    engine = db.get_engine()
    event.listen(engine, "before_cursor_execute", record)
    try:
        assert quran_store.load_local(session) == 0
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert len(statements) == 1 and "meta" in statements[0].lower()

    assert quran_store.load_local(session, force=True) == 0  # read again: every row already matches
    after = [(v.verse_key, v.text_simple, v.quarter) for v in session.scalars(select(Verse).order_by(Verse.idx))]
    assert after == before and count(session, VerseTranslation) == 12472


def test_the_manifest_matches_the_files_on_disk():
    local = quran_store.read_local()
    assert local.notes == []
    assert set(local.loaded) == {e["file"] for e in quran_store.read_manifest()}
    assert len(local.scripts["text_simple"]) == 6236 and len(local.quarters) == 6236
    assert set(local.translations) == {183, 193}
    assert len(local.word_meanings) == 83665 and local.word_texts == {} and local.chapters == {}


# -- a small folder of placeholders ---------------------------------------------------


def test_a_small_folder_imports_and_is_remembered(session, small_qul):
    assert quran_store.load_local(session) == 14
    assert [v.text_simple for v in quran_store.get_verses(session, "1:1", "1:7")] == [f"[simple {k}]" for k in SURAH_1]
    assert quran_store.get_translations(session, SURAH_1, 901) == {k: f"[english {k}]" for k in SURAH_1}
    assert quran_store.get_translations(session, SURAH_1, 902) == {}
    record = session.get(Meta, quran_store.LOCAL_META_KEY).value
    assert set(record["files"]) == {"simple.json", "en.json"}
    assert quran_store.load_local(session) == 0


def test_a_changed_file_replaces_what_is_stored_but_an_empty_value_never_does(session, small_qul):
    quran_store.load_local(session)
    verse = session.get(Verse, "1:2")
    verse.audio_url = "https://audio.example.test/1-2.mp3"  # as the API would have filled it
    verse.words = [{"position": 1, "text": "[w]", "char_type": "word", "translation": "", "transliteration": ""}]
    session.commit()

    files = placeholder_files(label="corrected")
    files["simple.json"][1]["1:3"]["text"] = ""  # an empty entry in the new file
    files["en.json"][1]["1:3"]["t"] = "  "
    make_qul(small_qul, files)

    assert quran_store.load_local(session) == 6  # six verses changed; the translation did not
    texts = {v.verse_key: v.text_simple for v in quran_store.get_verses(session, "1:1", "1:7")}
    assert texts["1:1"] == "[corrected 1:1]" and texts["1:3"] == "[simple 1:3]"
    assert quran_store.get_translations(session, ["1:3"], 901) == {"1:3": "[english 1:3]"}
    verse = session.get(Verse, "1:2")
    assert verse.audio_url == "https://audio.example.test/1-2.mp3" and verse.words[0]["text"] == "[w]"


def test_a_file_that_is_not_the_one_in_the_manifest_is_left_out(session, small_qul):
    (small_qul / "en.json").write_text(json.dumps({"1:1": {"t": "[edited by hand]"}}), encoding="utf-8")
    assert quran_store.load_local(session) == 7  # the verses only
    assert count(session, VerseTranslation) == 0
    assert set(session.get(Meta, quran_store.LOCAL_META_KEY).value["files"]) == {"simple.json"}
    local = quran_store.read_local()
    assert any("en.json was left out" in note and "sha256" in note for note in local.notes)
    # Not recorded as loaded, so the next start tries again (and loads it once it is right).
    make_qul(small_qul, placeholder_files())
    assert quran_store.load_local(session) == 7
    assert count(session, VerseTranslation) == 7


def test_no_manifest_means_nothing_to_load(session, tmp_path, monkeypatch):
    monkeypatch.setattr(quran_store, "qul_dir", lambda: tmp_path / "missing")
    assert quran_store.load_local(session) == 0 and count(session, Verse) == 0
    assert quran_store.local_word_meanings() == {}


def test_an_unknown_script_is_skipped_not_guessed(session, tmp_path, monkeypatch):
    folder = tmp_path / "qul"
    files = placeholder_files()
    files["glyphs.json"] = ({"kind": "script", "script": "qpc_v2"}, {k: {"verse_key": k, "text": "[glyph codes]"} for k in SURAH_1})
    files["other.json"] = ({"kind": "mushaf_layout"}, {"1": {}})
    make_qul(folder, files)
    monkeypatch.setattr(quran_store, "qul_dir", lambda: folder)
    quran_store.load_local(session)
    assert all(v.text_uthmani == "" for v in quran_store.get_verses(session, "1:1", "1:7"))
    notes = quran_store.read_local().notes
    assert any("glyphs.json was left out" in note and "column" in note for note in notes)
    assert any("other.json" in note and "not used" in note for note in notes)


def test_later_files_fill_uthmani_text_words_and_surah_names(session, tmp_path, monkeypatch):
    """The files Qasim may add later, in the shapes QUL's docs describe (placeholders here)."""
    folder = tmp_path / "qul"
    make_qul(folder, placeholder_files())
    monkeypatch.setattr(quran_store, "qul_dir", lambda: folder)
    quran_store.load_local(session)
    # The API filled 1:1 first: its transliteration is kept, word text and meaning come from the files.
    session.get(Verse, "1:1").words = [
        {"position": 1, "text": "[api w1]", "char_type": "word", "translation": "[api]", "transliteration": "[sound 1]"},
        {"position": 2, "text": "[api w2]", "char_type": "word", "translation": "[api]", "transliteration": "[sound 2]"},
        {"position": 3, "text": "[api end]", "char_type": "end", "translation": "", "transliteration": ""},
    ]
    session.commit()

    files = placeholder_files()
    files["uthmani.json"] = (
        {"kind": "script", "script": "qpc-hafs"},
        {k: {"verse_key": k, "text": f"[uthmani {k}]"} for k in SURAH_1},
    )
    files["words.json"] = (
        {"kind": "word_script"},
        {
            "1:1:1": {"id": 1, "surah": "1", "ayah": "1", "word": "1", "location": "1:1:1", "text": "[w1]"},
            "1:1:2": {"id": 2, "location": "1:1:2", "text": "[w2]"},
            "1:1:3": {"id": 3, "location": "1:1:3", "text": "١"},
            "1:2": {"verse_key": "1:2", "words": [{"position": 2, "text": "[b]", "location": "1:2:2"}, {"position": 1, "text": "[a]"}]},
        },
    )
    files["meanings.json"] = (
        {"kind": "word_translation", "language": "en"},
        {"1:1:1": "[meaning 1]", "1:1:2": "[meaning 2]", "1:1:3": "(1)", "1:2:1": "[meaning a]"},
    )
    files["surahs.json"] = (
        {"kind": "surah_names"},
        {"1": {"id": 1, "name": "[Surah One]", "name_simple": "[Surah-One]", "name_arabic": "[surah name]", "revelation_place": "Makkah", "verses_count": 7}},
    )
    make_qul(folder, files)
    assert quran_store.load_local(session) == 7 + 1  # seven verses updated, one surah made

    verses = {v.verse_key: v for v in quran_store.get_verses(session, "1:1", "1:7")}
    assert verses["1:4"].text_uthmani == "[uthmani 1:4]" and verses["1:4"].display_text == "[uthmani 1:4]"
    assert verses["1:4"].text_simple == "[simple 1:4]" and verses["1:4"].words is None
    assert verses["1:1"].words == [
        {"position": 1, "text": "[w1]", "char_type": "word", "translation": "[meaning 1]", "transliteration": "[sound 1]"},
        {"position": 2, "text": "[w2]", "char_type": "word", "translation": "[meaning 2]", "transliteration": "[sound 2]"},
        {"position": 3, "text": "١", "char_type": "end", "translation": "(1)", "transliteration": ""},
    ]
    assert [(w["position"], w["text"], w["translation"]) for w in verses["1:2"].words] == [
        (1, "[a]", "[meaning a]"), (2, "[b]", ""),
    ]
    chapter = quran_store.get_chapters(session)[1]
    assert (chapter.name_arabic, chapter.name_simple, chapter.revelation_place, chapter.verses_count) == (
        "[surah name]", "[Surah-One]", "makkah", 7,
    )
    assert quran_store.load_local(session, force=True) == 0


# -- filling gaps from the API ----------------------------------------------------------


def test_ensure_range_without_credentials_returns_what_is_stored(session, small_qul, monkeypatch):
    monkeypatch.setenv("QF_CLIENT_ID", "")
    monkeypatch.setenv("QF_CLIENT_SECRET", "")
    reset_settings()
    # The tables are empty: ensure_range imports the files itself.
    verses = quran_store.ensure_range(session, "1:1", "1:7")
    assert [v.verse_key for v in verses] == SURAH_1
    assert all(v.text_simple and v.words is None and v.audio_url is None for v in verses)
    assert session.get(Meta, quran_store.API_META_KEY) is None


def test_ensure_range_survives_an_api_that_cannot_be_reached(session, small_qul):
    # Real credentials may sit in this machine's environment: while tests run
    # the real client sends nothing, which looks like an unreachable API.
    verses = quran_store.ensure_range(session, "1:1", "1:7")
    assert [v.verse_key for v in verses] == SURAH_1
    assert session.get(Meta, quran_store.API_META_KEY) is None  # nothing learned, so it asks again later

    class Broken:
        name, supports_words, supports_audio, env = "broken", True, True, "prelive"

        def get_verses(self, *args):
            raise RuntimeError("boom")

        def get_chapters(self, *args):
            raise RuntimeError("boom")

    set_providers(quran=Broken())
    assert len(quran_store.ensure_range(session, "1:1", "1:7")) == 7
    assert session.get(Meta, quran_store.API_META_KEY) is None


def test_ensure_range_fills_blanks_from_the_api_once(session):
    load_local_files(session)
    session.commit()
    provider = fixture_provider()
    set_providers(quran=provider)

    verses = quran_store.ensure_range(session, "1:1", "1:7")
    from_api = {v.verse_key: v for v in fixture_verses()}
    meanings = quran_store.local_word_meanings()
    for verse in verses:
        api = from_api[verse.verse_key]
        assert verse.text_uthmani == api.text_uthmani and verse.audio_url == api.audio_url
        assert verse.text_simple == api.text_simple  # the file and the API agree here
        assert [w["text"] for w in verse.words] == [w.text for w in api.words]
        assert [w["char_type"] for w in verse.words] == [w.char_type for w in api.words]
        assert [w["transliteration"] for w in verse.words] == [w.transliteration for w in api.words]
        # Meanings are the QUL file's, matched by position.
        assert [w["translation"] for w in verse.words] == [
            meanings[f"{verse.verse_key}:{w.position}"] for w in api.words
        ]
        assert verse.words[-1]["char_type"] == "end"
    chapters = quran_store.get_chapters(session, [1, 2])
    english = fixture("qf/chapters_en.json")["chapters"][0]
    assert set(chapters) == {1, 2}  # every surah the API answered with is kept
    assert chapters[1].name_arabic == english["name_arabic"] and set(chapters[1].meanings) == {"en", "ur"}

    assert session.get(Meta, quran_store.API_META_KEY) is None  # nothing was lacking, nothing to remember

    # Everything is there now: a second call asks the API for nothing.
    asked = len(api_calls(provider))
    assert asked >= 1
    quran_store.ensure_range(session, "1:1", "1:7")
    assert len(api_calls(provider)) == asked


def test_api_values_only_fill_blanks(session):
    load_local_files(session)
    verse = session.get(Verse, "1:1")
    verse.text_uthmani, verse.audio_url = "[already stored]", "https://audio.example.test/kept.mp3"
    session.add(Chapter(number=1, name_arabic="[kept name]", name_simple="", meanings={"en": "[kept]"}, verses_count=7))
    session.commit()
    set_providers(quran=fixture_provider())
    first = quran_store.ensure_range(session, "1:1", "1:2")[0]
    assert first.text_uthmani == "[already stored]" and first.audio_url == "https://audio.example.test/kept.mp3"
    assert first.words  # the blank was filled
    chapter = quran_store.get_chapters(session, [1])[1]
    assert chapter.name_arabic == "[kept name]" and chapter.meanings["en"] == "[kept]"
    assert chapter.name_simple == "Al-Fatihah" and chapter.meanings["ur"]


def test_verses_the_api_lacks_are_asked_for_once_a_day(session, monkeypatch):
    load_local_files(session)
    session.commit()
    provider = fixture_provider()  # like pre-live: nothing beyond surah 2
    set_providers(quran=provider)

    def range_calls():
        return [c for c in api_calls(provider) if c["url"].endswith("/verses/by_range")]

    verses = quran_store.ensure_range(session, "3:1", "3:5")
    assert [v.verse_key for v in verses] == [f"3:{n}" for n in range(1, 6)]
    assert all(v.text_simple and not v.text_uthmani and v.words is None for v in verses)
    assert len(range_calls()) == 1
    session.commit()
    memory = session.get(Meta, quran_store.API_META_KEY).value["prelive"]
    meta = get_meta()
    assert [span[:2] for span in memory["verses"]] == [[meta.index("3:1"), meta.index("3:5")]]
    assert set(memory["chapters"]) == {"3"}

    calls = len(api_calls(provider))
    quran_store.ensure_range(session, "3:1", "3:5")
    quran_store.ensure_range(session, "3:2", "3:4")
    assert len(api_calls(provider)) == calls  # remembered: no call at all

    # A wider range asks only for the part not asked before.
    quran_store.ensure_range(session, "3:4", "3:8")
    assert range_calls()[-1]["params"]["from"] == "3:6" and range_calls()[-1]["params"]["to"] == "3:8"

    # A day later it asks again.
    later = quran_store._now() + timedelta(hours=25)
    monkeypatch.setattr(quran_store, "_now", lambda: later)
    before = len(range_calls())
    quran_store.ensure_range(session, "3:1", "3:5")
    assert len(range_calls()) == before + 1


def test_a_range_across_the_edge_of_what_the_api_holds(session):
    load_local_files(session)
    provider = fixture_provider()
    set_providers(quran=provider)
    verses = quran_store.ensure_range(session, "2:3", "2:8")
    assert [bool(v.words) for v in verses] == [True, True, True, False, False, False]
    assert [bool(v.audio_url) for v in verses] == [True, True, True, False, False, False]
    assert all(v.text_simple for v in verses)


def test_with_no_files_the_api_alone_can_make_the_rows(session, tmp_path, monkeypatch):
    monkeypatch.setattr(quran_store, "qul_dir", lambda: tmp_path / "missing")
    set_providers(quran=fixture_provider())
    verses = quran_store.ensure_range(session, "1:1", "1:7")
    from_api = {v.verse_key: v for v in fixture_verses()}
    assert [v.verse_key for v in verses] == SURAH_1
    assert [v.idx for v in verses] == list(range(1, 8))
    for verse in verses:
        api = from_api[verse.verse_key]
        assert (verse.text_simple, verse.text_uthmani, verse.quarter) == (api.text_simple, api.text_uthmani, 1)
        # No QUL meanings file here, so each word keeps the API's own meaning.
        assert [w["translation"] for w in verse.words] == [w.translation for w in api.words]


def test_word_meanings_never_slide_when_the_counts_differ(session, monkeypatch):
    api = {v.verse_key: v for v in fixture_verses()}["1:1"]
    short = {f"1:1:{w.position}": "[file meaning]" for w in api.words[:-1]}  # one entry too few
    monkeypatch.setattr(quran_store, "local_word_meanings", lambda directory=None: short)
    quran_store.store_api_verses(session, [api])
    assert [w["translation"] for w in session.get(Verse, "1:1").words] == [w.translation for w in api.words]


def test_api_words_without_arabic_text_are_not_stored(session):
    from app.providers.quran import verse_from_json

    glyphs = verse_from_json(fixture("qf/verse_by_key_2-255.json")["verse"])  # word text is glyph codes
    assert quran_store.store_api_verses(session, [glyphs]) == 1
    verse = session.get(Verse, "2:255")
    assert verse.words is None and verse.text_uthmani == glyphs.text_uthmani


def test_the_fixture_helper_gives_a_small_complete_store(session):
    keys = load_fixture_verses(session)
    assert keys == list(FIXTURE_KEYS) and count(session, Verse) == 13
    kursi = session.get(Verse, "2:255")
    assert kursi.text_uthmani and kursi.text_simple and kursi.audio_url.startswith("https://") and kursi.quarter == 17
    assert len(kursi.words) == 51
    sources = get_sources()
    for language in ("en", "ur"):
        texts = quran_store.get_translations(session, keys, sources.translations[language].id)
        assert set(texts) == set(keys) and all(texts.values())
    assert set(quran_store.get_chapters(session)) == {1, 2}
    assert quran_store.get_chapters(session, []) == {}
    with pytest.raises(ValueError):
        quran_store.get_verses(session, "2:5", "2:1")


# -- cross-check -----------------------------------------------------------------------


def test_the_files_and_the_saved_api_answers_agree(session):
    load_local_files(session)
    set_providers(quran=fixture_provider())
    assert quran_store.cross_check(session, "1:1", "1:7") == []
    report = quran_store.cross_check_report(session, "2:1", "2:10")
    assert report.compared == 5 and report.differences == []
    assert report.notes == ["Not compared: the API returned nothing for 2:6 to 2:10 (5 verses)."]
    assert quran_store.cross_check(session, "2:1", "2:10") == report.notes  # never an empty "all agree"


def test_cross_check_reports_each_difference(session, small_qul):
    quran_store.load_local(session)
    session.get(Verse, "1:2").quarter = 5
    session.get(Verse, "1:3").text_uthmani = "[not the API's]"
    session.delete(session.get(Verse, "1:7"))
    session.commit()
    set_providers(quran=fixture_provider())
    report = quran_store.cross_check_report(session, "1:1", "1:7")
    assert report.compared == 6 and report.notes == []
    lines = "\n".join(report.differences)
    for key in SURAH_1[:6]:
        assert f"{key}: the simple Arabic text differs: stored «[simple {key}]»" in lines
    assert "1:2: stored in quarter 5, the API says quarter 1." in lines
    assert "1:3: the Uthmani text differs" in lines
    assert "1:7: the API has this verse but it is not stored." in lines


def test_cross_check_says_so_when_nothing_could_be_compared(session, small_qul, monkeypatch):
    monkeypatch.setenv("QF_CLIENT_ID", "")
    monkeypatch.setenv("QF_CLIENT_SECRET", "")
    reset_settings()
    quran_store.load_local(session)
    lines = quran_store.cross_check(session, "1:1", "1:7")
    assert len(lines) == 1 and lines[0].startswith("Nothing was compared:") and "QF_CLIENT_ID" in lines[0]
