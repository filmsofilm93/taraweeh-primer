"""The lead's pages: home, create a mosque, the edit page, retry and the door poster.

Generation is never run here: the calls the pages make into ``app.generation``
are replaced with recorders. The schedule is the real one.
"""

from __future__ import annotations

import json
import re
from datetime import date, timedelta
from pathlib import Path

import pytest
import segno
from markupsafe import escape
from sqlalchemy import func, select

from app import generation, nights, providers, schedule, security, versions
from app.config import reset_settings
from app.i18n import t
from app.models import EventLog, Mosque, NightSnapshot, Override, Primer
from app.quran_meta import QUARTER_COUNT, get_meta
from app.routes import lead
import helpers_reader as h
from helpers_lead import (
    OTHER_PIN,
    PIN,
    SETUP_CODE,
    make_mosque,
    new_mosque_form,
    post,
    qr_decode,
    qr_matrix_from_svg,
    read_cookie_without_key,
    session_cookies,
    sign_in,
)


@pytest.fixture()
def queued(monkeypatch):
    """Stands in for generation.enqueue_for_mosque and records the slugs it was asked for."""
    calls: list[str] = []
    monkeypatch.setattr(
        generation, "enqueue_for_mosque", lambda session, mosque: calls.append(mosque.slug) or []
    )
    return calls


@pytest.fixture()
def setup_code(monkeypatch):
    monkeypatch.setenv("SETUP_CODE", SETUP_CODE)
    monkeypatch.setenv("REPORT_EMAIL", "help@example.org")
    reset_settings()
    yield SETUP_CODE
    monkeypatch.undo()
    reset_settings()


@pytest.fixture()
def no_setup_code(monkeypatch):
    monkeypatch.setenv("SETUP_CODE", "")
    reset_settings()
    yield
    monkeypatch.undo()
    reset_settings()


def mosques(session) -> list[Mosque]:
    session.expire_all()
    return list(session.scalars(select(Mosque).order_by(Mosque.id)))


def text(response) -> str:
    return response.get_data(as_text=True)


def words(response) -> str:
    """The page as a reader sees it: no tags, single spaces."""
    return words_of(text(response))


def words_of(page: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", page).split()).replace("&#39;", "'")


META = get_meta()


def picker_html(page: str, name: str) -> str:
    """The surah list and ayah box of one picker ("from" or "end") on the edit page."""
    found = re.search(rf'data-verse-picker="{name}".*?name="{name}_ayah"[^>]*>', page, re.S)
    assert found, f"no {name} picker on the page"
    return found.group(0)


def picked(page: str, name: str) -> str:
    """The verse a picker shows, as "surah:ayah"."""
    picker = picker_html(page, name)
    chosen = re.findall(r'<option value="(\d+)"[^>]*\bselected\b', picker)
    ayah = re.search(rf'name="{name}_ayah"[^>]*\bvalue="(\d*)"', picker, re.S)
    assert len(chosen) <= 1 and ayah
    return f"{chosen[0] if chosen else ''}:{ayah.group(1)}"


def hidden(page: str, name: str) -> str:
    return re.search(rf'<input type="hidden" name="{name}" value="([^"]*)"', page).group(1)


def range_form(start: str, end: str, action: str = "save", **more) -> dict:
    """The range form as the page sends it: both pickers, and what they held when the page was drawn."""
    from_surah, from_ayah = start.split(":")
    end_surah, end_ayah = end.split(":")
    form = {
        "form": "range",
        "action": action,
        "from_surah": from_surah,
        "from_ayah": from_ayah,
        "end_surah": end_surah,
        "end_ayah": end_ayah,
    }
    form.update(more)
    return form


def override_rows(session) -> list[tuple[int, str | None, str]]:
    session.expire_all()
    return [(o.night, o.start_key, o.end_key) for o in session.scalars(select(Override).order_by(Override.night))]


# -- home ----------------------------------------------------------------------


def test_home_says_what_the_app_is_and_offers_to_set_up_a_mosque(client):
    page = text(client.get("/"))
    assert "Your companion for every night of taraweeh" in page
    assert 'href="/new"' in page
    assert "/m/demo/tonight" not in page


def test_home_links_to_the_demo_once_it_exists(client, session):
    make_mosque(session, "demo", name="Demo Masjid", fixed_night=8)
    assert 'href="/m/demo/tonight"' in text(client.get("/"))


def menu_items(page: str) -> list[tuple[str, str]]:
    """The home menu's items in order: each one's address (or "times" for the prayer
    times' button) and its name."""
    menu = page.split('<nav class="home-menu" aria-labelledby="home-menu-title">', 1)[1].split("</nav>", 1)[0]
    found = re.findall(r'<li[^>]*>(?:<a class="home-tile[^"]*" href="([^"]+)"|<button type="button" class="home-tile" '
                       r'data-open-times aria-controls="day-times")>\s*<span class="home-tile__icon">.*?</span>'
                       r'<span class="home-tile__name">([^<]+)</span><span class="home-tile__line">[^<]+</span>',
                       menu, flags=re.DOTALL)
    return [(href or "times", name.replace("&#39;", "'")) for href, name in found]


def test_home_opens_on_a_menu_of_the_features_with_the_taraweeh_tracker(client, session):
    """Qasim, 13 Dec 2026: "create an intuitive menu on the home page to access all the different
    key features and make the taraweeh tracker a part of that menu. Do not land on the home page
    like this." With the demo mosque every feature opens on its pages; the tracker is its
    progress page."""
    make_mosque(session, "demo", name="Demo Masjid", fixed_night=8)
    page = text(client.get("/"))
    hero = page.split('<section class="home-hero">', 1)[1].split("</section>", 1)[0]
    assert '<nav class="home-menu"' in hero
    # The menu's heading names it for screen readers only: no title shows (Qasim, 14 Dec 2026).
    assert '<h2 class="home-menu__title" id="home-menu-title"><span class="home-menu__label">Menu</span></h2>' in hero
    assert "demo mosque" not in hero.lower() and "demo masjid" not in hero.lower()
    assert menu_items(page) == [
        ("/m/demo/tonight", "Tonight"),
        ("/m/demo/progress", "Taraweeh tracker"),
        ("/m/demo/plan", "Ramadan plan"),
        ("/m/demo/words", "Words"),
        ("/m/demo/listen", "Listen"),
        ("/m/demo/recite", "Recite"),
        ("times", "Prayer times"),
        ("/m/demo/nights", "Past nights"),
    ]
    # Every address answers.
    for href, _ in menu_items(page):
        if href != "times":
            assert client.get(href).status_code == 200, href
    # Tonight leads; the prayer times' item waits for the script that works the times out.
    assert '<a class="home-tile home-tile--first" href="/m/demo/tonight">' in hero
    assert '<li data-times-item hidden><button type="button" class="home-tile" data-open-times aria-controls="day-times">' in hero
    assert 'id="day-times"' in page
    # One own plan link, under the menu.
    assert page.count('href="/plan"') == 1
    assert h.a11y_problems(page) == []


def test_without_the_demo_the_menu_offers_what_someone_on_their_own_can_use(client):
    # Since 13 Dec 2026 the demo is made at every start, PIN or none (test_demo.py); this is
    # the page when its row is missing all the same (a start-up step that failed).
    page = text(client.get("/"))
    assert '<h2 class="home-menu__title" id="home-menu-title"><span class="home-menu__label">Menu</span></h2>' in page
    assert menu_items(page) == [("/plan", "Your Ramadan plan"), ("times", "Prayer times")]
    assert "/m/demo/" not in page


def test_home_how_it_works_is_a_button_at_the_foot_of_the_first_screen_that_opens_a_sheet(client):
    """Qasim, 13 Dec 2026: "the 'how it works' should be a stylized button in the bottom of the
    screen. there's too much dead space without it." The steps open as a popover: no script.
    Since the menu came, it sits at the foot beside the way to set up a mosque."""
    page = text(client.get("/"))
    language = "en"  # the home page is in English (lead.LANG)
    how = str(escape(t(language, "lead_home_how")))
    hero = page.split('<section class="home-hero">', 1)[1].split("</section>", 1)[0]
    # The button is in the foot, after the menu, beside the gold button.
    opener = '<button type="button" class="home-how-open" popovertarget="how" aria-controls="how">'
    assert hero.count(opener) == 1
    actions = hero.split('<div class="home-actions">', 1)[1].split("</div>", 1)[0]
    assert hero.index("</nav>") < hero.index('<div class="home-actions">')
    assert actions.index('class="btn btn--gold" href="/new"') < actions.index(opener)
    button = hero.split(opener, 1)[1]
    assert f"<span>{how}</span>" in button and button.count('class="icon') == 2
    # The sheet: named by its heading, with a close button that has a name of its own.
    assert page.count('<section class="home-how" id="how" popover aria-labelledby="how-title">') == 1
    sheet = page.split('id="how" popover', 1)[1].split("</section>", 1)[0]
    assert f'<h2 id="how-title">{how}</h2>' in sheet
    close = str(escape(t(language, "reader_close")))
    assert (f'<button type="button" class="home-how__close" popovertarget="how" popovertargetaction="hide" '
            f'aria-label="{close}">') in sheet
    # The same three steps and the line on where the words come from.
    assert sheet.count("<li>") == 3 and '<p class="home-trust-line">' in sheet
    for n in (1, 2, 3):
        assert str(escape(t(language, f"lead_home_step{n}_title"))) in sheet
    assert page.count('popovertarget="how"') == 2
    assert h.a11y_problems(page) == []


def test_the_home_hero_fills_the_screen_and_the_sheet_waits_for_popovers():
    css = (Path(__file__).resolve().parent.parent / "app" / "static" / "css" / "lead.css").read_text(encoding="utf-8")
    flat = " ".join(re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL).split())
    # At least as tall as the screen under the header: a phone's small viewport where the
    # browser knows it, the plain one before it for one that does not.
    hero = flat.split(".home-hero { ", 1)[1].split("}", 1)[0]
    assert hero.index("min-height: calc(100vh - var(--home-top));") < hero.index("min-height: calc(100svh - var(--home-top));")
    assert "display: flex; flex-direction: column;" in hero
    # The words take the room to spare above them, so they sit low.
    assert ".lead .home-hero > .home-title { margin-top: auto; }" in flat
    # The moon takes the height the menu leaves, on a phone and on a wide screen.
    moon = flat.split(".home-hero .cover-moon { ", 1)[1].split("}", 1)[0]
    assert "width: clamp(7rem, calc(100svh - 610px), 14rem);" in moon
    # The menu: two columns on a phone, four on a wide screen, tiles of one width, and a row
    # that is not full in the middle (Qasim: "centered and symmetrical"); a tile is a thumb's size.
    menu = flat.split(".home-menu__list { ", 1)[1].split("}", 1)[0]
    assert "--menu-columns: 2;" in menu and "flex-wrap: wrap; justify-content: center;" in menu
    assert ("flex: 0 0 calc((100% - (var(--menu-columns) - 1) * var(--menu-gap)) / var(--menu-columns));"
            in flat.split(".home-menu__list > li { ", 1)[1].split("}", 1)[0])
    assert "@media (min-width: 52rem) {" in flat and "--menu-columns: 4;" in flat
    # The two buttons at the foot are exactly one width, side by side from 23rem.
    assert "@media (min-width: 23rem) { .lead .home-actions .btn, .lead .home-actions .home-how-open { flex: 0 0 calc(50% - 5px); } }" in flat
    tile = flat.split(".lead .home-tile { ", 1)[1].split("}", 1)[0]
    assert "min-height: 56px;" in tile
    # A target a thumb can find.
    button = flat.split(".lead .home-how-open { ", 1)[1].split("}", 1)[0]
    assert "min-height: 48px;" in button
    # The sheet's own look is for a browser that opens it as one; elsewhere the steps stay on
    # the page and the two buttons, which would do nothing, are not shown.
    assert "@supports selector(:popover-open) { .lead .home-how[popover] { position: fixed;" in flat
    assert "@supports not selector(:popover-open) { .lead .home-how-open, .lead .home-how__close { display: none; } }" in flat
    assert ".lead .home-how[popover]::backdrop {" in flat
    outside, rest = "", flat
    while "@supports selector(:popover-open) {" in rest:
        head, rest = rest.split("@supports selector(:popover-open) {", 1)
        depth, at = 1, 0
        while depth:
            depth += {"{": 1, "}": -1}.get(rest[at], 0)
            at += 1
        outside, rest = outside + head, rest[at:]
    assert "[popover]" not in outside + rest and flat.count("[popover]") >= 3


