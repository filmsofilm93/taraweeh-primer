"""One small HTTP helper for the two API clients (Quran Foundation and Qaf).

The brief asks for "one HTTP client with retries that honours Retry-After"
and says "every response is cached, so a rerun never repeats a paid or
counted call". This module is both:

- ``HttpClient.request`` sends one JSON request with a timeout, and tries
  again a few times, waiting longer each time, on a network error or a 429,
  500, 502, 503 or 504 answer. When the server says how long to wait
  (``Retry-After``), it waits that long instead.
- ``DiskCache`` keeps each successful JSON answer in a file under
  ``data/cache/`` (git-ignored), named by a hash of the method, URL, query
  and body. Auth headers and keys are never part of the name or the file.
  If the folder cannot be written (a read-only production host), the cache
  quietly stops caching. One stored answer can be deleted again
  (``DiskCache.delete``): the model client does that for the replies a
  failed primer was built from.

Nothing here ever logs or stores a key or a token.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import random
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Callable, Mapping

import requests

log = logging.getLogger(__name__)


def tests_running() -> bool:
    """True while pytest runs a test.

    A client that would reach a real outside service (one built without a
    stand-in session or model client) refuses to send anything then, so a
    test can never spend a Qaf search or a model call by accident, even on a
    machine whose environment holds real keys.
    """
    return "PYTEST_CURRENT_TEST" in os.environ


#: Answers worth asking for again.
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})

#: Never sleep longer than this for one retry. A longer Retry-After (Qaf's
#: weekly limit can say days) is handed back to the caller as an error.
MAX_WAIT_SECONDS = 90.0

#: Decides whether a failed answer is worth another try:
#: ``(status, parsed error body or None, attempt number from 1) -> bool``.
RetryDecider = Callable[[int, Any, int], bool]


class HttpError(RuntimeError):
    """A request failed for good: a 4xx/5xx answer, or the network gave up.

    ``status`` is None for a network failure. ``data`` is the parsed JSON
    error body when there was one. The message never holds a key or a token.
    """

    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        data: Any = None,
        headers: Mapping[str, str] | None = None,
        retry_after: float | None = None,
    ):
        super().__init__(message)
        self.status = status
        self.data = data
        self.headers = dict(headers or {})
        self.retry_after = retry_after


@dataclass(frozen=True)
class HttpResult:
    status: int
    data: Any  # the parsed JSON answer
    headers: Mapping[str, str] = field(default_factory=dict)  # empty for a cached answer
    from_cache: bool = False


# --------------------------------------------------------------------------
# Disk cache


class DiskCache:
    """Raw JSON answers on disk, one file per request. Safe to lose at any time."""

    def __init__(self, directory: Path | str | None, enabled: bool = True):
        self.directory = Path(directory) if directory else None
        self.enabled = bool(enabled and self.directory)
        self._warned = False
        # Payloads that were to be deleted and could not be: never served again by this process.
        self._forgotten: set[tuple[str, str]] = set()

    @staticmethod
    def key(*parts: Any) -> str:
        """A stable name for a request (or a model call) from its plain parts."""
        blob = json.dumps(parts, sort_keys=True, ensure_ascii=False, default=str)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    def _path(self, namespace: str, key: str) -> Path:
        assert self.directory is not None
        return self.directory / namespace / f"{key}.json"

    def get(self, namespace: str, key: str) -> Any | None:
        """The stored payload, or None when there is none (or it cannot be read)."""
        if not self.enabled or (namespace, key) in self._forgotten:
            return None
        try:
            with open(self._path(namespace, key), encoding="utf-8") as handle:
                return json.load(handle)
        except (OSError, ValueError):
            return None

    def put(self, namespace: str, key: str, payload: Any) -> bool:
        """Store a payload. Never raises: a cache that cannot write just does not cache."""
        if not self.enabled:
            return False
        path = self._path(namespace, key)
        tmp = path.with_name(f"{path.name}.{os.getpid()}.{random.randrange(1 << 30)}.tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False)
            os.replace(tmp, path)  # readers never see a half-written file
            self._forgotten.discard((namespace, key))  # a new payload may be served again
            return True
        except OSError as exc:
            if not self._warned:
                log.info("response cache is off: cannot write to %s (%s)", self.directory, type(exc).__name__)
                self._warned = True
            self.enabled = False
            try:
                tmp.unlink()
            except OSError:
                pass
            return False

    def delete(self, namespace: str, key: str) -> bool:
        """Forget a stored payload, so the next ``get`` finds nothing. Never raises.

        For an answer that must not be served again: a model reply that a
        failed primer was built from. Returns True when the file is gone
        (or was never there). If it cannot be removed, this cache stops
        serving that one payload for as long as the process lives, and
        returns False.
        """
        if not self.enabled:
            return True  # nothing is stored, so nothing can be served
        try:
            os.unlink(self._path(namespace, key))
        except FileNotFoundError:
            return True
        except OSError as exc:
            self._forgotten.add((namespace, key))
            log.info("a cached answer could not be deleted (%s); it will not be used again", type(exc).__name__)
            return False
        return True


# --------------------------------------------------------------------------
# Requests


def _retry_after_seconds(value: str | None) -> float | None:
    """Read a Retry-After header: a number of seconds, or an HTTP date."""
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())


def _json_or_none(response: requests.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return None


class HttpClient:
    """Sends JSON requests for one outside service, with retries and a disk cache."""

    def __init__(
        self,
        *,
        namespace: str,
        cache: DiskCache | None = None,
        timeout: float = 30.0,
        retries: int = 3,
        backoff: float = 1.0,
        session: requests.Session | None = None,
        sleep: Callable[[float], None] = time.sleep,
        secrets: tuple[str, ...] = (),
    ):
        self.namespace = namespace  # the cache sub-folder, such as "qaf"
        self.cache = cache or DiskCache(None)
        self.timeout = timeout
        self.retries = retries  # extra tries after the first
        self.backoff = backoff
        self._real = session is None  # no stand-in: requests would leave the machine
        self.session = session or requests.Session()
        self.sleep = sleep
        # Strings that must never appear in an error message, whatever a server echoes.
        self._secrets = tuple(s for s in secrets if s)

    # -- cache --------------------------------------------------------------

    def cache_key(self, method: str, url: str, params: Mapping | None, json_body: Any) -> str:
        """Method, URL, query and body only: never a header, a key or a token."""
        query = sorted((str(k), str(v)) for k, v in (params or {}).items())
        return DiskCache.key(method.upper(), url, query, json_body)

    def cached(
        self, method: str, url: str, *, params: Mapping | None = None, json_body: Any = None
    ) -> Any | None:
        """The cached answer for a request, or None. Sends nothing."""
        stored = self.cache.get(self.namespace, self.cache_key(method, url, params, json_body))
        if isinstance(stored, dict) and "data" in stored:
            return stored["data"]
        return None

    # -- sending ------------------------------------------------------------

    def _scrub(self, text: str) -> str:
        for secret in self._secrets:
            text = text.replace(secret, "***")
        return text

    def _error(self, method: str, url: str, response: requests.Response, body: Any) -> HttpError:
        detail = ""
        if isinstance(body, dict):
            detail = str(body.get("message") or body.get("error_description") or body.get("error") or "")
        message = f"{method.upper()} {url} answered {response.status_code}"
        if detail:
            message += f": {detail[:300]}"
        return HttpError(
            self._scrub(message),
            status=response.status_code,
            data=body,
            headers=response.headers,
            retry_after=_retry_after_seconds(response.headers.get("Retry-After")),
        )

    def request(
        self,
        method: str,
        url: str,
        *,
        params: Mapping | None = None,
        json_body: Any = None,
        form: Mapping | None = None,
        headers: Mapping[str, str] | None = None,
        auth: tuple[str, str] | None = None,
        use_cache: bool = True,
        retry_decider: RetryDecider | None = None,
    ) -> HttpResult:
        """Send one request and return its JSON answer.

        A 2xx answer is cached (when ``use_cache``) and returned. Anything
        else raises ``HttpError`` once the retries are used up.
        ``retry_decider`` may refuse a retry (Qaf's weekly limit, for one).
        """
        key = self.cache_key(method, url, params, json_body)
        if use_cache:
            stored = self.cache.get(self.namespace, key)
            if isinstance(stored, dict) and "data" in stored:
                return HttpResult(status=200, data=stored["data"], from_cache=True)

        if self._real and tests_running():
            raise HttpError(f"{method.upper()} {url} was not sent: outside services are never called while tests run")

        attempt = 0
        while True:
            attempt += 1
            wait: float | None = None
            try:
                response = self.session.request(
                    method.upper(),
                    url,
                    params=dict(params) if params else None,
                    json=json_body,
                    data=dict(form) if form else None,
                    headers=dict(headers) if headers else None,
                    auth=auth,
                    timeout=self.timeout,
                )
            except requests.RequestException as exc:
                if attempt > self.retries:
                    raise HttpError(
                        self._scrub(f"{method.upper()} {url} failed: {type(exc).__name__}")
                    ) from None
            else:
                if 200 <= response.status_code < 300:
                    data = _json_or_none(response)
                    if data is None and response.content:
                        raise HttpError(
                            f"{method.upper()} {url} answered {response.status_code} without JSON",
                            status=response.status_code,
                            headers=response.headers,
                        )
                    if use_cache:
                        self.cache.put(
                            self.namespace,
                            key,
                            {
                                "request": {
                                    "method": method.upper(),
                                    "url": url,
                                    "params": dict(params) if params else None,
                                    "body": json_body,
                                },
                                "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                "data": data,
                            },
                        )
                    return HttpResult(status=response.status_code, data=data, headers=response.headers)

                body = _json_or_none(response)
                error = self._error(method, url, response, body)
                retryable = response.status_code in RETRY_STATUSES and attempt <= self.retries
                if retryable and retry_decider is not None:
                    retryable = retry_decider(response.status_code, body, attempt)
                if retryable and error.retry_after is not None and error.retry_after > MAX_WAIT_SECONDS:
                    retryable = False  # too long to sit and wait: the caller decides
                if not retryable:
                    raise error
                wait = error.retry_after

            if wait is None:
                # 1s, 2s, 4s ... with a little jitter so parallel callers spread out.
                wait = self.backoff * (2 ** (attempt - 1)) * (1 + random.random() * 0.25)
            self.sleep(min(wait, MAX_WAIT_SECONDS))
