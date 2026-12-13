"""The Shamsa: the art Qasim chose on 12 Dec 2026 (concept 2), wired into the pages.

The pieces are the art thread's, copied byte for byte from its folder
``art/2-shamsa/`` in the project files: ``paper-frame.svg`` and
``home-divider.svg`` (into ``static/img/art/``), ``apple-touch-icon.png`` (into
``static/img/``) and the inline medallion from ``insert.html`` (into
``templates/reader/_shamsa.html``, the element without the comment line above
it). The checksums below were taken from the art thread's files when they were
copied. A drawing that looks wrong goes back to the art thread; it is never
changed here.

Where the art goes: the medallion on the reader's cover card and on the home
page and nowhere else; the paper frame on the reader's paper panels on screen;
the divider on the home page; the icon on a phone's home screen. The browser
tab keeps the app's own icon.
"""

from __future__ import annotations

import hashlib
import re
from datetime import date, timedelta
from pathlib import Path

import pytest

import helpers_reader as h
from app.models import Primer
from helpers_lead import make_mosque as make_lead_mosque
from helpers_lead import sign_in
from test_static_rules import media_blocks, rules, styles

APP = Path(__file__).resolve().parent.parent / "app"
STATIC = APP / "static"
TEMPLATES = APP / "templates"

#: sha256 of each file as the art thread made it (art/2-shamsa/, 12 Dec 2026).
COPIED = {
    "img/art/paper-frame.svg": "2d4abb635241513e06a1e1f83018cd268bae973309c97485d0561c897f4cb27c",
    "img/art/home-divider.svg": "7dbaf65e8c2d7665341ba1638ffed2175e0e5b8217921d222cc38fb3f9bebcb9",
    "img/apple-touch-icon.png": "3498aea95fefd6d4633a146e904f2587669588c8fec7bd83604a2308817d30af",
}
#: sha256 of the medallion's element in insert.html: its second line, without the line's end.
SHAMSA = "60d6bf124f0b6851d9f5da124fd1551f6d7acaf508a6cff400c2229934f0d0a4"
#: sha256 of the concept's own icon.svg, which the browser tab does not use (too busy at 16 px).
SHAMSA_TAB_ICON = "9de8e2dd2ad7b65625ef1ee455a4363e36d2ee299d1129dfc8e7045df90f9792"

TAB_ICON = '<link rel="icon" type="image/svg+xml" href="/static/img/icon.svg">'
TOUCH_ICON = '<link rel="apple-touch-icon" href="/static/img/apple-touch-icon.png">'


@pytest.fixture(autouse=True)
def _simple_find(monkeypatch):
    """These tests are about pages, not about how the generation queue finds a primer."""
    h.use_simple_find(monkeypatch)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def text(response) -> str:
    assert response.status_code == 200, response.status_code
    return response.get_data(as_text=True)


def medallions(page: str) -> list[str]:
    """Every Shamsa medallion in a page, as markup (it holds no other svg inside it)."""
    return re.findall(r'<svg class="art-shamsa".*?</svg>', page, flags=re.S)


def partial() -> str:
    return (TEMPLATES / "reader" / "_shamsa.html").read_text(encoding="utf-8")


def ready_lead(client, session) -> None:
    """A real mosque on night 1, with night 1 stored and ready, and its lead signed in."""
    make_lead_mosque(session, "test-masjid", night=1)
    h.seed_night_one(session)
    assert sign_in(client, "test-masjid").status_code == 303


# -- the files are the art thread's ---------------------------------------------------


def test_the_art_files_are_the_art_threads_byte_for_byte(client):
    for name, digest in COPIED.items():
        data = (STATIC / name).read_bytes()
        assert sha256(data) == digest, name
        # The app serves them as they are.
        served = client.get(f"/static/{name}")
        assert served.status_code == 200 and served.data == data, name
        assert served.mimetype == ("image/png" if name.endswith(".png") else "image/svg+xml"), name
        served.close()
    for name in ("img/art/paper-frame.svg", "img/art/home-divider.svg"):
        svg = (STATIC / name).read_text(encoding="utf-8")
        # Each drawing keeps its content credentials, at the end, as it came.
        assert svg.count("<c2pa:manifest>") == 1 and svg.endswith("</c2pa:manifest></metadata></svg>")
        assert "<script" not in svg and "href" not in svg  # nothing in it reaches out or runs
    icon = (STATIC / "img" / "apple-touch-icon.png").read_bytes()
    assert icon[:8] == b"\x89PNG\r\n\x1a\n"
    assert (int.from_bytes(icon[16:20], "big"), int.from_bytes(icon[20:24], "big")) == (180, 180)