def metas(page: str) -> dict[str, str]:
    """The page's <meta> tags, by their ``property`` or ``name``."""
    found = re.findall(r'<meta (?:property|name)="([^"]+)" content="([^"]*)"', page)
    return {name: content.replace("&#39;", "'") for name, content in found}


def test_home_has_the_tags_a_chat_app_reads_for_a_link_preview(client):
    page = text(client.get("/"))
    tags = metas(page)
    assert tags["og:title"] == "Layali: Your companion for every night of taraweeh"
    assert tags["twitter:title"] == tags["og:title"]
    assert tags["description"] == tags["og:description"] == tags["twitter:description"]
    assert "what your mosque will recite tonight" in tags["description"]
    assert tags["og:type"] == "website" and tags["og:site_name"] == "Layali"
    assert tags["og:url"] == "http://localhost/"
    assert '<link rel="canonical" href="http://localhost/">' in page
    # One fixed picture, 1200 by 630, at a full address.
    # (Its address ends in a mark that changes when the file does: tests/test_og.py.)
    assert tags["og:image"].split("?v=")[0] == "http://localhost/static/img/home-preview.png"
    assert tags["twitter:image"] == tags["og:image"]
    assert (tags["og:image:width"], tags["og:image:height"]) == ("1200", "630")
    assert tags["twitter:card"] == "summary_large_image"
    assert tags["og:image:alt"]
    # The home page may be found by search; nothing on it says otherwise.
    assert "robots" not in tags
    picture = client.get("/static/img/home-preview.png")
    assert picture.status_code == 200 and picture.mimetype == "image/png"


def test_homes_preview_uses_the_public_address_in_production(client, monkeypatch):
    try:
        monkeypatch.setenv("BASE_URL", "https://primer.example.org/")
        reset_settings()
        tags = metas(text(client.get("/")))
    finally:
        monkeypatch.undo()
        reset_settings()
    assert tags["og:url"] == "https://primer.example.org/"
    assert tags["og:image"].split("?v=")[0] == "https://primer.example.org/static/img/home-preview.png"


# -- the two files asked for by name ---------------------------------------------------


def test_favicon_ico_answers_with_the_apps_icon(client):
    answer = client.get("/favicon.ico")
    assert answer.status_code == 200
    assert answer.mimetype == "image/svg+xml"
    icon = Path(lead.__file__).resolve().parents[1] / "static" / "img" / "icon.svg"
    assert answer.data == icon.read_bytes()
    assert "max-age" in answer.headers["Cache-Control"]
    answer.close()


def robots_rules(client) -> tuple[list[str], list[str]]:
    answer = client.get("/robots.txt")
    assert answer.status_code == 200 and answer.mimetype == "text/plain"
    lines = [line.strip() for line in text(answer).splitlines() if line.strip()]
    assert lines[0] == "User-agent: *"
    allowed = [line.split(": ", 1)[1] for line in lines if line.startswith("Allow: ")]
    refused = [line.split(": ", 1)[1] for line in lines if line.startswith("Disallow: ")]
    assert len(allowed) + len(refused) == len(lines) - 1
    return allowed, refused


def robots_refuses(refused: list[str], path: str) -> bool:
    """Whether a crawler that follows robots.txt (RFC 9309: * is any run of characters) stays away."""
    return any(re.match(re.escape(rule).replace(r"\*", ".*"), path) for rule in refused)


def test_robots_txt_closes_every_lead_page_and_leaves_the_shared_pages_open(app, client):
    allowed, refused = robots_rules(client)
    assert allowed == ["/$"]  # the home page
    # Every page of the lead blueprint under /m/ is closed, and so is /new ...
    lead_paths = [
        rule.rule.replace("<slug>", "some-masjid")
        for rule in app.url_map.iter_rules()
        if rule.endpoint.startswith("lead.") and rule.rule.startswith("/m/")
    ]
    assert len(lead_paths) >= 7
    for path in lead_paths + ["/new", "/m/some-masjid/edit?x=1", "/m/demo/prep?night=3"]:
        assert robots_refuses(refused, path), path
    # ... while what a pasted share link needs stays open to the chat apps that obey this file.
    for path in ("/", "/m/some-masjid/tonight", "/m/some-masjid/night/3", "/m/some-masjid/nights",
                 "/og/some-masjid/3.png", "/static/img/home-preview.png", "/favicon.ico"):
        assert not robots_refuses(refused, path), path


def test_mosque_pages_ask_search_engines_not_to_list_them(client, session):
    make_mosque(session)
    for path in ("/m/test-masjid/tonight", "/m/test-masjid/nights", "/m/test-masjid/pin",
                 "/og/test-masjid/3.png", "/m/nobody/tonight"):
        assert client.get(path).headers["X-Robots-Tag"] == "noindex", path
    for path in ("/", "/healthz", "/robots.txt", "/static/img/icon.svg"):
        answer = client.get(path)
        assert "X-Robots-Tag" not in answer.headers, path
        answer.close()


# -- create a mosque ---------------------------------------------------------------


def test_without_a_setup_code_anyone_can_set_up_a_mosque(client, session, no_setup_code, queued):
    """Qasim, 14 Dec 2026: "i want it open to everybody. this is just a demo that anyone can
    set up and experience what it's like to run the mosque"."""
    page = client.get("/new")
    assert page.status_code == 200
    assert "<form" in text(page) and 'name="setup_code"' not in text(page)
    form = new_mosque_form(first_night="2026-12-10")
    del form["setup_code"]
    made = post(client, "/new", form)
    assert made.status_code == 200
    assert len(mosques(session)) == 1


def test_the_form_asks_for_everything(client, setup_code):
    page = text(client.get("/new"))
    for name in ("setup_code", "name", "city", "timezone", "preset", "first_night", "pin"):
        assert f'name="{name}"' in page
    assert 'value="America/Edmonton"' in page and 'value="Asia/Karachi"' in page
    for preset in nights.PRESETS:
        assert f'value="{preset}"' in page
    assert SETUP_CODE not in page


@pytest.mark.parametrize("code", ["", "wrong-code", SETUP_CODE + "x", SETUP_CODE[:-1]])
def test_a_missing_or_wrong_setup_code_creates_nothing(client, session, setup_code, queued, code):
    refused = post(client, "/new", new_mosque_form(setup_code=code, first_night="2026-12-10"))
    assert refused.status_code == 403
    assert "setup code is not right" in text(refused)
    assert mosques(session) == [] and queued == []
    # What was typed is kept, except the code and the PIN.
    assert 'value="Masjid An-Noor"' in text(refused)
    assert PIN not in text(refused)


def test_wrong_setup_codes_are_rate_limited(client, session, setup_code, queued):
    form = new_mosque_form(setup_code="wrong-code", first_night="2026-12-10")
    for _ in range(security.MAX_PIN_FAILS):
        assert post(client, "/new", form).status_code == 403
    # Now even the right code has to wait.
    locked = post(client, "/new", new_mosque_form(first_night="2026-12-10"))
    assert locked.status_code == 429
    assert mosques(session) == []
    kinds = set(session.scalars(select(EventLog.kind)))
    assert kinds == {security.SETUP_FAIL}


def test_creating_a_mosque(client, session, setup_code, queued):
    today = date.today().isoformat()
    done = post(client, "/new", new_mosque_form(first_night=today))
    # The answer to the form is the confirmation page itself: nothing redirects.
    assert done.status_code == 200
    assert "Location" not in done.headers
    assert done.headers["Cache-Control"] == "no-store"

    (mosque,) = mosques(session)
    assert (mosque.slug, mosque.name, mosque.city) == ("masjid-an-noor", "Masjid An-Noor", "Calgary")
    assert (mosque.timezone, mosque.preset) == ("America/Edmonton", "juz")
    assert mosque.first_night.isoformat() == today
    assert mosque.show_occasions is False  # off by default for a new mosque
    assert mosque.fixed_night is None
    assert mosque.range_set_at is not None
    # Only a hash of the PIN is stored.
    assert PIN not in mosque.pin_hash and security.check_pin(mosque.pin_hash, PIN)
    assert queued == ["masjid-an-noor"]  # tonight's primer and tomorrow's

    # The confirmation page: both links, the lost-PIN address, and the PIN once.
    page = text(done)
    assert "Masjid An-Noor is set up" in page
    assert "http://localhost/m/masjid-an-noor/tonight" in page
    assert "http://localhost/m/masjid-an-noor/edit" in page
    assert "help@example.org" in page
    assert page.count(PIN) == 1
    assert f'translate="no" data-shown-once="/m/masjid-an-noor/created">{PIN}</p>' in page
    assert "Write it down now" in page

    # Opened again at its own address: everything except the PIN.
    again = client.get("/m/masjid-an-noor/created")
    assert again.status_code == 200 and again.headers["Cache-Control"] == "no-store"
    again = text(again)
    assert PIN not in again and "data-shown-once" not in again
    assert "was shown once" in again and "not shown again" in again
    assert "http://localhost/m/masjid-an-noor/tonight" in again
    assert "http://localhost/m/masjid-an-noor/edit" in again
    # The creator is signed in as the lead.
    assert client.get("/m/masjid-an-noor/edit").status_code == 200


def test_the_new_pin_never_enters_a_cookie(client, session, setup_code, queued):
    """The session cookie is signed, not secret: anyone holding it can read it.

    Every answer of the create flow is checked: each cookie it sets is read
    back without the key, and the PIN is in none of them.
    """
    today = date.today().isoformat()
    form_page = client.get("/new")
    form_id = re.search(r'name="form_id" value="([^"]+)"', text(form_page)).group(1)
    form = new_mosque_form(first_night=today, form_id=form_id)
    answers = [
        form_page,
        post(client, "/new", {**form, "setup_code": "wrong-code"}),  # 403
        post(client, "/new", {**form, "name": ""}),  # 400: a mistake in the form
        post(client, "/new", form),  # 200: created, the PIN is on this page
        post(client, "/new", form),  # 303: the same form again
        client.get("/m/masjid-an-noor/created"),
        client.get("/m/masjid-an-noor/edit"),
        client.get("/m/masjid-an-noor/poster"),
        post(client, "/m/masjid-an-noor/signout"),
        sign_in(client, "masjid-an-noor"),
    ]
    assert [a.status_code for a in answers] == [200, 403, 400, 200, 303, 200, 200, 200, 303, 303]
    assert PIN in text(answers[3])  # the one page that shows it

    read = 0
    for answer in answers:
        for header in answer.headers.getlist("Set-Cookie"):
            assert PIN not in header
        for value in session_cookies(answer):
            inside = read_cookie_without_key(value)
            json.loads(inside)  # it really is the session, readable with no key
            assert PIN not in inside, inside
            read += 1
    assert read >= 3  # the reader above did find and open cookies

    # What the cookie holds after creating: the sign-in mark and which form made which mosque.
    with client.session_transaction() as cookie:
        assert set(cookie) <= {"csrf", "lead", "made", "_flashes", "_fresh"}
        assert cookie["made"] == {form_id: "masjid-an-noor"}
        assert PIN not in json.dumps(dict(cookie))
    # And nothing of the PIN is in any other cookie either.
    for name in ("session", "lang"):
        kept = client.get_cookie(name)
        assert kept is None or PIN not in kept.value


