"""Helpers for the lead-side tests: make a mosque, send a form with its CSRF token, sign in,
read a session cookie the way a stranger could."""

from __future__ import annotations

from datetime import timedelta
from functools import lru_cache

from app import schedule, security
from app.models import Mosque

PIN = "482915"  # a made-up PIN for tests
OTHER_PIN = "730164"
SETUP_CODE = "test-setup-code"  # a made-up setup code for tests
TOKEN = "test-csrf-token"


@lru_cache(maxsize=8)
def _hash(pin: str) -> str:
    # Hashing is slow on purpose; one hash per PIN is enough for a test run.
    return security.hash_pin(pin)


def make_mosque(
    session,
    slug: str = "test-masjid",
    *,
    name: str = "Test Masjid",
    city: str = "Edmonton",
    pin: str = PIN,
    preset: str = "juz",
    night: int = 3,
    fixed_night: int | None = None,
    show_occasions: bool = False,
    timezone: str = "America/Edmonton",
) -> Mosque:
    """A saved mosque for which tonight is night ``night`` (by its own clock)."""
    mosque = Mosque(
        slug=slug,
        name=name,
        city=city,
        timezone=timezone,
        pin_hash=_hash(pin),
        preset=preset,
        show_occasions=show_occasions,
        fixed_night=fixed_night,
    )
    mosque.first_night = schedule.taraweeh_date(mosque) - timedelta(days=night - 1)
    session.add(mosque)
    session.commit()
    return mosque


def csrf(client) -> str:
    """Make sure the client's session holds a CSRF token, and return it."""
    with client.session_transaction() as cookie:
        cookie.setdefault("csrf", TOKEN)
        return cookie["csrf"]


def post(client, path: str, data: dict | None = None, **kwargs):
    """POST a form the way a page does: with the session's CSRF token in it."""
    form = dict(data or {})
    form["csrf_token"] = csrf(client)
    return client.post(path, data=form, **kwargs)


def sign_in(client, slug: str, pin: str = PIN):
    return post(client, f"/m/{slug}/pin", {"pin": pin})


def session_cookies(response) -> list[str]:
    """The value of every session cookie this answer sets (usually none or one)."""
    values = []
    for header in response.headers.getlist("Set-Cookie"):
        name, _, rest = header.partition("=")
        if name.strip() == "session":
            values.append(rest.split(";", 1)[0])
    return values


def read_cookie_without_key(value: str) -> str:
    """What anyone holding a Flask session cookie can read in it, with no key at all.

    The cookie is signed, not encrypted: its first part is the session's JSON
    in URL-safe base64, zlib-compressed when the value starts with a dot. The
    signature is not checked here, on purpose.
    """
    import base64
    import zlib

    packed = value.startswith(".")
    payload = value.lstrip(".").split(".", 1)[0]
    raw = base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
    if packed:
        raw = zlib.decompress(raw)
    return raw.decode("utf-8")


def new_mosque_form(**changes) -> dict:
    form = {
        "setup_code": SETUP_CODE,
        "name": "Masjid An-Noor",
        "city": "Calgary",
        "timezone": "America/Edmonton",
        "preset": "juz",
        "first_night": "",
        "pin": PIN,
    }
    form.update(changes)
    return form


# -- reading a QR code back ---------------------------------------------------------
# The poster test does not simply trust the library that drew the code: it reads
# the drawn squares back into text with this small reader (versions 1 to 6,
# byte mode, no error correction needed because nothing is damaged).

