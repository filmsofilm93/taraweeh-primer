"""Small helpers for comparing Arabic text, and for copying it from a stored source.

Nothing here writes Arabic of its own. Most helpers only match: the term
filter, the word blocklist, search queries. One returns Arabic:
``copy_from_source`` replaces Arabic the model typed inside a translation
with the same words cut out of the stored passage, so what is saved and
shown is the source's own text, character for character.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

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


# --------------------------------------------------------------------------
# Copying Quran words from the stored passage
#
# A book quote often carries words of the Quran, and the app's translation
# leaves them in Arabic. The model types those words into its answer, and a
# model's typing is not the source: real runs showed it reordering the vowel
# marks and sometimes changing them. So its Arabic is used only as a pointer.
# Code finds the same words in the quoted sentences and puts the passage's own
# characters in their place. Arabic that cannot be found there is refused.

_ARABIC_DIGITS = frozenset("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹")


@dataclass(frozen=True)
class Token:
    """One Arabic word, or one number in Arabic digits, and where it sits in its text."""

    text: str
    start: int
    end: int


def tokens(text: str) -> list[Token]:
    """The Arabic words and Arabic-digit numbers of a text, in order, with their places.

    A word is a run of Arabic letters with their marks; it always starts on a
    letter, so a pause sign standing alone is not a word.
    """
    found: list[Token] = []
    start, kind = 0, ""

    def close(end: int) -> None:
        nonlocal kind
        if kind:
            found.append(Token(text[start:end], start, end))
        kind = ""

    for index, char in enumerate(text or ""):
        if char in _ARABIC_DIGITS:
            if kind != "number":
                close(index)
                start, kind = index, "number"
        elif _is_arabic_letter_or_mark(char) or char == _TATWEEL:
            is_letter = char != _TATWEEL and unicodedata.category(char)[0] == "L"
            if kind == "word":
                continue
            close(index)
            if is_letter:
                start, kind = index, "word"
        else:
            close(index)
    close(len(text or ""))
    return found


def _see_through(gap: str) -> bool:
    """True when only spaces, loose marks or invisible signs stand between two tokens."""
    return all(c.isspace() or c == _TATWEEL or _is_mark(c) for c in gap)


def token_runs(text: str, start: int = 0, end: int | None = None) -> list[list[Token]]:
    """Tokens grouped into stretches: neighbours with nothing but spaces between them.

    Brackets, punctuation and any other writing end a stretch, so each one is
    a single piece of Arabic that should stand, whole and in order, in the source.
    ``start`` and ``end`` limit the search to one part of the text.
    """
    end = len(text or "") if end is None else end
    runs: list[list[Token]] = []
    for token in tokens((text or "")[:end]):
        if token.start < start:
            continue
        if runs and _see_through(text[runs[-1][-1].end : token.start]):
            runs[-1].append(token)
        else:
            runs.append([token])
    return runs


def letters(text: str) -> str:
    """A word without its marks or stretching; the letters themselves are left as written."""
    return "".join(c for c in (text or "") if c != _TATWEEL and not _is_mark(c))


#: How two words are compared, strictest first: as written; letters only
#: (the marks may differ or come in another order); plain letters (the alef
#: may be written another way, as the Uthmani script does).
_EXACT, _LETTERS, _PLAIN = 0, 1, 2
_KEYS = (lambda word: word, letters, bare_word)


class Source:
    """A stored Arabic text, ready to have stretches of its words found and copied."""

    def __init__(self, text: str) -> None:
        self.text = text or ""
        self.tokens = tokens(self.text)
        self._is_number = [token.text[0] in _ARABIC_DIGITS for token in self.tokens]
        self._keys: dict[int, list[str]] = {}

    def _level(self, level: int) -> list[str]:
        if level not in self._keys:
            self._keys[level] = [_KEYS[level](token.text) for token in self.tokens]
        return self._keys[level]

    def _match(self, have: list[str], wanted: list[str], first: int, skip_numbers: bool) -> int | None:
        """Match ``wanted`` from token ``first`` on; the index after the last token, or None."""
        at = first
        for word in wanted:
            # A printed book's footnote number may stand between two words of
            # the source; a translation that passes over it still points here.
            while skip_numbers and at > first and at < len(have) and self._is_number[at] and have[at] != word:
                at += 1
            if at >= len(have) or have[at] != word:
                return None
            at += 1
        return at

    def find(
        self, words: list[str], after: int = 0, loosest: int = _PLAIN, skip_numbers: bool = True
    ) -> tuple[int, int] | None:
        """Where these words stand in the source, in order and side by side, or None.

        Returns the first token's index and the index after the last. The
        strictest comparison that matches wins. Among several places, the
        first at or after ``after`` is taken (a translation follows the order
        of its source), else the first of all.
        """
        if not words:
            return None
        for level in range(loosest + 1):
            wanted = [_KEYS[level](word) for word in words]
            have = self._level(level)
            hits = []
            for first in range(len(have)):
                last = self._match(have, wanted, first, skip_numbers)
                if last is not None:
                    hits.append((first, last))
            if hits:
                return next((hit for hit in hits if hit[0] >= after), hits[0])
        return None

    def cut(self, first: int, last: int) -> str:
        """The source's own characters from one token to another, untouched."""
        return self.text[self.tokens[first].start : self.tokens[last - 1].end]