def test_the_same_form_sent_twice_makes_one_mosque_and_shows_the_pin_once(
    client, session, setup_code, queued
):
    """A refresh of the confirmation page, or Back and "send again", sends the same form."""
    today = date.today().isoformat()
    form_id = re.search(r'name="form_id" value="([^"]+)"', text(client.get("/new"))).group(1)
    form = new_mosque_form(first_night=today, form_id=form_id)
    first = post(client, "/new", form)
    assert first.status_code == 200 and PIN in text(first)

    for _ in range(3):
        again = post(client, "/new", form)
        assert again.status_code == 303
        assert again.headers["Location"] == "/m/masjid-an-noor/created"
        assert PIN not in text(again)
    assert [m.slug for m in mosques(session)] == ["masjid-an-noor"]
    assert queued == ["masjid-an-noor"]  # and nothing was queued a second time
    landed = text(client.get("/m/masjid-an-noor/created"))
    assert PIN not in landed and "was shown once" in landed

    # A resend is recognised before the setup code is looked at: it is not a guess.
    assert session.scalar(select(func.count()).select_from(EventLog)) == 0

    # A fresh form (the page opened anew) is a new mosque, as it should be.
    fresh_id = re.search(r'name="form_id" value="([^"]+)"', text(client.get("/new"))).group(1)
    assert fresh_id != form_id
    second = post(client, "/new", new_mosque_form(first_night=today, form_id=fresh_id))
    assert second.status_code == 200
    assert [m.slug for m in mosques(session)] == ["masjid-an-noor", "masjid-an-noor-calgary"]


def test_another_browser_cannot_reuse_a_form_id_to_find_a_mosque(app, client, session, setup_code, queued):
    today = date.today().isoformat()
    form = new_mosque_form(first_night=today, form_id="a-form-id-someone-else-used")
    assert post(client, "/new", form).status_code == 200
    stranger = app.test_client()
    # In a browser that did not send it, the same id is just a new form.
    theirs = post(stranger, "/new", {**form, "name": "Another Masjid"})
    assert theirs.status_code == 200
    assert [m.slug for m in mosques(session)] == ["masjid-an-noor", "another-masjid"]


def test_a_form_kept_through_a_mistake_keeps_its_id(client, session, setup_code, queued):
    today = date.today().isoformat()
    form_id = re.search(r'name="form_id" value="([^"]+)"', text(client.get("/new"))).group(1)
    refused = post(client, "/new", new_mosque_form(first_night=today, form_id=form_id, pin="123"))
    assert refused.status_code == 400
    assert f'name="form_id" value="{form_id}"' in text(refused)
    # An id that is not one of ours is replaced, never echoed into the page.
    planted = '"><script>'
    odd = text(post(client, "/new", new_mosque_form(first_night=today, form_id=planted, pin="123")))
    assert planted not in odd and "&gt;&lt;script&gt;" not in odd
    fresh = re.search(r'name="form_id" value="([^"]+)"', odd).group(1)
    assert re.fullmatch(r"[A-Za-z0-9_-]{16,40}", fresh)
    # The page holds no script beyond those of the same page asked for plainly.
    assert odd.count("<script") == text(client.get("/new")).count("<script")
    assert mosques(session) == []


def test_slugs_are_unique_and_never_a_reserved_word(client, session, setup_code, queued):
    today = date.today().isoformat()
    names = [
        ("Masjid An-Noor", "Calgary"),
        ("Masjid An-Noor", "Calgary"),
        ("Masjid An-Noor", "Red Deer"),
        ("Masjid An-Noor", ""),
        ("Demo", ""),
        ("New", "Edmonton"),
        ("مسجد", ""),  # no Latin letters at all
    ]
    for name, city in names:
        assert post(client, "/new", new_mosque_form(name=name, city=city, first_night=today)).status_code == 200
    slugs = [m.slug for m in mosques(session)]
    assert slugs == [
        "masjid-an-noor",
        "masjid-an-noor-calgary",
        "masjid-an-noor-red-deer",
        "masjid-an-noor-2",
        "demo-2",
        "new-edmonton",
        "masjid",
    ]
    assert len(set(slugs)) == len(slugs)
    assert not set(slugs) & lead.RESERVED_SLUGS


def test_make_slug_shapes(session):
    assert lead.slugify("  Masjid Al-Ḥamd (North)  ") == "masjid-al-hamd-north"
    assert lead.slugify("Édifice Ça") == "edifice-ca"
    assert len(lead.make_slug(session, "A very long mosque name " * 5)) <= lead.MAX_SLUG
    for word in ("demo", "new", "edit", "static", "script", "app"):
        assert lead.make_slug(session, word) not in lead.RESERVED_SLUGS


def test_every_word_the_apps_addresses_use_is_reserved(app):
    """A mosque can never be given a slug that is a word of the app's own addresses.

    Read from the app itself, so a route or a static folder added later
    fails here until its word is reserved.
    """
    words = {"demo"}
    for rule in app.url_map.iter_rules():
        for part in rule.rule.split("/"):
            if part and not part.startswith("<"):
                words.add(part.split(".")[0])  # "favicon.ico" -> "favicon"
    static = Path(app.static_folder)
    words |= {entry.name for entry in static.iterdir() if entry.is_dir()}
    # The names generation.py counts runs under that are not mosques: a mosque
    # called "script" would be left out of the app-wide daily cap.
    words |= {generation.SCRIPT_SCOPE, generation.APP_SCOPE}
    assert {"m", "og", "new", "static", "healthz", "favicon", "robots", "tonight", "nights",
            "night", "print", "edit", "pin", "prep", "poster", "created", "retry", "signout",
            "css", "js", "img", "fonts", "script", "app"} <= words
    assert words <= lead.RESERVED_SLUGS, sorted(words - lead.RESERVED_SLUGS)
    # Every reserved word is one a slug could otherwise be.
    assert all(lead.slugify(word) == word for word in lead.RESERVED_SLUGS)


def test_a_mosque_named_script_does_not_escape_the_app_wide_cap(client, session, setup_code, queued):
    done = post(client, "/new", new_mosque_form(name="Script", city="", first_night=date.today().isoformat()))
    assert done.status_code == 200
    (mosque,) = mosques(session)
    assert mosque.slug == "script-2" and mosque.slug != generation.SCRIPT_SCOPE


@pytest.mark.parametrize(
    "change, field",
    [
        ({"name": ""}, "name"),
        ({"timezone": "Mars/Olympus"}, "timezone"),
        ({"timezone": ""}, "timezone"),
        ({"preset": "weekly"}, "preset"),
        ({"first_night": "soon"}, "first_night"),
        ({"first_night": "0026-12-10"}, "first_night"),
        ({"pin": "12345"}, "pin"),
        ({"pin": "abcdef"}, "pin"),
    ],
)
def test_a_form_with_a_mistake_creates_nothing_and_marks_the_field(
    client, session, setup_code, queued, change, field
):
    form = new_mosque_form(first_night=date.today().isoformat())
    form.update(change)
    refused = post(client, "/new", form)
    assert refused.status_code == 400
    assert f'id="{field}-error"' in text(refused)
    assert mosques(session) == [] and queued == []
    assert SETUP_CODE not in text(refused)


def test_a_generation_cap_at_creation_is_a_friendly_message(client, session, setup_code, monkeypatch):
    def capped(session, mosque):
        raise generation.CapReached("app_day")

    monkeypatch.setattr(generation, "enqueue_for_mosque", capped)
    done = post(client, "/new", new_mosque_form(first_night=date.today().isoformat()))
    assert done.status_code == 200
    assert len(mosques(session)) == 1  # the mosque is saved all the same
    assert "today's limit" in text(done).replace("&#39;", "'")
    assert PIN in text(done)  # and its PIN is still shown, this once
    # The message was shown with the page; it does not turn up again on the next one.
    assert "today's limit" not in text(client.get("/m/masjid-an-noor/edit")).replace("&#39;", "'")


def test_creating_is_paused_after_many_mosques_in_a_day(client, session, setup_code, queued, monkeypatch):
    monkeypatch.setattr(lead, "MAX_NEW_MOSQUES_PER_DAY", 1)
    today = date.today().isoformat()
    assert post(client, "/new", new_mosque_form(first_night=today)).status_code == 200
    paused = post(client, "/new", new_mosque_form(name="Another", first_night=today))
    assert paused.status_code == 429
    assert len(mosques(session)) == 1


# -- the edit page -------------------------------------------------------------------


def test_the_pin_form_sits_on_a_raised_card_like_the_page_it_opens(client, session):
    make_mosque(session)
    page = text(client.get("/m/test-masjid/pin"))
    form = page.split("<form", 1)[1].split("</form>", 1)[0]
    assert form.lstrip().startswith('class="lead-form card"')
    assert 'name="pin"' in form and 'type="submit"' in form


def test_the_edit_page_is_behind_the_pin(client, session):
    make_mosque(session)
    asked = client.get("/m/test-masjid/edit")
    assert asked.status_code == 303
    form = client.get(asked.headers["Location"])
    assert form.status_code == 200 and 'name="pin"' in text(form)
    assert post(client, "/m/test-masjid/edit", {"form": "range"}).status_code == 303
    assert sign_in(client, "test-masjid", OTHER_PIN).status_code == 403
    assert sign_in(client, "test-masjid").status_code == 303
    assert client.get("/m/test-masjid/edit").status_code == 200


def test_the_edit_page_shows_tonight_and_its_controls(client, session):
    make_mosque(session, night=3)
    sign_in(client, "test-masjid")
    page = text(client.get("/m/test-masjid/edit"))
    tonight = nights.compute_nights("juz")[2]
    assert "Night 3" in page
    assert tonight.from_key in page and tonight.to_key in page
    # Two pickers, From and To, each a surah and an ayah. Each lists every surah
    # with the number of ayahs it has, read from the quarters file.
    for name in ("from", "end"):
        picker = picker_html(page, name)
        for number, count in enumerate(META.verse_counts, start=1):
            assert f'<option value="{number}" data-min="1" data-max="{count}"' in picker
        assert f'<option value="{len(META.verse_counts) + 1}"' not in picker
    # They start on tonight's range as it stands, so a lead who only moves the end
    # does not have to touch the start.
    assert picked(page, "from") == tonight.from_key
    assert picked(page, "end") == tonight.to_key
    assert hidden(page, "was_from") == tonight.from_key and hidden(page, "was_end") == tonight.to_key
    assert "This is the plan under" in words_of(page)
    assert "Nothing changes until you press Save" in page  # the one line of help
    assert 'value="reset"' not in page  # tonight is on the plan: nothing to go back to
    for name in ("from_surah", "from_ayah", "end_surah", "end_ayah", "juz", "end_quick",
                 "preset", "first_night", "show_occasions"):
        assert f'name="{name}"' in page
    assert 'href="/m/test-masjid/poster"' in page
    assert "http://localhost/m/test-masjid/tonight" in page
    assert 'href="/m/test-masjid/prep"' in page
    assert 'action="/m/test-masjid/signout"' in page


def test_tonights_range_reads_at_a_glance_from_to_and_how_long(client, session):
    make_mosque(session, night=3)
    sign_in(client, "test-masjid")
    page = text(client.get("/m/test-masjid/edit"))
    tonight = nights.compute_nights("juz")[2]
    # Where it starts and where it ends, side by side, each a surah (its name when stored,
    # its number when not) over its verse key; then the length, the count first.
    strip = page.split('<dl class="range-strip">')[1].split("</dl>")[0]
    assert re.findall(r"<dt>([^<]+)</dt>", strip) == [t("en", "lead_edit_from"), t("en", "lead_edit_to")]
    assert re.findall(r'<strong class="range-strip__key">([\d:]+)</strong>', strip) == [tonight.from_key, tonight.to_key]
    surahs = re.findall(r'<span class="range-strip__surah">([^<]+)</span>', strip)
    assert len(surahs) == 2 and all(name.strip() for name in surahs)
    count = META.count(tonight.from_key, tonight.to_key)
    assert f'<p class="range-length">\n        <strong>{count} ayahs</strong>, {lead.size_words(tonight.from_key, tonight.to_key)}.' in page
    # The two pickers stand one under the other on a rail: the start, then the end.
    assert page.index('<div class="leg leg--from">') < page.index('name="from_surah"') < page.index('<div class="leg leg--to">')
    assert page.index('<div class="leg leg--to">') < page.index('name="end_surah"') < page.index('id="range-preview"')
    # Each quick choice is a list with a button level with its foot.
    assert page.count('<div class="pair pair--end">') == 2


