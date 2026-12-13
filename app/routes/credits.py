"""The Credits page: every source, credit and licence Layali uses, on one page.

Qasim, 13 Dec 2026: "put all the licenses and credits into one separate tab that
people can click somewhere in a menu, i don't want it to continuously show up
again and again". So the reader's pages carry no credit lines of their own; this
page holds them all. It is reached from the language menu on every reader page
(``reader/_macros.html``, ``language_menu``) and from the foot of the lead's pages.

- ``/credits``                        open to anyone, in the reader's language
                                      (``?lang=`` included), like every reader page
- ``/credits?from=/m/demo/tonight``   the page the reader came from, for the back link

The Quranic Arabic Corpus asks that it be named with a link to corpus.quran.com
wherever it is used, and that its copyright notice (and the Tanzil notice it
carries) be reproduced in works derived from it: this page does both, reading
the two notices word for word from the corpus file itself.

Nothing here calls a model or an API. Every name comes from a file:
``data/sources.json``, ``data/qul/manifest.json``, the corpus file, and the
font and Tilawa licence files. A QUL file whose licence Qasim has not
confirmed is named and linked, and no licence is stated for it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote, urlsplit

from flask import Blueprint, request, url_for

from .. import words
from ..sources import get_sources
from . import reader
from .language import page_language
from .recite import TILAWA_LICENCE, TILAWA_SITE

bp = Blueprint("credits", __name__)

ROOT = Path(__file__).resolve().parent.parent.parent
CORPUS_FILE = ROOT / "data" / "qac" / "quranic-corpus-morphology-0.4.txt"
QUL_MANIFEST = ROOT / "data" / "qul" / "manifest.json"

QUL_URL = "https://qul.tarteel.ai/"
QURAN_COM = ("Quran.com", "https://quran.com")
QAF_NAME = "Qaf"
TANZIL_NAME = "Tanzil Quran Text"
TANZIL_URL = "http://tanzil.info"  # the address Tanzil's terms ask for
TILAWA_NAME = "Tilawa"
TILAWA_ENGINE = "MIT"
#: The engine's own copyright line, from static/vendor/tilawa/LICENSE-tilawa.txt.
TILAWA_NOTICE = "@tilawa/core 2.4.0, Copyright (c) 2026 yazinsai"
CC_BY_URL = "https://creativecommons.org/licenses/by/4.0/"
ADHAN = ("adhan", "https://github.com/batoulapps/adhan-js")  # static/vendor/adhan/README.md
GEONAMES = ("GeoNames", "https://www.geonames.org/")  # data/places/cities.json, built by scripts/build_places.py
OFL = "SIL Open Font License 1.1"


@dataclass(frozen=True)
class Font:
    name: str
    by: str  # as the font's own copyright line names its makers
    licence_file: str  # in static/fonts/licences/
    unchanged: bool = False  # its licence allows no change: served exactly as received


#: Every font the pages load (static/css/fonts.css), the Quran's first.
FONTS = (
    Font("KFGQPC HAFS Uthmanic Script", "King Fahd Glorious Quran Printing Complex", "kfgqpc-hafs-uthmanic-LICENCE.txt", True),
    Font("DigitalKhatt IndoPak", "Amine Anane, Tarteel Inc.", "digitalkhatt-indopak-OFL.txt"),
    Font("Noto Sans Arabic", "The Noto Project Authors", "noto-sans-arabic-OFL.txt"),
    Font("Noto Nastaliq Urdu", "The Noto Project Authors", "noto-nastaliq-urdu-OFL.txt"),
    Font("Amiri", "The Amiri Project Authors", "amiri-OFL.txt"),
    Font("Amiri Quran", "The Amiri Project Authors", "amiri-quran-OFL.txt"),
    Font("Instrument Sans", "The Instrument Sans Project Authors", "instrument-sans-OFL.txt"),
    Font("Marcellus", "Brian J. Bonislawsky DBA Astigmatic (AOETI)", "marcellus-OFL.txt"),
)


@dataclass(frozen=True)
class Notice:
    """One copyright block from the corpus file: its first lines, and the whole block."""

    heading: tuple[str, ...]  # name and version, copyright, licence
    text: str


@lru_cache(maxsize=1)
def corpus_notices() -> tuple[Notice, ...]:
    """The corpus file's copyright blocks (the corpus's, then Tanzil's), word for word."""
    blocks: list[list[str]] = []
    with CORPUS_FILE.open(encoding="utf-8") as lines:
        for line in lines:
            if not line.startswith("#") and line.strip():
                break  # the header ends where the data begins
            text = line.rstrip("\n")
            if "DO NOT REMOVE" in text:
                blocks.append([])
                continue
            if not blocks or text.startswith("#="):
                continue
            blocks[-1].append(text[3:] if text.startswith("#  ") else text.lstrip("#"))
    notices = []
    for block in blocks:
        body = "\n".join(block).strip("\n")
        if not body:
            continue
        heading = tuple(line.strip() for line in body.split("\n\n", 1)[0].splitlines() if line.strip())
        notices.append(Notice(heading=heading, text=body))
    return tuple(notices)


