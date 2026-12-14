"""Quran quoted inside book text, shown vowelled (Qasim, 13 Dec 2026).

Qasim, on the published app: "for some of the verses there's no harakat? it's
also hard to read. standardize the text and make sure all the harakat is
present." Verses on the app's own panels are the QPC Hafs text already. The
books quote the Quran too, between ornate brackets (U+FD3F ... U+FD3E), and
many printings set those words without vowel marks.

What this does, on a page only: a stretch between ornate brackets whose words
are, letter for letter, a run of words of one stored verse is shown as the
stored QPC Hafs words of that run, in the Quran's own font. The brackets stay.
Nothing else in the book's text changes, and nothing stored changes: the
bundles, the passages, the sentence numbers and the quote ids are as before.

How a stretch is matched. Letters only (vowel marks, tatweel and the Quran's
small signs are set aside), with the spellings books and the Quran's two
scripts differ in brought together (alef with hamza or wasla, alef maqsura,
ta marbuta, hamza on waw or ya). The comparison is with the stored Imlaei
simple text, whose spelling is the books', word by word; its word N is the
QPC Hafs text's word N where the two count the same words (5,866 of the
6,236 verses; the rest are never used). A stretch is changed only when every
place in the Quran that it matches gives the very same vowelled words, and
only when it is two words or more, so a single word, which the Quran voices
differently in different places, is left as the book has it. Anything that is
not a run of whole words (a part of a word, an ellipsis, a number) is left
as the book has it too.

The text comes from the stored QUL files (``quran_store.read_local``), read
once per process. ``VOWEL_QURAN_IN_BOOKS`` is the switch: False shows every
book's text exactly as stored again.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

#: Qasim's switch. False leaves the Quran inside book text exactly as the book has it.
VOWEL_QURAN_IN_BOOKS = True

#: The kind a piece of book text has when it is such a stretch (beside False, plain
#: text, and True, a heading line of the book).
QURAN = "quran"

OPEN, CLOSE = "﴿", "﴾"
_STRETCH = re.compile("﴿([^﴿﴾\n]{1,600})﴾")
MIN_WORDS = 2

_SAME = str.maketrans({
    "أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ٲ": "ا", "ٳ": "ا",
    "ى": "ي", "ی": "ي", "ئ": "ي",
    "ة": "ه",
    "ؤ": "و",
    "ک": "ك",
})


def bare(word: str) -> str:
    """A word's letters only, spelled the one way (see the module's note)."""
    out = []
    for char in word.translate(_SAME):
        if "ء" <= char <= "ي" and char != "ـ":  # Arabic letters, no tatweel
            out.append(char)
    return "".join(out).replace("ء", "")


def _words(text: str) -> list[str] | None:
    """The stretch as bare words, or None when it holds anything but whole words."""
    found = []
    for token in text.split():
        letters = bare(token)
        if letters:
            found.append(letters)
            continue
        # A token with no letter: only marks the Quran's text itself carries may pass.
        if all(unicodedata.category(c) in ("Mn", "Cf") or "ۖ" <= c <= "ۭ" for c in token):
            continue
        return None
    return found


@lru_cache(maxsize=1)
def _index() -> tuple[dict[str, list[tuple[int, int]]], list[tuple[tuple[str, ...], tuple[str, ...]]]]:
    """The stored Quran, once: verses as (bare simple words, QPC Hafs words) and where each first word stands."""
    from . import quran_store, words as word_data

    local = quran_store.read_local(kinds={"script"})
    simple, hafs = local.scripts.get("text_simple", {}), local.scripts.get("text_hafs", {})
    verses: list[tuple[tuple[str, ...], tuple[str, ...]]] = []
    starts: dict[str, list[tuple[int, int]]] = {}
    for key, text in simple.items():
        count = word_data.word_count(key)
        shown = word_data.units(hafs.get(key), count) if count else None
        plain = text.split()
        if not shown or len(plain) != count:
            continue
        number = len(verses)
        verses.append((tuple(bare(w) for w in plain), tuple(shown)))
        for at, word in enumerate(verses[-1][0]):
            starts.setdefault(word, []).append((number, at))
    return starts, verses


def vowelled(stretch: str) -> str | None:
    """The stored QPC Hafs words for a stretch of quoted Quran, or None (see the module's note)."""
    wanted = _words(stretch)
    if not wanted or len(wanted) < MIN_WORDS:
        return None
    starts, verses = _index()
    found: set[str] = set()
    for number, at in starts.get(wanted[0], ()):
        plain, shown = verses[number]
        if tuple(plain[at : at + len(wanted)]) == tuple(wanted):
            found.add(" ".join(shown[at : at + len(wanted)]))
            if len(found) > 1:
                return None
    return found.pop() if found else None


def split(text: str, kind=False) -> list[tuple[str, object]]:
    """Plain book text cut where it quotes the Quran: (text, kind) pieces, kind QURAN for a matched stretch."""
    if not VOWEL_QURAN_IN_BOOKS or kind or OPEN not in (text or ""):
        return [(text, kind)]
    pieces: list[tuple[str, object]] = []
    at = 0
    for match in _STRETCH.finditer(text):
        shown = vowelled(match.group(1))
        if shown is None:
            continue
        if match.start() > at:
            pieces.append((text[at : match.start()], kind))
        pieces.append((OPEN + shown + CLOSE, QURAN))
        at = match.end()
    if at < len(text):
        pieces.append((text[at:], kind))
    return pieces or [(text, kind)]


def pieces(parts) -> tuple[tuple[str, object], ...]:
    """Book text pieces ((text, is_heading) pairs) with every matched stretch of Quran vowelled."""
    out: list[tuple[str, object]] = []
    for text, kind in parts:
        out.extend(split(text, kind))
    return tuple(out)


def islands(parts) -> tuple[tuple[str, object], ...]:
    """A translation's (text, is_arabic) pieces with each Arabic island that quotes the Quran vowelled."""
    out: list[tuple[str, object]] = []
    for text, arabic in parts:
        if not arabic:
            out.append((text, arabic))
            continue
        out.extend((piece, kind or arabic) for piece, kind in split(text, False))
    return tuple(out)