def test_saving_tonights_end_moves_tomorrow(client, session, queued):
    make_mosque(session, night=3)
    sign_in(client, "test-masjid")
    before = nights.compute_nights("juz")
    start = before[2].from_key
    surah, ayah = start.split(":")
    new_end = f"{surah}:{int(ayah) + 20}"

    saved = post(
        client,
        "/m/test-masjid/edit",
        {"form": "range", "action": "save", "end_surah": surah, "end_ayah": int(ayah) + 20},
    )
    assert saved.status_code == 303
    override = session.scalars(select(Override)).one()
    assert (override.night, override.end_key) == (3, new_end)
    assert queued == ["test-masjid"]

    (mosque,) = mosques(session)
    now = schedule.get_schedule(session, mosque)
    assert now.night(3).to_key == new_end
    assert now.night(4).from_key == f"{surah}:{int(ayah) + 21}"
    # Past nights never change.
    assert [(n.from_key, n.to_key) for n in now.nights[:2]] == [
        (n.from_key, n.to_key) for n in before[:2]
    ]
    # The start was left alone, so none is stored: the override is of the end only.
    assert override_rows(session) == [(3, None, new_end)]
    page = text(client.get("/m/test-masjid/edit"))
    assert f"Saved. Tonight now runs from {start} to {new_end}." in page
    assert "You set this end yourself" in page


def test_going_back_to_the_usual_end(client, session, queued):
    make_mosque(session, night=3)
    sign_in(client, "test-masjid")
    usual = nights.compute_nights("juz")[2]
    surah, ayah = usual.from_key.split(":")
    post(client, "/m/test-masjid/edit",
         {"form": "range", "action": "save", "end_surah": surah, "end_ayah": int(ayah) + 5})
    assert session.scalar(select(func.count()).select_from(Override)) == 1
    back = post(client, "/m/test-masjid/edit", {"form": "range", "action": "reset"})
    assert back.status_code == 303
    assert session.scalar(select(func.count()).select_from(Override)) == 0
    (mosque,) = mosques(session)
    assert schedule.get_schedule(session, mosque).night(3).to_key == usual.to_key
    assert queued == ["test-masjid", "test-masjid"]


def test_an_end_beyond_the_twelve_quarter_cap_is_refused_with_the_reason(client, session, queued):
    make_mosque(session, night=3)
    sign_in(client, "test-masjid")
    start = nights.compute_nights("juz")[2].from_key
    latest = nights.max_end(start)
    surah, ayah = (int(part) for part in latest.split(":"))

    too_far = post(
        client,
        "/m/test-masjid/edit",
        {"form": "range", "action": "save", "end_surah": surah, "end_ayah": ayah + 1},
    )
    assert too_far.status_code == 400
    assert "too far for one night" in text(too_far) and latest in text(too_far)
    assert session.scalar(select(func.count()).select_from(Override)) == 0
    assert queued == []

    # The last ayah allowed is accepted.
    ok = post(
        client,
        "/m/test-masjid/edit",
        {"form": "range", "action": "save", "end_surah": surah, "end_ayah": ayah},
    )
    assert ok.status_code == 303
    assert session.scalars(select(Override.end_key)).one() == latest


@pytest.mark.parametrize(
    "surah, ayah, words",
    [
        ("1", "1", "cannot end before"),
        ("2", "999", f"Surah 2 has {META.verse_counts[1]} ayahs"),
        ("", "", "Choose a surah and an ayah"),
        ("abc", "5", "Choose a surah and an ayah"),
        ("115", "1", "Choose a surah and an ayah"),
    ],
)
def test_an_end_that_cannot_be_is_refused_with_the_reason(client, session, queued, surah, ayah, words):
    make_mosque(session, night=3)
    sign_in(client, "test-masjid")
    refused = post(
        client,
        "/m/test-masjid/edit",
        {"form": "range", "action": "save", "end_surah": surah, "end_ayah": ayah},
    )
    assert refused.status_code == 400
    assert words in text(refused)
    assert session.scalar(select(func.count()).select_from(Override)) == 0
    assert queued == []


def test_the_preview_shows_the_shift_and_saves_nothing(client, session, queued):
    make_mosque(session, night=3)
    sign_in(client, "test-masjid")
    before = nights.compute_nights("juz")
    surah, ayah = before[2].from_key.split(":")
    new_end, next_start = f"{surah}:{int(ayah) + 20}", f"{surah}:{int(ayah) + 21}"

    shown = post(
        client,
        "/m/test-masjid/edit",
        {"form": "range", "action": "preview", "end_surah": surah, "end_ayah": int(ayah) + 20},
    )
    assert shown.status_code == 200
    page = words(shown)
    assert "If you save this" in page
    after = nights.compute_nights("juz", overrides={3: new_end})
    assert f"{before[2].from_key} – {new_end}" in page  # tonight's new range
    assert after[3].from_key == next_start  # tomorrow starts where tonight ends
    assert f"{next_start} – {after[3].to_key}" in page
    assert f"{before[3].from_key} – {before[3].to_key}" in page  # and what it is now
    assert session.scalar(select(func.count()).select_from(Override)) == 0
    assert queued == []

    # lead.js asks for the preview alone.
    part = post(
        client,
        "/m/test-masjid/edit",
        {"form": "range", "action": "preview", "end_surah": surah, "end_ayah": int(ayah) + 20},
        headers={"X-Requested-With": "fetch"},
    )
    assert part.headers["X-Fragment"] == "preview"
    assert "<html" not in text(part) and "If you save this" in text(part)


def test_saving_the_settings(client, session, queued):
    make_mosque(session, night=3)
    sign_in(client, "test-masjid")
    (mosque,) = mosques(session)
    new_first = mosque.first_night - timedelta(days=1)

    saved = post(
        client,
        "/m/test-masjid/edit",
        {
            "form": "settings",
            "action": "save",
            "preset": "finish27",
            "first_night": new_first.isoformat(),
            "show_occasions": "on",
        },
    )
    assert saved.status_code == 303
    (mosque,) = mosques(session)
    assert mosque.preset == "finish27"
    assert mosque.first_night == new_first
    assert mosque.show_occasions is True
    assert queued == ["test-masjid"]
    assert schedule.get_schedule(session, mosque).tonight == 4

    # An unticked switch turns it off again.
    post(
        client,
        "/m/test-masjid/edit",
        {"form": "settings", "action": "save", "preset": "finish27",
         "first_night": new_first.isoformat()},
    )
    (mosque,) = mosques(session)
    assert mosque.show_occasions is False


def test_settings_with_a_mistake_are_not_saved(client, session, queued):
    make_mosque(session, night=3)
    sign_in(client, "test-masjid")
    refused = post(
        client,
        "/m/test-masjid/edit",
        {"form": "settings", "action": "save", "preset": "weekly", "first_night": "never"},
    )
    assert refused.status_code == 400
    assert 'id="preset-error"' in text(refused) and 'id="first_night-error"' in text(refused)
    (mosque,) = mosques(session)
    assert mosque.preset == "juz" and queued == []


def test_a_settings_preview_shows_the_shift_and_saves_nothing(client, session, queued):
    make_mosque(session, night=3)
    sign_in(client, "test-masjid")
    (mosque,) = mosques(session)
    shown = post(
        client,
        "/m/test-masjid/edit",
        {"form": "settings", "action": "preview", "preset": "finish27",
         "first_night": mosque.first_night.isoformat()},
    )
    assert shown.status_code == 200
    # Nights 1 and 2 are already recited, so the rest follows the new preset from night 3.
    then = schedule.preview_schedule(session, mosque, preset="finish27")
    assert then.last_night < 30
    assert f"completed on night {then.last_night}" in words(shown)
    assert f"{then.night(4).from_key} – {then.night(4).to_key}" in words(shown)
    (mosque,) = mosques(session)
    assert mosque.preset == "juz" and queued == []


def test_before_the_first_night_there_is_no_range_to_set(client, session, queued):
    make_mosque(session, night=-4)  # the first night is five days away
    sign_in(client, "test-masjid")
    page = text(client.get("/m/test-masjid/edit"))
    assert "has not started" in page
    assert 'name="end_ayah"' not in page
    refused = post(
        client,
        "/m/test-masjid/edit",
        {"form": "range", "action": "save", "end_surah": "2", "end_ayah": "100"},
    )
    assert refused.status_code == 400
    assert "no night to change" in text(refused)
    assert session.scalar(select(func.count()).select_from(Override)) == 0


def test_once_the_quran_is_complete_there_is_no_range_to_set(client, session, queued):
    make_mosque(session, night=40)  # ten nights after the khatm
    sign_in(client, "test-masjid")
    page = text(client.get("/m/test-masjid/edit"))
    assert "The Quran is complete" in page and "night 30 was the last" in page
    assert 'name="end_ayah"' not in page
    assert 'name="preset"' in page  # the settings can still be changed


def test_a_generation_cap_on_save_is_a_friendly_message(client, session, monkeypatch):
    def capped(session, mosque):
        raise generation.CapReached("mosque_day")

    monkeypatch.setattr(generation, "enqueue_for_mosque", capped)
    make_mosque(session, night=3)
    sign_in(client, "test-masjid")
    surah, ayah = nights.compute_nights("juz")[2].from_key.split(":")
    saved = post(
        client,
        "/m/test-masjid/edit",
        {"form": "range", "action": "save", "end_surah": surah, "end_ayah": int(ayah) + 9},
    )
    assert saved.status_code == 303
    assert session.scalar(select(func.count()).select_from(Override)) == 1  # the change is kept
    page = text(client.get(saved.headers["Location"]))
    assert "Saved" in page and "limit of 3 new primers" in page


# -- tonight's range, from and to (10 Dec 2026: masjids differ) -----------------------------
#
# Night 3 of one juz a night is 2:253 to 3:92 by the plan.


def test_saving_a_start_and_an_end_sets_tonights_range(app, client, session, queued):
    make_mosque(session, night=3)
    sign_in(client, "test-masjid")
    before = nights.compute_nights("juz")
    start, end = "3:10", "3:120"  # it starts part-way through a surah

    saved = post(client, "/m/test-masjid/edit", range_form(start, end))
    assert saved.status_code == 303
    assert override_rows(session) == [(3, start, end)]
    assert queued == ["test-masjid"]  # tonight's primer and tomorrow's are asked for

    (mosque,) = mosques(session)
    now = schedule.get_schedule(session, mosque)
    assert (now.night(3).from_key, now.night(3).to_key) == (start, end)
    assert now.night(4).from_key == "3:121"  # tomorrow follows tonight's end
    assert [(n.from_key, n.to_key) for n in now.nights[:2]] == [(n.from_key, n.to_key) for n in before[:2]]

    page = text(client.get("/m/test-masjid/edit"))
    assert f"Saved. Tonight now runs from {start} to {end}." in page
    assert "You set this range yourself. The plan is 2:253 to 3:92." in words_of(page)
    assert picked(page, "from") == start and picked(page, "end") == end
    assert hidden(page, "was_from") == start and hidden(page, "was_end") == end
    assert "Go back to the plan (2:253 to 3:92)" in page

    # A reader's page for tonight shows the range the mosque set.
    reader = words(app.test_client().get("/m/test-masjid/tonight"))
    assert "3:10" in reader and "3:120" in reader and "2:253" not in reader


