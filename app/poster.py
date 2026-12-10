"""The door poster's QR code.

The poster (build brief, feature 12) carries a large QR code to the mosque's
share link. The code is drawn on the server as SVG, so it prints sharply at
any size and the page needs no script and no outside service.
"""

from __future__ import annotations

import segno
from markupsafe import Markup


def qr_svg(url: str, title: str = "") -> Markup:
    """An inline ``<svg>`` QR code for ``url``, black on white, sized by CSS.

    A full-size QR code is forced (``micro=False``): phone cameras do not read
    Micro QR codes. Error correction starts at level M and segno raises it for
    free when the code has room, which helps a poster that gets creased.
    """
    code = segno.make(url, error="m", micro=False)
    svg = code.svg_inline(
        border=4,  # the quiet zone scanners need
        dark="#000",
        light="#fff",
        omitsize=True,  # a viewBox only: the stylesheet decides the printed size
        svgclass="poster-qr",
        lineclass=None,
        title=title or None,
    )
    return Markup(svg)


def display_link(url: str) -> str:
    """The link as people type it: without the "https://" in front."""
    for prefix in ("https://", "http://"):
        if url.startswith(prefix):
            return url[len(prefix) :]
    return url
