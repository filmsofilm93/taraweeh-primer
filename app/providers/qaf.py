"""Qaf: the classical-books library (https://docs.qaf.ai, read 10 Dec 2026).

What the app uses:

- ``POST /v1/search``: passages by meaning and by wording, up to 20, filtered
  by author, by book and by genre. Each real search counts against Qaf's
  2,500 searches a week; a cached answer costs nothing.
- ``GET /v1/passages/{id}?radius=N``: one passage with its footnotes and up
  to 5 neighbours on each side, in reading order. Not counted as a search.
- ``GET /v1/catalog/lookup``: an author or book name to the id filters take.

The budget (brief, "Qaf search budget"): the app keeps its own count of real
searches in ``event_log`` and refuses to send one once 2,000 have been made
in the last seven days. Qaf's own week "starts over a week after it last
did, not on a fixed weekday", so a rolling seven days is the safe reading.

Passage text is handed on exactly as Qaf returned it. Nothing here is
written by the model or typed by hand.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

import requests

from .http import DiskCache, HttpClient, HttpError
from .types import CatalogCandidate, QafBudgetReached, QafNeighbour, QafPassage

log = logging.getLogger(__name__)

BASE_URL = "https://api.qaf.ai/v1"

#: The app stops at 2,000 real searches in a week; Qaf allows 2,500.
WEEKLY_STOP = 2000
WEEK = timedelta(days=7)

MAX_QUERY_CHARS = 2000
MAX_LIMIT = 20
MAX_RADIUS = 5

EVENT_KIND = "qaf_search"
EVENT_SCOPE = "week"


class QafError(RuntimeError):
    """Qaf refused a request, or could not be reached. Never names a key.

    ``status`` is the HTTP status (None when Qaf could not be reached) and
    ``reason`` is Qaf's own ``data.reason`` when it gave one.
    """

    def __init__(self, message: str, *, status: int | None = None, reason: str = ""):
        super().__init__(message)
        self.status = status
        self.reason = reason


class QafNotFound(QafError):
    """No passage has this id."""


def _trim_query(query: str) -> str:
    """Qaf takes 1 to 2,000 characters. Cut a longer query at a word boundary."""
    query = " ".join((query or "").split())
    if not query:
        raise ValueError("a Qaf search needs a query")
    if len(query) > MAX_QUERY_CHARS:
        query = query[:MAX_QUERY_CHARS].rsplit(" ", 1)[0]
    return query


def _search_body(
    query: str,
    author_ids: list[int] | None,
    book_ids: list[str] | None,
    genres: list[str] | None,
    limit: int,
) -> dict[str, Any]:
    """The JSON body of one search. The disk cache is keyed on exactly this."""
    body: dict[str, Any] = {
        "query": _trim_query(query),
        "limit": max(1, min(int(limit), MAX_LIMIT)),
        "locale": "en",
    }
    filters: dict[str, Any] = {}
    if author_ids:
        filters["authorIds"] = [int(a) for a in author_ids]
    if book_ids:
        filters["bookIds"] = [str(b) for b in book_ids]
    if genres:
        filters["genres"] = [str(g) for g in genres]
    if filters:  # Qaf refuses an empty "filters"
        body["filters"] = filters
    return body


def _footnotes(raw: Any) -> tuple:
    """Qaf sends a passage's footnotes as one text, a line per note."""
    if not raw:
        return ()
    if isinstance(raw, str):
        return tuple(line for line in raw.split("\n") if line.strip())
    return tuple(raw)


def passage_from_json(raw: dict, *, title_ar: str = "") -> QafPassage:
    """Map one passage as Qaf's API returns it (a search result or a fetched passage).

    ``raw`` is the answer asked for with ``locale=en``, so ``title`` is the
    English citation line. Qaf sends the Arabic book and author names with
    every answer; the Arabic citation line needs a second look-up
    (``locale=ar``), passed in here as ``title_ar``.
    """
    book = raw.get("book") or {}
    author = raw.get("author") or {}
    return QafPassage(
        id=str(raw["id"]),
        text=raw.get("text") or "",
        title_en=raw.get("title") or "",
        title_ar=title_ar,
        url=raw.get("url") or "",
        turath_url=raw.get("turathUrl") or "",
        book_id=str(book.get("id") or ""),
        book_title=book.get("title") or "",
        book_title_ar=book.get("titleArabic") or "",
        author_id=author.get("id"),
        author_name=author.get("name") or "",
        author_name_ar=author.get("nameArabic") or "",
        pages=tuple(dict(p) for p in (raw.get("pages") or [])),
        footnotes=_footnotes(raw.get("footnotes")),
        before=tuple(
            QafNeighbour(id=str(n["id"]), text=n.get("text") or "") for n in (raw.get("before") or [])
        ),
        after=tuple(
            QafNeighbour(id=str(n["id"]), text=n.get("text") or "") for n in (raw.get("after") or [])
        ),
    )