def test_an_end_left_alone_follows_a_moved_start(client, session, queued):
    """The To pickers still hold what the page put in them: the end is the usual one from the new start."""
    make_mosque(session, night=3)
    sign_in(client, "test-masjid")
    tonight = nights.compute_nights("juz")[2]
    page = text(client.get("/m/test-masjid/edit"))
    was = {"was_from": hidden(page, "was_from"), "was_end": hidden(page, "was_end")}
    assert was == {"was_from": tonight.from_key, "was_end": tonight.to_key}

    start = "5:1"
    usual = nights.default_end("juz", 3, start)
    shown = post(client, "/m/test-masjid/edit", range_form(start, tonight.to_key, "preview", **was))
    assert shown.status_code == 200
    answer = text(shown)
    assert f"Tonight (night 3) would cover {start} to {usual}" in words_of(answer)
    # The page comes back with the pickers on the range it worked out.
    assert picked(answer, "from") == start and picked(answer, "end") == usual
    assert hidden(answer, "was_from") == start and hidden(answer, "was_end") == usual
    assert override_rows(session) == []

    # Saving the same form saves the same range.
    saved = post(client, "/m/test-masjid/edit", range_form(start, tonight.to_key, "save", **was))
    assert saved.status_code == 303
    assert override_rows(session) == [(3, start, usual)]

    # An end the lead did choose is kept, even beside a moved start.
    page = text(client.get("/m/test-masjid/edit"))
    was = {"was_from": hidden(page, "was_from"), "was_end": hidden(page, "was_end")}
    post(client, "/m/test-masjid/edit", range_form("5:10", "5:40", "save", **was))
    assert override_rows(session) == [(3, "5:10", "5:40")]
    # And an end left alone beside a start left alone is simply kept.
    page = text(client.get("/m/test-masjid/edit"))
    was = {"was_from": hidden(page, "was_from"), "was_end": hidden(page, "was_end")}
    post(client, "/m/test-masjid/edit", range_form("5:10", "5:40", "save", **was))
    assert override_rows(session) == [(3, "5:10", "5:40")]


def test_moving_only_the_end_keeps_a_saved_start(client, session, queued):
    make_mosque(session, night=3)
    sign_in(client, "test-masjid")
    post(client, "/m/test-masjid/edit", range_form("3:10", "3:120"))
    # A form with no From pickers at all (as the page was before) moves the end only.
    saved = post(client, "/m/test-masjid/edit",
                 {"form": "range", "action": "save", "end_surah": "3", "end_ayah": "60"})
    assert saved.status_code == 303
    assert override_rows(session) == [(3, "3:10", "3:60")]
    # And its end is checked against the start tonight really has.
    refused = post(client, "/m/test-masjid/edit",
                   {"form": "range", "action": "save", "end_surah": "3", "end_ayah": "9"})
    assert refused.status_code == 400
    assert "Tonight would start at 3:10, so it cannot end before that." in words(refused)
    assert override_rows(session) == [(3, "3:10", "3:60")]


def test_the_plans_own_range_saves_no_override(client, session, queued):
    make_mosque(session, night=3)
    sign_in(client, "test-masjid")
    post(client, "/m/test-masjid/edit", range_form("3:10", "3:120"))
    assert len(override_rows(session)) == 1
    saved = post(client, "/m/test-masjid/edit", range_form("2:253", "3:92"))
    assert saved.status_code == 303
    assert override_rows(session) == []
    page = text(client.get("/m/test-masjid/edit"))
    assert "This is the plan under" in words_of(page) and 'value="reset"' not in page


def _cap_from(start: str) -> tuple[str, str]:
    """The furthest end allowed from a start, and the verse after it."""
    cap = nights.max_end(start)
    return cap, META.next_key(cap)


@pytest.mark.parametrize(
    "start, end, field, says",
    [
        # backwards
        ("3:50", "3:49", "end", "Tonight would start at 3:50, so it cannot end before that."),
        ("3:50", "2:1", "end", "Tonight would start at 3:50, so it cannot end before that."),
        # too long: one verse past the 12th quarter from the start
        ("4:1", _cap_from("4:1")[1], "end",
         f"That is too far for one night. The furthest tonight can end is {_cap_from('4:1')[0]}"),
        ("1:1", "3:92", "end", f"The furthest tonight can end is {_cap_from('1:1')[0]}"),
        # past the end of a surah, and past the end of the Quran
        ("3:50", f"3:{META.verse_counts[2] + 1}", "end",
         f"Surah 3 has {META.verse_counts[2]} ayahs. Choose an ayah from 1 to {META.verse_counts[2]}."),
        ("114:1", f"114:{META.verse_counts[113] + 1}", "end",
         f"Surah 114 has {META.verse_counts[113]} ayahs."),
        ("114:1", "115:1", "end", "Choose a surah and an ayah."),
        # a start that is no verse
        (f"3:{META.verse_counts[2] + 1}", "3:100", "from", f"Surah 3 has {META.verse_counts[2]} ayahs."),
        ("3:0", "3:100", "from", f"Surah 3 has {META.verse_counts[2]} ayahs."),
        ("115:1", "3:100", "from", "Choose a surah and an ayah to start from."),
        (":", "3:100", "from", "Choose a surah and an ayah to start from."),
    ],
)
def test_a_range_that_is_out_of_bounds_is_refused_with_the_true_reason(
    client, session, queued, start, end, field, says
):
    make_mosque(session, night=3)
    sign_in(client, "test-masjid")
    for action in ("save", "preview"):
        refused = post(client, "/m/test-masjid/edit", range_form(start, end, action))
        assert refused.status_code == 400
        page = text(refused)
        error = re.search(rf'<p class="field-error" id="{field}-error" role="alert">(.*?)</p>', page, re.S)
        assert error and says in words_of(error.group(1))
        other = "end" if field == "from" else "from"
        assert f'id="{other}-error"' not in page
        assert f'aria-describedby="{field}-hint {field}-error"' in page
        assert "If you save this" not in page
        # The pickers still hold what was sent, to be corrected.
        from_surah, from_ayah = start.split(":")
        assert f'name="from_ayah" type="number" inputmode="numeric" required' in page
        assert re.search(rf'name="end_ayah"[^>]*value="{end.split(":")[1]}"', page, re.S)
        if from_ayah:
            assert re.search(rf'name="from_ayah"[^>]*value="{from_ayah}"', page, re.S)
    assert override_rows(session) == []
    assert queued == []


def test_the_cap_exactly_is_accepted_from_a_start_of_the_leads(client, session, queued):
    make_mosque(session, night=3)
    sign_in(client, "test-masjid")
    cap, _ = _cap_from("4:1")
    assert post(client, "/m/test-masjid/edit", range_form("4:1", cap)).status_code == 303
    assert override_rows(session) == [(3, "4:1", cap)]
    # One verse, at either end of the Quran, is a range too.
    assert post(client, "/m/test-masjid/edit", range_form("1:1", "1:1")).status_code == 303
    assert override_rows(session) == [(3, "1:1", "1:1")]
    # "1 ayah", never "1 ayahs": the count is set in bold, so the comma stands after its tag.
    said = words(client.get("/m/test-masjid/edit"))
    assert re.search(r"\b1 ayah ?,", said) and "1 ayahs" not in said


def test_reset_puts_the_start_and_the_end_back_on_the_plan(client, session, queued):
    make_mosque(session, night=3)
    sign_in(client, "test-masjid")
    post(client, "/m/test-masjid/edit", range_form("6:1", "6:90"))
    assert override_rows(session) == [(3, "6:1", "6:90")]
    assert "Go back to the plan (2:253 to 3:92)" in text(client.get("/m/test-masjid/edit"))

    # The preview of the same says what would come back, and saves nothing.
    back = post(client, "/m/test-masjid/edit", {"form": "range", "action": "reset"})
    assert back.status_code == 303
    assert override_rows(session) == []
    page = text(client.get(back.headers["Location"]))
    assert "Saved. Tonight is back on the plan: 2:253 to 3:92." in page
    assert picked(page, "from") == "2:253" and picked(page, "end") == "3:92"
    (mosque,) = mosques(session)
    tonight = schedule.get_schedule(session, mosque).tonight_night
    assert (tonight.from_key, tonight.to_key, tonight.source) == ("2:253", "3:92", "preset")
    assert queued == ["test-masjid", "test-masjid"]


def test_after_a_save_the_page_opens_at_its_top_where_the_notice_is(client, session, queued):
    """The forms post to "...#range-preview"; a browser would carry that mark over and hide "Saved"."""
    make_mosque(session, night=3)
    sign_in(client, "test-masjid")
    page = text(client.get("/m/test-masjid/edit"))
    assert 'action="/m/test-masjid/edit#range-preview"' in page
    assert 'action="/m/test-masjid/edit#settings-preview"' in page
    assert '<main id="main"' in page
    (mosque,) = mosques(session)
    for form in (
        range_form("3:10", "3:120"),
        {"form": "range", "action": "reset"},
        {"form": "settings", "action": "save", "preset": "juz", "first_night": mosque.first_night.isoformat()},
    ):
        saved = post(client, "/m/test-masjid/edit", form)
        assert saved.status_code == 303 and saved.headers["Location"] == "/m/test-masjid/edit#main"
        landed = text(client.get(saved.headers["Location"]))
        assert re.search(r'<main id="main"[^>]*>\s*<p class="lead-note lead-note--ok" role="status">Saved', landed)


def test_the_range_form_needs_its_csrf_token_and_the_pin(app, client, session, queued):
    make_mosque(session, night=3)
    form = range_form("3:10", "3:120")
    stranger = app.test_client()
    assert stranger.post("/m/test-masjid/edit", data=form).status_code == 400  # no token
    assert post(stranger, "/m/test-masjid/edit", form).status_code == 303  # a token, but not signed in
    sign_in(client, "test-masjid")
    assert client.post("/m/test-masjid/edit", data=form).status_code == 400
    assert client.post("/m/test-masjid/edit", data={**form, "csrf_token": "not-the-token"}).status_code == 400
    assert override_rows(session) == [] and queued == []
    saved = post(client, "/m/test-masjid/edit", form)
    assert saved.status_code == 303
    assert override_rows(session) == [(3, "3:10", "3:120")]
    assert client.get(saved.headers["Location"]).headers["Cache-Control"] == "no-store"


def test_the_preview_fragment_says_the_range_in_words_and_how_the_nights_shift(client, session, queued):
    make_mosque(session, night=3)
    sign_in(client, "test-masjid")
    before = nights.compute_nights("juz")
    start, end = "3:10", "3:150"
    part = post(client, "/m/test-masjid/edit", range_form(start, end, "preview"),
                headers={"X-Requested-With": "fetch"})
    assert part.status_code == 200
    assert part.headers["X-Fragment"] == "preview" and part.headers["Cache-Control"] == "no-store"
    page = text(part)
    assert "<html" not in page and "<form" not in page
    said = words_of(page)
    # The range in words, how many verses, and roughly how many quarters and juz.
    count = META.count(start, end)
    assert f"Tonight (night 3) would cover {start} to {end}: {count} ayahs." in said
    assert f"That is {lead.size_words(start, end)}." in said
    assert "quarters of a hizb" in said and "juz)" in said
    # More or less than the plan, and what a later start passes over.
    plan_count = META.count("2:253", "3:92")
    assert count > plan_count
    assert f"That is {count - plan_count} ayahs more than the plan (2:253 to 3:92)." in said
    assert f"It starts {META.count('2:253', '3:9')} ayahs after the plan's start, so 2:253 to 3:9 would not be" in said
    # The next three nights as they would shift, beside what they are now.
    after = nights.compute_nights("juz", {3: end}, starts={3: start})
    for number in (4, 5, 6):
        now_night, then_night = before[number - 1], after[number - 1]
        assert then_night.from_key == META.next_key(after[number - 2].to_key)
        assert f"{now_night.from_key} – {now_night.to_key} {then_night.from_key} – {then_night.to_key}" in said
    assert f"completed on night {len(after)}" in said
    # lead.js reads the range off the answer to fill the pickers in.
    assert f'data-range-from="{start}" data-range-to="{end}"' in page
    assert override_rows(session) == [] and queued == []

    # A range that is out of bounds answers with the reason alone, and no range to fill in.
    refused = post(client, "/m/test-masjid/edit", range_form("3:50", "3:49", "preview"),
                   headers={"X-Requested-With": "fetch"})
    assert refused.status_code == 400 and refused.headers["X-Fragment"] == "preview"
    assert "cannot end before" in text(refused) and "data-range-from" not in text(refused)
    assert "<html" not in text(refused)