_QR_LEVELS = {1: "L", 0: "M", 3: "Q", 2: "H"}
_QR_ECC_PER_BLOCK = {
    "L": [7, 10, 15, 20, 26, 18],
    "M": [10, 16, 26, 18, 24, 16],
    "Q": [13, 22, 18, 26, 18, 24],
    "H": [17, 28, 22, 16, 22, 28],
}
_QR_BLOCKS = {
    "L": [1, 1, 1, 1, 1, 2],
    "M": [1, 1, 1, 2, 2, 4],
    "Q": [1, 1, 2, 2, 4, 4],
    "H": [1, 1, 2, 4, 4, 4],
}
_QR_MASKS = [
    lambda x, y: (x + y) % 2 == 0,
    lambda x, y: y % 2 == 0,
    lambda x, y: x % 3 == 0,
    lambda x, y: (x + y) % 3 == 0,
    lambda x, y: (x // 3 + y // 2) % 2 == 0,
    lambda x, y: x * y % 2 + x * y % 3 == 0,
    lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
    lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0,
]


def qr_matrix_from_svg(svg: str, border: int = 4) -> list[list[bool]]:
    """The dark squares of an inline QR code, read from its SVG path (rows of runs)."""
    import re

    size = int(re.search(r'viewBox="0 0 (\d+) ', svg).group(1)) - 2 * border
    path = re.search(r'<path stroke="#000" d="([^"]+)"', svg).group(1)
    grid = [[False] * size for _ in range(size)]
    x = y = 0.0
    for command, rest in re.findall(r"([Mmh])([^Mmh]*)", path):
        numbers = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", rest)]
        if command == "M":
            x, y = numbers
        elif command == "m":
            x, y = x + numbers[0], y + numbers[1]
        else:  # "h": a run of dark squares
            for i in range(int(numbers[0])):
                grid[int(y) - border][int(x) + i - border] = True
            x += numbers[0]
    return grid


def qr_decode(grid: list[list[bool]]) -> str:
    """The text a QR code holds, given its squares (True is dark) without the quiet zone."""
    size = len(grid)
    version = (size - 17) // 4
    assert 1 <= version <= 6 and all(len(row) == size for row in grid), "unsupported QR size"

    # The format bits beside the top-left corner give the error level and the mask.
    places = [(8, i) for i in range(6)] + [(8, 7), (8, 8), (7, 8)]
    places += [(14 - i, 8) for i in range(9, 15)]
    fmt = sum(int(grid[y][x]) << i for i, (x, y) in enumerate(places)) ^ 0x5412
    level, mask = _QR_LEVELS[fmt >> 13], _QR_MASKS[(fmt >> 10) & 7]

    # Squares that are part of the pattern, not of the message.
    fixed = [[False] * size for _ in range(size)]

    def mark(x0: int, y0: int, width: int, height: int) -> None:
        for yy in range(y0, y0 + height):
            for xx in range(x0, x0 + width):
                fixed[yy][xx] = True

    mark(0, 0, 9, 9)
    mark(size - 8, 0, 8, 9)
    mark(0, size - 8, 9, 8)
    mark(6, 0, 1, size)
    mark(0, 6, size, 1)
    if version >= 2:
        mark(size - 9, size - 9, 5, 5)

    # The message runs in two-square columns from the right, up and down in turn.
    bits: list[bool] = []
    right = size - 1
    while right >= 1:
        if right == 6:
            right = 5
        for step in range(size):
            for j in range(2):
                x = right - j
                upward = ((right + 1) & 2) == 0
                y = size - 1 - step if upward else step
                if not fixed[y][x]:
                    bits.append(grid[y][x] != mask(x, y))
        right -= 2
    raw = [
        int("".join("1" if b else "0" for b in bits[i : i + 8]), 2)
        for i in range(0, len(bits) - len(bits) % 8, 8)
    ]

    # Undo the interleaving of the blocks and drop the error-correction part.
    blocks = _QR_BLOCKS[level][version - 1]
    short = len(raw) // blocks - _QR_ECC_PER_BLOCK[level][version - 1]
    lengths = [short + (0 if b < blocks - len(raw) % blocks else 1) for b in range(blocks)]
    data: list[list[int]] = [[] for _ in range(blocks)]
    k = 0
    for i in range(max(lengths)):
        for b in range(blocks):
            if i < lengths[b]:
                data[b].append(raw[k])
                k += 1
    stream = "".join(f"{byte:08b}" for block in data for byte in block)

    out = bytearray()
    at = 0
    while at + 4 <= len(stream):
        mode, at = stream[at : at + 4], at + 4
        if mode == "0000":
            break
        assert mode == "0100", "only byte mode is read here"
        count, at = int(stream[at : at + 8], 2), at + 8
        for _ in range(count):
            out.append(int(stream[at : at + 8], 2))
            at += 8
    return out.decode("utf-8")