def _reason(body: Any) -> str:
    if isinstance(body, dict) and isinstance(body.get("data"), dict):
        return str(body["data"].get("reason") or "")
    return ""


def _plain_wait(seconds: float | None) -> str:
    if not seconds:
        return "later"
    if seconds >= 36 * 3600:
        return f"in about {round(seconds / 86400)} days"
    if seconds >= 5400:
        return f"in about {round(seconds / 3600)} hours"
    return f"in about {max(1, round(seconds / 60))} minutes"


class QafApiClient:
    """Qaf's HTTP API, with the disk cache and the weekly search count."""

    def __init__(
        self,
        *,
        api_key: str,
        cache: DiskCache | None = None,
        http: HttpClient | None = None,
        base_url: str = BASE_URL,
        weekly_stop: int = WEEKLY_STOP,
        log_event: Callable[[str, str, dict], bool] | None = None,
        count_events: Callable[[str, datetime], int] | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self._api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.weekly_stop = weekly_stop
        self.http = http or HttpClient(namespace="qaf", cache=cache, secrets=(api_key,), sleep=sleep)
        self._sleep = sleep
        self._log_event = log_event
        self._count_events = count_events
        self._lock = threading.Lock()
        self._unlogged = 0  # real searches whose event row could not be written
        # Qaf's own per-minute window, from its X-RateLimit-* headers.
        self.rate_limit: dict[str, float] = {}

    def __repr__(self) -> str:  # never show the key
        return f"<QafApiClient {self.base_url}>"

    # -- the weekly count ---------------------------------------------------

    def searches_this_week(self) -> int:
        """Real (uncached) searches this app has sent in the last seven days."""
        since = datetime.now(timezone.utc) - WEEK
        try:
            if self._count_events is not None:
                counted = self._count_events(EVENT_KIND, since)
            else:
                from . import count_events

                counted = count_events(EVENT_KIND, since)
        except Exception as exc:  # noqa: BLE001 - fall back to what this process knows
            log.warning("could not read the Qaf search count (%s)", type(exc).__name__)
            counted = 0
        return counted + self._unlogged

    def _record_search(self, label: str, query: str, results: int) -> None:
        data = {"label": label, "query_chars": len(query), "results": results}
        if self._log_event is not None:
            written = self._log_event(EVENT_KIND, EVENT_SCOPE, data)
        else:
            from . import log_event

            written = log_event(EVENT_KIND, EVENT_SCOPE, data)
        if not written:
            with self._lock:
                self._unlogged += 1

    # -- sending ------------------------------------------------------------

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key}", "Accept": "application/json"}

    def _pace(self) -> None:
        """Wait out Qaf's minute window when its headers said none is left."""
        left = self.rate_limit.get("remaining")
        if left is not None and left <= 0:
            wait = self.rate_limit.get("reset_at", 0.0) - time.monotonic()
            if wait > 0:
                self._sleep(min(wait + 0.5, 61.0))
            self.rate_limit.pop("remaining", None)

    def _note_rate_limit(self, headers: Any) -> None:
        try:
            if headers.get("X-RateLimit-Remaining") is None:
                return
            self.rate_limit = {
                "limit": float(headers.get("X-RateLimit-Limit") or 0),
                "remaining": float(headers.get("X-RateLimit-Remaining")),
                "reset_at": time.monotonic() + float(headers.get("X-RateLimit-Reset") or 0),
            }
        except (TypeError, ValueError, AttributeError):
            pass

    def _send(self, method: str, path: str, *, params=None, json_body=None, use_cache: bool = True):
        """One request to Qaf. Turns its refusals into plain errors."""
        url = f"{self.base_url}{path}"
        key_refusals = 0

        def decide(status: int, body: Any, attempt: int) -> bool:
            nonlocal key_refusals
            if status != 429:
                return True
            reason = _reason(body)
            if reason == "week":
                return False  # can last days: stop, never wait
            if reason == "invalid_keys":
                key_refusals += 1
                return key_refusals == 1  # Qaf's advice: wait, retry once
            return True  # "minute": wait Retry-After and send again

        if not use_cache or self.http.cached(method, url, params=params, json_body=json_body) is None:
            self._pace()
        try:
            result = self.http.request(
                method,
                url,
                params=params,
                json_body=json_body,
                headers=self._headers(),
                use_cache=use_cache,
                retry_decider=decide,
            )
        except HttpError as exc:
            self._note_rate_limit(exc.headers)
            raise self._plain_error(exc) from None
        if not result.from_cache:
            self._note_rate_limit(result.headers)
        return result

    def _plain_error(self, exc: HttpError) -> Exception:
        reason = _reason(exc.data)
        if exc.status == 429 and reason == "week":
            return QafBudgetReached(
                "Qaf's weekly search allowance is used up. Searches work again "
                f"{_plain_wait(exc.retry_after)}."
            )
        if exc.status == 429 and reason == "invalid_keys":
            message = (
                "Qaf is refusing requests from this address because of invalid API keys. "
                "Check the QAF_API_KEY setting, then try again in a minute."
            )
        elif exc.status == 401:
            message = "Qaf did not accept the API key. Check the QAF_API_KEY setting."
        elif exc.status == 403:
            message = "Qaf says this account cannot use the API."
        elif exc.status == 404:
            return QafNotFound("Qaf has no passage with this id.", status=404, reason=reason)
        elif exc.status is None:
            message = "Qaf could not be reached."
        else:
            message = str(exc)
        return QafError(message, status=exc.status, reason=reason)

    # -- the three calls ----------------------------------------------------

    def search(
        self,
        query: str,
        *,
        author_ids: list[int] | None = None,
        book_ids: list[str] | None = None,
        genres: list[str] | None = None,
        limit: int = 5,
        label: str = "",
    ) -> list[QafPassage]:
        """Find passages. Counts one search unless the answer comes from the cache.

        Raises QafBudgetReached instead of sending search number 2,001 of a
        week. ``label`` (such as the range) is kept with the count.
        Results carry the English citation line; ``get_passage`` adds the
        Arabic one.
        """
        body = _search_body(query, author_ids, book_ids, genres, limit)
        query = body["query"]
        cached = self.http.cached("POST", f"{self.base_url}/search", json_body=body)
        if cached is None and self.searches_this_week() >= self.weekly_stop:
            raise QafBudgetReached(
                f"The app's stop of {self.weekly_stop:,} Qaf searches in a week has been reached "
                "(Qaf allows 2,500). No search was sent."
            )
        try:
            result = self._send("POST", "/search", json_body=body)
        except QafError as exc:
            # "No book can match the filters together" is an empty answer, not a failure.
            if exc.reason == "no_matching_books":
                return []
            raise
        results = (result.data or {}).get("results") or []
        if not result.from_cache:
            self._record_search(label, query, len(results))
        return [passage_from_json(item) for item in results]

    def search_is_saved(
        self,
        query: str,
        *,
        author_ids: list[int] | None = None,
        book_ids: list[str] | None = None,
        genres: list[str] | None = None,
        limit: int = 5,
    ) -> bool:
        """True when this exact search is in the disk cache, so asking again costs nothing."""
        body = _search_body(query, author_ids, book_ids, genres, limit)
        return self.http.cached("POST", f"{self.base_url}/search", json_body=body) is not None

    def get_passage(self, passage_id: str, radius: int = 0) -> QafPassage:
        """One passage with its footnotes and up to ``radius`` neighbours each side.

        Reading a passage is not a search and is not counted. The Arabic
        citation line comes from a second look-up of the same passage with
        ``locale=ar``; if that one fails the passage still comes back.
        """
        radius = max(0, min(int(radius), MAX_RADIUS))
        path = f"/passages/{passage_id}"
        result = self._send("GET", path, params={"radius": radius, "locale": "en"})
        title_ar = ""
        try:
            arabic = self._send("GET", path, params={"radius": 0, "locale": "ar"})
            title_ar = (arabic.data or {}).get("title") or ""
        except QafError as exc:
            log.info("no Arabic citation line for a passage (%s)", exc)
        return passage_from_json(result.data, title_ar=title_ar)

    def catalog_lookup(self, query: str, type: str = "author") -> list[CatalogCandidate]:
        """Turn an author or book name into the ids that search filters take."""
        if type not in ("author", "book"):
            raise ValueError('type must be "author" or "book"')
        result = self._send(
            "GET", "/catalog/lookup", params={"type": type, "query": query.strip()[:200], "locale": "en"}
        )
        return [
            CatalogCandidate(
                type=item.get("type") or type,
                id=item["id"],
                label=item.get("label") or "",
                death_year_ah=item.get("deathYearAH"),
                match_score=float(item.get("matchScore") or 0.0),
            )
            for item in (result.data or {}).get("candidates") or []
        ]


# --------------------------------------------------------------------------
# Offline: saved answers only


class _SendsNothing:
    """Stands in for the HTTP session of an offline client: no request ever leaves."""

    def request(self, *args: Any, **kwargs: Any):
        raise requests.ConnectionError("this client is offline: nothing is sent")


def offline_client(cache: DiskCache | None = None, **options: Any) -> QafApiClient:
    """A Qaf client that answers from the disk cache and can send nothing (dry runs).

    It needs no key. A search or a passage that is not saved fails with
    "Qaf could not be reached" at once, without a retry.
    """
    http = HttpClient(namespace="qaf", cache=cache, session=_SendsNothing(), retries=0)
    return QafApiClient(api_key="", http=http, **options)
