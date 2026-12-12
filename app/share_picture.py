"""The share picture: one night as a picture a reader sends on WhatsApp.

Qasim, 12 Dec 2026, on a decision card: "Verse name, not its text". The
picture names the night's verses (surah names and verse numbers, as the
cover does) and carries tonight's line, never any verse's own text. As the
build brief says of the link preview (``app/og.py``): no verse text ever goes
into an image. Nothing here reads a ``Verse`` row; every string drawn comes
from a ``Picture``, which holds interface wording, names, verse keys and one
sentence of the night's short summary.

The picture is a 1080 by 1350 PNG (a WhatsApp chat and status both show it
whole): the mosque's name, the moon in its ring (drawn as ``og.py`` draws
it), the night, the juz line, the range, tonight's line with "Written with
AI" under it, and at the foot the app's name, the mosque's tonight address
and a small QR code to the night's page.

Tonight's line is the first sentence the page itself shows of the night's
short summary in that language: it is taken from the ``NightView`` that
``viewmodel.build_night`` built, whose summary has already lost every
sentence ``data/hidden.txt`` names. A night with no such sentence has no line.

Arabic and Urdu are shaped by Pillow's Raqm layout. The Arabic fonts the app
ships hold Arabic letters only, so a line is cut into runs: Arabic letters in
Noto Sans Arabic (Noto Nastaliq Urdu on an Urdu page), digits, Latin letters and
punctuation in Instrument Sans, laid right to left. When Raqm is missing, a
line that needs Arabic script is left out rather than drawn unshaped (its
letters would stand apart and run left to right): an Arabic or Urdu picture
then shows the moon, the foot and little else, and says nothing false.
"""

from __future__ import annotations

import hashlib
import io
import math
import threading
from dataclasses import astuple, dataclass
from functools import lru_cache
from pathlib import Path

import segno
from PIL import Image, ImageDraw, ImageFont, features

from . import og
from .hidden import brief_sentences
from .i18n import t

WIDTH, HEIGHT = 1080, 1350
_S = og._SCALE  # drawn at twice the size, then shrunk
#: Raise when the drawing changes: every kept copy is then drawn again.
VERSION = "2"  # 2: Arabic in Noto Sans Arabic (was Amiri), 12 Dec 2026

_FONTS = og._FONTS
LATIN_HEADING = og.HEADING_FONT
LATIN_TEXT = og.TEXT_FONT
LATIN_BOLD = og.TEXT_FONT_BOLD
ARABIC = og.ARABIC_TEXT_FONT
ARABIC_BOLD = og.ARABIC_FONT
NASTALIQ = _FONTS / "noto-nastaliq-urdu-arabic-400-normal.woff2"
NASTALIQ_BOLD = _FONTS / "noto-nastaliq-urdu-arabic-700-normal.woff2"

MARGIN = 72
LATIN_IN_ARABIC = 0.86  # the Latin face's size inside an Arabic or Urdu line
TEXT_WIDTH = WIDTH - 2 * MARGIN
QR_SIZE = 164  # the code with its quiet zone, in the picture's pixels
FOOT_TOP = HEIGHT - MARGIN - QR_SIZE - 24  # nothing above the foot comes lower than this

# The moon in its ring, smaller than on the link preview and centred.
RING = {"cx": 540, "cy": 368, "ring_r": 188, "stroke": 16, "moon_r": 112}
HAZE_SIZE = 520

# Stars as (x, y, radius, colour): round dots only, all clear of the ring and
# of the words. None is gold (a gold dot by the ring would read as one of its
# odd-night dots).
_STARS = (
    (96, 236, 2.4, og.STAR), (168, 452, 1.8, og.STAR_COOL), (64, 560, 1.6, og.STAR),
    (236, 178, 1.4, og.STAR_COOL), (986, 248, 2.2, og.STAR_COOL), (920, 476, 1.8, og.STAR),
    (1018, 566, 1.4, og.STAR_COOL), (842, 170, 1.3, og.STAR),
)
_FAINT_STARS = (
    (300, 600), (780, 610), (40, 380), (1044, 380), (150, 320), (936, 340), (420, 168), (662, 172),
    (30, 700), (1050, 760), (26, 960), (1054, 1010),
)

