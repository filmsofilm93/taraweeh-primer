"""The link preview image: what a chat app shows when the share link is pasted.

Build brief: a 1200 by 630 image drawn with Pillow on the server, cached per
mosque and night. It shows the ground colour, the moon in its ring, "Night N",
the range and the mosque's name. No verse text ever goes into an image: the
range appears as verse keys and surah names only.

The moon and the ring use the same geometry as the page (``app/moon.py``), and
the same look: a soft haze round the moon, shading across its lit face, a
faintly lit dark part, and a few stars in the empty sky round the ring. The
corners stay the plain ground colour, and no star lies under the words.

The home page has one fixed picture of the same kind, with the app's name in
place of a night: ``static/img/home-preview.png``. It is drawn here too and
kept as a file; ``python -m app.og`` draws it again after a change.
"""

from __future__ import annotations

import hashlib
import io
import math
import threading
import unicodedata
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps, features

from . import moon
from .nights import Night
from .quran_meta import get_meta

WIDTH, HEIGHT = 1200, 630
_SCALE = 2  # drawn at twice the size, then shrunk: smooth arcs and edges
#: Raise when the drawing changes. Every kept copy is then replaced: the
#: picture's tag changes, and with it the address a night's page gives for it.
VERSION = "4"

# The palette of the build brief (the same values as static/css/tokens.css).
GROUND = (11, 16, 38)
SURFACE = (22, 29, 63)
HAIRLINE = (42, 49, 87)
TEXT = (242, 236, 221)
TEXT_2 = (201, 206, 227)
GOLD = (230, 190, 122)
GOLD_DIM = (185, 154, 99)  # nights already recited (--gold-dim on the page)
GOLD_BRIGHT = (245, 214, 155)  # tonight's segment (--gold-bright)
HAZE = (142, 156, 224)  # the glow round the moon
STAR = (246, 241, 228)
STAR_COOL = (220, 227, 255)
STAR_FAINT = (54, 62, 104)  # --star-cap
MOON_LIGHT = ((255, 251, 238), (246, 236, 210), (220, 203, 162))  # sunlit limb, face, far edge
MOON_DARK = ((29, 38, 84), (18, 25, 56))  # the unlit part, by earthshine
MOON_SEA = (138, 122, 85)

# Stars round the ring, as (x, y, radius, colour) on the 1200 by 630 picture.
# All of them lie left of the words; none is near a corner.
_STARS = (
    (62, 118, 2.2, STAR), (96, 470, 1.6, STAR_COOL), (36, 318, 1.4, STAR), (86, 566, 1.8, STAR),
    (548, 92, 2.0, STAR_COOL), (566, 498, 1.6, STAR), (522, 588, 1.3, STAR), (478, 44, 1.4, STAR),
    (184, 40, 1.2, STAR_COOL), (236, 596, 1.2, STAR), (24, 204, 1.1, STAR_COOL),
    (36, 600, 1.1, STAR_COOL),
)
# Faint ones anywhere but under the words' own lines; they are the page's
# brightness cap for a star behind text.
_FAINT_STARS = (
    (150, 250), (412, 598), (330, 22), (602, 168), (640, 52), (742, 28), (908, 44), (1052, 30),
    (1164, 96), (1176, 300), (1150, 548), (980, 600), (812, 592), (668, 604), (20, 420),
    (1120, 196), (700, 96), (850, 84), (40, 520), (500, 300),
)
# The moon's seas as soft patches: (across, down, width), in shares of its radius
# from its centre. The same five as on the page (reader/_moon.html).
_SEAS = (
    (-0.36, -0.34, 0.9), (0.26, -0.26, 0.76), (0.46, 0.12, 0.58), (-0.52, 0.14, 0.86),
    (-0.06, 0.5, 0.7),
)
# Four-point glints: (x, y, half-length).
_GLINTS = ((548, 204, 9), (60, 240, 7))