@lru_cache(maxsize=1)
def qul_pages() -> dict[str, str]:
    """Each downloaded QUL file's page, by the start of its name (``"Saheeh International"``)."""
    manifest = json.loads(QUL_MANIFEST.read_text(encoding="utf-8"))
    return {entry["name"]: entry.get("page", "") for entry in manifest.get("files", [])}


def qul_page(name: str) -> str:
    """The QUL page of the file whose name starts with ``name``, or QUL's own address."""
    wanted = name.casefold()
    for listed, page in qul_pages().items():
        if listed.casefold().startswith(wanted) and page:
            return page
    return QUL_URL


def back_path(raw: str | None) -> str:
    """Where the back link goes: the reader's page if ``from`` names one on this site, else home."""
    # A browser drops tabs and line breaks from an address, so "/\t/x" would become "//x".
    if raw and any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        return "/"
    if raw and raw.startswith("/") and not raw.startswith("//") and "\\" not in raw:
        parts = urlsplit(raw)
        if not parts.scheme and not parts.netloc:
            return raw
    return "/"


@bp.get("/credits")
def credits_page():
    language, chosen = page_language()
    back = back_path(request.args.get("from"))
    here = "/credits" if back == "/" else f"/credits?from={quote(back, safe='/')}"
    sources = get_sources()
    translations = {
        code: named.name
        for code in ("en", "ur")
        if (named := sources.verse_translation(code)) is not None and named.name
    }
    books = [
        author
        for author in (
            *sources.tafsir_authors, sources.dictionary_author, sources.occasions_author,
            *sources.last_ten_books,
        )
        if author is not None and author.book_name
    ]
    notices = corpus_notices()
    return reader._page(
        "reader/credits.html",
        language,
        chosen,
        here=here,
        back=back,
        mosque=None,
        og=None,
        qul_url=QUL_URL,
        qul_hafs=("QPC Hafs", qul_page("QPC Hafs script")),
        qul_indopak=("Digital Khatt IndoPak", qul_page("Digital Khatt Indopak")),
        qul_words=qul_page("English Word by Word"),
        quran_com=QURAN_COM,
        translations={code: (name, qul_page(name)) for code, name in translations.items()},
        reciter=sources.reciter.name if sources.reciter else "",
        corpus=(words.CORPUS_NAME, words.CORPUS_URL),
        corpus_notice=notices[0] if notices else None,
        tanzil=(TANZIL_NAME, TANZIL_URL),
        tanzil_notice=notices[1] if len(notices) > 1 else None,
        qaf_name=QAF_NAME,
        books=books,
        tilawa=(TILAWA_NAME, TILAWA_SITE, f"https://{TILAWA_SITE}"),
        tilawa_engine=(TILAWA_ENGINE, url_for("static", filename="vendor/tilawa/LICENSE-tilawa.txt")),
        tilawa_models=(TILAWA_LICENCE, CC_BY_URL),
        tilawa_notice=TILAWA_NOTICE,
        tilawa_notices_url=url_for("static", filename="vendor/tilawa/NOTICE-tilawa.md"),
        adhan=ADHAN,
        adhan_licence=("MIT", url_for("static", filename="vendor/adhan/LICENSE")),
        adhan_notice="Copyright (c) 2016 Batoul Apps",
        geonames=GEONAMES,
        geonames_licence=("CC BY 4.0", CC_BY_URL),
        fonts=[
            {
                "name": font.name,
                "by": font.by,
                "licence": None if font.unchanged else OFL,
                "url": url_for("static", filename=f"fonts/licences/{font.licence_file}"),
                "unchanged": font.unchanged,
            }
            for font in FONTS
        ],
    )
