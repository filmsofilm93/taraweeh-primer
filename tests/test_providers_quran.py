"""The Quran Foundation client: token flow, paging, and mapping of saved answers.

The verse answers come from tests/fixtures/qf/: real API answers saved to files.
"""

from __future__ import annotations

import copy

import pytest

from app.providers.http import DiskCache, HttpClient
from app.providers.quran import (
    AUDIO_BASE_URL,
    SCOPES,
    QuranApiError,
    QuranFoundationProvider,
    absolute_audio_url,
    strip_markup,
    verse_from_json,
)
from app.providers.types import QuranProvider
from helpers_providers import FakeResponse, FakeSession, Sleeps, fixture

CLIENT_ID = "test-client-id"
SECRET = "test-client-secret-never-real"
AUTH = "https://prelive-oauth2.quran.foundation/oauth2/token"
API = "https://apis-prelive.quran.foundation/content/api/v4"

SURAH_1 = fixture("qf/verses_by_range_1-1_1-7.json")
BAQARAH_START = fixture("qf/verses_by_range_2-1_2-5.json")
KURSI = fixture("qf/verses_by_range_2-255_2-255.json")


def token(value: str = "token-one", expires_in: int = 3600) -> dict:
    return {"access_token": value, "expires_in": expires_in, "token_type": "bearer", "scope": SCOPES}


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def make(tmp_path, answers, *, env: str = "prelive", cached: bool = False):
    session = FakeSession(answers)
    cache = DiskCache(tmp_path / "cache", enabled=cached)
    http = HttpClient(namespace=f"qf-{env}", cache=cache, session=session, sleep=Sleeps(), secrets=(SECRET,))
    clock = Clock()
    provider = QuranFoundationProvider(
        client_id=CLIENT_ID, client_secret=SECRET, env=env, http=http, recitation_id=7, clock=clock
    )
    return provider, session, clock


def by_url(routes: dict):
    """Answer by URL; a list value is used up one call at a time."""

    def answer(call):
        value = routes[call["url"]]
        if callable(value):
            return value(call)
        if isinstance(value, list):
            return value.pop(0)
        return value

    return answer


# -- token flow ---------------------------------------------------------------


def test_token_is_asked_for_with_basic_auth_and_granular_scopes(tmp_path):
    provider, session, _ = make(tmp_path, by_url({AUTH: token(), f"{API}/chapters": {"chapters": []}}))
    provider.get_chapters(("en",))
    ask, call = session.calls
    assert ask["method"] == "POST" and ask["url"] == AUTH
    assert ask["auth"] == (CLIENT_ID, SECRET)
    assert ask["data"] == {"grant_type": "client_credentials", "scope": SCOPES}
    assert "content.quran.read" in SCOPES and "content " not in SCOPES + " "
    assert call["headers"]["x-auth-token"] == "token-one"
    assert call["headers"]["x-client-id"] == CLIENT_ID


def test_token_is_reused_until_shortly_before_it_expires(tmp_path):
    routes = {AUTH: [token("token-one", 3600), token("token-two", 3600)], f"{API}/chapters": {"chapters": []}}
    provider, session, clock = make(tmp_path, by_url(routes))
    provider.get_chapters(("en",))
    clock.now += 3000
    provider.get_chapters(("ur",))
    assert [c["url"] for c in session.calls].count(AUTH) == 1  # still the first token
    clock.now += 560  # 40 seconds before the hour: inside the safety margin
    provider.get_chapters(("en",))
    assert [c["url"] for c in session.calls].count(AUTH) == 2
    assert session.calls[-1]["headers"]["x-auth-token"] == "token-two"


def test_a_401_fetches_one_new_token_and_retries_once(tmp_path):
    routes = {
        AUTH: [token("token-one"), token("token-two")],
        f"{API}/chapters": [FakeResponse(401, {"message": "expired"}), {"chapters": []}],
    }
    provider, session, _ = make(tmp_path, by_url(routes))
    assert provider.get_chapters(("en",)) == []
    assert [c["url"] for c in session.calls] == [AUTH, f"{API}/chapters", AUTH, f"{API}/chapters"]
    assert session.calls[-1]["headers"]["x-auth-token"] == "token-two"