def test_the_preview_says_fewer_than_the_plan_and_a_start_before_it(client, session, queued):
    make_mosque(session, night=3)
    sign_in(client, "test-masjid")
    shown = words(post(client, "/m/test-masjid/edit", range_form("2:200", "2:230", "preview")))
    assert "Tonight (night 3) would cover 2:200 to 2:230: 31 ayahs." in shown
    fewer = META.count("2:253", "3:92") - 31
    assert f"That is {fewer} ayahs fewer than the plan (2:253 to 3:92)." in shown
    assert "It starts 53 ayahs before the plan's start (2:253)" in shown and "2:200 to 2:252" in shown
    # Going back makes the month longer, and the page says by how much.
    after = nights.compute_nights("juz", {3: "2:230"}, starts={3: "2:200"})
    assert len(after) > 30
    assert f"The Quran would be completed on night {len(after)}. Now it is night 30." in shown

    # The plan's own range says so, and that nothing would change.
    same = words(post(client, "/m/test-masjid/edit", range_form("2:253", "3:92", "preview")))
    assert "This is the plan for tonight." in same
    assert "That is tonight's range as it stands, so nothing would change." in same
    # One verse is "1 ayah", and as long as the plan is said so.
    one = words(post(client, "/m/test-masjid/edit", range_form("2:255", "2:255", "preview")))
    assert "2:255 to 2:255: 1 ayah." in one and "less than half a quarter of a hizb" in one


def test_quick_choices_fill_the_pickers_in_from_the_quarters_file(client, session, queued):
    make_mosque(session, night=3)
    sign_in(client, "test-masjid")
    page = text(client.get("/m/test-masjid/edit"))
    # Every juz is offered with its first verse, read from the quarters file.
    for juz in range(1, 31):
        assert f'<option value="{juz}">Juz {juz} (starts at {nights.juz_start(juz)})</option>' in page
    assert QUARTER_COUNT // 8 == 30 and '<option value="31">Juz' not in page

    # "Start at the beginning of juz 5": the start moves there and the end is the usual one from it.
    juz5 = nights.juz_start(5)
    usual = nights.default_end("juz", 3, juz5)
    answer = text(post(client, "/m/test-masjid/edit",
                       range_form("2:253", "3:92", "save", quick="from_juz", juz="5")))
    assert picked(answer, "from") == juz5 and picked(answer, "end") == usual
    assert f"would cover {juz5} to {usual}" in words_of(answer)
    assert META.juz_of(juz5) == META.juz_of(usual) == 5

    # Lengths from a start: to the end of its quarter, 8 quarters, 12 quarters.
    start = "3:10"
    quarter = META.quarter_of(start)
    for choice, last_quarter in (("quarter", quarter), ("juz", quarter + 7), ("most", quarter + 11)):
        answer = text(post(client, "/m/test-masjid/edit",
                           range_form(start, "3:11", "preview", quick="end", end_quick=choice)))
        assert picked(answer, "from") == start
        assert picked(answer, "end") == META.quarter_end(last_quarter)
    assert META.quarter_end(quarter + 11) == nights.max_end(start)

    # A quick choice only ever previews, even beside "save"; a choice that is none is ignored.
    assert override_rows(session) == [] and queued == []
    for odd in ({"quick": "from_juz", "juz": "31"}, {"quick": "from_juz", "juz": ""},
                {"quick": "end", "end_quick": "everything"}, {"quick": "nonsense"}):
        answer = post(client, "/m/test-masjid/edit", range_form("2:253", "3:92", "save", **odd))
        assert answer.status_code == 200 and picked(text(answer), "from") == "2:253"
    assert override_rows(session) == [] and queued == []


def submit_buttons(page: str) -> list[dict[str, str]]:
    """Every submit button of the range form, in page order, as its attributes."""
    form = re.search(r"<form[^>]*\bdata-range-form\b.*?</form>", page, re.S)
    assert form, "no range form on the page"
    buttons = []
    for tag in re.findall(r"<button\b[^>]*>", form.group(0)):
        attrs = dict(re.findall(r'([\w-]+)="([^"]*)"', tag))
        attrs.update({word: "" for word in re.findall(r"\s(hidden|formnovalidate)(?=[\s>])", tag)})
        if attrs.get("type") == "submit":
            buttons.append(attrs)
    return buttons


def test_the_enter_key_in_an_ayah_box_previews_what_the_pickers_hold(client, session, queued):
    """With the page's script off, Enter presses the form's first button.

    That button must be "See what changes". When it was the first quick
    choice ("Use" beside the juz list), a start moved in the pickers lost its
    usual end and the page answered that tonight cannot end before it starts.
    """
    make_mosque(session, night=3)
    sign_in(client, "test-masjid")
    tonight = nights.compute_nights("juz")[2]
    page = text(client.get("/m/test-masjid/edit"))

    buttons = submit_buttons(page)
    first = buttons[0]
    assert (first["name"], first["value"]) == ("action", "preview")
    # It is there for the Enter key alone: not shown, not read out, not a tab stop.
    assert "hidden" in first and first["tabindex"] == "-1"
    assert "class" not in first  # a class could give it a display of its own and show it
    # The buttons a lead sees are all still there, after it.
    seen = [(b["name"], b["value"]) for b in buttons[1:]]
    assert seen == [("quick", "from_juz"), ("quick", "end"), ("action", "preview"), ("action", "save")]
    assert not any("hidden" in b for b in buttons[1:])

    # What a browser sends for Enter: every field of the form as the page drew
    # it, the start changed by hand, both quick lists on "nothing chosen", and
    # the first button's own name and value.
    start = "5:1"  # later than tonight's end, so an end that did not follow would be refused
    usual = nights.default_end("juz", 3, start)
    sent = range_form(start, tonight.to_key, first["value"], was_from=hidden(page, "was_from"),
                      was_end=hidden(page, "was_end"), juz="", end_quick="")
    assert sent["action"] == "preview" and "quick" not in sent
    answer = post(client, "/m/test-masjid/edit", sent)
    assert answer.status_code == 200
    assert f"Tonight (night 3) would cover {start} to {usual}" in words(answer)
    assert "cannot end before" not in text(answer)
    assert picked(text(answer), "from") == start and picked(text(answer), "end") == usual
    # A juz left chosen in the quick list is not what Enter asks about: the pickers are.
    answer = post(client, "/m/test-masjid/edit", {**sent, "juz": "9"})
    assert answer.status_code == 200 and picked(text(answer), "from") == start
    assert override_rows(session) == [] and queued == []


@pytest.mark.parametrize(
    "pressed",
    [
        {"quick": "from_juz", "juz": ""},  # "Use" beside the juz list, nothing chosen
        {"quick": "from_juz", "juz": "31"},  # no such juz
        {"quick": "end", "end_quick": ""},  # "Use" beside the lengths, nothing chosen
        {"quick": "end", "end_quick": "everything"},  # no such length
        {"quick": "nonsense"},
    ],
)
def test_a_quick_button_with_nothing_chosen_is_an_ordinary_preview(client, session, queued, pressed):
    """The end still follows a moved start, as it does under "See what changes".

    A browser that takes a quick "Use" button for the form's default button
    sends this when Enter is pressed in an ayah box.
    """
    make_mosque(session, night=3)
    sign_in(client, "test-masjid")
    tonight = nights.compute_nights("juz")[2]
    page = text(client.get("/m/test-masjid/edit"))
    was = {"was_from": hidden(page, "was_from"), "was_end": hidden(page, "was_end")}
    start = "5:1"
    usual = nights.default_end("juz", 3, start)

    plain = post(client, "/m/test-masjid/edit", range_form(start, tonight.to_key, "preview", **was))
    form = range_form(start, tonight.to_key, "preview", **was, **pressed)
    del form["action"]  # a pressed button sends its own name only
    answer = post(client, "/m/test-masjid/edit", form)
    assert answer.status_code == plain.status_code == 200
    assert f"Tonight (night 3) would cover {start} to {usual}" in words(answer)
    assert picked(text(answer), "from") == start and picked(text(answer), "end") == usual
    assert "cannot end before" not in text(answer)

    # An end the lead did choose stands, and one that cannot be is still refused.
    kept = post(client, "/m/test-masjid/edit", {**form, "end_surah": "5", "end_ayah": "40"})
    assert kept.status_code == 200 and picked(text(kept), "end") == "5:40"
    refused = post(client, "/m/test-masjid/edit", {**form, "end_surah": "4", "end_ayah": "176"})
    assert refused.status_code == 400
    assert "Tonight would start at 5:1, so it cannot end before that." in words(refused)

    # It only ever previews, even with "save" forged beside it.
    forged = post(client, "/m/test-masjid/edit", {**form, "action": "save"})
    assert forged.status_code == 200
    assert override_rows(session) == [] and queued == []


def test_a_range_that_makes_tonight_the_last_night_asks_first(client, session, queued):
    """After the khatm there is no range to set, so this save cannot be undone the next day."""
    make_mosque(session, night=3)
    sign_in(client, "test-masjid")
    start = META.quarter_start(QUARTER_COUNT - 3)
    form = range_form(start, META.last_key)

    asked = post(client, "/m/test-masjid/edit", form)
    assert asked.status_code == 400
    page = words(asked)
    assert "Nothing was saved yet. Tick the box below to confirm that tonight is the last night" in page
    assert "Tonight would be the last night" in page and "no range left to set" in page
    assert "The Quran would be completed on night 3. Now it is night 30." in page
    assert 'name="confirm_last" value="yes"' in text(asked)
    assert override_rows(session) == [] and queued == []

    # The preview carries the same warning and box before any save is tried.
    assert 'name="confirm_last"' in text(post(client, "/m/test-masjid/edit", {**form, "action": "preview"}))

    saved = post(client, "/m/test-masjid/edit", {**form, "confirm_last": "yes"})
    assert saved.status_code == 303
    assert override_rows(session) == [(3, start, META.last_key)]
    assert "Nothing was saved yet" not in text(client.get(saved.headers["Location"]))
    (mosque,) = mosques(session)
    assert schedule.get_schedule(session, mosque).last_night == 3
    # The same night it can still be put back on the plan, without being asked.
    assert post(client, "/m/test-masjid/edit", {"form": "range", "action": "reset"}).status_code == 303
    assert schedule.get_schedule(session, mosques(session)[0]).last_night == 30


@pytest.mark.parametrize("tick", ["on", "1", "true", "y", "YES", "Yes", " yes", "yes ", "no", ""])
def test_only_the_boxs_own_value_counts_as_the_tick(client, session, queued, tick):
    """The box on the page sends "yes". Nothing else may pass for it: this save cannot be undone tomorrow."""
    make_mosque(session, night=3)
    sign_in(client, "test-masjid")
    start = META.quarter_start(QUARTER_COUNT - 3)
    form = range_form(start, META.last_key)

    asked = post(client, "/m/test-masjid/edit", {**form, "confirm_last": tick})
    assert asked.status_code == 400
    assert "Nothing was saved yet. Tick the box below" in words(asked)
    assert override_rows(session) == [] and queued == []
    (mosque,) = mosques(session)
    assert schedule.get_schedule(session, mosque).last_night == 30
    # The page comes back with the box still unticked, and the value it will send.
    box = re.search(r'<input type="checkbox" name="confirm_last"[^>]*>', text(asked)).group(0)
    assert 'value="yes"' in box and "checked" not in box

    assert post(client, "/m/test-masjid/edit", {**form, "confirm_last": "yes"}).status_code == 303
    assert override_rows(session) == [(3, start, META.last_key)]