#: Brackets swap sides in a right-to-left line.
_MIRROR = str.maketrans("()[]{}<>«»", ")(][}{><»«")
#: Characters the Latin faces draw beyond what ``og.latin_text`` keeps.
_LATIN_EXTRA = {0x201C, 0x201D, 0x2026}

MAX_CACHED = 256
_cache: dict[tuple[str, int, str], tuple[str, bytes]] = {}
_lock = threading.Lock()


def has_raqm() -> bool:
    """True when Pillow can shape Arabic script (the Raqm layout)."""
    return bool(features.check("raqm"))


# -- what is drawn --------------------------------------------------------------


@dataclass(frozen=True)
class Picture:
    """Everything the picture shows, as plain data. No field ever holds a verse's text."""

    language: str
    mosque_name: str
    night: int
    night_label: str
    juz_line: str
    range_start: str  # "Al-Anfal 8:41": the surah's name and the verse key
    range_to: str  # the word between the two ends: "to"
    range_end: str
    line: str  # tonight's line; "" when the page shows no summary sentence
    ai_note: str  # "Written with AI", under the line
    app_name: str
    address: str  # the mosque's tonight address, as people type it
    qr_url: str  # the night's own page
    quarters_before: float
    quarters_after: float

    @property
    def rtl(self) -> bool:
        return self.language in ("ar", "ur")


def tonights_line(summary) -> str:
    """The first sentence of the short summary as the page shows it ("" when none is shown)."""
    for paragraph in summary or ():
        sentences = brief_sentences(paragraph)
        if sentences:
            return sentences[0]
    return ""


def _end_label(ref, language: str) -> str:
    name = ref.surah_name or t(language, "reader_surah_number", n=ref.chapter)
    return f"{name} {ref.key}"


def picture_for(view, *, address: str, qr_url: str) -> Picture:
    """The picture of one ready night, from the page's own ``NightView``.

    ``address`` is the mosque's tonight address as text; ``qr_url`` is the
    night's page in full. The view must be ready (``view.is_ready``).
    """
    language = view.language
    line = tonights_line(view.summary)
    return Picture(
        language=language,
        mosque_name=view.mosque.name,
        night=view.night,
        night_label=view.night_label,
        juz_line=view.progress.label,
        range_start=_end_label(view.range.start, language),
        range_to=t(language, "reader_range_to"),
        range_end=_end_label(view.range.end, language),
        line=line,
        ai_note=t(language, "share_picture_ai") if line else "",
        app_name=t(language, "app_name"),
        address=address,
        qr_url=qr_url,
        quarters_before=view.progress.quarters_before,
        quarters_after=view.progress.quarters_after,
    )


def picture_tag(picture: Picture) -> str:
    """A short name for one exact picture: the drawing's version and everything drawn."""
    parts = [VERSION, "raqm" if has_raqm() else "plain", *map(str, astuple(picture))]
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:24]


def image_for(slug: str, picture: Picture) -> tuple[bytes, str]:
    """(PNG bytes, tag) for one night of one mosque in one language, drawn once while it stands."""
    tag = picture_tag(picture)
    key = (slug, picture.night, picture.language)
    with _lock:
        hit = _cache.get(key)
        if hit is not None and hit[0] == tag:
            return hit[1], tag
    png = draw(picture)
    with _lock:
        _cache.pop(key, None)
        while len(_cache) >= MAX_CACHED:
            _cache.pop(next(iter(_cache)))  # the oldest picture makes room
        _cache[key] = (tag, png)
    return png, tag


# -- text: faces, runs and lines -------------------------------------------------


@dataclass(frozen=True)
class Face:
    """One kind of line: its Latin face, its Arabic-script face (None on an English page), its size."""

    latin: Path
    arabic: Path | None
    size: int  # in the picture's pixels
    language: str = "en"

    def smaller(self, size: int) -> Face:
        return Face(self.latin, self.arabic, size, self.language)


