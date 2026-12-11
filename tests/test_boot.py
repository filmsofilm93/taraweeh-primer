"""The stand-in that answers while the app is starting (``boot.py``), and the entry point that uses it.

A host lets a published app go live only if its home page answers within a few
seconds, and a first start (the whole Quran into a new database) takes longer.
So: an answer at once while the app is built in the background, the real app
as soon as it is there, and a failed build said plainly and tried again.

Every test but the last uses made-up builds that the test lets finish when it
wants to. The last one starts the real app, in a process of its own, on a
database file in a temporary folder; it uses no key and no network.
"""

from __future__ import annotations

import ast
import json
import logging
import os
import sqlite3
import subprocess
import sys
import threading
from pathlib import Path

import pytest

import boot
from app.quran_meta import get_meta

REPO = Path(__file__).resolve().parent.parent


# -- helpers ------------------------------------------------------------------


def ask(app, path: str = "/", method: str = "GET"):
    """One request, the way a server program makes it. Returns (status, headers, body)."""
    seen: dict = {}

    def start_response(status, headers, exc_info=None):
        seen["status"], seen["headers"] = status, dict(headers)

    environ = {"REQUEST_METHOD": method, "PATH_INFO": path, "QUERY_STRING": "", "wsgi.url_scheme": "http"}
    body = b"".join(app(environ, start_response))
    return seen["status"], seen["headers"], body


def the_real_app(environ, start_response):
    start_response("200 OK", [("Content-Type", "text/plain")])
    return [b"the real app at " + environ["PATH_INFO"].encode("utf-8")]


class Build:
    """A build the test controls.

    Each call waits for the test's go-ahead, then gives the next outcome: an
    app to return or an exception to raise. The last outcome repeats.
    """

    def __init__(self, *outcomes) -> None:
        self.outcomes = outcomes or (the_real_app,)
        self.calls = 0
        self.go = threading.Event()

    def __call__(self):
        self.calls += 1
        outcome = self.outcomes[min(self.calls, len(self.outcomes)) - 1]
        assert self.go.wait(30), "the test never let the build finish"
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


@pytest.fixture()
def build():
    """Makes builds, and lets every one of them finish when the test is over."""
    made: list[Build] = []

    def make(*outcomes) -> Build:
        made.append(Build(*outcomes))
        return made[-1]

    yield make
    for one in made:
        one.go.set()


def never_waiting(build_, **options) -> boot.Starting:
    """A stand-in whose requests never wait for the app: they get the answer of the moment."""
    return boot.Starting(build_, patience=0, **options)


# -- while the app is being built --------------------------------------------------


def test_while_the_app_is_being_built_the_home_page_and_the_health_check_say_starting(build):
    app = never_waiting(build())

    status, headers, body = ask(app, "/")
    assert status == "200 OK"
    assert headers["Content-Type"] == "text/html; charset=utf-8"
    assert body == boot.STARTING_PAGE and b"Taraweeh Primer is starting" in body
    assert headers["Content-Length"] == str(len(body))
    # Nothing keeps a copy of this page, and no search engine lists it.
    assert headers["Cache-Control"] == "no-store" and headers["X-Robots-Tag"] == "noindex"
    # The browser looks again by itself.
    assert f'<meta http-equiv="refresh" content="{boot.REFRESH_SECONDS}">'.encode() in body

    status, headers, body = ask(app, "/healthz")
    assert status == "200 OK" and headers["Content-Type"] == "application/json"
    assert json.loads(body) == {"ok": True, "starting": True}
    assert not app.ready


def test_any_other_request_is_asked_to_come_back_in_a_moment(build):
    app = never_waiting(build())

    for path, method in (("/m/some-masjid/tonight", "GET"), ("/new", "GET"), ("/", "POST"), ("/m/x/edit", "POST")):
        status, headers, body = ask(app, path, method)
        assert status == "503 Service Unavailable", (path, method)
        assert headers["Retry-After"] == str(boot.REFRESH_SECONDS)
        assert body == boot.STARTING_PAGE

    # A HEAD request gets the home page's answer without the page.
    status, headers, body = ask(app, "/", "HEAD")
    assert status == "200 OK" and body == b""


def test_the_starting_page_holds_nothing_the_visitor_sent(build):
    app = never_waiting(build())
    _, _, body = ask(app, '/m/<script>alert("x")</script>/tonight')
    assert body == boot.STARTING_PAGE and b"script" not in body


# -- once it is built ----------------------------------------------------------------


def test_once_the_app_is_built_every_request_goes_to_it_untouched(build):
    answer = [b"exactly this"]
    seen = []

    def real(environ, start_response):
        seen.append((environ, start_response))
        return answer

    job = build(real)
    app = never_waiting(job)
    job.go.set()
    assert app.wait_until_ready(30) and app.ready

    environ, start_response = {"REQUEST_METHOD": "POST", "PATH_INFO": "/m/x/edit"}, object()
    # The very objects go in and come out: the server program closes what the app returned.
    assert app(environ, start_response) is answer
    assert seen == [(environ, start_response)]


