"""The link preview image: a 1200 by 630 PNG per mosque and night, cached, never with verse text."""

from __future__ import annotations

import io
import re

import pytest
from PIL import Image
from sqlalchemy import select

from app import og
from app.models import Chapter, Mosque
from app.nights import Night, compute_nights
from helpers_lead import make_mosque, post, sign_in


@pytest.fixture(autouse=True)
def empty_cache():
    og._cache.clear()
    yield
    og._cache.clear()


def picture(data: bytes) -> Image.Image:
    return Image.open(io.BytesIO(data))


def test_the_image_route_returns_a_1200_by_630_png(client, session):
    make_mosque(session, night=3)
    answer = client.get("/og/test-masjid/3.png")
    assert answer.status_code == 200
    assert answer.mimetype == "image/png"
    image = picture(answer.data)
    assert image.format == "PNG" and image.size == (1200, 630)
    # The ground colour of the brief, in the corner.
    assert image.convert("RGB").getpixel((5, 5)) == og.GROUND
    assert "max-age" in answer.headers["Cache-Control"] and answer.headers["ETag"]


def test_an_unknown_mosque_or_night_is_not_found(client, session):
    make_mosque(session, night=3)
    assert client.get("/og/nobody/1.png").status_code == 404
    last = len(compute_nights("juz"))
    for path in (f"/og/test-masjid/{last + 1}.png", "/og/test-masjid/0.png",
                 "/og/test-masjid/-1.png", "/og/test-masjid/x.png", "/og/test-masjid/3"):
        assert client.get(path).status_code == 404, path


def test_a_night_that_is_not_open_yet_has_no_picture(client, session):
    """The picture shows a night's range, so it is there only once the night's page is."""
    make_mosque(session, night=3)
    for number in (1, 2, 3):
        assert client.get(f"/og/test-masjid/{number}.png").status_code == 200
    last = len(compute_nights("juz"))
    for number in (4, 5, last):
        refused = client.get(f"/og/test-masjid/{number}.png")
        assert refused.status_code == 404, number
        assert refused.mimetype != "image/png"


@pytest.mark.parametrize(
    "slug, night, fixed_night",
    [
        ("not-started", -4, None),  # the first night is five days away
        ("mid-month", 3, None),
        ("complete", 40, None),  # ten nights after the khatm
        ("demo", 5, 8),  # the demo opens any night
    ],
)
def test_the_picture_answers_exactly_when_the_nights_page_does(client, session, slug, night, fixed_night):
    make_mosque(session, slug, night=night, fixed_night=fixed_night)
    last = len(compute_nights("juz"))
    opened = []
    for number in (0, 1, 2, 3, 4, 8, 9, last, last + 1):
        page = client.get(f"/m/{slug}/night/{number}").status_code
        picture = client.get(f"/og/{slug}/{number}.png").status_code
        assert (page == 404) == (picture == 404), (slug, number, page, picture)
        assert picture in (200, 404)
        if picture == 200:
            opened.append(number)
    expected = {
        "not-started": [],
        "mid-month": [1, 2, 3],
        "complete": [1, 2, 3, 4, 8, 9, last],
        "demo": [1, 2, 3, 4, 8, 9, last],
    }
    assert opened == expected[slug]


def picture_address(client, path: str) -> str:
    """The address a page gives a chat app for its picture (``og:image``)."""
    page = client.get(path).get_data(as_text=True)
    found = re.search(r'<meta property="og:image" content="([^"]*)"', page)
    assert found, f"{path} names no picture"
    return found.group(1).replace("&amp;", "&")


def test_tonights_page_only_names_a_picture_that_exists(client, session):
    make_mosque(session, night=3)
    address = picture_address(client, "/m/test-masjid/tonight")
    assert address.startswith("http://localhost/og/test-masjid/3.png?v=")
    assert client.get(address.removeprefix("http://localhost")).status_code == 200
    assert client.get("/og/test-masjid/3.png").status_code == 200
    # Before the first night the page names no picture at all.
    make_mosque(session, "not-started", night=-4)
    assert "/og/not-started/" not in client.get("/m/not-started/tonight").get_data(as_text=True)