def test_the_planned_last_night_needs_no_tick(client, session, queued):
    make_mosque(session, night=30)
    sign_in(client, "test-masjid")
    tonight = nights.compute_nights("juz")[29]
    assert tonight.to_key == META.last_key
    page = text(client.get("/m/test-masjid/edit"))
    assert picked(page, "end") == META.last_key
    # Tonight is the last night already: starting a little later changes nothing about that.
    later = META.key(META.index(tonight.from_key) + 5)
    saved = post(client, "/m/test-masjid/edit", range_form(later, META.last_key))
    assert saved.status_code == 303
    assert override_rows(session) == [(30, later, META.last_key)]


@pytest.fixture()
def a_day_every_reading(monkeypatch):
    """A clock that is a day later each time it is read, for the lead's page and the schedule.

    The night turns over at noon by the mosque's clock. Under this clock any
    step of a request that read the time for itself would be working on a
    later night than the step before it. It starts when ``start()`` is called.
    """
    from datetime import datetime as real

    class Ticking(real):
        reads: int | None = None  # None: not started, the real time

        @classmethod
        def now(cls, tz=None):
            if cls.reads is None:
                return real.now(tz)
            cls.reads += 1
            return real.now(tz) + timedelta(days=cls.reads - 1)

    monkeypatch.setattr(lead, "datetime", Ticking)
    monkeypatch.setattr(schedule, "datetime", Ticking)

    class Clock:
        @staticmethod
        def start() -> None:
            Ticking.reads = 0

        @staticmethod
        def stop() -> int:
            reads, Ticking.reads = Ticking.reads, None
            return reads

    return Clock


def test_one_request_reads_the_clock_once_so_every_step_is_about_the_same_night(
    client, session, queued, a_day_every_reading
):
    """On the last night a second reading after noon finds the khatm complete and no tonight.

    The page used to read the clock at each step. A request that straddled
    noon could then preview one night and save another; on the last night,
    going back to the plan broke the page.
    """
    make_mosque(session, night=30)
    sign_in(client, "test-masjid")
    tonight = nights.compute_nights("juz")[29]
    later = META.key(META.index(tonight.from_key) + 5)
    assert post(client, "/m/test-masjid/edit", range_form(later, META.last_key)).status_code == 303
    assert override_rows(session) == [(30, later, META.last_key)]

    clock = a_day_every_reading
    # The whole page, a preview of another start, and a preview of the settings.
    (mosque,) = mosques(session)
    settings = {"form": "settings", "action": "preview", "preset": "juz",
                "first_night": mosque.first_night.isoformat()}
    for send in (
        lambda: client.get("/m/test-masjid/edit"),
        lambda: post(client, "/m/test-masjid/edit", range_form(tonight.from_key, META.last_key, "preview")),
        lambda: post(client, "/m/test-masjid/edit", settings),
    ):
        clock.start()
        answer = send()
        assert clock.stop() == 1  # the request read the clock once
        assert answer.status_code == 200
        # Tonight is still night 30 on the page, with its range form.
        assert "Tonight: Night 30" in words(answer) and 'name="from_ayah"' in text(answer)
    assert override_rows(session) == [(30, later, META.last_key)]

    # Saving another start, then going back to the plan: both land on night 30.
    other = META.key(META.index(tonight.from_key) + 9)
    clock.start()
    saved = post(client, "/m/test-masjid/edit", range_form(other, META.last_key))
    assert clock.stop() == 1 and saved.status_code == 303
    assert override_rows(session) == [(30, other, META.last_key)]
    clock.start()
    back = post(client, "/m/test-masjid/edit", {"form": "range", "action": "reset"})
    assert clock.stop() == 1 and back.status_code == 303
    assert override_rows(session) == []
    session.expire_all()
    kept = {s.night: (s.from_key, s.to_key) for s in session.scalars(select(NightSnapshot))}
    assert kept[30] == (tonight.from_key, tonight.to_key) and 31 not in kept


def test_the_day_after_a_start_was_saved_the_night_is_frozen_and_tonight_follows(client, session, queued):
    """A night that was tonight keeps the range it was shown with."""
    make_mosque(session, night=3)
    sign_in(client, "test-masjid")
    post(client, "/m/test-masjid/edit", range_form("3:10", "3:120"))
    client.get("/m/test-masjid/tonight")
    # A day passes. (Here the first night is put one day further back, which makes
    # tonight night 4; what matters is that night 3 was shown and is now past.)
    (mosque,) = mosques(session)
    mosque.first_night = mosque.first_night - timedelta(days=1)
    session.commit()
    page = text(client.get("/m/test-masjid/edit"))
    assert "Night 4" in page and picked(page, "from") == "3:121"
    post(client, "/m/test-masjid/edit", range_form("2:1", "2:20"))
    session.expire_all()
    kept = {s.night: (s.from_key, s.to_key) for s in session.scalars(select(NightSnapshot))}
    assert kept[3] == ("3:10", "3:120") and kept[4] == ("2:1", "2:20")
    assert kept[1] == ("1:1", "2:141") and kept[2] == ("2:142", "2:252")


# -- a copy of the app with no service keys ---------------------------------------------
#
# Here the pages run the real ``app.generation``, with the settings really
# empty, so the whole way from the button to the answer is what is tested.

KEY_SETTINGS = ("QAF_API_KEY", "PRIMER_ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY", "QF_CLIENT_ID", "QF_CLIENT_SECRET")
NOT_SET_UP = "cannot write new primers yet, because its service keys are not set"
READER_NOT_READY = ("Tonight's primer is not ready yet", "Please look again a little later.")


@pytest.fixture()
def no_service_keys(monkeypatch):
    """No key for Qaf, the model or the Quran API, as on a host where none has been added."""
    for name in KEY_SETTINGS:  # set to empty: a deleted variable would be refilled from .env
        monkeypatch.setenv(name, "")
    reset_settings()
    providers.reset_providers()
    yield
    monkeypatch.undo()
    reset_settings()
    providers.reset_providers()


def _generation_rows(session) -> tuple[int, int]:
    """How many primers are on record, and how many runs have been counted."""
    session.expire_all()
    return (
        session.scalar(select(func.count()).select_from(Primer)),
        session.scalar(
            select(func.count()).select_from(EventLog).where(EventLog.kind == EventLog.GENERATION)
        ),
    )


def _plain(response) -> str:
    return text(response).replace("&#39;", "'")


def _notices(page: str) -> dict[str, str]:
    """The notices at the top of a lead page, by kind ("ok" for "Saved.", "warn" for a problem)."""
    found = re.findall(r'<p class="lead-note lead-note--(\w+)" role="status">(.*?)</p>', page, re.S)
    assert len(found) == len(dict(found))  # one of each kind at most
    return dict(found)


def test_saving_without_service_keys_saves_the_range_and_says_no_primer_can_be_written(
    app, client, session, no_service_keys, monkeypatch
):
    make_mosque(session, night=3)
    sign_in(client, "test-masjid")
    surah, ayah = nights.compute_nights("juz")[2].from_key.split(":")

    # More saves than the mosque has runs in a day.
    for step in range(1, generation.MAX_RUNS_PER_MOSQUE_PER_DAY + 3):
        saved = post(
            client,
            "/m/test-masjid/edit",
            {"form": "range", "action": "save", "end_surah": surah, "end_ayah": int(ayah) + step},
        )
        assert saved.status_code == 303
        notices = _notices(_plain(client.get(saved.headers["Location"])))
        # The range itself is saved, and the page says so, without promising a primer ...
        assert notices["ok"] == f"Saved. Tonight now runs from {surah}:{ayah} to {surah}:{int(ayah) + step}."
        assert session.scalars(select(Override.end_key)).all() == [f"{surah}:{int(ayah) + step}"]
        # ... and says plainly why none will come. It is never the daily limit's message.
        assert NOT_SET_UP in notices["warn"] and "Nothing was counted against today's limit" in notices["warn"]
        assert "limit of 3" not in notices["warn"] and "Save again tomorrow" not in notices["warn"]
        assert _generation_rows(session) == (0, 0)  # nothing queued, no run counted

    # The settings form and its "Saved." go the same way.
    saved = post(
        client,
        "/m/test-masjid/edit",
        {"form": "settings", "action": "save", "preset": "juz",
         "first_night": mosques(session)[0].first_night.isoformat()},
    )
    notices = _notices(_plain(client.get(saved.headers["Location"])))
    assert notices["ok"] == "Saved." and NOT_SET_UP in notices["warn"]
    assert _generation_rows(session) == (0, 0)

    # A reader sees the wording a night without a primer always had.
    reader = _plain(app.test_client().get("/m/test-masjid/tonight"))
    assert all(line in reader for line in READER_NOT_READY) and "Check again" in reader
    assert "service keys" not in reader and "Try again" not in reader

    # The keys are added. The same save now queues the primers as one run: the
    # day's allowance was not touched by anything above.
    monkeypatch.setattr(generation, "_providers", lambda: (object(), object()))
    monkeypatch.setattr(generation, "_qaf_searches_this_week", lambda: 0)
    saved = post(
        client,
        "/m/test-masjid/edit",
        {"form": "range", "action": "save", "end_surah": surah, "end_ayah": int(ayah) + 1},
    )
    notices = _notices(_plain(client.get(saved.headers["Location"])))
    assert notices == {
        "ok": f"Saved. Tonight now runs from {surah}:{ayah} to {surah}:{int(ayah) + 1}. "
        "If this range is new, its primer takes a few minutes to write."
    }
    # Tonight and tomorrow, in every primer language (English, Urdu, Arabic).
    assert _generation_rows(session) == (2 * len(versions.LANGUAGES), 1)


def test_try_again_without_service_keys_starts_nothing_and_counts_nothing(
    app, client, session, no_service_keys
):
    make_mosque(session, night=3)
    tonight = nights.compute_nights("juz")[2]
    for language in ("en", "ur"):
        row = generation._new_row(tonight.from_key, tonight.to_key, language)
        row.status, row.error = Primer.FAILED, "[why it failed]"
        session.add(row)
    session.commit()
    sign_in(client, "test-masjid")
    assert "Try again" in text(client.get("/m/test-masjid/tonight"))  # the lead is offered the button

    for _ in range(generation.MAX_RUNS_PER_MOSQUE_PER_DAY + 2):
        answer = post(client, "/m/test-masjid/retry", {"night": "3"})
        # Not the "Not today" page of a daily limit: the edit page, with the reason.
        assert answer.status_code == 303 and answer.headers["Location"] == "/m/test-masjid/edit"
        notices = _notices(_plain(client.get(answer.headers["Location"])))
        assert set(notices) == {"warn"}
        assert notices["warn"].startswith("Nothing was tried again") and NOT_SET_UP in notices["warn"]
        assert "Nothing was counted against today's limit" in notices["warn"]
        session.expire_all()
        failed = session.scalars(select(Primer)).all()
        assert [(p.status, p.error) for p in failed] == [("failed", "[why it failed]")] * 2
        assert _generation_rows(session) == (2, 0)
    # The notice was shown once with its page; it does not turn up again.
    assert _notices(_plain(client.get("/m/test-masjid/edit"))) == {}

    reader = _plain(app.test_client().get("/m/test-masjid/tonight"))
    assert all(line in reader for line in READER_NOT_READY)
    assert "service keys" not in reader and "Try again" not in reader


def test_creating_a_mosque_without_service_keys_creates_it_and_says_so(
    client, session, setup_code, no_service_keys
):
    done = post(client, "/new", new_mosque_form(first_night=date.today().isoformat()))
    assert done.status_code == 200
    assert len(mosques(session)) == 1 and PIN in text(done)  # made, and its PIN shown this once
    assert NOT_SET_UP in _notices(_plain(done))["warn"]
    assert _generation_rows(session) == (0, 0)


