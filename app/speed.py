"""Faster pages (Qasim, 13 Dec 2026, on the published app: "the launch and refresh time
for the app is very slow, do some optimization work here").

Measured before this, on the demo's night page: a 305 KB page and 24 files, none
of them compressed, and every one asked for again on each refresh ("no-cache"),
so a phone waited on two dozen round trips to the server before it could draw.
The server itself takes a few hundredths of a second a page. Three changes:

1. **Compression.** A page, a style sheet, a script, JSON or an SVG of 1 KB or more
   is sent gzipped to a browser that says it takes gzip (every browser does). The
   night page goes from about 305 KB to about 50 KB. Files are compressed once per
   process and kept (``_packed``); a page is compressed as it is sent.
2. **Versioned style sheets and scripts.** ``url_for('static', ...)`` adds
   ``?v=`` and the first 10 hex digits of the file's SHA-256 to every ``.css`` and
   ``.js`` address, and a file asked for with ``v`` may be kept for a year: a
   changed file has a new address, so a browser never keeps an old one.
3. **Kept files.** Fonts are kept for 30 days (they never change: the Quran's font
   may not be modified at all), other files without ``v`` (pictures, the licence
   files) for a day.
4. **Pages that have not changed.** A reader page is still checked on every visit
   ("no-cache"), and now carries an ETag made from its words, so a refresh of a page
   that has not changed is answered "not modified" with no page sent again. A lead's
   page is still never kept ("no-store") and gets no tag.

5. **A warm start.** The published app asks for the pages a first visitor is most
   likely to open once, in the background, as soon as it is built (``warm``, from
   ``main.build_and_warm``): the first night page after a start took half a second,
   the ones after it a twentieth.

Nothing here changes what a page says. ``init_app`` wires it in; the app factory
calls it.
"""

from __future__ import annotations

import gzip
import hashlib
import logging
import threading
from collections import OrderedDict
from functools import lru_cache
from pathlib import Path

from flask import Flask, request

YEAR = 365 * 24 * 3600
MONTH = 30 * 24 * 3600
DAY = 24 * 3600

VERSIONED = (".css", ".js")
FONTS = (".woff2", ".woff", ".ttf", ".otf")
COMPRESSED_TYPES = {
    "text/html",
    "text/css",
    "text/plain",
    "text/javascript",
    "application/javascript",
    "application/json",
    "image/svg+xml",
}
MIN_BYTES = 1024
LEVEL = 6
#: How many compressed files are kept in memory (each is the file's gzip bytes).
KEPT_FILES = 256
#: The pages a first visitor is most likely to open, asked for by ``warm``.
WARM_PATHS = ("/", "/m/demo/tonight", "/m/demo/listen", "/m/demo/words", "/m/demo/recite", "/m/demo/plan")

log = logging.getLogger(__name__)


@lru_cache(maxsize=1024)
def _digest(path: str, mtime: float, size: int) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:10]


def file_version(static_folder: str, filename: str) -> str | None:
    """The first 10 hex digits of the file's SHA-256, or None when there is no such file."""
    path = Path(static_folder) / filename
    try:
        stat = path.stat()
    except OSError:
        return None
    if not path.is_file():
        return None
    return _digest(str(path), stat.st_mtime, stat.st_size)


class _Packed:
    """Compressed static files, by path and ETag, the most recent ``KEPT_FILES``."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._kept: OrderedDict[tuple[str, str], bytes] = OrderedDict()

    def get(self, key: tuple[str, str], make) -> bytes:
        with self._lock:
            found = self._kept.get(key)
            if found is not None:
                self._kept.move_to_end(key)
                return found
        packed = make()
        with self._lock:
            self._kept[key] = packed
            while len(self._kept) > KEPT_FILES:
                self._kept.popitem(last=False)
        return packed


_packed = _Packed()


def _accepts_gzip() -> bool:
    return "gzip" in (request.headers.get("Accept-Encoding") or "").lower()


def compress(response):
    """Gzip a text response for a browser that takes it (see the module's note)."""
    response.vary.add("Accept-Encoding")
    if (
        request.method != "GET"
        or response.status_code != 200
        or "Content-Encoding" in response.headers
        or response.mimetype not in COMPRESSED_TYPES
        or not _accepts_gzip()
    ):
        return response
    static = response.direct_passthrough
    if response.is_streamed and not static:
        return response  # a page sent as it is made: left alone
    length = response.content_length
    if length is not None and length < MIN_BYTES:
        return response
    if static:
        response.direct_passthrough = False
    data = response.get_data()
    if len(data) < MIN_BYTES:
        return response
    etag, _weak = response.get_etag()
    if static and etag:
        packed = _packed.get((request.path, etag), lambda: gzip.compress(data, LEVEL, mtime=0))
    else:
        packed = gzip.compress(data, LEVEL, mtime=0)
    response.set_data(packed)
    response.headers["Content-Encoding"] = "gzip"
    if etag:
        # The same file, another encoding: a weak tag still answers "not modified".
        response.set_etag(etag, weak=True)
    return response


def tag_page(response):
    """Give a "no-cache" page an ETag from its words and answer "not modified" when it
    matches what the browser holds. Anything else is left as it is."""
    control = response.cache_control
    if (
        request.method != "GET"
        or response.status_code != 200
        or not control.no_cache
        or control.no_store
        or response.is_streamed
        or response.direct_passthrough
        or response.get_etag()[0]
    ):
        return response
    response.add_etag()
    return response.make_conditional(request)


def init_app(app: Flask) -> None:
    static_folder = app.static_folder

    @app.url_defaults
    def _static_version(endpoint, values):
        if endpoint != "static" or "v" in values:
            return
        filename = values.get("filename") or ""
        if filename.endswith(VERSIONED):
            version = file_version(static_folder, filename)
            if version:
                values["v"] = version

    def max_age(filename):
        name = filename or ""
        if request.args.get("v"):
            return YEAR
        if name.endswith(FONTS):
            return MONTH
        return DAY

    app.get_send_file_max_age = max_age

    @app.after_request
    def _speed(response):
        if request.path.startswith(app.static_url_path + "/") and response.status_code in (200, 304):
            if request.args.get("v"):
                response.cache_control.immutable = True
            response.cache_control.public = True
            response.cache_control.no_cache = None
        else:
            response = tag_page(response)
        return compress(response)


def warm(app: Flask, paths=WARM_PATHS) -> None:
    """Ask for ``paths`` inside the process (templates compiled, the word data and the
    Quran's index read into memory). Nothing is stored or counted by a reader page, so
    this changes nothing a reader sees. Errors are logged and nothing else."""
    try:
        client = app.test_client()
        for path in paths:
            client.get(path, headers={"Accept-Encoding": "gzip"})
        log.info("The first pages are warmed up.")
    except Exception:  # noqa: BLE001  (a page that fails here fails for a visitor too, and logs there)
        log.warning("Warming up the first pages did not finish.", exc_info=True)