def _is_arabic(ch: str) -> bool:
    code = ord(ch)
    return (
        0x0600 <= code <= 0x06FF
        or 0x0750 <= code <= 0x077F
        or 0x08A0 <= code <= 0x08FF
        or 0xFB50 <= code <= 0xFDFF
        or 0xFE70 <= code <= 0xFEFF
    )


def needs_shaping(text: str) -> bool:
    """True when ``text`` holds Arabic script, which only Raqm can draw joined and right to left."""
    return any(_is_arabic(ch) for ch in text)


def _latin(text: str) -> str:
    """``text`` with only what the Latin faces draw (``og.latin_text``, plus curly quotes and "…")."""
    kept = []
    for ch in text:
        kept.append(ch if ord(ch) in _LATIN_EXTRA else og.latin_text(ch) or (" " if ch.isspace() else ""))
    return " ".join("".join(kept).split())


@lru_cache(maxsize=64)
def _shaping_font(path: Path, size: int):
    return ImageFont.truetype(str(path), size, layout_engine=ImageFont.Layout.RAQM)


def _latin_font(face: Face):
    return og._font(face.latin, face.size * _S)


@dataclass(frozen=True)
class _Piece:
    text: str
    font: object
    options: tuple  # keyword arguments for Pillow, as pairs
    space: bool = False


def _pieces(text: str, face: Face) -> list[_Piece]:
    """One line as pieces in the order they stand from left to right.

    On an English page the line is one piece. On an Arabic or Urdu page it is
    cut into runs: Arabic letters (shaped right to left by Raqm in the Arabic
    face), runs of digits and Latin letters (left to right, in the Latin
    face, with the spaces between their words), and lone punctuation (in the
    Latin face, mirrored). The runs then stand right to left.
    """
    if face.arabic is None:
        return [_Piece(_latin(text), _latin_font(face), ())]
    arabic_font = _shaping_font(face.arabic, round(face.size * og.ARABIC_SIZE.get(face.arabic, 1.0)) * _S)
    # Digits and Latin letters stand a little smaller beside Arabic letters,
    # whose faces have a small body for their size.
    latin_font = og._font(face.latin, round(face.size * LATIN_IN_ARABIC) * _S)
    shaped = (("direction", "rtl"), ("language", face.language))

    # Cut into groups: Arabic, space, or anything else.
    groups: list[tuple[str, str]] = []
    for ch in text:
        kind = "S" if ch.isspace() else "A" if _is_arabic(ch) else "X"
        if groups and groups[-1][0] == kind:
            groups[-1] = (kind, groups[-1][1] + (" " if kind == "S" else ch))
        else:
            groups.append((kind, " " if kind == "S" else ch))
    # Punctuation at either end of a Latin group stands alone ("8." ends with a lone ".").
    items: list[tuple[str, str]] = []
    for kind, chunk in groups:
        if kind != "X":
            items.append((kind, chunk))
            continue
        start, end = 0, len(chunk)
        while start < end and not chunk[start].isalnum():
            start += 1
        while end > start and not chunk[end - 1].isalnum():
            end -= 1
        if chunk[:start]:
            items.append(("N", chunk[:start]))
        if chunk[start:end]:
            items.append(("L", chunk[start:end]))
        if chunk[end:]:
            items.append(("N", chunk[end:]))
    # Words of one kind with only spaces between them are one run: Arabic words
    # are shaped together, Latin words stand left to right together.
    merged: list[tuple[str, str]] = []
    for kind, chunk in items:
        if (
            kind in ("A", "L")
            and len(merged) >= 2
            and merged[-1][0] == "S"
            and merged[-2][0] == kind
        ):
            merged.pop()
            merged[-1] = (kind, merged[-1][1] + " " + chunk)
        else:
            merged.append((kind, chunk))

    pieces = []
    for kind, chunk in reversed(merged):  # the first in reading order stands rightmost
        if kind == "A":
            pieces.append(_Piece(chunk, arabic_font, shaped))
        elif kind == "S":
            pieces.append(_Piece(" ", arabic_font, shaped, space=True))
        elif kind == "L":
            pieces.append(_Piece(_latin(chunk), latin_font, ()))
        else:
            pieces.append(_Piece(_latin(chunk[::-1].translate(_MIRROR)), latin_font, ()))
    return pieces