def test_a_second_401_is_an_error_not_a_loop(tmp_path):
    routes = {
        AUTH: [token("token-one"), token("token-two")],
        f"{API}/chapters": lambda call: FakeResponse(401, {"message": "no"}),
    }
    provider, session, _ = make(tmp_path, by_url(routes))
    with pytest.raises(QuranApiError) as caught:
        provider.get_chapters(("en",))
    assert caught.value.status == 401
    assert len(session.calls) == 4


def test_bad_credentials_give_a_clear_error_without_the_secret(tmp_path):
    refused = FakeResponse(401, {"error": "invalid_client", "error_description": f"bad secret {SECRET}"})
    provider, _, _ = make(tmp_path, by_url({AUTH: lambda call: refused}))
    with pytest.raises(QuranApiError) as caught:
        provider.get_chapters(("en",))
    assert "QF_CLIENT_SECRET" in str(caught.value)
    assert SECRET not in str(caught.value) and SECRET not in repr(provider)


def test_older_credentials_fall_back_to_the_content_scope(tmp_path):
    routes = {
        AUTH: [FakeResponse(400, {"error": "invalid_scope"}), token()],
        f"{API}/chapters": {"chapters": []},
    }
    provider, session, _ = make(tmp_path, by_url(routes))
    provider.get_chapters(("en",))
    assert session.calls[1]["data"]["scope"] == "content"


def test_hosts_follow_the_environment(tmp_path):
    provider, _, _ = make(tmp_path, [], env="production")
    assert provider.auth_url == "https://oauth2.quran.foundation"
    assert provider.api_url == "https://apis.quran.foundation"
    with pytest.raises(ValueError):
        QuranFoundationProvider(client_id="a", client_secret="b", env="staging")


def test_the_token_is_never_written_to_the_cache(tmp_path):
    routes = {AUTH: token("token-that-must-stay-in-memory"), f"{API}/chapters": fixture("qf/chapters_en.json")}
    provider, _, _ = make(tmp_path, by_url(routes), cached=True)
    provider.get_chapters(("en",))
    files = list((tmp_path / "cache").rglob("*.json"))
    assert len(files) == 1  # the chapters answer only
    text = files[0].read_text(encoding="utf-8")
    assert "token-that-must-stay-in-memory" not in text and SECRET not in text


# -- verses ---------------------------------------------------------------------


def test_a_saved_verse_answer_maps_to_verse_data(tmp_path):
    provider, session, _ = make(tmp_path, by_url({AUTH: token(), f"{API}/verses/by_range": SURAH_1}))
    verses = provider.get_verses("1:1", "1:7", [])

    sent = session.calls[1]["params"]
    assert sent["from"] == "1:1" and sent["to"] == "1:7"
    assert sent["words"] == "true" and sent["audio"] == 7 and sent["per_page"] == 50
    assert sent["fields"] == "text_uthmani,text_imlaei_simple" and sent["word_fields"] == "text_uthmani"
    assert "translations" not in sent

    assert [v.verse_key for v in verses] == [f"1:{n}" for n in range(1, 8)]
    first, raw = verses[0], SURAH_1["verses"][0]
    assert (first.chapter, first.number) == (1, 1)
    assert first.text_uthmani == raw["text_uthmani"]  # exactly as the API sent it
    assert first.text_simple == raw["text_imlaei_simple"]
    assert first.quarter == raw["rub_el_hizb_number"] == 1
    assert first.audio_url == AUDIO_BASE_URL + raw["audio"]["url"]
    assert first.audio_url.startswith("https://") and first.audio_url.endswith(".mp3")

    # Words: positions from 1, the API's char_type_name, meanings and transliteration.
    assert [w.position for w in first.words] == list(range(1, len(raw["words"]) + 1))
    assert [w.char_type for w in first.words] == [w["char_type_name"] for w in raw["words"]]
    assert first.words[-1].char_type == "end" and not first.words[-1].is_word
    assert first.words[0].is_word
    assert first.words[0].text == raw["words"][0]["text_uthmani"]
    assert first.words[0].translation == raw["words"][0]["translation"]["text"]
    assert first.words[0].transliteration == raw["words"][0]["transliteration"]["text"]
    assert first.words[-1].transliteration == ""  # null in the API


def test_asked_for_translations_come_back_by_id_exactly(tmp_path):
    provider, session, _ = make(tmp_path, by_url({AUTH: token(), f"{API}/verses/by_range": SURAH_1}))
    verses = provider.get_verses("1:1", "1:7", [85, 234])
    assert session.calls[1]["params"]["translations"] == "85,234"
    raw = {t["resource_id"]: t["text"] for t in SURAH_1["verses"][1]["translations"]}
    assert verses[1].translations == raw