def test_the_pictures_address_carries_the_pictures_own_tag(client, session):
    """A chat app keeps a link's picture by its address: the mark in it is the picture's ETag."""
    make_mosque(session, night=3)
    for number, name in ((2, "Second surah"), (3, "Third surah")):  # stand-in names
        session.add(Chapter(number=number, name_arabic="", name_simple=name, verses_count=7))
    session.commit()
    for path in ("/m/test-masjid/tonight", "/m/test-masjid/night/3", "/m/test-masjid/night/2"):
        address = picture_address(client, path)
        number = "2" if path.endswith("/2") else "3"
        start, mark = address.split("?v=")
        assert start == f"http://localhost/og/test-masjid/{number}.png"
        assert re.fullmatch(r"[0-9a-f]{24}", mark)
        served = client.get(address.removeprefix("http://localhost"))
        assert served.status_code == 200 and served.mimetype == "image/png"
        assert served.headers["ETag"] == f'"{mark}"'
    # English and Urdu pages name one and the same picture.
    assert picture_address(client, "/m/test-masjid/tonight?lang=ur") == picture_address(
        client, "/m/test-masjid/tonight?lang=en"
    )
    # Opening the page again changes nothing: the address is new only when the picture is.
    assert picture_address(client, "/m/test-masjid/tonight") == picture_address(client, "/m/test-masjid/tonight")


def test_the_pictures_address_changes_when_the_picture_does(client, session, monkeypatch):
    make_mosque(session, night=3)
    seen = [picture_address(client, "/m/test-masjid/tonight")]

    # The lead moves where tonight starts and ends.
    sign_in(client, "test-masjid")
    saved = post(client, "/m/test-masjid/edit",
                 {"form": "range", "action": "save", "from_surah": "3", "from_ayah": "10",
                  "end_surah": "3", "end_ayah": "120"})
    assert saved.status_code == 303
    seen.append(picture_address(client, "/m/test-masjid/tonight"))
    # The surahs' names are stored, so the picture gains a line.
    session.add(Chapter(number=3, name_arabic="", name_simple="Third surah", verses_count=200))
    session.commit()
    seen.append(picture_address(client, "/m/test-masjid/tonight"))
    # The mosque's name changes.
    session.scalars(select(Mosque)).one().name = "Renamed Masjid"
    session.commit()
    seen.append(picture_address(client, "/m/test-masjid/tonight"))
    # The drawing itself changes.
    monkeypatch.setattr(og, "VERSION", og.VERSION + "-next")
    seen.append(picture_address(client, "/m/test-masjid/tonight"))

    assert len(set(seen)) == len(seen) == 5
    for address in seen:
        assert address.startswith("http://localhost/og/test-masjid/3.png?v=")
    # Each time the mark is the tag of the picture as it now stands.
    now = client.get("/og/test-masjid/3.png")
    assert seen[-1].endswith("?v=" + now.headers["ETag"].strip('"'))
    # A night that did not change keeps its address through all of it.
    assert picture_address(client, "/m/test-masjid/night/2").endswith(
        "?v=" + client.get("/og/test-masjid/2.png").headers["ETag"].strip('"')
    )


def test_the_picture_is_the_one_that_stands_now_whatever_mark_asks_for_it(client, session):
    """An old address (a chat app's, from before a change) still answers, with today's picture."""
    make_mosque(session, night=3)
    plain = client.get("/og/test-masjid/3.png")
    for mark in ("?v=000000000000000000000000", "?v=", "?v=3-2.253-3.92", "?other=1"):
        marked = client.get("/og/test-masjid/3.png" + mark)
        assert marked.status_code == 200 and marked.data == plain.data
        assert marked.headers["ETag"] == plain.headers["ETag"]
    # A night that is not open has no picture under any mark.
    assert client.get("/og/test-masjid/4.png?v=" + plain.headers["ETag"].strip('"')).status_code == 404


