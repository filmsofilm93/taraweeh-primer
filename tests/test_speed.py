"""Faster pages (Qasim, 13 Dec 2026: "the launch and refresh time for the app is very
slow, do some optimization work here"). See app/speed.py for what was measured.

Compression, addresses that carry a file's version, how long a browser may keep a
file, "not modified" for a page that has not changed, and the warm-up after a start.
"""

from __future__ import annotations

import gzip
import re
from pathlib import Path

import helpers_reader as h
from app import speed

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "app" / "static"
GZIP = {"Accept-Encoding": "gzip, deflate, br"}


def static_address(page: str, name: str) -> str:
    found = re.search(r'="(/static/' + re.escape(name) + r'\?v=[0-9a-f]{10})"', page)
    assert found, name
    return found.group(1)


def test_style_sheets_and_scripts_carry_their_version(client, session):
    h.make_mosque(session)
    h.seed_night_one(session)
    page = client.get("/m/test/tonight").get_data(as_text=True)
    for name in ("css/reader.css", "css/tokens.css", "js/day.js"):
        address = static_address(page, name)
        assert address.endswith("?v=" + speed.file_version(str(STATIC), name))
    # Only style sheets and scripts: a picture or a font keeps its plain address.
    assert re.search(r'/static/img/[^"?]+"', page)


def test_a_versioned_file_is_kept_for_a_year_and_compressed(client, session):
    h.make_mosque(session)
    h.seed_night_one(session)
    page = client.get("/m/test/tonight").get_data(as_text=True)
    address = static_address(page, "css/reader.css")
    plain = (STATIC / "css" / "reader.css").read_bytes()

    sent = client.get(address, headers=GZIP)
    assert sent.status_code == 200
    assert sent.headers["Content-Encoding"] == "gzip"
    assert sent.cache_control.max_age == speed.YEAR
    assert sent.cache_control.public and sent.cache_control.immutable
    assert not sent.cache_control.no_cache
    assert "Accept-Encoding" in sent.headers["Vary"]
    assert gzip.decompress(sent.get_data()) == plain
    assert int(sent.headers["Content-Length"]) == len(sent.get_data()) < len(plain) / 2

    # A browser that takes no gzip gets the file as it is.
    as_is = client.get(address)
    assert "Content-Encoding" not in as_is.headers
    assert as_is.get_data() == plain

    # The ETag of the compressed file still answers "not modified".
    again = client.get(address, headers={**GZIP, "If-None-Match": sent.headers["ETag"]})
    assert again.status_code == 304 and again.get_data() == b""


def test_fonts_are_kept_for_a_month_and_never_changed(client):
    name = "fonts/kfgqpc-hafs-uthmanic-v22.woff2"
    sent = client.get("/static/" + name, headers=GZIP)
    assert sent.status_code == 200
    assert "Content-Encoding" not in sent.headers
    assert sent.get_data() == (STATIC / name).read_bytes()
    assert sent.cache_control.max_age == speed.MONTH and sent.cache_control.public


def test_other_files_without_a_version_are_kept_for_a_day(client):
    sent = client.get("/static/css/reader.css")
    assert sent.cache_control.max_age == speed.DAY
    assert not sent.cache_control.immutable


def test_a_reader_page_is_compressed_and_answers_not_modified(client, session):
    h.make_mosque(session)
    h.seed_night_one(session)
    plain = client.get("/m/test/tonight")
    sent = client.get("/m/test/tonight", headers=GZIP)
    assert sent.headers["Content-Encoding"] == "gzip"
    assert gzip.decompress(sent.get_data()) == plain.get_data()
    # Still checked on every visit: tonight changes at noon and when the lead moves it.
    assert sent.cache_control.no_cache
    assert "Accept-Encoding" in sent.headers["Vary"] and "Cookie" in sent.headers["Vary"]
    assert sent.headers["ETag"]

    again = client.get("/m/test/tonight", headers={**GZIP, "If-None-Match": sent.headers["ETag"]})
    assert again.status_code == 304 and again.get_data() == b""
    stale = client.get("/m/test/tonight", headers={**GZIP, "If-None-Match": 'W/"another"'})
    assert stale.status_code == 200 and stale.get_data() == sent.get_data()


def test_only_a_no_cache_page_gets_a_tag(client):
    # The home page sets no caching of its own: it is compressed and left untagged.
    sent = client.get("/", headers=GZIP)
    assert sent.status_code == 200
    assert sent.headers["Content-Encoding"] == "gzip"
    assert "ETag" not in sent.headers
    assert not sent.cache_control.no_cache and not sent.cache_control.max_age


def test_a_small_answer_is_not_compressed(client):
    sent = client.get("/healthz", headers=GZIP)
    assert sent.status_code == 200 and "Content-Encoding" not in sent.headers


def test_an_error_page_is_not_tagged(client):
    sent = client.get("/m/no-such-mosque/tonight", headers=GZIP)
    assert sent.status_code == 404
    assert "ETag" not in sent.headers


def test_the_first_pages_are_warmed_up_after_a_start(app, monkeypatch):
    asked = []

    class Client:
        def get(self, path, headers=None):
            asked.append(path)

    monkeypatch.setattr(app, "test_client", lambda: Client())
    speed.warm(app)
    assert asked == list(speed.WARM_PATHS)
    assert "/" in asked and "/m/demo/tonight" in asked


def test_a_failed_warm_up_is_logged_and_nothing_else(app, monkeypatch, caplog):
    def broken():
        raise RuntimeError("no client")

    monkeypatch.setattr(app, "test_client", broken)
    speed.warm(app)
    assert "did not finish" in caplog.text


def test_the_published_app_warms_up_after_it_is_built():
    main = (ROOT / "main.py").read_text(encoding="utf-8")
    assert "app = boot.Starting(build_and_warm)" in main
    assert "target=speed.warm" in main and "daemon=True" in main