_FONTS = Path(__file__).resolve().parent / "static" / "fonts"
HEADING_FONT = _FONTS / "marcellus-latin-400-normal.woff"
TEXT_FONT = _FONTS / "instrument-sans-latin-400-normal.woff"
TEXT_FONT_BOLD = _FONTS / "instrument-sans-latin-600-normal.woff"
ARABIC_FONT = _FONTS / "noto-sans-arabic-arabic-700-normal.woff2"
ARABIC_TEXT_FONT = _FONTS / "noto-sans-arabic-arabic-400-normal.woff2"
#: The pages draw Noto Sans Arabic at 88% (fonts.css, size-adjust); pictures do the same.
ARABIC_SIZE = {ARABIC_FONT: 0.88, ARABIC_TEXT_FONT: 0.88}

#: The home page's own preview picture, as a path under ``static/``.
HOME_IMAGE = "img/home-preview.png"
#: The night whose moon and ring the home page shows (the demo's night).
HOME_NIGHT = 8

MAX_CACHED = 256
_cache: dict[tuple[str, int], tuple[str, bytes]] = {}
_lock = threading.Lock()


# -- geometry shared with the home page ----------------------------------------


def moon_polygon(
    night: int, cx: float, cy: float, r: float, steps: int = 64
) -> list[tuple[float, float]]:
    """The outline of the moon's lit part on a night of the month.

    Half of the disc's edge plus the terminator, a half-ellipse whose width
    follows ``moon.lit_fraction``; lit on the right while waxing.
    """
    side = 1 if moon.is_waxing(night) else -1
    k = 1 - 2 * moon.lit_fraction(night)  # +1 at new moon, -1 at full moon
    points = []
    for i in range(steps + 1):  # the outer edge, top to bottom
        a = -math.pi / 2 + math.pi * i / steps
        points.append((cx + side * r * math.cos(a), cy + r * math.sin(a)))
    for i in range(steps + 1):  # the terminator, bottom back to top
        a = math.pi / 2 - math.pi * i / steps
        points.append((cx + side * k * r * math.cos(a), cy + r * math.sin(a)))
    return points


def _arc_path(cx: float, cy: float, r: float, start: float, end: float) -> str:
    """An SVG arc between two angles in degrees (0 at the top, clockwise)."""

    def point(angle: float) -> str:
        rad = math.radians(angle)
        return f"{cx + r * math.sin(rad):.2f} {cy - r * math.cos(rad):.2f}"

    return f"M{point(start)} A{r:g} {r:g} 0 0 1 {point(end)}"


def cover_art(night: int = 8, size: int = 200) -> dict:
    """The moon in its ring as SVG path data, for the home page.

    Drawn for a one-juz-a-night mosque on ``night``: that many of the ring's
    30 segments are filled and the last of them is tonight's.

    ``ring`` is the same night as a ``moon.MoonRing``, which is what the page's
    own moon (``reader/_moon.html``) is drawn from, so the home page shows the
    very moon a reader sees on that night's cover.
    """
    c = size / 2
    segments = []
    for seg in moon.ring_segments((night - 1) * 8.0, night * 8.0):
        state = "tonight" if seg.tonight else "done" if seg.fill >= 1 else "todo"
        segments.append(
            {"d": _arc_path(c, c, size * 0.45, seg.start_angle, seg.end_angle), "state": state}
        )
    lit = moon_polygon(night, c, c, size * 0.27, steps=32)
    return {
        "size": size,
        "centre": c,
        "moon_r": size * 0.27,
        "moon_d": "M" + " L".join(f"{x:.2f} {y:.2f}" for x, y in lit) + " Z",
        "segments": segments,
        "ring": moon.moon_ring(night, (night - 1) * 8.0, night * 8.0),
    }


# -- text -----------------------------------------------------------------------