def test_raising_the_drawings_version_replaces_a_kept_picture(client, session, monkeypatch):
    """``og.VERSION`` is raised when the drawing changes: no copy made before may pass as current."""
    make_mosque(session, night=3)
    drawn = []
    real = og.draw_image
    monkeypatch.setattr(og, "draw_image", lambda *a: drawn.append(a) or real(*a))
    first = client.get("/og/test-masjid/3.png")
    kept = client.get("/og/test-masjid/3.png", headers={"If-None-Match": first.headers["ETag"]})
    assert kept.status_code == 304 and len(drawn) == 1

    monkeypatch.setattr(og, "VERSION", og.VERSION + "-next")
    # A browser that asks "has it changed?" with the old tag is sent the picture again...
    asked = client.get("/og/test-masjid/3.png", headers={"If-None-Match": first.headers["ETag"]})
    assert asked.status_code == 200 and asked.data
    assert asked.headers["ETag"] != first.headers["ETag"]
    # ...and the server's own kept copy was not handed out: it drew a new one.
    assert len(drawn) == 2
    night = Night(3, "2:253", "3:92", "preset")
    assert og.picture_tag("Test Masjid", night) == asked.headers["ETag"].strip('"')
    monkeypatch.undo()
    assert og.picture_tag("Test Masjid", night) == first.headers["ETag"].strip('"')


def test_the_home_pages_picture_is_marked_with_the_kept_files_own_tag(client, tmp_path, monkeypatch):
    def home_picture() -> str:
        return picture_address(client, "/")

    address = home_picture()
    start, mark = address.split("?v=")
    assert start == "http://localhost/static/img/home-preview.png"
    assert mark == og.home_image_tag() and re.fullmatch(r"[0-9a-f]{12}", mark)
    assert client.get(address.removeprefix("http://localhost")).mimetype == "image/png"
    assert home_picture() == address  # the same file, the same address

    # Another file (a picture drawn again) gives another address; no file, no mark.
    other = tmp_path / "home.png"
    other.write_bytes(b"not the kept picture")
    monkeypatch.setattr(og, "home_image_path", lambda: other)
    assert og.home_image_tag() != mark
    assert home_picture() == f"{start}?v={og.home_image_tag()}"
    other.write_bytes(b"drawn once more, a little longer")
    assert home_picture() == f"{start}?v={og.home_image_tag()}" != address
    monkeypatch.setattr(og, "home_image_path", lambda: tmp_path / "missing.png")
    assert og.home_image_tag() == "" and home_picture() == start


def test_the_image_is_kept_and_a_browser_can_ask_if_it_changed(client, session, monkeypatch):
    make_mosque(session, night=3)
    drawn = []
    real = og.draw_image
    monkeypatch.setattr(og, "draw_image", lambda *a: drawn.append(a) or real(*a))

    first = client.get("/og/test-masjid/3.png")
    second = client.get("/og/test-masjid/3.png")
    assert first.data == second.data and len(drawn) == 1  # drawn once, then kept
    unchanged = client.get("/og/test-masjid/3.png", headers={"If-None-Match": first.headers["ETag"]})
    assert unchanged.status_code == 304 and unchanged.data == b""
    client.get("/og/test-masjid/2.png")
    assert len(drawn) == 2  # one picture per night


def test_the_image_is_redrawn_when_the_name_or_the_range_changes(client, session):
    make_mosque(session, night=3)
    first = client.get("/og/test-masjid/3.png")

    mosque = session.scalars(select(Mosque)).one()
    mosque.name = "Renamed Masjid"
    session.commit()
    renamed = client.get("/og/test-masjid/3.png")
    assert renamed.headers["ETag"] != first.headers["ETag"] and renamed.data != first.data

    sign_in(client, "test-masjid")
    surah, ayah = compute_nights("juz")[2].from_key.split(":")
    post(client, "/m/test-masjid/edit",
         {"form": "range", "action": "save", "end_surah": surah, "end_ayah": int(ayah) + 30})
    moved = client.get("/og/test-masjid/3.png")
    assert moved.headers["ETag"] != renamed.headers["ETag"] and moved.data != renamed.data
    assert len(og._cache) == 1  # still one picture for this mosque and night