def test_the_health_check_is_the_real_apps_own_once_it_is_built(build):
    job = build()
    app = never_waiting(job)
    job.go.set()
    assert app.wait_until_ready(30)
    assert ask(app, "/healthz") == ("200 OK", {"Content-Type": "text/plain"}, b"the real app at /healthz")


def test_the_app_is_built_once_however_many_requests_come_in(build):
    job = build()
    app = never_waiting(job)
    for _ in range(5):
        ask(app, "/")
    job.go.set()
    assert app.wait_until_ready(30)
    for _ in range(5):
        assert ask(app, "/")[2] == b"the real app at /"
    assert job.calls == 1


# -- the first moments: a restart should not show ------------------------------------


def test_a_request_in_the_first_moments_waits_for_the_app(build):
    job = build()
    # A clock that stands still: every request is "in the first moments".
    app = boot.Starting(job, patience=60, clock=lambda: 100.0)
    threading.Timer(0.05, job.go.set).start()
    # Without the wait this would be the "starting" page.
    assert ask(app, "/m/some-masjid/tonight") == ("200 OK", {"Content-Type": "text/plain"}, b"the real app at /m/some-masjid/tonight")


def test_after_the_first_moments_nobody_is_kept_waiting(build):
    now = {"t": 100.0}
    app = boot.Starting(build(), patience=60, clock=lambda: now["t"])
    now["t"] += 61  # the build has been running for longer than the patience

    got: list = []
    request = threading.Thread(target=lambda: got.append(ask(app, "/")), daemon=True)
    request.start()
    request.join(10)
    assert got, "the request waited for an app that is nowhere near ready"
    assert got[0][0] == "200 OK" and got[0][2] == boot.STARTING_PAGE


def test_a_start_that_takes_very_long_is_noted_in_the_log_once_a_minute(build, caplog):
    now = {"t": 0.0}
    app = boot.Starting(build(), patience=0, clock=lambda: now["t"])

    def lines() -> int:
        return caplog.text.count("The app has been starting for")

    with caplog.at_level(logging.WARNING, logger="boot"):
        now["t"] = boot.SLOW_SECONDS - 1
        ask(app, "/")
        assert lines() == 0
        now["t"] = 200.0
        ask(app, "/")
        ask(app, "/healthz")
        assert lines() == 1 and "starting for 200 seconds and is not ready yet" in caplog.text
        now["t"] = 259.0
        ask(app, "/")
        assert lines() == 1
        now["t"] = 261.0
        ask(app, "/")
        assert lines() == 2


# -- a build that fails -----------------------------------------------------------------


def test_a_build_that_fails_is_logged_and_tried_again_until_it_works(build, caplog):
    job = build(RuntimeError("the database is not answering"), the_real_app)
    asleep, wake = threading.Event(), threading.Event()
    waits: list[float] = []

    def sleep(seconds: float) -> None:
        waits.append(seconds)
        asleep.set()
        assert wake.wait(30), "the test never woke the stand-in"

    job.go.set()
    with caplog.at_level(logging.INFO, logger="boot"):
        app = never_waiting(job, retry=15, sleep=sleep)
        assert asleep.wait(30)

        # It failed: every page says so, plainly, and the health check is not "ok".
        for path in ("/", "/m/some-masjid/tonight"):
            status, headers, body = ask(app, path)
            assert status == "500 Internal Server Error"
            assert body == boot.FAILED_PAGE and b"could not start" in body
            assert headers["Cache-Control"] == "no-store"
        status, _, body = ask(app, "/healthz")
        assert status == "500 Internal Server Error" and json.loads(body) == {"ok": False, "starting": True}
        # The reason is in the log, with which try it was and when the next one is.
        assert "The app could not start (try 1). Trying again in 15 seconds." in caplog.text
        assert "the database is not answering" in caplog.text

        # It tries again after the wait, and this time the app is there.
        wake.set()
        assert app.wait_until_ready(30)
    assert waits == [15] and job.calls == 2
    assert ask(app, "/")[2] == b"the real app at /"
    assert "The app is ready" in caplog.text


def test_a_build_that_returns_nothing_counts_as_failed(build, caplog):
    job = build(None, the_real_app)
    asleep, wake = threading.Event(), threading.Event()

    def sleep(seconds: float) -> None:
        asleep.set()
        assert wake.wait(30), "the test never woke the stand-in"

    job.go.set()
    with caplog.at_level(logging.INFO, logger="boot"):
        app = never_waiting(job, sleep=sleep)
        assert asleep.wait(30)
        assert ask(app, "/")[0] == "500 Internal Server Error" and not app.ready
        assert "the build returned no app" in caplog.text
        wake.set()
        assert app.wait_until_ready(30)
    assert ask(app, "/")[2] == b"the real app at /"


