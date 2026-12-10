"""Plain spelling for the model's own English lines."""

from __future__ import annotations

import unicodedata

#: Signs a transliteration uses for the Arabic letters ayn and hamza.
_AYN_HAMZA = dict.fromkeys(map(ord, "\u02bf\u02be\u02bb\u02bc"), "'")


def plain_latin(text: str) -> str:
    """The text with the marks of a transliteration taken off its Latin letters.

    Seen on 10 Dec 2026: the outlines of nights 2 and 5 spelt names with
    long-vowel marks and dots, as the Saheeh International translation they
    read does, while the other six nights, the interface and the brief
    spell them plainly ("Allah", "Ramadan"). So the model's own English
    lines (summary, titles, gists, reasons) are stored in the plain
    spelling: a letter keeps its base and loses its marks. Nothing else
    changes, and the app's translations of quotes are left alone, because a
    dictionary entry may spell out a word's forms.
    """
    letters = []
    for char in text.translate(_AYN_HAMZA):
        base, *marks = unicodedata.normalize("NFD", char)
        plain = base.isascii() and base.isalpha() and marks and all(map(unicodedata.combining, marks))
        letters.append(base if plain else char)
    return "".join(letters)