def test_the_image_names_the_surahs_once_they_are_stored(client, session):
    make_mosque(session, night=1)
    plain = client.get("/og/test-masjid/1.png")
    for number, name in ((1, "First surah"), (2, "Second surah")):  # stand-in names
        session.add(Chapter(number=number, name_arabic="", name_simple=name, verses_count=7))
    session.commit()
    named = client.get("/og/test-masjid/1.png")
    assert named.headers["ETag"] != plain.headers["ETag"]


def test_only_keys_names_and_numbers_go_into_the_drawing(monkeypatch):
    """No verse text ever goes into an image: the drawing is given plain facts only."""
    seen = []
    monkeypatch.setattr(og, "draw_image", lambda *a: seen.append(a) or b"png")
    night = Night(8, "6:111", "7:87", "preset")
    og.image_for("demo", "Demo Masjid", night, ("Surah A", "Surah B"))
    (args,) = seen
    assert args[:4] == (8, "6:111 to 7:87", "Surah A to Surah B", "Demo Masjid")
    assert 0 < args[4] < args[5] <= 240  # quarters recited before and after tonight


def test_the_ring_counts_what_has_been_recited(monkeypatch):
    seen = []
    monkeypatch.setattr(og, "draw_image", lambda *a: seen.append(a) or b"png")
    ranges = compute_nights("juz")
    og.image_for("a", "A", ranges[0])
    og.image_for("b", "B", ranges[29])
    assert seen[0][4:] == (0.0, 8.0)
    assert seen[1][4:] == (232.0, 240.0)


@pytest.mark.parametrize(
    "name",
    [
        "Demo Masjid",
        "A",
        "Islamic Centre of Greater North-West Edmonton and All the Surrounding Communities",
        "Masjid Ḥamzah ʿAlī, Montréal",
        "مسجد الاختبار",  # a name in Arabic script ("the test mosque")
        "Masjid مسجد",
        "🕌",
        "",
    ],
)
def test_any_name_draws(name):
    for night in compute_nights("juz")[::7]:
        image = picture(og.draw_image(night.number, "1:1 to 2:141", "", name, 0.0, 8.0))
        assert image.size == (og.WIDTH, og.HEIGHT)


def test_names_keep_what_the_fonts_can_draw():
    assert og.latin_text("Masjid Ḥamzah ʿAlī") == "Masjid Hamzah Ali"
    assert og.latin_text("Montréal – Centre") == "Montréal – Centre"
    assert og.latin_text("مسجد") == ""


def test_the_fonts_open():
    for path in (og.HEADING_FONT, og.TEXT_FONT, og.TEXT_FONT_BOLD):
        assert path.exists()
        assert og._font(path, 40).getname()[0] in ("Marcellus", "Instrument Sans", "Instrument Sans SemiBold")


def test_the_cache_stays_small(monkeypatch):
    monkeypatch.setattr(og, "draw_image", lambda *a: b"png")
    monkeypatch.setattr(og, "MAX_CACHED", 5)
    night = compute_nights("juz")[0]
    for i in range(12):
        og.image_for(f"mosque-{i}", "Name", night)
    assert len(og._cache) == 5
    assert ("mosque-11", 1) in og._cache and ("mosque-0", 1) not in og._cache


def test_the_moon_grows_on_the_right_and_shrinks_on_the_left():
    def lit_side(night: int) -> float:
        xs = [x for x, _ in og.moon_polygon(night, 0, 0, 100)]
        return sum(xs) / len(xs)

    assert lit_side(5) > 0  # waxing: lit on the right
    assert lit_side(25) < 0  # waning: lit on the left


def test_cover_art_for_the_home_page():
    art = og.cover_art(night=8)
    states = [seg["state"] for seg in art["segments"]]
    assert len(states) == 30
    assert states[:7] == ["done"] * 7 and states[7] == "tonight" and set(states[8:]) == {"todo"}
    assert art["moon_d"].startswith("M") and art["moon_d"].endswith("Z")


# -- the home page's picture ---------------------------------------------------------


def test_the_home_picture_is_a_1200_by_630_png_kept_with_the_static_files():
    path = og.home_image_path()
    assert path.exists() and path.parts[-3:] == ("static", "img", "home-preview.png")
    image = picture(path.read_bytes())
    assert image.format == "PNG" and image.size == (1200, 630)
    assert image.convert("RGB").getpixel((5, 5)) == og.GROUND
    assert path.stat().st_size < 400_000  # chat apps skip a picture that is too heavy


