"""Answers at once while the app is still starting.

The published app is run by a server program (gunicorn) that imports
``main.app`` and sends it every request. Building the real app takes a
moment, and the first time it takes much longer: it loads the whole Quran
and the ready-made primers into a new, empty database. Replit lets a
published app go live only if its home page answers within five seconds, and
a first start can need more than that.

So the server program is handed the stand-in below. It builds the real app in
a background thread, and until that is done it answers by itself:

- the home page and ``/healthz`` say "starting" with status 200, which is what
  a host's check needs;
- every other address gets the same small page with status 503;
- the page asks the browser to look again every few seconds, so whatever a
  visitor asked for appears by itself once the app is ready.

When the real app is built, every request goes straight to it. If building
fails, the reason is written to the log, requests get a plain "could not
start" page with status 500, and the build is tried again every
``RETRY_SECONDS``.

Keep this file cheap to load: the standard library only, and nothing from the
``app`` package. That is what lets the server answer within a fraction of a
second of starting.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from typing import Any, Callable, Iterable

log = logging.getLogger("boot")

#: For this long after the build began, a request waits for the app instead
#: of getting the "starting" page: on a fast machine a restart is done within
#: it, and visitors see nothing of it. After it, the stand-in answers at once.
#: Keep it well under the five seconds a host's check allows.
PATIENCE_SECONDS = 1.5
#: How long to wait after a failed build before trying again.
RETRY_SECONDS = 15.0
#: How often the stand-in's page asks the browser to look again.
REFRESH_SECONDS = 2
#: A build still running after this long gets a line in the log, and another
#: one each minute after that, for as long as somebody is asking for pages.
SLOW_SECONDS = 120.0

_PAGE = """<!doctype html>
<html lang="en" dir="ltr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<meta http-equiv="refresh" content="{refresh}">
<title>{heading}</title>
<style>
  html {{ background: #0B1026; color: #F2ECDD; font: 18px/1.5 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }}
  body {{ margin: 0; min-height: 100vh; display: grid; place-items: center; }}
  main {{ max-width: 22rem; padding: 2rem 1.5rem; text-align: center; }}
  h1 {{ margin: 0 0 0.75rem; font-size: 1.35rem; font-weight: 600; }}
  p {{ margin: 0; color: #C9CEE3; }}
</style>
</head>
<body>
<main>
<h1>{heading}</h1>
<p>{line}</p>
</main>
</body>
</html>
"""

STARTING_PAGE = _PAGE.format(
    refresh=REFRESH_SECONDS,
    heading="Taraweeh Primer is starting",
    line="It will be ready in a moment. This page reloads by itself.",
).encode("utf-8")

FAILED_PAGE = _PAGE.format(
    refresh=REFRESH_SECONDS,
    heading="Taraweeh Primer could not start",
    line="It keeps trying, and this page reloads by itself. "
    "If you run this app, the reason is in its logs.",
).encode("utf-8")


class Starting:
    """A WSGI app that stands in for the real one until ``build`` has returned it.

    ``build`` takes no arguments and returns the real WSGI app. It is called
    in a background thread, and again after ``retry`` seconds each time it
    raises. ``clock`` and ``sleep`` are there for the tests.
    """

    def __init__(
        self,
        build: Callable[[], Any],
        *,
        patience: float = PATIENCE_SECONDS,
        retry: float = RETRY_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._build = build
        self._patience = patience
        self._retry = retry
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._ready = threading.Event()
        self._real: Any = None
        self._failed = False
        self._began = clock()
        self._said_slow_at = 0.0
        self._pid: int | None = None
        self._ensure_building()

    # -- building ---------------------------------------------------------

    def _ensure_building(self) -> None:
        """Start the build, once for each process.

        The second half matters only if the server program was told to load
        the app before it makes its worker processes ("--preload"): a worker
        made that way has none of its parent's threads, so it builds the app
        again for itself instead of waiting for ever.
        """
        pid = os.getpid()
        if self._pid == pid:
            return
        with self._lock:
            if self._pid == pid:
                return
            if self._pid is not None:
                log.warning(
                    "The app was loaded in one process and is serving in another. "
                    "Building it again here. Start the server without --preload."
                )
                self._ready = threading.Event()
                self._real = None
                self._failed = False
                self._began = self._clock()
                self._said_slow_at = 0.0
            self._pid = pid
            threading.Thread(target=self._run, name="app-start", daemon=True).start()

    def _run(self) -> None:
        began = self._clock()
        attempt = 0
        while True:
            attempt += 1
            try:
                real = self._build()
                if real is None:
                    raise RuntimeError("the build returned no app")
            except BaseException:  # noqa: BLE001  (whatever went wrong, say so and try again)
                self._failed = True
                log.exception(
                    "The app could not start (try %d). Trying again in %d seconds.",
                    attempt,
                    round(self._retry),
                )
                self._sleep(self._retry)
                continue
            self._real = real
            self._failed = False
            self._ready.set()
            log.info("The app is ready (%.1f seconds after it began to start).", self._clock() - began)
            return

    @property
    def ready(self) -> bool:
        """Whether the real app is built and answering."""
        return self._real is not None

    def wait_until_ready(self, timeout: float | None = None) -> bool:
        """Wait for the real app. Returns whether it is ready."""
        return self._ready.wait(timeout)

    # -- answering --------------------------------------------------------

    def __call__(self, environ: dict, start_response: Callable) -> Iterable[bytes]:
        real = self._real
        if real is None:
            self._ensure_building()
            remaining = self._patience - (self._clock() - self._began)
            if remaining > 0:
                self._ready.wait(remaining)
            real = self._real
        if real is not None:
            return real(environ, start_response)
        return self._stand_in(environ, start_response)

    def _note_slowness(self) -> None:
        """Say in the log that the app has been starting for a long while (at most once a minute)."""
        waited = self._clock() - self._began
        if self._failed or waited < SLOW_SECONDS or waited - self._said_slow_at < 60:
            return
        self._said_slow_at = waited
        log.warning("The app has been starting for %d seconds and is not ready yet.", waited)

    def _stand_in(self, environ: dict, start_response: Callable) -> Iterable[bytes]:
        self._note_slowness()
        failed = self._failed
        path = environ.get("PATH_INFO") or "/"
        method = (environ.get("REQUEST_METHOD") or "GET").upper()
        if path == "/healthz":
            body = json.dumps({"ok": not failed, "starting": True}).encode("utf-8")
            content_type = "application/json"
            status = "500 Internal Server Error" if failed else "200 OK"
        else:
            body = FAILED_PAGE if failed else STARTING_PAGE
            content_type = "text/html; charset=utf-8"
            if failed:
                status = "500 Internal Server Error"
            elif path == "/" and method in ("GET", "HEAD"):
                status = "200 OK"
            else:
                status = "503 Service Unavailable"
        headers = [
            ("Content-Type", content_type),
            ("Content-Length", str(len(body))),
            ("Cache-Control", "no-store"),
            ("X-Robots-Tag", "noindex"),
        ]
        if not status.startswith("200"):
            headers.append(("Retry-After", str(REFRESH_SECONDS)))
        start_response(status, headers)
        return [b"" if method == "HEAD" else body]
