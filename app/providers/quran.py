"""The Quran Foundation Content API (https://api-docs.quran.foundation, read 10 Dec 2026).

Since Qasim's decision of 10 Dec the stored Quran comes from QUL files
(app/quran_store.py). This API fills what the files lack (the Uthmani
script, word-by-word data, verse audio, surah details) and cross-checks the
text. It also lists translations and recitations, and holds the tafsir that
is the fallback source for lessons.

How it is called (live docs, which differ from the brief in places):

- OAuth2 client credentials: ``POST {auth}/oauth2/token`` with HTTP Basic
  client id and secret and the granular content scopes. The token lives an
  hour; it is kept in memory until shortly before it expires and is asked
  for again once after a 401.
- Every call sends ``x-auth-token`` and ``x-client-id``.
- Hosts differ for pre-live and production. Pre-live holds surahs 1 and 2
  only: a verse outside them simply is not in the answer, so ``get_verses``
  may return fewer verses than the range holds, or none. That is "no data",
  never an error.
- Verse lists are paged (50 a page at most). Every page is read.
- A verse's audio comes back as a path such as "Alafasy/mp3/001001.mp3".
  The official JS SDK (quran/api-js, packages/api/src/sdk/audio.ts) resolves
  it against https://verses.quran.com, one of the audio hosts the API's FAQ
  names. The same is done here.

Nothing here is written by the model or typed by hand: every text field is
handed on exactly as the API sent it.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from html import unescape
from html.parser import HTMLParser
from typing import Any, Callable

from ..quran_meta import get_meta
from .http import DiskCache, HttpClient, HttpError
from .types import (
    ChapterData,
    RecitationInfo,
    TafsirEntry,
    TranslationInfo,
    VerseData,
    WordData,
)

log = logging.getLogger(__name__)

HOSTS = {
    "production": ("https://oauth2.quran.foundation", "https://apis.quran.foundation"),
    "prelive": ("https://prelive-oauth2.quran.foundation", "https://apis-prelive.quran.foundation"),
}
API_PATH = "/content/api/v4"

#: New apps hold granular scopes; asking for the old "content" scope is refused.
SCOPES = (
    "content.quran.read content.translations.read content.tafsirs.read "
    "content.audio.read content.metadata.read"
)
LEGACY_SCOPE = "content"  # credentials issued before the granular scopes

#: Where a verse's relative audio path is played from (see the module note).
AUDIO_BASE_URL = "https://verses.quran.com/"

PER_PAGE = 50  # the API's maximum
MAX_PAGES = 200  # far beyond any range; a guard against a paging loop
TOKEN_MARGIN = 60.0  # ask for a new token this many seconds before expiry

#: The API's name for each interface language.
LANGUAGE_NAMES = {"en": "english", "ur": "urdu"}


class QuranApiError(RuntimeError):
    """The Quran Foundation API refused a request, or could not be reached."""

    def __init__(self, message: str, *, status: int | None = None):
        super().__init__(message)
        self.status = status


# --------------------------------------------------------------------------
# Mapping the API's JSON to the app's shapes


def absolute_audio_url(path: str | None) -> str | None:
    """A playable URL from the API's audio path (relative, or already absolute)."""
    if not path:
        return None
    if path.startswith(("http://", "https://")):
        return path
    if path.startswith("//"):
        return "https:" + path
    return AUDIO_BASE_URL + path.lstrip("/")


def word_from_json(raw: dict) -> WordData:
    """One word of a verse. ``char_type_name`` "word" is a real word; "end" the verse-end mark."""
    # Without word_fields=text_uthmani the API's "text" is a font glyph code, not Arabic.
    text = raw.get("text_uthmani")
    if text is None and "code_v1" not in raw and "code_v2" not in raw:
        text = raw.get("text")
    return WordData(
        position=int(raw["position"]),
        text=text or "",
        char_type=str(raw.get("char_type_name") or "word").lower(),
        translation=(raw.get("translation") or {}).get("text") or "",
        transliteration=(raw.get("transliteration") or {}).get("text") or "",
    )


def verse_from_json(raw: dict) -> VerseData:
    """One verse as the verses endpoints return it."""
    key = raw["verse_key"]
    chapter, number = (int(part) for part in key.split(":"))
    words = sorted((word_from_json(w) for w in raw.get("words") or []), key=lambda w: w.position)
    return VerseData(
        verse_key=key,
        chapter=chapter,
        number=number,
        text_uthmani=raw.get("text_uthmani") or "",
        text_simple=raw.get("text_imlaei_simple") or "",
        words=tuple(words),
        audio_url=absolute_audio_url((raw.get("audio") or {}).get("url")),
        quarter=raw.get("rub_el_hizb_number"),
        translations={
            int(t["resource_id"]): t.get("text") or ""
            for t in raw.get("translations") or []
            if t.get("resource_id") is not None
        },
    )