def test_the_home_picture_is_drawn_from_interface_wording_only(monkeypatch, tmp_path):
    """It is drawn by the same code as a night's picture and is given three plain strings."""
    seen = []
    real = og.draw_home_image
    monkeypatch.setattr(og, "draw_home_image", lambda *a: seen.append(a) or real(*a))
    monkeypatch.setattr(og, "home_image_path", lambda: tmp_path / "home.png")  # leave the kept file alone
    written = og.write_home_image()
    (args,) = seen
    assert args[0] == "Layali"
    assert args[1] == "Your companion for every night of taraweeh"
    assert "what your mosque will recite tonight" in args[2]
    # Latin letters only: no Arabic script of any kind goes into it.
    assert all(ord(ch) < 0x0600 for text in args for ch in text)
    image = picture(written.read_bytes())
    assert image.format == "PNG" and image.size == (og.WIDTH, og.HEIGHT)
    assert image.convert("RGB").getpixel((5, 5)) == og.GROUND


# -- the picture's sky and moon ------------------------------------------------------


def brightness(pixel) -> float:
    return 0.2126 * pixel[0] + 0.7152 * pixel[1] + 0.0722 * pixel[2]


@pytest.mark.parametrize("night, quarters", [(1, (0.0, 8.0)), (15, (112.0, 120.0)), (30, (232.0, 240.0))])
def test_every_corner_stays_the_ground_colour_and_the_picture_stays_light(night, quarters):
    data = og.draw_image(night, "1:1 to 2:141", "Surah A to Surah B", "Test Masjid", *quarters)
    image = picture(data).convert("RGB")
    for corner in ((5, 5), (og.WIDTH - 6, 5), (5, og.HEIGHT - 6), (og.WIDTH - 6, og.HEIGHT - 6)):
        assert image.getpixel(corner) == og.GROUND
    assert len(data) < 400_000  # chat apps skip a picture that is too heavy


def test_no_bright_star_lies_under_the_words_or_in_a_corner():
    for x, y, radius, _ in og._STARS:
        assert x <= 600, "the words begin at 600"
        assert 20 <= x <= og.WIDTH - 20 and 20 <= y <= og.HEIGHT - 20
        # Clear of the ring and the moon inside it (centre 300, 315; the ring's outer edge is at 224).
        assert ((x - 300) ** 2 + (y - 315) ** 2) ** 0.5 > 236
    for x, y, arm in og._GLINTS:
        assert x + arm <= 600
        assert ((x - 300) ** 2 + (y - 315) ** 2) ** 0.5 > 236 + arm


def test_the_moon_is_shaded_brightest_at_its_sunlit_edge_and_faintly_lit_on_its_dark_part():
    cx, cy = 300, 315
    waxing = picture(og.draw_image(8, "x", "", "A", 56.0, 64.0)).convert("RGB")
    waning = picture(og.draw_image(22, "x", "", "A", 168.0, 176.0)).convert("RGB")
    # Night 8 is lit on the right: brighter near the right edge than beside the terminator.
    assert brightness(waxing.getpixel((cx + 108, cy - 44))) > brightness(waxing.getpixel((cx + 6, cy + 96)))
    # Night 22 is its mirror image.
    assert brightness(waning.getpixel((cx - 108, cy - 44))) > brightness(waning.getpixel((cx - 6, cy + 96)))
    # The dark part is still a moon: lighter than the sky, far darker than the lit part.
    dark = waxing.getpixel((cx - 80, cy))
    assert brightness(og.GROUND) < brightness(dark) < brightness(waxing.getpixel((cx + 80, cy))) / 3


def test_cover_art_carries_the_same_ring_the_reader_pages_draw():
    from app import moon

    art = og.cover_art(night=8)
    ring = art["ring"]
    assert isinstance(ring, moon.MoonRing) and ring.night == 8
    assert ring.filled == pytest.approx(8.0)
    assert [shape.tonight for shape in ring.shapes].index(True) == 7
    assert all(shape.dot is None for shape in ring.shapes)  # the home page marks no night
