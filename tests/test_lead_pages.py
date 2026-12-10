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
from sqlalchemy import func, select

from app import generation, nights, providers, schedule, security
from app.config import reset_settings
from app.models import EventLog, Mosque, Override, Primer
from app.routes import lead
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
    return " ".join(re.sub(r"<[^>]+>", " ", text(response)).split())


# -- home ----------------------------------------------------------------------


def test_home_says_what_the_app_is_and_offers_to_set_up_a_mosque(client):
    page = text(client.get("/"))
    assert "Tonight's taraweeh in 2 minutes" in page.replace("&#39;", "'")
    assert 'href="/new"' in page
    assert "/m/demo/tonight" not in page


def test_home_links_to_the_demo_once_it_exists(client, session):
    make_mosque(session, "demo", name="Demo Masjid", fixed_night=8)
    assert 'href="/m/demo/tonight"' in text(client.get("/"))


def metas(page: str) -> dict[str, str]:
    """The page's <meta> tags, by their ``property`` or ``name``."""
    found = re.findall(r'<meta (?:property|name)="([^"]+)" content="([^"]*)"', page)
    return {name: content.replace("&#39;", "'") for name, content in found}


def test_home_has_the_tags_a_chat_app_reads_for_a_link_preview(client):
    page = text(client.get("/"))
    tags = metas(page)
    assert tags["og:title"] == "Taraweeh Primer: Tonight's taraweeh in 2 minutes"
    assert tags["twitter:title"] == tags["og:title"]
    assert tags["description"] == tags["og:description"] == tags["twitter:description"]
    assert "what your mosque will recite tonight" in tags["description"]
    assert tags["og:type"] == "website" and tags["og:site_name"] == "Taraweeh Primer"
    assert tags["og:url"] == "http://localhost/"
    assert '<link rel="canonical" href="http://localhost/">' in page
    # One fixed picture, 1200 by 630, at a full address.
    assert tags["og:image"] == "http://localhost/static/img/home-preview.png"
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
    assert tags["og:image"] == "https://primer.example.org/static/img/home-preview.png"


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


def test_creation_is_closed_when_no_setup_code_is_set(client, session, no_setup_code, queued):
    page = client.get("/new")
    assert page.status_code == 200
    assert "closed" in text(page)
    assert "<form" not in text(page)
    for code in ("", "anything"):
        refused = post(client, "/new", new_mosque_form(setup_code=code, first_night="2026-12-10"))
        assert refused.status_code == 403
    assert mosques(session) == [] and queued == []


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
    odd = post(client, "/new", new_mosque_form(first_night=today, form_id='"><script>', pin="123"))
    assert "<script>" not in text(odd).replace('<script src="/static/js/lead.js" defer></script>', "")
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
    # Only surahs tonight may end in are offered, with the ayahs allowed in each.
    first, last = (int(k.split(":")[0]) for k in (tonight.from_key, nights.max_end(tonight.from_key)))
    for number in range(first, last + 1):
        assert f'<option value="{number}"' in page
    assert f'<option value="{first - 1}"' not in page
    assert f'<option value="{last + 1}"' not in page
    for name in ("end_ayah", "preset", "first_night", "show_occasions"):
        assert f'name="{name}"' in page
    assert 'href="/m/test-masjid/poster"' in page
    assert "http://localhost/m/test-masjid/tonight" in page
    assert 'href="/m/test-masjid/prep"' in page
    assert 'action="/m/test-masjid/signout"' in page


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
    page = text(client.get("/m/test-masjid/edit"))
    assert "Saved" in page and "You set this end yourself" in page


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
        ("2", "999", "has 286 ayahs"),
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
        assert notices["ok"] == f"Saved. Tonight now ends at {surah}:{int(ayah) + step}."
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
        "ok": f"Saved. Tonight now ends at {surah}:{int(ayah) + 1}. "
        "If this range is new, its primer takes a few minutes to write."
    }
    assert _generation_rows(session) == (4, 1)  # tonight and tomorrow, in two languages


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


def test_the_poster_has_an_svg_qr_code_for_the_mosques_link(client, session):
    make_mosque(session, name="Masjid An-Noor")
    sign_in(client, "test-masjid")
    page = text(client.get("/m/test-masjid/poster"))
    link = "http://localhost/m/test-masjid/tonight"

    # The QR code on the page is the one segno makes for the absolute link.
    expected = segno.make(link, error="m", micro=False).svg_inline(
        border=4, dark="#000", light="#fff", omitsize=True, svgclass="poster-qr", lineclass=None
    )
    drawn = page[page.index("<svg") : page.index("</svg>") + len("</svg>")]
    assert drawn.count("<path") == 2 and 'class="poster-qr"' in drawn
    assert drawn[drawn.index("<path") :] == expected[expected.index("<path") :]
    # Read back square by square, the code says the link and nothing else.
    assert qr_decode(qr_matrix_from_svg(drawn)) == link

    assert "Masjid An-Noor" in page
    assert "Tonight's taraweeh in 2 minutes" in page.replace("&#39;", "'")
    assert 'lang="ur" dir="rtl"' in page  # the Urdu line
    assert "localhost/m/test-masjid/tonight" in page  # the link in text
    assert "No app, no login." in page


def test_a_mosques_name_cannot_put_markup_into_the_poster(client, session):
    make_mosque(session, name='</title><script>alert(1)</script>')
    sign_in(client, "test-masjid")
    page = text(client.get("/m/test-masjid/poster"))
    assert "<script>alert" not in page
    assert page.count("<script") == 1  # only the page's own lead.js
    edit = text(client.get("/m/test-masjid/edit"))
    assert "<script>alert" not in edit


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
    drawn = page[page.index("<svg") : page.index("</svg>") + len("</svg>")]
    assert qr_decode(qr_matrix_from_svg(drawn)) == "https://primer.example.org/m/test-masjid/tonight"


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