@lru_cache(maxsize=32)
def _font(path: Path, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    try:
        return ImageFont.truetype(str(path), size)
    except OSError:  # this Pillow cannot read the file: still draw, in its own face
        return ImageFont.load_default(size)


def _in_latin_font(ch: str) -> bool:
    """True for characters the Latin files of Marcellus and Instrument Sans hold."""
    code = ord(ch)
    return 0x20 <= code <= 0x7E or 0xA0 <= code <= 0xFF or code in (0x2013, 0x2014, 0x2018, 0x2019)


def _is_arabic_script(ch: str) -> bool:
    return 0x0600 <= ord(ch) <= 0x06FF or 0x0750 <= ord(ch) <= 0x077F


def latin_text(text: str) -> str:
    """``text`` with only the characters the image's Latin fonts can draw.

    Accented letters lose their accent ("ā" becomes "a") instead of turning
    into empty boxes; anything else the fonts lack is left out.
    """
    out = []
    for ch in text:
        if _in_latin_font(ch):
            out.append(ch)
            continue
        base = unicodedata.normalize("NFKD", ch)
        out.extend(c for c in base if _in_latin_font(c))
    return " ".join("".join(out).split())


def _width(draw: ImageDraw.ImageDraw, text: str, font, **kw) -> float:
    return draw.textlength(text, font=font, **kw)


def _fit(draw, text: str, path: Path, size: int, smallest: int, max_width: int):
    """The largest font from ``size`` down to ``smallest`` at which ``text`` fits."""
    while size > smallest and _width(draw, text, _font(path, size)) > max_width:
        size -= 2
    return _font(path, size)


def _wrap(draw, text: str, font, max_width: int, max_lines: int = 2) -> list[str]:
    """Break ``text`` into at most ``max_lines`` lines, ending in "..." if it is cut."""
    lines: list[str] = []
    words = text.split()
    while words and len(lines) < max_lines:
        line = words.pop(0)
        while words and _width(draw, f"{line} {words[0]}", font) <= max_width:
            line += " " + words.pop(0)
        lines.append(line)
    if words:  # more text than lines
        lines[-1] += "..."
    for i, line in enumerate(lines):  # a single word wider than the image
        while len(line) > 4 and _width(draw, line, font) > max_width:
            line = line[:-4].rstrip() + "..."
        lines[i] = line
    return lines


# -- the drawing ------------------------------------------------------------------


def draw_image(
    night: int,
    range_text: str,
    surahs_text: str,
    mosque_name: str,
    quarters_before: float,
    quarters_after: float,
) -> bytes:
    """Draw the preview and return it as PNG bytes. Every argument is plain data."""
    s = _SCALE
    image, draw = _sky(night, quarters_before, quarters_after)

    # The words: night, range, mosque.
    left, max_width = 600 * s, 540 * s
    heading = _fit(draw, f"Night {night}", HEADING_FONT, 136 * s, 96 * s, max_width)
    draw.text((left, 232 * s), f"Night {night}", font=heading, fill=TEXT, anchor="ls")

    # The range is set in the text face: Marcellus draws 1 like a capital I and
    # 0 like an O, so "1:1 to 2:141" would read "I:I to 2:I4I".
    range_font = _fit(draw, range_text, TEXT_FONT_BOLD, 56 * s, 36 * s, max_width)
    draw.text((left, 315 * s), range_text, font=range_font, fill=GOLD, anchor="ls")

    y = 372 * s
    surahs_text = latin_text(surahs_text)
    if surahs_text:
        surah_font = _fit(draw, surahs_text, TEXT_FONT, 36 * s, 26 * s, max_width)
        draw.text((left, y), surahs_text, font=surah_font, fill=TEXT_2, anchor="ls")
        y += 50 * s
    else:
        y += 5 * s

    draw.line((left, y - 12 * s, left + 96 * s, y - 12 * s), fill=GOLD, width=3 * s)
    _draw_name(draw, mosque_name, left, y + 44 * s, max_width)
    return _png(image)


#: Pillow's radial gradient runs from 0 in the middle to 255 at the corners; at
#: the middle of a side it has reached this much. A patch that ends there is a
#: true circle touching the square's sides, with no square edge left showing.
_SIDE = 180


def _soft_disc(size: int, strength: float, power: float = 2.0) -> Image.Image:
    """A round patch of light as a mask: strongest in the middle, nothing at its edge."""
    falloff = [round(255 * strength * (1 - min(1.0, v / _SIDE)) ** power) for v in range(256)]
    return Image.radial_gradient("L").resize((size, size), Image.BILINEAR).point(falloff)


def _shaded(size: int, centre: tuple[float, float], colours) -> Image.Image:
    """A square of ``size`` shaded outward from ``centre`` (given as shares of the square)."""
    big = int(size * 1.6)
    spread = Image.radial_gradient("L").resize((big, big), Image.BILINEAR)
    left = int(big / 2 - centre[0] * size)
    top = int(big / 2 - centre[1] * size)
    window = spread.crop((left, top, left + size, top + size))
    if len(colours) == 3:
        return ImageOps.colorize(window, colours[0], colours[2], mid=colours[1])
    return ImageOps.colorize(window, colours[0], colours[1])


def _sky(night: int, quarters_before: float, quarters_after: float):
    """The night sky with the khatm ring and the moon on the left. Returns (image, draw)."""
    s = _SCALE
    image = Image.new("RGB", (WIDTH * s, HEIGHT * s), GROUND)
    cx, cy = 300 * s, 315 * s

    # A soft haze round the moon. It ends well inside the picture, so the
    # corners stay the plain ground colour.
    draw_haze(image, cx, cy, 590 * s)
    draw = ImageDraw.Draw(image)

    # Stars: faint ones across the sky, brighter ones only round the ring.
    for x, y in _FAINT_STARS:
        draw.ellipse(((x - 1.3) * s, (y - 1.3) * s, (x + 1.3) * s, (y + 1.3) * s), fill=STAR_FAINT)
    for x, y, r, colour in _STARS:
        glow = int(r * 7 * s)
        image.paste(colour, (int(x * s - glow / 2), int(y * s - glow / 2)), _soft_disc(glow, 0.3))
        draw.ellipse(((x - r) * s, (y - r) * s, (x + r) * s, (y + r) * s), fill=colour)
    for x, y, arm in _GLINTS:
        thin = 1.1
        for ax, ay in ((arm, thin), (thin, arm)):  # the wide ray, then the tall one
            draw.polygon(
                [((x - ax) * s, y * s), (x * s, (y - ay) * s), ((x + ax) * s, y * s), (x * s, (y + ay) * s)],
                fill=STAR,
            )

    draw_ring_and_moon(
        image, night, quarters_before, quarters_after,
        cx=cx, cy=cy, ring_r=215 * s, stroke=18 * s, moon_r=128 * s, scale=s,
    )
    return image, ImageDraw.Draw(image)


def draw_haze(image: Image.Image, cx: int, cy: int, size: int) -> None:
    """The soft haze round the moon, ``size`` across, centred on (cx, cy)."""
    image.paste(HAZE, (cx - size // 2, cy - size // 2), _soft_disc(size, 0.26))


def draw_ring_and_moon(
    image: Image.Image,
    night: int,
    quarters_before: float,
    quarters_after: float,
    *,
    cx: int,
    cy: int,
    ring_r: int,
    stroke: int,
    moon_r: int,
    scale: int = _SCALE,
) -> None:
    """The khatm ring and the moon inside it, as the link preview draws them.

    Shared with the share picture (``app/share_picture.py``), which places
    them elsewhere and at another size. Sizes are in the image's own pixels.
    """
    s = scale
    draw = ImageDraw.Draw(image)
    # The khatm ring: 30 segments, filled as far as the mosque has recited.
    box = (cx - ring_r, cy - ring_r, cx + ring_r, cy + ring_r)
    for seg in moon.ring_segments(quarters_before, quarters_after):
        start, end = seg.start_angle - 90, seg.end_angle - 90  # Pillow counts from 3 o'clock
        draw.arc(box, start, end, fill=HAIRLINE, width=stroke)
        if seg.fill > 0:
            colour = GOLD_BRIGHT if seg.tonight else GOLD_DIM
            draw.arc(box, start, start + (end - start) * seg.fill, fill=colour, width=stroke)

    # The moon: its dark part faintly lit, then the lit part on top, brightest
    # towards the sunlit limb, with soft patches where its seas lie.
    side = 1 if moon.is_waxing(night) else -1
    size = 2 * moon_r
    corner = (cx - moon_r, cy - moon_r)
    disc = Image.new("L", (size, size), 0)
    ImageDraw.Draw(disc).ellipse((0, 0, size - 1, size - 1), fill=255)
    image.paste(_shaded(size, (0.5 - 0.12 * side, 0.42), MOON_DARK), corner, disc)
    draw.ellipse(
        (cx - moon_r, cy - moon_r, cx + moon_r, cy + moon_r), outline=HAIRLINE, width=2 * s
    )

    face = _shaded(size, (0.5 + 0.22 * side, 0.38), MOON_LIGHT)
    for dx, dy, share in _SEAS:
        patch = int(moon_r * share)
        where = (int(moon_r * (1 + dx) - patch / 2), int(moon_r * (1 + dy) - patch / 2))
        face.paste(MOON_SEA, where, _soft_disc(patch, 0.2, 1.4))
    lit = Image.new("L", (size, size), 0)
    outline = moon_polygon(night, cx, cy, moon_r - 2 * s)
    ImageDraw.Draw(lit).polygon([(x - corner[0], y - corner[1]) for x, y in outline], fill=255)
    image.paste(face, corner, lit)


def _png(image: Image.Image) -> bytes:
    """The finished drawing at its real size, as PNG bytes."""
    image = image.resize((WIDTH, HEIGHT), Image.LANCZOS)
    out = io.BytesIO()
    image.save(out, format="PNG", optimize=True)
    return out.getvalue()


def draw_home_image(title: str, tagline: str, lede: str) -> bytes:
    """The home page's preview: the moon in its ring, the app's name and what it is.

    Every argument is interface wording. Like every picture drawn here, it
    holds no verse text.
    """
    s = _SCALE
    image, draw = _sky(HOME_NIGHT, (HOME_NIGHT - 1) * 8.0, HOME_NIGHT * 8.0)
    left, max_width = 600 * s, 540 * s

    title = latin_text(title)
    heading = _fit(draw, title, HEADING_FONT, 92 * s, 60 * s, max_width)
    draw.text((left, 236 * s), title, font=heading, fill=TEXT, anchor="ls")

    tagline = latin_text(tagline)
    tagline_font = _fit(draw, tagline, TEXT_FONT_BOLD, 40 * s, 26 * s, max_width)
    draw.text((left, 306 * s), tagline, font=tagline_font, fill=GOLD, anchor="ls")

    draw.line((left, 346 * s, left + 96 * s, 346 * s), fill=GOLD, width=3 * s)

    lede_font = _font(TEXT_FONT, 30 * s)
    for i, line in enumerate(_wrap(draw, latin_text(lede), lede_font, max_width, max_lines=3)):
        draw.text((left, (402 + i * 44) * s), line, font=lede_font, fill=TEXT_2, anchor="ls")
    return _png(image)


def _draw_name(draw, name: str, left: int, baseline: int, max_width: int) -> None:
    """The mosque's name, on up to two lines. A name the fonts cannot draw is left out."""
    s = _SCALE
    latin = latin_text(name)
    arabic = [ch for ch in name if _is_arabic_script(ch)]
    if arabic and not any(ch.isascii() and ch.isalpha() for ch in name):
        # A name in Arabic script needs letter shaping (Raqm) and an Arabic face.
        if features.check("raqm"):
            try:
                font = ImageFont.truetype(
                    str(ARABIC_FONT), round(46 * ARABIC_SIZE[ARABIC_FONT]) * s, layout_engine=ImageFont.Layout.RAQM
                )
                kw = {"direction": "rtl", "language": "ar"}
                shown = " ".join(name.split())
                while len(shown) > 4 and _width(draw, shown, font, **kw) > max_width:
                    shown = shown[:-1].rstrip()
                draw.text((left, baseline), shown, font=font, fill=TEXT, anchor="ls", **kw)
            except (OSError, ValueError, KeyError):
                pass
        return
    font = _font(TEXT_FONT_BOLD, 42 * s)
    for i, line in enumerate(_wrap(draw, latin, font, max_width)):
        draw.text((left, baseline + i * 54 * s), line, font=font, fill=TEXT, anchor="ls")


# -- the cache ---------------------------------------------------------------------


def _surahs_line(surah_names: tuple[str, str]) -> str:
    """The surahs a night runs through, as the picture names them: "A", "A to B" or ""."""
    first, last = surah_names
    if not (first and last):
        return ""
    return first if first == last else f"{first} to {last}"


def picture_tag(name: str, night: Night, surah_names: tuple[str, str] = ("", "")) -> str:
    """A short name for one exact picture: everything that is drawn goes into it.

    A new drawing (``VERSION``), another range, other surah names or another
    name for the mosque each give another tag. It is the picture's ETag, and
    a night's page puts it in the picture's address (``?v=``): a chat app
    keeps a link's picture by its address, so the address has to change when
    the picture does.
    """
    parts = [VERSION, name, str(night.number), night.from_key, night.to_key, _surahs_line(surah_names)]
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:24]


def image_for(
    slug: str, name: str, night: Night, surah_names: tuple[str, str] = ("", "")
) -> tuple[bytes, str]:
    """The preview for one night of one mosque: (PNG bytes, a tag for that exact picture).

    One picture is kept per mosque and night, and drawn again when its range,
    the surah names or the mosque's name change (``picture_tag``).
    """
    meta = get_meta()
    before_key = meta.prev_key(night.from_key)
    before = meta.quarters_done(before_key) if before_key else 0.0
    after = meta.quarters_done(night.to_key)
    surahs = _surahs_line(surah_names)
    range_text = f"{night.from_key} to {night.to_key}"

    tag = picture_tag(name, night, surah_names)
    key = (slug, night.number)
    with _lock:
        hit = _cache.get(key)
        if hit is not None and hit[0] == tag:
            return hit[1], tag
    png = draw_image(night.number, range_text, surahs, name, before, after)
    with _lock:
        _cache.pop(key, None)
        while len(_cache) >= MAX_CACHED:
            _cache.pop(next(iter(_cache)))  # the oldest picture makes room
        _cache[key] = (tag, png)
    return png, tag


# -- the home page's picture, kept as a file ---------------------------------------


def home_image_path() -> Path:
    return Path(__file__).resolve().parent / "static" / HOME_IMAGE


@lru_cache(maxsize=4)
def _file_tag(path: Path, modified: int, size: int) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


def home_image_tag() -> str:
    """A short name for the home page's picture as the kept file stands now ("" if it is missing).

    The home page puts it in the picture's address, like a night's page does,
    so a picture drawn again is fetched again by a chat app that kept the old one.
    """
    path = home_image_path()
    try:
        facts = path.stat()
        return _file_tag(path, facts.st_mtime_ns, facts.st_size)
    except OSError:
        return ""


def write_home_image() -> Path:
    """Draw the home page's preview from the interface wording and save it under ``static/``."""
    from .i18n import t

    png = draw_home_image(t("en", "app_name"), t("en", "tagline"), t("en", "lead_home_lede"))
    path = home_image_path()
    path.write_bytes(png)
    return path


if __name__ == "__main__":  # python -m app.og
    print(f"wrote {write_home_image()}")