def test_only_the_pieces_the_app_uses_are_shipped():
    """The concept's other files (its full drawing, its icons at other sizes) stay with the art thread."""
    assert sorted(p.name for p in (STATIC / "img" / "art").iterdir()) == ["home-divider.svg", "paper-frame.svg"]
    shipped = {p.name for p in STATIC.rglob("*") if p.is_file()}
    for name in ("shamsa.svg", "icon-192.png", "icon-512.png", "icon-maskable-512.png", "icon-maskable.svg"):
        assert name not in shipped, name


def test_the_medallion_is_the_art_threads_markup():
    element = partial().rstrip("\n")
    assert sha256(element.encode("utf-8")) == SHAMSA
    assert "\n" not in element  # one line, as insert.html has it, and nothing else in the file
    assert element.startswith('<svg class="art-shamsa" ') and element.endswith("</svg>")
    assert element.count("<svg") == 1
    # Decoration only: hidden from a screen reader and never a stop for the keyboard.
    opener = element.split(">", 1)[0]
    assert 'aria-hidden="true"' in opener and 'focusable="false"' in opener
    # It holds no words, and nothing a template would read as its own.
    assert not re.sub(r"<[^>]+>", "", element).strip()
    assert not re.search(r"{[{%#]", element)


# -- the medallion: the cover and the home page, and nowhere else ---------------------------


def assert_one_medallion_on_the_big_moon(page: str) -> None:
    found = medallions(page)
    assert len(found) == 1 and page.count("art-shamsa") == 1
    assert found[0] == partial().rstrip("\n")
    assert sha256(found[0].encode("utf-8")) == SHAMSA
    # The first thing in the moon's box, so it lies under the ring and the moon.
    assert re.search(r'<div class="cover-moon"(?: aria-hidden="true")?>\s*<svg class="art-shamsa"', page)
    # Its stage has the box that cuts the rays at the sides, and no stars of its own.
    assert page.count('<div class="moon-stage moon-stage--shamsa" data-stage>') == 1
    assert page.count('<div class="shamsa-clip">') == 1
    assert "moon-stars" not in page
    assert "moon-stage--small" not in page
    assert h.a11y_problems(page) == []


@pytest.mark.parametrize("language", ["en", "ur"])
def test_the_cover_card_carries_the_medallion(client, session, language):
    ready_lead(client, session)
    page = text(client.get(f"/m/test-masjid/tonight?lang={language}"))
    assert_one_medallion_on_the_big_moon(page)
    cover = page.split('<section class="card card--cover"', 1)[1].split('<section class="card ', 1)[0]
    assert medallions(cover) == medallions(page)


def test_a_past_nights_cover_carries_it_too(client, session):
    h.make_mosque(session, "real", fixed_night=None, first_night=date.today() - timedelta(days=3))
    h.seed_night_one(session)
    page = text(client.get("/m/real/night/1"))
    assert '<section class="card card--cover"' in page
    assert_one_medallion_on_the_big_moon(page)


@pytest.mark.parametrize("language", ["en", "ur"])
def test_the_home_page_carries_the_medallion(client, session, language):
    page = text(client.get(f"/?lang={language}"))
    assert_one_medallion_on_the_big_moon(page)
    hero = page.split('<section class="home-hero">', 1)[1].split("</section>", 1)[0]
    assert medallions(hero) == medallions(page)


def assert_no_medallion(page: str, *, small_moon: bool = False) -> None:
    for mark in ("art-shamsa", "shamsa-clip", "moon-stage--shamsa"):
        assert mark not in page, mark
    if small_moon:
        # The small moon keeps its stars.
        assert '<div class="moon-stage moon-stage--small" data-stage>' in page
        assert '<div class="moon-stars" aria-hidden="true">' in page


@pytest.mark.parametrize("language", ["en", "ur"])
def test_the_waiting_page_has_the_small_moon_without_the_medallion(client, session, language):
    h.make_mosque(session)
    h.add_chapters(session)
    h.add_primer(session, None, status=Primer.QUEUED, language=language)
    page = text(client.get(f"/m/test/tonight?lang={language}"))
    assert 'data-state="preparing"' in page
    assert_no_medallion(page, small_moon=True)


@pytest.mark.parametrize("language", ["en", "ur"])
def test_the_past_nights_page_has_no_medallion(client, session, language):
    # Before the khatm: the list alone.
    h.make_mosque(session, "real", fixed_night=None, first_night=date.today() - timedelta(days=3))
    assert_no_medallion(text(client.get(f"/m/real/nights?lang={language}")))
    # After it: the small moon over the list, with its stars.
    h.make_mosque(session, "done", fixed_night=None, first_night=date.today() - timedelta(days=45))
    h.add_chapters(session)
    assert_no_medallion(text(client.get(f"/m/done/nights?lang={language}")), small_moon=True)


