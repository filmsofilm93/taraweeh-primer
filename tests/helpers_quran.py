"""Helpers for tests that need a stored Quran. No network, nothing typed by hand.

Two ways to fill a test database:

- ``load_fixture_verses(session)``: the verses of the saved Quran Foundation
  answers in tests/fixtures/qf/ (surah 1, 2:1 to 2:5 and 2:255) with their
  Uthmani text, words and audio links, the two named translations for those
  verses from the real QUL files, and surahs 1 and 2. Fast.
- ``load_local_files(session)``: the whole Quran from data/qul/ (6,236
  verses, both translations), as the app loads it at start-up. About a
  third of a second.

``fixture_provider()`` is the real Quran Foundation client fed the saved
answers instead of the network, for tests of code that calls the API.
"""

from __future__ import annotations

from typing import Any

from app import quran_store
from app.models import VerseTranslation
from app.providers.http import DiskCache, HttpClient
from app.providers.quran import API_PATH, HOSTS, QuranFoundationProvider, verse_from_json
from app.providers.types import ChapterData, VerseData
from app.quran_meta import get_meta
from helpers_providers import FakeResponse, FakeSession, Sleeps, fixture

VERSE_FIXTURES = (
    "qf/verses_by_range_1-1_1-7.json",
    "qf/verses_by_range_2-1_2-5.json",
    "qf/verses_by_range_2-255_2-255.json",
)
#: The verse keys the saved answers hold, in reading order.
FIXTURE_KEYS = tuple([f"1:{n}" for n in range(1, 8)] + [f"2:{n}" for n in range(1, 6)] + ["2:255"])
FIXTURE_ENV = "prelive"


def fixture_verse_json() -> dict[str, dict]:
    """The saved verses as the API sent them, by verse key."""
    return {raw["verse_key"]: raw for name in VERSE_FIXTURES for raw in fixture(name)["verses"]}


def fixture_verses() -> list[VerseData]:
    """The saved verses as the provider hands them on."""
    meta = get_meta()
    verses = [verse_from_json(raw) for raw in fixture_verse_json().values()]
    return sorted(verses, key=lambda v: meta.index(v.verse_key))


def fixture_provider() -> QuranFoundationProvider:
    """The real Quran Foundation client, answered from the saved files.

    It holds what pre-live holds in the fixtures: the verses above, surahs 1
    and 2, the translation, recitation and tafsir lists, and the tafsir entry
    for 1:1. Anything else is "no data". ``api_calls(provider)`` lists the
    requests it made.
    """
    auth, api = HOSTS[FIXTURE_ENV]
    base = api + API_PATH
    verses = fixture_verse_json()
    meta = get_meta()

    def answer(call: dict) -> Any:
        url, params = call["url"], call.get("params") or {}
        if url == f"{auth}/oauth2/token":
            return {"access_token": "fixture-token", "expires_in": 3600}
        if url == f"{base}/verses/by_range":
            found = [
                raw for key, raw in verses.items() if meta.in_range(key, params["from"], params["to"])
            ]
            found.sort(key=lambda raw: meta.index(raw["verse_key"]))
            return {
                "verses": found,
                "pagination": {
                    "per_page": 50, "current_page": 1, "next_page": None,
                    "total_pages": 1, "total_records": len(found),
                },
            }
        if url == f"{base}/chapters":
            language = params.get("language")
            return fixture(f"qf/chapters_{language if language in ('en', 'ur') else 'en'}.json")
        for name in ("translations", "recitations", "tafsirs"):
            if url == f"{base}/resources/{name}":
                return fixture(f"qf/resources_{name}.json")
        if url == f"{base}/tafsirs/169/by_ayah/1:1":
            return fixture("qf/tafsir_169_1-1.json")
        return FakeResponse(404, {"message": "not found", "type": "not_found"})

    http = HttpClient(
        namespace="qf-test", cache=DiskCache(None), session=FakeSession(answer), sleep=Sleeps()
    )
    return QuranFoundationProvider(
        client_id="fixture-client", client_secret="fixture-secret", env=FIXTURE_ENV, http=http, recitation_id=7
    )


def api_calls(provider: QuranFoundationProvider) -> list[dict]:
    """The requests a fixture provider made, sign-in left out."""
    return [c for c in provider.http.session.calls if not c["url"].endswith("/oauth2/token")]


def fixture_chapters() -> list[ChapterData]:
    """Surahs 1 and 2 with the English and Urdu meaning of each name."""
    return fixture_provider().get_chapters(("en", "ur"))


def load_fixture_verses(session, *, translations: bool = True, chapters: bool = True) -> list[str]:
    """Store the saved verses with words and audio; returns their keys in order.

    The translations are the app's named ones (the ids in data/sources.json),
    read from the real QUL files for these verses only.
    """
    quran_store.store_api_verses(session, fixture_verses())
    if translations:
        local = quran_store.read_local(kinds={"translation"})
        session.add_all(
            VerseTranslation(verse_key=key, translation_id=translation_id, text=texts[key])
            for translation_id, texts in local.translations.items()
            for key in FIXTURE_KEYS
            if key in texts
        )
    if chapters:
        quran_store.store_api_chapters(session, fixture_chapters())
    session.flush()
    return list(FIXTURE_KEYS)


def load_local_files(session) -> int:
    """Import the whole of data/qul/ as the app does at start-up; returns the rows written."""
    return quran_store.load_local(session)