# -- a server told to load the app before it makes its workers ---------------------


def test_a_worker_process_made_after_loading_builds_the_app_for_itself(build, caplog):
    stuck, mine = build(), build()
    builds = iter([stuck, mine])
    app = boot.Starting(lambda: next(builds)(), patience=60, clock=lambda: 100.0)
    # What a worker made by "--preload" sees: the stand-in, in a process that is
    # not the one that began the build, without the thread that was doing it.
    app._pid = os.getpid() + 1
    mine.go.set()
    with caplog.at_level(logging.WARNING, logger="boot"):
        assert ask(app, "/")[2] == b"the real app at /"
    assert "without --preload" in caplog.text
    assert stuck.calls == 1 and mine.calls == 1


# -- cheap to load, which is the whole point ------------------------------------------


def top_level_imports(path: Path) -> set[str]:
    """The modules a file loads the moment it is loaded itself (not those inside its functions)."""
    names: set[str] = set()
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            names.add((node.module or "").split(".")[0])
    return names


def test_boot_and_the_top_of_main_load_nothing_but_the_standard_library():
    # Loading "app" brings in Flask, SQLAlchemy and the database driver: on a
    # small server that alone can use up the seconds a host's check allows.
    assert top_level_imports(REPO / "boot.py") <= sys.stdlib_module_names
    assert top_level_imports(REPO / "main.py") <= sys.stdlib_module_names | {"boot"}


# -- the real thing ---------------------------------------------------------------------

_AS_A_SERVER_WOULD = r"""
import io, json, sys

import main  # the way a server program loads the app: this has to come back at once


def ask(path):
    seen = {}
    environ = {
        "REQUEST_METHOD": "GET", "PATH_INFO": path, "QUERY_STRING": "", "SERVER_NAME": "localhost",
        "SERVER_PORT": "80", "HTTP_HOST": "localhost", "SERVER_PROTOCOL": "HTTP/1.1",
        "wsgi.version": (1, 0), "wsgi.url_scheme": "http", "wsgi.input": io.BytesIO(),
        "wsgi.errors": sys.stderr, "wsgi.multithread": True, "wsgi.multiprocess": False,
        "wsgi.run_once": False,
    }
    result = main.app(environ, lambda status, headers, exc_info=None: seen.update(status=status))
    try:
        body = b"".join(result)
    finally:
        if hasattr(result, "close"):
            result.close()
    return seen["status"], body.decode("utf-8")


main.app._patience = 0  # the answer of this very moment, not a wait for the app
at_once = ask("/healthz"), ask("/")[0], ask("/m/demo/tonight")[0]
ready = main.app.wait_until_ready(240)
health, home = ask("/healthz"), ask("/")
print(json.dumps({
    "at_once": at_once, "ready": ready, "health": health,
    "home_status": home[0], "home_is_the_app": "is starting" not in home[1] and "Taraweeh Primer" in home[1],
}))
"""


def test_the_entry_point_answers_at_once_and_hands_over_to_the_real_app(tmp_path):
    env = dict(os.environ)
    env.update({
        "DATABASE_URL": f"sqlite:///{tmp_path / 'served.db'}",
        "START_WORKER": "0", "DEMO_PIN": "", "SECRET_KEY": "test", "PYTHONDONTWRITEBYTECODE": "1",
    })
    for key in ("QAF_API_KEY", "PRIMER_ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY", "QF_CLIENT_ID", "QF_CLIENT_SECRET"):
        env[key] = ""
    done = subprocess.run(
        [sys.executable, "-c", _AS_A_SERVER_WOULD], cwd=REPO, env=env, capture_output=True, text=True, timeout=300
    )
    assert done.returncode == 0, done.stderr[-2000:]
    said = json.loads(done.stdout.strip().splitlines()[-1])

    # Before the app is built: "starting" for the health check and the home page, "come back" for a mosque page.
    health, home_status, mosque_status = said["at_once"]
    assert health[0] == "200 OK" and json.loads(health[1]) == {"ok": True, "starting": True}
    assert home_status == "200 OK" and mosque_status == "503 Service Unavailable"

    # Then the real app, on the database it was given.
    assert said["ready"] is True
    assert said["health"][0] == "200 OK" and json.loads(said["health"][1]) == {"database": "sqlite", "ok": True}
    assert said["home_status"] == "200 OK" and said["home_is_the_app"]
    # It was a real first start: the whole Quran is in that database now.
    with sqlite3.connect(tmp_path / "served.db") as stored:
        assert stored.execute("select count(*) from verse").fetchone()[0] == get_meta().total_verses
    # The start-up notes are still written, and the stand-in says when the app was ready.
    assert "Database: a SQLite file on this machine" in done.stderr
    assert "The app is ready" in done.stderr and "start-up step failed" not in done.stderr