def test_the_leads_pages_the_sheets_and_the_poster_have_no_medallion(client, session):
    # Before signing in: the PIN page, and the closed page for creating a mosque.
    make_lead_mosque(session, "test-masjid", night=1)
    h.seed_night_one(session)
    for path in ("/m/test-masjid/pin", "/new", "/m/nobody/tonight"):
        assert_no_medallion(client.get(path).get_data(as_text=True))
    assert sign_in(client, "test-masjid").status_code == 303
    for path in ("/m/test-masjid/edit", "/m/test-masjid/poster", "/m/test-masjid/prep",
                 "/m/test-masjid/tonight/print", "/m/test-masjid/tonight/print?lang=ur"):
        page = text(client.get(path))
        assert_no_medallion(page)
        assert "moon-stage" not in page, path


# -- icons -------------------------------------------------------------------------------


def test_reader_and_lead_pages_offer_the_home_screen_icon_and_keep_the_tab_icon(client, session):
    make_lead_mosque(session, "test-masjid", night=1)
    h.seed_night_one(session)
    pages = ["/", "/new", "/m/test-masjid/pin", "/m/test-masjid/tonight", "/m/test-masjid/tonight?lang=ur",
             "/m/test-masjid/nights", "/m/nobody/tonight"]
    for path in pages:
        page = client.get(path).get_data(as_text=True)
        head = page.split("</head>", 1)[0]
        assert head.count(TOUCH_ICON) == 1, path
        assert head.count(TAB_ICON) == 1, path
        assert 'rel="manifest"' not in page, path  # no web manifest
    assert sign_in(client, "test-masjid").status_code == 303
    for path in ("/m/test-masjid/edit", "/m/test-masjid/poster", "/m/test-masjid/prep"):
        head = text(client.get(path)).split("</head>", 1)[0]
        assert head.count(TOUCH_ICON) == 1 and head.count(TAB_ICON) == 1, path
    # The tab keeps the app's own icon, not the concept's.
    assert sha256((STATIC / "img" / "icon.svg").read_bytes()) != SHAMSA_TAB_ICON


# -- the styles ----------------------------------------------------------------------------


def at_blocks(css: str, opener: str) -> list[str]:
    """What stands inside every ``<opener> { ... }`` of a stylesheet, braces matched."""
    blocks = []
    for found in re.finditer(re.escape(opener) + r"\s*\{", css):
        depth, at = 1, found.end()
        while depth and at < len(css):
            depth += {"{": 1, "}": -1}.get(css[at], 0)
            at += 1
        blocks.append(css[found.end() : at - 1])
    return blocks


def outside_blocks(css: str) -> str:
    """A stylesheet without anything inside an @media or @supports block."""
    for opener in re.findall(r"@(?:media|supports)[^{]*", css):
        for block in at_blocks(css, opener.strip()):
            css = css.replace(block, "")
    return css


def declared(css: str, selector: str) -> list[dict[str, str]]:
    return [values for selectors, values in rules(css) if selector in selectors]


def test_the_medallion_is_placed_as_the_art_thread_placed_it():
    css = styles("tokens.css")
    (placed,) = declared(outside_blocks(css), ".art-shamsa")
    assert placed == {
        "position": "absolute", "left": "50%", "top": "50%", "width": "190%", "height": "190%",
        "transform": "translate(-50%, -50%)", "pointer-events": "none", "overflow": "visible",
    }
    # The stars round the moon are still drawn wherever a stage has no medallion.
    assert declared(outside_blocks(css), ".moon-stars")


def widest(width: str) -> float:
    """The most rem a moon's width can come to: a plain ``Nrem``, the smallest plain
    ``Nrem`` among the arguments of ``min(...)``, or the last (the most) of ``clamp(...)``."""
    plain = re.fullmatch(r"([\d.]+)rem", width)
    if plain:
        return float(plain.group(1))
    clamp = re.fullmatch(r"clamp\(.*,\s*([\d.]+)rem\)", width)
    if clamp:
        return float(clamp.group(1))
    assert width.startswith("min(") and width.endswith(")"), width
    args, depth, part = [], 0, ""
    for char in width[4:-1]:
        depth += {"(": 1, ")": -1}.get(char, 0)
        if char == "," and depth == 0:
            args.append(part.strip())
            part = ""
        else:
            part += char
    args.append(part.strip())
    caps = [float(m.group(1)) for m in (re.fullmatch(r"([\d.]+)rem", a) for a in args) if m]
    assert caps, width
    return min(caps)