def _piece_width(draw, piece: _Piece) -> float:
    if not piece.text:
        return 0.0
    return draw.textlength(piece.text, font=piece.font, **dict(piece.options))


def _width(draw, text: str, face: Face) -> float:
    return sum(_piece_width(draw, p) for p in _pieces(text, face))


def _drawable(text: str, face: Face) -> bool:
    """False for a line that needs Arabic script where Raqm is missing: it is left out, never drawn unshaped."""
    if not text.strip():
        return False
    if needs_shaping(text) and (face.arabic is None or not has_raqm()):
        return False
    return True


def _draw_line(draw, text: str, face: Face, x: float, baseline: float, fill, align: str = "center") -> None:
    """One line at ``baseline``: centred on ``x``, or starting (``left``) or ending (``right``) at it."""
    pieces = _pieces(text, face)
    widths = [_piece_width(draw, p) for p in pieces]
    total = sum(widths)
    left = {"center": x - total / 2, "left": x, "right": x - total}[align]
    for piece, width in zip(pieces, widths):
        if piece.text and not piece.space:
            draw.text((left, baseline), piece.text, font=piece.font, fill=fill, anchor="ls", **dict(piece.options))
        left += width


def _fit(draw, text: str, face: Face, smallest: int, max_width: float) -> Face:
    """The largest size from ``face.size`` down to ``smallest`` at which ``text`` fits on one line."""
    size = face.size
    while size > smallest and _width(draw, text, face.smaller(size)) > max_width:
        size -= 2
    return face.smaller(size)


def _wrap(draw, text: str, face: Face, max_width: float, max_lines: int) -> tuple[list[str], bool]:
    """``text`` in lines that fit; True with them when it all fitted in ``max_lines``."""
    words = text.split()
    lines: list[str] = []
    while words:
        line = words.pop(0)
        while words and _width(draw, f"{line} {words[0]}", face) <= max_width:
            line += " " + words.pop(0)
        lines.append(line)
    if len(lines) <= max_lines and all(_width(draw, line, face) <= max_width for line in lines):
        return lines, True
    kept = lines[:max_lines]
    last = kept[-1] + "…"
    while " " in last and _width(draw, last, face) > max_width:
        last = last[:-1].rsplit(" ", 1)[0] + "…"
    kept[-1] = last
    return kept, False


# -- the faces of each language ---------------------------------------------------


def _faces(language: str) -> dict[str, Face]:
    """The face and size of each kind of line, and how far apart its lines stand."""
    if language == "ar":
        return {
            "night": Face(LATIN_BOLD, ARABIC_BOLD, 96, "ar"),
            "juz": Face(LATIN_TEXT, ARABIC, 36, "ar"),
            "range": Face(LATIN_BOLD, ARABIC_BOLD, 42, "ar"),
            "line": Face(LATIN_TEXT, ARABIC, 42, "ar"),
            "small": Face(LATIN_TEXT, ARABIC, 28, "ar"),
            "app": Face(LATIN_BOLD, ARABIC_BOLD, 30, "ar"),
        }
    if language == "ur":
        return {
            "night": Face(LATIN_BOLD, NASTALIQ_BOLD, 68, "ur"),
            "juz": Face(LATIN_TEXT, NASTALIQ, 30, "ur"),
            "range": Face(LATIN_BOLD, ARABIC_BOLD, 42, "ar"),  # Arabic surah names, as the page marks them
            "line": Face(LATIN_TEXT, NASTALIQ, 32, "ur"),
            "small": Face(LATIN_TEXT, NASTALIQ, 22, "ur"),
            "app": Face(LATIN_BOLD, NASTALIQ_BOLD, 24, "ur"),
        }
    return {
        "night": Face(LATIN_HEADING, None, 108),
        "juz": Face(LATIN_BOLD, None, 32),
        "range": Face(LATIN_BOLD, None, 40),
        "line": Face(LATIN_TEXT, None, 40),
        "small": Face(LATIN_TEXT, None, 24),
        "app": Face(LATIN_BOLD, None, 26),
    }