def test_every_page_of_a_range_is_read(tmp_path):
    verses = SURAH_1["verses"]

    def page(call):
        number = call["params"]["page"]
        chunk = verses[(number - 1) * 3 : number * 3]
        return {
            "verses": chunk,
            "pagination": {
                "per_page": 3,
                "current_page": number,
                "next_page": number + 1 if number < 3 else None,
                "total_pages": 3,
                "total_records": 7,
            },
        }

    provider, session, _ = make(tmp_path, by_url({AUTH: token(), f"{API}/verses/by_range": page}))
    result = provider.get_verses("1:1", "1:7", [])
    assert [v.verse_key for v in result] == [f"1:{n}" for n in range(1, 8)]
    assert [c["params"]["page"] for c in session.calls[1:]] == [1, 2, 3]


def test_a_range_the_api_has_no_data_for_is_empty_not_a_crash(tmp_path):
    # What pre-live really answers for surah 3: an empty list with a record count.
    empty = {
        "verses": [],
        "pagination": {"per_page": 50, "current_page": 1, "next_page": None, "total_pages": 1, "total_records": 2},
    }
    provider, _, _ = make(tmp_path, by_url({AUTH: token(), f"{API}/verses/by_range": empty}))
    assert provider.get_verses("36:1", "36:2", []) == []

    missing = FakeResponse(404, {"message": "Verse not found", "type": "not_found", "success": False})
    provider, _, _ = make(tmp_path, by_url({AUTH: token(), f"{API}/verses/by_range": missing}))
    assert provider.get_verses("36:1", "36:2", []) == []


def test_a_paging_loop_cannot_run_forever(tmp_path):
    stuck = {**SURAH_1, "pagination": {**SURAH_1["pagination"], "next_page": 1}}
    provider, session, _ = make(tmp_path, by_url({AUTH: token(), f"{API}/verses/by_range": stuck}))
    assert len(provider.get_verses("1:1", "1:7", [])) == 7
    assert len(session.calls) == 2  # the token and one page


def test_bad_ranges_are_refused_before_any_call(tmp_path):
    provider, session, _ = make(tmp_path, [])
    with pytest.raises(ValueError):
        provider.get_verses("1:7", "1:1", [])
    with pytest.raises(ValueError):
        provider.get_verses("1:1", "1:8", [])  # no such verse
    assert session.calls == []


def test_the_newer_2_255_answer_has_arabic_words_and_audio(tmp_path):
    verse = verse_from_json(KURSI["verses"][0])
    assert verse.verse_key == "2:255" and verse.quarter == 17
    assert verse.audio_url == AUDIO_BASE_URL + "Alafasy/mp3/002255.mp3"
    assert sum(1 for w in verse.words if w.is_word) == len(verse.words) - 1
    assert all(w.text for w in verse.words)


def test_a_glyph_code_is_never_taken_for_arabic_text():
    # The older saved answer was asked for without word_fields=text_uthmani:
    # its word "text" is a font glyph code, so the word text stays empty.
    verse = verse_from_json(fixture("qf/verse_by_key_2-255.json")["verse"])
    assert verse.text_uthmani and verse.audio_url is None and verse.text_simple == ""
    assert all(w.text == "" for w in verse.words)
    assert verse.words[0].translation.strip() == "Allah"


def test_audio_paths_become_absolute_urls():
    assert absolute_audio_url("Alafasy/mp3/001001.mp3") == "https://verses.quran.com/Alafasy/mp3/001001.mp3"
    assert absolute_audio_url("//mirrors.example.test/a.mp3") == "https://mirrors.example.test/a.mp3"
    assert absolute_audio_url("https://example.test/a.mp3") == "https://example.test/a.mp3"
    assert absolute_audio_url(None) is None and absolute_audio_url("") is None


# -- chapters, lists, tafsir ------------------------------------------------------