class _TextOnly(HTMLParser):
    """Keeps the text of an HTML fragment, with a line break after each block."""

    BLOCKS = {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "blockquote", "tr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag == "br":
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.BLOCKS:
            self.parts.append("\n")


def strip_markup(html: str) -> str:
    """Tafsir text without its HTML: the words are untouched, the tags are gone."""
    parser = _TextOnly()
    parser.feed(html or "")
    parser.close()
    text = unescape("".join(parser.parts)).replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n")]
    return "\n".join(line for line in lines if line)


# --------------------------------------------------------------------------
# The client


class QuranFoundationProvider:
    """Quran text, words, audio links, surah details, translation lists and tafsir."""

    name = "quran_foundation"
    supports_words = True
    supports_audio = True

    def __init__(
        self,
        *,
        client_id: str,
        client_secret: str,
        env: str = "production",
        cache: DiskCache | None = None,
        http: HttpClient | None = None,
        recitation_id: int | None = None,
        clock: Callable[[], float] = time.monotonic,
    ):
        if env not in HOSTS:
            raise ValueError(f"unknown Quran Foundation environment: {env!r}")
        self.env = env
        self.auth_url, self.api_url = HOSTS[env]
        self._client_id = client_id
        self._client_secret = client_secret
        # Pre-live and production answers differ, so each has its own cache folder.
        self.http = http or HttpClient(
            namespace=f"qf-{env}", cache=cache, secrets=(client_secret,)
        )
        self._recitation_id = recitation_id
        self._clock = clock
        self._token: str | None = None
        self._token_expires = 0.0
        self._scope = SCOPES
        self._lock = threading.Lock()

    def __repr__(self) -> str:  # never show a credential
        return f"<QuranFoundationProvider {self.env}>"

    # -- token ----------------------------------------------------------------

    def _fetch_token(self) -> None:
        def ask(scope: str) -> Any:
            return self.http.request(
                "POST",
                f"{self.auth_url}/oauth2/token",
                form={"grant_type": "client_credentials", "scope": scope},
                auth=(self._client_id, self._client_secret),
                headers={"Accept": "application/json"},
                use_cache=False,  # a token is never written to disk
            )

        try:
            try:
                result = ask(self._scope)
            except HttpError as exc:
                refused = isinstance(exc.data, dict) and exc.data.get("error") == "invalid_scope"
                if not refused or self._scope == LEGACY_SCOPE:
                    raise
                self._scope = LEGACY_SCOPE  # older credentials hold "content" instead
                result = ask(self._scope)
        except HttpError as exc:
            if exc.status in (400, 401, 403):
                raise QuranApiError(
                    "The Quran Foundation did not accept the client id and secret "
                    f"for the {self.env} environment. Check QF_CLIENT_ID, QF_CLIENT_SECRET and QF_ENV.",
                    status=exc.status,
                ) from None
            raise QuranApiError("The Quran Foundation sign-in could not be reached.", status=exc.status) from None

        token = (result.data or {}).get("access_token")
        if not token:
            raise QuranApiError("The Quran Foundation sign-in answered without a token.")
        lifetime = float((result.data or {}).get("expires_in") or 3600)
        self._token = token
        self._token_expires = self._clock() + max(0.0, lifetime - TOKEN_MARGIN)

    def _auth_headers(self, *, fresh: bool = False) -> dict[str, str]:
        with self._lock:
            if fresh or self._token is None or self._clock() >= self._token_expires:
                self._fetch_token()
            return {
                "x-auth-token": self._token or "",
                "x-client-id": self._client_id,
                "Accept": "application/json",
            }

    # -- requests ---------------------------------------------------------------

    def _get(self, path: str, params: dict | None = None) -> Any | None:
        """One GET. Returns the JSON, or None when the API has nothing there (404)."""
        url = f"{self.api_url}{API_PATH}{path}"
        cached = self.http.cached("GET", url, params=params)
        if cached is not None:
            return cached  # no token needed for an answer already on disk
        for attempt in (1, 2):
            try:
                headers = self._auth_headers(fresh=attempt == 2)
                return self.http.request("GET", url, params=params, headers=headers).data
            except HttpError as exc:
                if exc.status == 401 and attempt == 1:
                    continue  # the token may have expired early: one new token, one retry
                if exc.status == 404:
                    return None
                if exc.status in (401, 403):
                    raise QuranApiError(
                        "The Quran Foundation API refused the request. Check that the credentials, "
                        "QF_ENV and the app's permissions belong together.",
                        status=exc.status,
                    ) from None
                if exc.status is None:
                    raise QuranApiError("The Quran Foundation API could not be reached.") from None
                raise QuranApiError(str(exc), status=exc.status) from None
        return None  # not reached

    # -- the contract (app/providers/types.py) ---------------------------------

    def _recitation(self) -> int | None:
        if self._recitation_id is None:
            from ..sources import get_sources

            self._recitation_id = get_sources().reciter.id
        return self._recitation_id

    def get_verses(self, from_key: str, to_key: str, translation_ids: list[int]) -> list[VerseData]:
        """The verses of the range that the API holds, in order, reading every page.

        Each has its Uthmani and simple text, words, the audio link of the
        reciter in data/sources.json and its quarter number. With pre-live
        credentials a verse outside surahs 1 and 2 is simply not returned.
        """
        meta = get_meta()
        from_key, to_key = meta.normalize(from_key), meta.normalize(to_key)
        if meta.index(from_key) > meta.index(to_key):
            raise ValueError(f"the range runs backwards: {from_key} to {to_key}")

        params: dict[str, Any] = {
            "from": from_key,
            "to": to_key,
            "words": "true",
            "language": "en",
            "fields": "text_uthmani,text_imlaei_simple",
            "word_fields": "text_uthmani",
            "per_page": PER_PAGE,
        }
        recitation = self._recitation()
        if recitation:
            params["audio"] = recitation
        if translation_ids:
            params["translations"] = ",".join(str(int(t)) for t in translation_ids)

        verses: dict[str, VerseData] = {}
        page: int | None = 1
        while page and page <= MAX_PAGES:
            data = self._get("/verses/by_range", {**params, "page": page})
            if not data:
                break
            for raw in data.get("verses") or []:
                verse = verse_from_json(raw)
                if meta.in_range(verse.verse_key, from_key, to_key):
                    verses[verse.verse_key] = verse
            next_page = (data.get("pagination") or {}).get("next_page")
            page = int(next_page) if next_page and int(next_page) > page else None
        return sorted(verses.values(), key=lambda v: meta.index(v.verse_key))

    def get_chapters(self, languages: tuple[str, ...] = ("en", "ur")) -> list[ChapterData]:
        """The surahs the API holds (all 114 in production, 2 in pre-live), with name meanings."""
        chapters: dict[int, dict] = {}
        meanings: dict[int, dict[str, str]] = {}
        for language in languages:
            data = self._get("/chapters", {"language": language}) or {}
            for raw in data.get("chapters") or []:
                number = int(raw["id"])
                chapters.setdefault(number, raw)
                translated = raw.get("translated_name") or {}
                # The API answers in English when it lacks a language: keep only a real match.
                wanted = LANGUAGE_NAMES.get(language)
                got = str(translated.get("language_name") or "").lower()
                if translated.get("name") and (wanted is None or got == wanted):
                    meanings.setdefault(number, {})[language] = translated["name"]
        return [
            ChapterData(
                number=number,
                name_arabic=raw.get("name_arabic") or "",
                name_simple=raw.get("name_simple") or "",
                meanings=meanings.get(number, {}),
                revelation_place=str(raw.get("revelation_place") or "").lower(),
                verses_count=int(raw.get("verses_count") or 0),
            )
            for number, raw in sorted(chapters.items())
        ]

    def list_translations(self, language: str) -> list[TranslationInfo]:
        """The translations the API offers in a language ("english", "urdu")."""
        wanted = LANGUAGE_NAMES.get(language.lower(), language.lower())
        data = self._get("/resources/translations", {"language": "en"}) or {}
        return [
            TranslationInfo(
                id=int(raw["id"]),
                name=raw.get("name") or "",
                author_name=raw.get("author_name") or "",
                language=str(raw.get("language_name") or "").lower(),
                slug=raw.get("slug") or "",
            )
            for raw in data.get("translations") or []
            if str(raw.get("language_name") or "").lower() == wanted
        ]

    def list_recitations(self) -> list[RecitationInfo]:
        """The verse-by-verse recitations the API offers."""
        data = self._get("/resources/recitations", {"language": "en"}) or {}
        return [
            RecitationInfo(
                id=int(raw["id"]),
                reciter_name=raw.get("reciter_name") or "",
                style=raw.get("style") or "",
            )
            for raw in data.get("recitations") or []
        ]

    def get_tafsir(self, verse_key: str, tafsir_id: int) -> TafsirEntry | None:
        """A verse's entry in one of the API's tafsirs, markup removed, or None."""
        verse_key = get_meta().normalize(verse_key)
        data = self._get(f"/tafsirs/{int(tafsir_id)}/by_ayah/{verse_key}") or {}
        raw = data.get("tafsir") or {}
        text = strip_markup(raw.get("text") or "")
        if not text:
            return None
        return TafsirEntry(
            verse_key=verse_key,
            tafsir_id=int(raw.get("resource_id") or tafsir_id),
            tafsir_name=raw.get("resource_name") or "",
            text=text,
            language=self._tafsir_language(int(tafsir_id)),
        )

    def _tafsir_language(self, tafsir_id: int) -> str:
        """The language of a tafsir, from the API's own list ("" if it cannot be read)."""
        try:
            data = self._get("/resources/tafsirs", {"language": "en"}) or {}
        except QuranApiError:
            return ""
        for raw in data.get("tafsirs") or []:
            if raw.get("id") == tafsir_id:
                return str(raw.get("language_name") or "").lower()
        return ""