#: Line spacing as a share of the size: Nastaliq stands tall, Noto Sans Arabic less so.
_LEADING = {"en": 1.38, "ar": 1.62, "ur": 2.25}


def _name_face(name: str) -> Face:
    """The mosque's name: an Arabic-script name in Noto Sans Arabic, any other in the Latin face (as ``og.py``)."""
    latin_letters = any(ch.isascii() and ch.isalpha() for ch in name)
    if needs_shaping(name) and not latin_letters:
        return Face(LATIN_BOLD, ARABIC_BOLD, 60, "ar")
    return Face(LATIN_BOLD, None, 50)


# -- the drawing ----------------------------------------------------------------------


def _eight_point_star(draw, cx: float, cy: float, r: float, fill) -> None:
    points = []
    for i in range(16):
        radius = r if i % 2 == 0 else r * 0.5
        angle = math.pi / 8 * i - math.pi / 2
        points.append((cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
    draw.polygon(points, fill=fill)


def _sky(picture: Picture) -> Image.Image:
    s = _S
    image = Image.new("RGB", (WIDTH * s, HEIGHT * s), og.GROUND)
    cx, cy = RING["cx"] * s, RING["cy"] * s
    og.draw_haze(image, cx, cy, HAZE_SIZE * s)
    draw = ImageDraw.Draw(image)
    for x, y in _FAINT_STARS:
        draw.ellipse(((x - 1.3) * s, (y - 1.3) * s, (x + 1.3) * s, (y + 1.3) * s), fill=og.STAR_FAINT)
    for x, y, r, colour in _STARS:
        glow = int(r * 7 * s)
        image.paste(colour, (int(x * s - glow / 2), int(y * s - glow / 2)), og._soft_disc(glow, 0.3))
        draw.ellipse(((x - r) * s, (y - r) * s, (x + r) * s, (y + r) * s), fill=colour)
    og.draw_ring_and_moon(
        image,
        picture.night,
        picture.quarters_before,
        picture.quarters_after,
        cx=cx,
        cy=cy,
        ring_r=RING["ring_r"] * s,
        stroke=RING["stroke"] * s,
        moon_r=RING["moon_r"] * s,
        scale=s,
    )
    return image


def _qr(url: str, size: int) -> Image.Image:
    """The QR code for ``url`` as a ``size`` square: dark modules on the light panel, with its quiet zone."""
    code = segno.make(url, error="m", micro=False)
    rows = [list(row) for row in code.matrix]
    count = len(rows) + 8  # four modules of quiet zone on each side
    module = max(1, size // count)
    side = module * count
    image = Image.new("RGB", (side, side), og.TEXT)
    pen = ImageDraw.Draw(image)
    for y, row in enumerate(rows):
        for x, dark in enumerate(row):
            if dark:
                left, top = (x + 4) * module, (y + 4) * module
                pen.rectangle((left, top, left + module - 1, top + module - 1), fill=og.GROUND)
    return image


def draw(picture: Picture) -> bytes:
    """Draw the picture and return it as PNG bytes. Every field of ``picture`` is plain data."""
    s = _S
    faces = _faces(picture.language)
    leading = _LEADING.get(picture.language, 1.4)
    image = _sky(picture)
    pen = ImageDraw.Draw(image)
    centre = WIDTH / 2 * s
    width = TEXT_WIDTH * s

    def line(text: str, face: Face, baseline: float, fill, smallest: int | None = None) -> bool:
        if not _drawable(text, face):
            return False
        if smallest is not None:
            face = _fit(pen, text, face, smallest, width)
        _draw_line(pen, text, face, centre, baseline * s, fill)
        return True

    # The mosque's name, above the moon, on up to two lines.
    name_face = _name_face(picture.mosque_name)
    if _drawable(picture.mosque_name, name_face):
        fitted = _fit(pen, picture.mosque_name, name_face, 36, width)
        names, _ = _wrap(pen, picture.mosque_name, fitted, width, 2)
        top = 112 if len(names) == 1 else 88
        for i, text in enumerate(names):
            _draw_line(pen, text, fitted, centre, (top + i * 54) * s, og.TEXT)

    # The night, the juz line and the range, under the ring.
    y = 674
    line(picture.night_label, faces["night"], y, og.TEXT, smallest=60)
    y += 64 if picture.language != "ur" else 78
    line(picture.juz_line, faces["juz"], y, og.TEXT_2, smallest=24)
    y += 66 if picture.language != "ur" else 72
    whole = f"{picture.range_start} {picture.range_to} {picture.range_end}"
    range_face = faces["range"]
    if _drawable(whole, range_face):
        fitted = _fit(pen, whole, range_face, 32, width)
        if _width(pen, whole, fitted) <= width:
            _draw_line(pen, whole, fitted, centre, y * s, og.GOLD)
        else:  # two lines: the first end with "to", then the last end
            _draw_line(pen, f"{picture.range_start} {picture.range_to}", range_face, centre, y * s, og.GOLD)
            y += round(range_face.size * 1.5)
            _draw_line(pen, picture.range_end, range_face, centre, y * s, og.GOLD)

    # A small eight-pointed star between two short rules.
    y += 52
    pen.line(((WIDTH / 2 - 84) * s, y * s, (WIDTH / 2 - 22) * s, y * s), fill=og.GOLD_DIM, width=2 * s)
    pen.line(((WIDTH / 2 + 22) * s, y * s, (WIDTH / 2 + 84) * s, y * s), fill=og.GOLD_DIM, width=2 * s)
    _eight_point_star(pen, WIDTH / 2 * s, y * s, 10 * s, og.GOLD)

    # Tonight's line, as large as fits above the foot, and "Written with AI" under it.
    line_face = faces["line"]
    small = faces["small"]
    if _drawable(picture.line, line_face):
        note_room = round(small.size * leading) + 14
        first = y + round(line_face.size * (leading + 0.2))
        for size in range(line_face.size, line_face.size - 12, -2):
            face = line_face.smaller(size)
            step = round(size * leading)
            room = FOOT_TOP - note_room - first
            lines, whole_line = _wrap(pen, picture.line, face, width, max(1, room // step + 1))
            if whole_line:
                break
        for i, text in enumerate(lines):
            _draw_line(pen, text, face, centre, (first + i * step) * s, og.TEXT)
        below = first + (len(lines) - 1) * step + round(small.size * leading) + 8
        line(picture.ai_note, small, below, og.TEXT_2)

    # The foot: the QR code on one side; the app's name and the address on the other.
    rtl = picture.rtl
    qr_left = WIDTH - MARGIN - QR_SIZE if rtl else MARGIN
    qr_top = HEIGHT - MARGIN - QR_SIZE
    words_x = (qr_left - 28) if rtl else (qr_left + QR_SIZE + 28)
    words_width = (WIDTH - 2 * MARGIN - QR_SIZE - 28) * s
    align = "right" if rtl else "left"
    app_face = faces["app"]
    if _drawable(picture.app_name, app_face):
        fitted = _fit(pen, picture.app_name, app_face, 18, words_width)
        _draw_line(pen, picture.app_name, fitted, words_x * s, (qr_top + 62) * s, og.GOLD, align)
    address_face = Face(LATIN_TEXT, None, 28)
    if _drawable(picture.address, address_face):
        fitted = _fit(pen, picture.address, address_face, 16, words_width)
        _draw_line(pen, picture.address, fitted, words_x * s, (qr_top + 112) * s, og.TEXT_2, align)

    final = image.resize((WIDTH, HEIGHT), Image.LANCZOS)
    if picture.qr_url:
        code = _qr(picture.qr_url, QR_SIZE)
        offset = (QR_SIZE - code.width) // 2
        final.paste(code, (qr_left + offset, qr_top + offset))
    out = io.BytesIO()
    final.save(out, format="PNG", optimize=True)
    return out.getvalue()