def test_chapters_merge_the_meaning_of_each_name_per_language(tmp_path):
    def chapters(call):
        return fixture(f"qf/chapters_{call['params']['language']}.json")

    provider, _, _ = make(tmp_path, by_url({AUTH: token(), f"{API}/chapters": chapters}))
    result = provider.get_chapters(("en", "ur"))
    english = fixture("qf/chapters_en.json")["chapters"]
    urdu = fixture("qf/chapters_ur.json")["chapters"]
    assert [c.number for c in result] == [1, 2]
    assert result[0].name_arabic == english[0]["name_arabic"]
    assert result[0].name_simple == "Al-Fatihah"
    assert result[0].meanings == {"en": english[0]["translated_name"]["name"], "ur": urdu[0]["translated_name"]["name"]}
    assert (result[0].revelation_place, result[1].revelation_place) == ("makkah", "madinah")
    assert (result[0].verses_count, result[1].verses_count) == (7, 286)


def test_a_meaning_in_the_wrong_language_is_left_out(tmp_path):
    english_only = fixture("qf/chapters_en.json")  # the API answers in English when it lacks a language
    provider, _, _ = make(tmp_path, by_url({AUTH: token(), f"{API}/chapters": english_only}))
    result = provider.get_chapters(("en", "ur"))
    assert set(result[0].meanings) == {"en"}


def test_translation_and_recitation_lists(tmp_path):
    routes = {
        AUTH: token(),
        f"{API}/resources/translations": fixture("qf/resources_translations.json"),
        f"{API}/resources/recitations": fixture("qf/resources_recitations.json"),
    }
    provider, _, _ = make(tmp_path, by_url(routes))
    english = provider.list_translations("english")
    assert english and all(t.language == "english" for t in english)
    assert {t.id for t in english} >= {85}
    assert [t.name for t in provider.list_translations("ur")] == ["Fatah Muhammad Jalandhari"]
    recitations = provider.list_recitations()
    assert (7, "Mishari Rashid al-`Afasy") in [(r.id, r.reciter_name) for r in recitations]
    assert all(r.style == "" for r in recitations)  # null in the API


def test_tafsir_text_comes_back_without_markup(tmp_path):
    saved = fixture("qf/tafsir_169_1-1.json")
    routes = {
        AUTH: token(),
        f"{API}/tafsirs/169/by_ayah/1:1": saved,
        f"{API}/resources/tafsirs": fixture("qf/resources_tafsirs.json"),
    }
    provider, _, _ = make(tmp_path, by_url(routes))
    entry = provider.get_tafsir("1:1", 169)
    assert entry.verse_key == "1:1" and entry.tafsir_id == 169
    assert entry.tafsir_name == "Ibn Kathir (Abridged)" and entry.language == "english"
    assert "<" not in entry.text and "&nbsp;" not in entry.text and "\xa0" not in entry.text
    assert entry.text.startswith("Introduction to Fatihah\nWhich was revealed in Makkah")
    # Only the tags are gone: every word of the source is still there, in order.
    words = strip_markup(saved["tafsir"]["text"]).split()
    assert words == entry.text.split() and len(words) > 1000


def test_a_verse_without_a_tafsir_entry_is_none(tmp_path):
    missing = FakeResponse(404, {"message": "Tafsir not found", "type": "not_found"})
    provider, _, _ = make(tmp_path, by_url({AUTH: token(), f"{API}/tafsirs/169/by_ayah/36:1": missing}))
    assert provider.get_tafsir("36:1", 169) is None


def test_strip_markup_keeps_text_and_breaks_blocks():
    html = '<h2>Title</h2><p>One&nbsp;<strong style="color: rgb(1, 2, 3);">two </strong>three</p><p>Four<br>five</p>'
    assert strip_markup(html) == "Title\nOne two three\nFour\nfive"
    assert strip_markup("") == ""


# -- cache and contract -------------------------------------------------------------


def test_cached_answers_need_no_token_and_no_request(tmp_path):
    routes = {AUTH: token(), f"{API}/verses/by_range": copy.deepcopy(BAQARAH_START)}
    provider, session, _ = make(tmp_path, by_url(routes), cached=True)
    first = provider.get_verses("2:1", "2:5", [])
    assert len(session.calls) == 2

    again, session_two, _ = make(tmp_path, [], cached=True)  # a new process: no token yet
    assert again.get_verses("2:1", "2:5", []) == first
    assert session_two.calls == []


def test_the_provider_satisfies_the_contract(tmp_path):
    provider, _, _ = make(tmp_path, [])
    typed: QuranProvider = provider  # the Protocol in app/providers/types.py
    assert typed.name == "quran_foundation" and typed.supports_words and typed.supports_audio