def test_the_rays_never_make_a_page_scroll_sideways_and_are_cut_only_at_the_sides():
    css = styles("tokens.css")
    (clip,) = at_blocks(css, "@supports (overflow: clip)")
    assert declared(clip, ".shamsa-clip") == [{"overflow-x": "clip"}]
    # Before iOS 16 (no overflow: clip): hidden, with room above and below for the whole medallion.
    (old,) = at_blocks(css, "@supports not (overflow: clip)")
    assert declared(old, ".shamsa-clip") == [{
        "overflow": "hidden", "padding-top": "6.3rem", "padding-bottom": "6.3rem",
        "margin-top": "-6.3rem", "margin-bottom": "-6.3rem",
    }]
    assert declared(old, ".moon-stage--shamsa") == [{"display": "flow-root", "pointer-events": "none"}]
    # 6.3rem is the medallion's reach past a moon 14rem wide (45% of it): no moon is wider.
    widths = []
    for name in ("tokens.css", "reader.css", "lead.css"):
        for selectors, values in rules(styles(name)):
            if any(s.endswith(".cover-moon") for s in selectors) and "width" in values:
                widths.append(widest(values["width"]))
    assert len(widths) >= 4 and max(widths) == 14
    assert round(0.45 * max(widths), 2) == 6.3
    # On the cover the box reaches over the card's padding, at every width.
    reader = styles("reader.css")
    assert declared(outside_blocks(reader), ".card") == [{"display": "flex", "flex-direction": "column", "padding": "0 20px"}]
    assert declared(outside_blocks(reader), ".card--cover .shamsa-clip") == [{
        "margin-left": "-20px", "margin-right": "-20px", "padding-left": "20px", "padding-right": "20px",
    }]
    (small,) = media_blocks(reader, "(max-width: 359px)")
    assert declared(small, ".card")[0]["padding-inline"] == "14px"
    assert declared(small, ".card--cover .shamsa-clip") == [{
        "margin-left": "-14px", "margin-right": "-14px", "padding-left": "14px", "padding-right": "14px",
    }]


def test_the_paper_frame_is_on_the_readers_panels_on_screen_only():
    reader = styles("reader.css")
    # Everywhere: the plain rule, as before.
    (plain,) = declared(outside_blocks(reader), ".paper::before")
    assert plain["border"] == "1px solid var(--paper-rule)" and "border-image" not in plain
    # On screen: the frame, 18 px cells, 5 px in from the edge.
    framed = [values for block in media_blocks(reader, "screen") for values in declared(block, ".paper::before")]
    assert framed == [{
        "inset": "5px", "border": "18px solid transparent", "border-radius": "0",
        "border-image": "url(../img/art/paper-frame.svg) 18 / 18px stretch",
    }]
    # With forced colours: the plain rule again, in the system's colour.
    (forced,) = media_blocks(reader, "(forced-colors: active)")
    (reset,) = declared(forced, ".paper::before")
    assert reset["border"] == "1px solid CanvasText" and reset["border-image"] == "none"
    assert reset["inset"] == "6px"
    assert reader.index("@media (forced-colors: active)") > reader.index("@media screen")
    # The frame is named once, and only by the reader's stylesheet: the prep sheet,
    # the print sheet and the poster keep their plain rules.
    for name in ("tokens.css", "lead.css", "prep.css", "print.css", "extras.css", "fonts.css"):
        assert "paper-frame.svg" not in styles(name), name
        assert "border-image" not in styles(name), name
    assert reader.count("paper-frame.svg") == 1
    (prep,) = declared(outside_blocks(styles("prep.css")), ".prep-page .paper::before")
    assert prep["border"] == "1px solid var(--paper-rule)"


def test_the_home_divider_replaces_the_short_gold_rule_on_the_home_page_only():
    lead = styles("lead.css")
    (divider,) = declared(outside_blocks(lead), ".lead .home-menu__title::before")
    assert divider["background"] == "url(../img/art/home-divider.svg) center / contain no-repeat"
    assert (divider["width"], divider["height"], divider["margin-left"], divider["top"]) == ("132px", "14px", "-66px", "-5px")
    assert lead.count("home-divider.svg") == 1
    for name in ("tokens.css", "reader.css", "prep.css", "print.css", "extras.css"):
        assert "home-divider.svg" not in styles(name), name
    # The menu's heading it sits over is the home page's alone.
    using = [p.relative_to(TEMPLATES).as_posix() for p in TEMPLATES.rglob("*.html") if "home-menu__title" in p.read_text(encoding="utf-8")]
    assert using == ["lead/home.html"]


def test_the_art_is_wired_without_important():
    """The art thread's own screenshots needed !important to sit over the live styles; the app's rules do not."""
    art = ("art-shamsa", "shamsa-clip", "moon-stage--shamsa", ".paper::before", "home-menu__title::before")
    for path in sorted((STATIC / "css").glob("*.css")):
        for selectors, values in rules(styles(path.name)):
            if any(mark in s for s in selectors for mark in art):
                assert not any("!important" in v for v in values.values()), (path.name, selectors)
