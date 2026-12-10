"""Small helpers for comparing Arabic text. Nothing here writes Arabic.

They are used to match, never to display: the term filter, the word
blocklist, search queries, and the check that any Arabic inside the app's
translation was copied from the stored passage.
"""

from __future__ import annotations

import re
import unicodedata

_TATWEEL = "ـ"
_DAGGER_ALEF = "ٰ"  # the small alef the Uthmani script writes above a letter
_ALEF = "ا"
_ALEF_FORMS = str.maketrans({"آ": _ALEF, "أ": _ALEF, "إ": _ALEF, "ٱ": _ALEF})

#: Any character from the Arabic blocks (letters, marks, signs, presentation forms).
_ARABIC_CHAR = re.compile(r"[؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿]")

#: The small honorific signs: U+0610 to U+0614, and the ligatures U+FDFA, U+FDFB.
_HONORIFIC_SIGNS = re.compile(r"[ؐ-ؔﷺﷻ]")


def has_arabic(text: str) -> bool:
    return bool(_ARABIC_CHAR.search(text or ""))


def has_honorific_sign(text: str) -> bool:
    """True when the text uses a small honorific sign instead of the written-out words."""
    return bool(_HONORIFIC_SIGNS.search(text or ""))


def _is_mark(char: str) -> bool:
    return unicodedata.category(char) in ("Mn", "Me", "Cf")


def bare(text: str) -> str:
    """Text without vowel marks or stretching, with every form of alef made plain.

    Used so a term matches whether or not the source wrote its marks.
    """
    kept = (c for c in (text or "") if c != _TATWEEL and not _is_mark(c))
    return "".join(kept).translate(_ALEF_FORMS)


def bare_word(word: str) -> str:
    """One Quran word in plain letters, as a dictionary or a person would type it."""
    return bare((word or "").replace(_DAGGER_ALEF, _ALEF))


def _is_arabic_letter_or_mark(char: str) -> bool:
    if not _ARABIC_CHAR.match(char):
        return False
    return unicodedata.category(char)[0] in ("L", "M")


def arabic_words(text: str) -> list[str]:
    """The Arabic words in a text, in order: runs of Arabic letters and their marks.

    Brackets, punctuation, digits and Latin text are not part of any word, so
    two texts can be compared word for word whatever surrounds the Arabic.
    """
    words: list[str] = []
    current: list[str] = []
    for char in text or "":
        if _is_arabic_letter_or_mark(char) or (current and char == _TATWEEL):
            current.append(char)
        elif current:
            words.append("".join(current))
            current = []
    if current:
        words.append("".join(current))
    return words


def arabic_runs(text: str) -> list[list[str]]:
    """Arabic words grouped into runs: words separated only by spaces, brackets or punctuation.

    A run ends at the first Latin letter or digit, so each run is one stretch
    of Arabic inside a translation.
    """
    runs: list[list[str]] = []
    run: list[str] = []
    word: list[str] = []
    for char in (text or "") + "\n":
        if _is_arabic_letter_or_mark(char) or (word and char == _TATWEEL):
            word.append(char)
            continue
        if word:
            run.append("".join(word))
            word = []
        if char.isalnum() or char == "\n":
            if run:
                runs.append(run)
                run = []
    return runs


def contains_run(haystack: list[str], needle: list[str]) -> bool:
    """True when ``needle`` appears in ``haystack`` as consecutive, identical words."""
    if not needle:
        return True
    span = len(needle)
    return any(haystack[i : i + span] == needle for i in range(len(haystack) - span + 1))