def copy_from_source(text: str, source: str) -> tuple[str, int]:
    """Replace every stretch of Arabic in a translation with the source's own characters.

    Returns ``(new_text, missing)``: the text with each stretch cut afresh
    from ``source``, and how many stretches are not in the source at all
    (those are left as they were, for the caller to refuse).
    """
    return _copy(text, Source(source), [(0, len(text or ""))], whole_runs=True)


#: Quran words inside a book quote sit between the ornate brackets U+FD3F and U+FD3E.
_BRACKETED = re.compile("﴿([^﴾]*)﴾")

#: Outside the ornate brackets, a stretch in Arabic-script prose (Urdu) is
#: taken for the source's own words only when at least this many stand
#: together, letter for letter, in the source's order. Two is enough: Urdu
#: spells most shared words with its own letters, and where two words do
#: match, the passage's own writing of them is what belongs there.
_LOOSE_MINIMUM = 2


def copy_into_arabic_script(text: str, source: str) -> tuple[str, int]:
    """The same for a translation written in Arabic script (Urdu).

    Code cannot tell Urdu words from Quran words by their letters, so:

    - Everything inside the ornate brackets ﴿ ﴾ must stand in the source and
      is replaced by the source's own characters. ``missing`` counts brackets
      whose words are not there.
    - Elsewhere, two or more words standing together with the same letters
      as in the source are taken to be the source's words and replaced the
      same way. Nothing is refused there, and a single Arabic word outside
      brackets cannot be told from Urdu, so it stays as the model wrote it.
    """
    text = text or ""
    index = Source(source)
    inside = [(m.start(1), m.end(1)) for m in _BRACKETED.finditer(text)]
    copied, missing = _copy(text, index, inside, whole_runs=True)
    # The brackets may have moved by a character or two; find the rest afresh.
    outside: list[tuple[int, int]] = []
    last = 0
    for match in _BRACKETED.finditer(copied):
        outside.append((last, match.start()))
        last = match.end()
    outside.append((last, len(copied)))
    copied, _ = _copy(copied, index, outside, whole_runs=False)
    return copied, missing


def _copy(text: str, source: Source, regions: list[tuple[int, int]], *, whole_runs: bool) -> tuple[str, int]:
    text = text or ""
    swaps: list[tuple[int, int, str]] = []
    missing = 0
    after = 0
    for start, end in regions:
        for run in token_runs(text, start, end):
            if whole_runs:
                found = source.find([t.text for t in run], after)
                if found is None:
                    missing += 1
                    continue
                swaps.append((run[0].start, run[-1].end, source.cut(*found)))
                after = found[1]
                continue
            first = 0
            while first + _LOOSE_MINIMUM <= len(run):
                span = len(run) - first
                found = None
                while span >= _LOOSE_MINIMUM:
                    found = source.find(
                        [t.text for t in run[first : first + span]], after,
                        loosest=_LETTERS, skip_numbers=False,
                    )
                    if found is not None:
                        break
                    span -= 1
                if found is None:
                    first += 1
                    continue
                swaps.append((run[first].start, run[first + span - 1].end, source.cut(*found)))
                after = found[1]
                first += span
    parts: list[str] = []
    last = 0
    for start, end, replacement in sorted(swaps):
        parts += [text[last:start], replacement]
        last = end
    parts.append(text[last:])
    return "".join(parts), missing


def not_copied(text: str, source: str, *, only_bracketed: bool = False) -> int:
    """How many stretches of Arabic in a saved translation are not, exactly, in the source.

    The strict check run before a primer is saved or loaded from a seed file:
    every word and every mark must be the source's. With ``only_bracketed``
    (Urdu), only the words inside ornate brackets are checked.
    """
    text = text or ""
    index = Source(source)
    regions = (
        [(m.start(1), m.end(1)) for m in _BRACKETED.finditer(text)] if only_bracketed else [(0, len(text))]
    )
    count = 0
    for start, end in regions:
        for run in token_runs(text, start, end):
            if index.find([t.text for t in run], loosest=_EXACT, skip_numbers=False) is None:
                count += 1
    return count