def test_the_notice_about_missing_keys_never_shows_a_key(client, session, monkeypatch):
    """One key is set and one is not: the notice names neither, and nothing of the one that is set."""
    made_up = "made-up-qaf-key-0123456789"
    try:
        for name in KEY_SETTINGS:
            monkeypatch.setenv(name, "")
        monkeypatch.setenv("QAF_API_KEY", made_up)
        reset_settings()
        providers.reset_providers()
        make_mosque(session, night=3)
        sign_in(client, "test-masjid")
        surah, ayah = nights.compute_nights("juz")[2].from_key.split(":")
        saved = post(
            client,
            "/m/test-masjid/edit",
            {"form": "range", "action": "save", "end_surah": surah, "end_ayah": int(ayah) + 9},
        )
        page = _plain(client.get(saved.headers["Location"]))
        notice = _notices(page)["warn"]
        assert NOT_SET_UP in notice
        assert made_up not in page and made_up[:8] not in page
        # No setting's name, and no number at all (so no length either).
        assert "QAF" not in notice and "ANTHROPIC" not in notice and "KEY" not in notice
        assert not any(character.isdigit() for character in notice)
    finally:
        monkeypatch.undo()
        reset_settings()
        providers.reset_providers()


# -- the demo mosque ------------------------------------------------------------------


def test_the_demo_mosques_edit_page_saves_nothing(client, session, queued):
    make_mosque(session, "demo", name="Demo Masjid", fixed_night=8, show_occasions=True)
    sign_in(client, "demo")
    (demo,) = mosques(session)
    kept = (demo.preset, demo.first_night, demo.show_occasions, demo.range_set_at)
    tonight = nights.compute_nights("juz")[7]
    surah, ayah = tonight.from_key.split(":")

    page = text(client.get("/m/demo/edit"))
    assert "Night 8" in page and "nothing is saved" in page
    assert 'value="save"' not in page and 'value="reset"' not in page
    # "Preview a night" opens any night.
    for number in (1, 8, 30):
        assert f'href="/m/demo/night/{number}"' in page

    # Even a hand-made "save" only previews.
    for action in ("save", "reset", "preview"):
        answer = post(
            client,
            "/m/demo/edit",
            {"form": "range", "action": action, "end_surah": surah, "end_ayah": int(ayah) + 10},
        )
        assert answer.status_code == 200
        assert "What this would do" in text(answer)
    # Both pickers are there, and a start of the lead's previews like any other range.
    assert 'name="from_surah"' in page and 'name="end_surah"' in page
    for action in ("save", "preview"):
        answer = post(client, "/m/demo/edit", range_form("20:1", "20:135", action))
        assert answer.status_code == 200
        assert "Tonight (night 8) would cover 20:1 to 20:135" in words(answer)
        assert picked(text(answer), "from") == "20:1" and 'value="save"' not in text(answer)
    # A range to the last verse shows the warning, with no box to tick: nothing can be saved here.
    last = post(client, "/m/demo/edit", range_form("110:1", META.last_key, "save", confirm_last="yes"))
    assert last.status_code == 200 and "Tonight would be the last night" in words(last)
    assert 'name="confirm_last"' not in text(last)
    answer = post(
        client,
        "/m/demo/edit",
        {"form": "settings", "action": "save", "preset": "finish27", "first_night": "2026-12-01"},
    )
    assert answer.status_code == 200 and "What this would do" in text(answer)

    (demo,) = mosques(session)
    assert (demo.preset, demo.first_night, demo.show_occasions, demo.range_set_at) == kept
    assert session.scalar(select(func.count()).select_from(Override)) == 0
    assert schedule.get_schedule(session, demo).night(8).to_key == tonight.to_key
    assert queued == []


# -- retry ---------------------------------------------------------------------------------


@pytest.fixture()
def primers(monkeypatch):
    """A failed English primer and a ready Urdu one for any range; records the retries."""
    retried: list[tuple[str, str, str]] = []

    def find_primer(session, from_key, to_key, language):
        status = Primer.FAILED if language == "en" else Primer.READY
        return Primer(from_key=from_key, to_key=to_key, language=language, status=status)

    def retry_failed(session, primer, *, mosque=None):
        retried.append((primer.language, primer.from_key, mosque.slug))
        return primer

    monkeypatch.setattr(generation, "find_primer", find_primer)
    monkeypatch.setattr(generation, "retry_failed", retry_failed)
    return retried


def test_retry_is_for_the_lead_only(client, session, primers):
    make_mosque(session, night=3)
    asked = post(client, "/m/test-masjid/retry", {"night": "3"})
    assert asked.status_code == 303
    assert asked.headers["Location"] == "/m/test-masjid/pin?next=/m/test-masjid/tonight"
    assert primers == []


def test_retry_requeues_the_failed_primers_and_returns_to_the_night(client, session, primers):
    make_mosque(session, night=3)
    sign_in(client, "test-masjid")
    ranges = nights.compute_nights("juz")
    done = post(client, "/m/test-masjid/retry", {"night": "3"})
    assert done.status_code == 303 and done.headers["Location"] == "/m/test-masjid/tonight"
    assert primers == [("en", ranges[2].from_key, "test-masjid")]  # the ready one is left alone
    earlier = post(client, "/m/test-masjid/retry", {"night": "2"})
    assert earlier.headers["Location"] == "/m/test-masjid/night/2"
    assert post(client, "/m/test-masjid/retry", {"night": "99"}).status_code == 404
    assert post(client, "/m/test-masjid/retry", {"night": "x"}).status_code == 400
    assert post(client, "/m/test-masjid/retry", {}).status_code == 400


def test_retry_at_a_cap_is_a_friendly_page(client, session, monkeypatch, primers):
    def capped(session, primer, *, mosque=None):
        raise generation.CapReached("qaf_week")

    monkeypatch.setattr(generation, "retry_failed", capped)
    make_mosque(session, night=3)
    sign_in(client, "test-masjid")
    answer = post(client, "/m/test-masjid/retry", {"night": "3"})
    assert answer.status_code == 429
    assert "this week" in text(answer) and 'href="/m/test-masjid/tonight"' in text(answer)


def test_retry_starts_nothing_for_the_demo(client, session, primers):
    make_mosque(session, "demo", fixed_night=8)
    sign_in(client, "demo")
    assert post(client, "/m/demo/retry", {"night": "8"}).status_code == 303
    assert primers == []


# -- the door poster -----------------------------------------------------------------------


def test_the_poster_is_behind_the_pin(client, session):
    make_mosque(session)
    assert client.get("/m/test-masjid/poster").status_code == 303


def poster_qr(page: str) -> str:
    """The poster's one QR code, whatever other drawings the page carries."""
    codes = re.findall(r'<svg[^>]*class="poster-qr".*?</svg>', page, re.S)
    assert len(codes) == 1 and page.count('class="poster__qr"') == 1
    return codes[0]


def test_the_poster_has_an_svg_qr_code_for_the_mosques_link(client, session):
    make_mosque(session, name="Masjid An-Noor")
    sign_in(client, "test-masjid")
    page = text(client.get("/m/test-masjid/poster"))
    link = "http://localhost/m/test-masjid/tonight"

    # The QR code on the page is the one segno makes for the absolute link.
    expected = segno.make(link, error="m", micro=False).svg_inline(
        border=4, dark="#000", light="#fff", omitsize=True, svgclass="poster-qr", lineclass=None
    )
    drawn = poster_qr(page)
    assert drawn.count("<path") == 2 and 'class="poster-qr"' in drawn
    assert drawn[drawn.index("<path") :] == expected[expected.index("<path") :]
    # Read back square by square, the code says the link and nothing else.
    assert qr_decode(qr_matrix_from_svg(drawn)) == link

    assert "Masjid An-Noor" in page
    assert "Your companion for every night of taraweeh" in page
    # The second language's lines: Arabic once its words are written, else Urdu.
    second = lead.second_language()
    assert second in ("ar", "ur")
    assert f'lang="{second}" dir="rtl"' in page
    assert t(second, "tagline") in page
    assert "localhost/m/test-masjid/tonight" in page  # the link in text
    assert "No app, no login." in page


def test_a_mosques_name_cannot_put_markup_into_the_poster(client, session):
    make_mosque(session, name='</title><script>alert(1)</script>')
    sign_in(client, "test-masjid")
    page = text(client.get("/m/test-masjid/poster"))
    assert "<script>alert" not in page
    edit = text(client.get("/m/test-masjid/edit"))
    assert "<script>alert" not in edit
    # Only the pages' own scripts: as many as the same pages of a mosque with a plain name.
    make_mosque(session, "plain-masjid", name="Plain Masjid")
    sign_in(client, "plain-masjid")
    assert page.count("<script") == text(client.get("/m/plain-masjid/poster")).count("<script")
    assert edit.count("<script") == text(client.get("/m/plain-masjid/edit")).count("<script")
    assert 'src="/static/js/lead.js?v=' in page


def test_the_poster_uses_the_public_address_in_production(client, session, monkeypatch):
    make_mosque(session)
    sign_in(client, "test-masjid")
    try:
        monkeypatch.setenv("BASE_URL", "https://primer.example.org/")
        reset_settings()
        page = text(client.get("/m/test-masjid/poster"))
    finally:
        monkeypatch.undo()
        reset_settings()
    # BASE_URL, not the address the request happened to arrive at.
    assert "primer.example.org/m/test-masjid/tonight" in page
    assert "localhost" not in page
    assert qr_decode(qr_matrix_from_svg(poster_qr(page))) == "https://primer.example.org/m/test-masjid/tonight"


# -- every route answers ---------------------------------------------------------------------


def test_every_lead_route_answers(app, client, session, setup_code):
    make_mosque(session)
    sign_in(client, "test-masjid")
    paths = {
        "lead.home": "/",
        "lead.new_mosque": "/new",
        "lead.created": "/m/test-masjid/created",
        "lead.pin": "/m/test-masjid/pin",
        "lead.edit": "/m/test-masjid/edit",
        "lead.poster": "/m/test-masjid/poster",
        "lead.prep": "/m/test-masjid/prep",
        "lead.og_image": "/og/test-masjid/3.png",
        "lead.favicon": "/favicon.ico",
        "lead.robots": "/robots.txt",
    }
    post_only = {"lead.signout", "lead.retry_primer"}
    endpoints = {rule.endpoint for rule in app.url_map.iter_rules() if rule.endpoint.startswith("lead.")}
    assert endpoints == set(paths) | post_only
    for endpoint, path in paths.items():
        expected = 303 if endpoint == "lead.pin" else 200  # a signed-in lead is sent on
        answer = client.get(path)
        assert answer.status_code == expected, path
        answer.close()
    post(client, "/m/test-masjid/signout")
    assert client.get("/m/test-masjid/pin").status_code == 200


def test_pages_with_forms_are_never_cached_or_framed(client, session, setup_code):
    make_mosque(session)
    for path in ("/new", "/m/test-masjid/pin"):
        headers = client.get(path).headers
        assert headers["Cache-Control"] == "no-store"
        assert headers["X-Frame-Options"] == "DENY"


def test_every_lead_page_behind_the_pin_is_sent_no_store(client, session):
    make_mosque(session)
    sign_in(client, "test-masjid")
    for path in ("/m/test-masjid/edit", "/m/test-masjid/prep", "/m/test-masjid/poster",
                 "/m/test-masjid/created"):
        answer = client.get(path)
        assert answer.status_code == 200, path
        assert answer.headers["Cache-Control"] == "no-store", path
    # So are the answers to its forms: a preview, a refused change, a refused PIN.
    preview = post(client, "/m/test-masjid/edit", {"form": "range", "action": "preview",
                                                    "end_surah": "2", "end_ayah": "260"})
    refused = post(client, "/m/test-masjid/edit", {"form": "range", "action": "save",
                                                    "end_surah": "", "end_ayah": ""})
    post(client, "/m/test-masjid/signout")
    wrong = sign_in(client, "test-masjid", OTHER_PIN)
    for answer in (preview, refused, wrong):
        assert answer.headers["Cache-Control"] == "no-store", answer.status_code
    # And a form sent without its token.
    assert client.post("/m/test-masjid/pin", data={"pin": PIN}).headers["Cache-Control"] == "no-store"
