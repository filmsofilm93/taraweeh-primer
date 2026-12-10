"""Small helpers for comparing Arabic text, and for copying it from a stored source.

Nothing here writes Arabic of its own. Most helpers only match: the term
filter, the word blocklist, search queries, and whether a passage quotes a
verse (``verse_match``, ``opening_match``). One returns Arabic:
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


#: Letters an Urdu keyboard types in place of the Arabic ones. Used only to
#: find a word in the source; what is saved is always the source's own text.
_URDU_KEYS = str.maketrans({"ی": "ي", "ى": "ي", "ے": "ي", "ک": "ك", "ہ": "ه", "ھ": "ه", "ۃ": "ة"})


def keyboard_plain(word: str) -> str:
    """A word in plain letters, whichever keyboard (Arabic or Urdu) typed it."""
    return bare_word(word).translate(_URDU_KEYS)


#: How two words are compared, strictest first: as written; letters only
#: (the marks may differ or come in another order); plain letters (the alef
#: may be written another way, as the Uthmani script does); and plain letters
#: whichever keyboard typed them (a model writing Urdu types Urdu letters).
_EXACT, _LETTERS, _PLAIN, _KEYBOARD = 0, 1, 2, 3
_KEYS = (lambda word: word, letters, bare_word, keyboard_plain)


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

#: Outside the ornate brackets, a stretch of unmarked words in Arabic-script
#: prose (Urdu) is taken for the source's own words only when at least this
#: many stand together, letter for letter, in the source's order. It was two,
#: until the first occasion reports were translated (night 4): the names in
#: a chain of narrators share their letters with Urdu, so pieces of names
#: came out dressed in the Arabic's case endings in the middle of an Urdu
#: sentence. Four words is a phrase, not a piece of a name. Words the model
#: leaves in Arabic with their vowel marks are copied whatever their number
#: (``_copy_vocalised``).
_LOOSE_MINIMUM = 4

#: The short-vowel marks, the doubling mark and the no-vowel mark (U+064B to
#: U+0652). Quran text carries them on nearly every word; Urdu prose carries
#: at most one on a word (the joining zer, a final tanween).
_VOWEL_MARKS = frozenset(chr(code) for code in range(0x064B, 0x0653))


def vowel_marks(word: str) -> int:
    return sum(1 for char in word or "" if char in _VOWEL_MARKS)


def is_vocalised(word: str) -> bool:
    """True for a word written with its vowel marks, the way Quran text is written.

    Two marks or more. This is how code tells Arabic that was left in a
    translation written in Arabic script (Urdu) from the translation's own
    words, which it cannot do by the letters.
    """
    return vowel_marks(word) >= 2


def strip_vowel_marks(word: str) -> str:
    return "".join(char for char in word or "" if char not in _VOWEL_MARKS)


def has_ornate_bracket(text: str) -> bool:
    """True when the text holds one of the brackets printed books put around Quran words."""
    return "﴿" in (text or "") or "﴾" in (text or "")


def bracketed_share(text: str) -> float:
    """How much of a text stands inside ornate brackets: its quoted Quran words (0 to 1)."""
    text = text or ""
    letters = sum(1 for char in text if not char.isspace())
    if not letters:
        return 0.0
    inside = sum(
        sum(1 for char in match.group(1) if not char.isspace()) for match in _BRACKETED.finditer(text)
    )
    return inside / letters


def unpaired_brackets(text: str) -> int:
    """How many ornate brackets stand without their partner.

    What is inside a pair is checked against the source; a bracket left open
    would put the words after it outside that check.
    """
    text = text or ""
    paired = 2 * len(_BRACKETED.findall(text))
    return text.count("﴿") + text.count("﴾") - paired


def _outside_brackets(text: str) -> list[tuple[int, int]]:
    regions: list[tuple[int, int]] = []
    last = 0
    for match in _BRACKETED.finditer(text):
        regions.append((last, match.start()))
        last = match.end()
    regions.append((last, len(text)))
    return regions


def _vocalised_stretches(run: list[Token]) -> list[list[Token]]:
    """The vocalised words of a run, grouped where they stand side by side."""
    stretches: list[list[Token]] = []
    current: list[Token] = []
    for token in run:
        if is_vocalised(token.text):
            current.append(token)
        elif current:
            stretches.append(current)
            current = []
    if current:
        stretches.append(current)
    return stretches


def copy_into_arabic_script(text: str, source: str) -> tuple[str, int]:
    """The same for a translation written in Arabic script (Urdu).

    Code cannot tell Urdu words from Quran words by their letters, so:

    - Everything inside the ornate brackets ﴿ ﴾ must stand in the source and
      is replaced by the source's own characters. ``missing`` counts brackets
      whose words are not there.
    - Elsewhere, four or more words standing together with the same letters
      as in the source are taken to be the source's words and replaced the
      same way.
    - Elsewhere too, a word written with vowel marks is Arabic the model
      left in place. Where it stands in the source (whichever keyboard typed
      it), the source's own characters replace it. What is then still
      vocalised and not the source's is counted by ``unverified_vocalised``
      for the caller to refuse.

    A single word without vowel marks cannot be told from Urdu, and stays.
    """
    text = text or ""
    index = Source(source)
    inside = [(m.start(1), m.end(1)) for m in _BRACKETED.finditer(text)]
    copied, missing = _copy(text, index, inside, whole_runs=True, loosest=_KEYBOARD)
    # The brackets may have moved by a character or two; find the rest afresh.
    copied, _ = _copy(copied, index, _outside_brackets(copied), whole_runs=False)
    copied = _copy_vocalised(copied, index)
    return copied, missing


def _copy(
    text: str,
    source: Source,
    regions: list[tuple[int, int]],
    *,
    whole_runs: bool,
    loosest: int = _PLAIN,
) -> tuple[str, int]:
    text = text or ""
    swaps: list[tuple[int, int, str]] = []
    missing = 0
    after = 0
    for start, end in regions:
        for run in token_runs(text, start, end):
            if whole_runs:
                found = source.find([t.text for t in run], after, loosest=loosest)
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
    return _swap(text, swaps), missing


def _swap(text: str, swaps: list[tuple[int, int, str]]) -> str:
    parts: list[str] = []
    last = 0
    for start, end, replacement in sorted(swaps):
        parts += [text[last:start], replacement]
        last = end
    parts.append(text[last:])
    return "".join(parts)


def _copy_vocalised(text: str, source: Source) -> str:
    """Outside the brackets, put the source's characters where its vocalised words were typed."""
    swaps: list[tuple[int, int, str]] = []
    after = 0
    for start, end in _outside_brackets(text):
        for run in token_runs(text, start, end):
            for stretch in _vocalised_stretches(run):
                first = 0
                while first < len(stretch):
                    span = len(stretch) - first
                    found = None
                    while span >= 1:
                        found = source.find(
                            [t.text for t in stretch[first : first + span]], after,
                            loosest=_KEYBOARD, skip_numbers=False,
                        )
                        if found is not None:
                            break
                        span -= 1
                    if found is None:
                        first += 1
                        continue
                    swaps.append((stretch[first].start, stretch[first + span - 1].end, source.cut(*found)))
                    after = found[1]
                    first += span
    return _swap(text, swaps)


def _unverified(text: str, source: Source) -> list[list[Token]]:
    """Outside the brackets: vocalised words, side by side, that are not the source's own."""
    exact = {token.text for token in source.tokens}
    groups: list[list[Token]] = []
    for start, end in _outside_brackets(text):
        for run in token_runs(text, start, end):
            for stretch in _vocalised_stretches(run):
                current: list[Token] = []
                for token in stretch:
                    if token.text in exact:
                        if current:
                            groups.append(current)
                        current = []
                    else:
                        current.append(token)
                if current:
                    groups.append(current)
    return groups


def unverified_vocalised(text: str, source: str) -> tuple[int, int]:
    """Vocalised Arabic outside the brackets that is not in the source: ``(stretches, single words)``.

    A stretch is two or more such words side by side: a phrase the model
    supplied. A single one is nearly always an Urdu word the model chose to
    write with its vowel marks.
    """
    groups = _unverified(text or "", Source(source))
    return sum(1 for g in groups if len(g) > 1), sum(1 for g in groups if len(g) == 1)


def strip_unverified_marks(text: str, source: str) -> str:
    """Take the vowel marks off single vocalised words that are not the source's.

    Without its marks such a word is plain Urdu text. Stretches of two or
    more are left alone: those are refused, never repaired.
    """
    text = text or ""
    swaps = [
        (group[0].start, group[0].end, strip_vowel_marks(group[0].text))
        for group in _unverified(text, Source(source))
        if len(group) == 1
    ]
    return _swap(text, swaps)


def vocalised_words(text: str) -> int:
    """How many words of a text are written with their vowel marks."""
    return sum(1 for token in tokens(text or "") if is_vocalised(token.text))


def strip_all_vowel_marks(text: str) -> str:
    """The text with the vowel marks taken off every vocalised word (other words untouched)."""
    text = text or ""
    swaps = [
        (token.start, token.end, strip_vowel_marks(token.text))
        for token in tokens(text)
        if is_vocalised(token.text)
    ]
    return _swap(text, swaps)


def not_copied(text: str, source: str, *, only_bracketed: bool = False) -> int:
    """How many stretches of Arabic in a saved translation are not, exactly, in the source.

    The strict check run before a primer is saved or loaded from a seed file:
    every word and every mark must be the source's. With ``only_bracketed``
    (Urdu), the words inside ornate brackets are checked this way, and
    outside them every vocalised word must be a word of the source, mark
    for mark.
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
    if only_bracketed:
        count += len(_unverified(text, index)) + unpaired_brackets(text)
    return count


# --------------------------------------------------------------------------
# Does a passage quote a verse?
#
# A printed book writes a verse with vowel marks and often in Quran spelling;
# the stored simple text has neither. Dropping the marks, the hamzas and the
# letters alif, waw and ya (which the two spellings use differently) leaves a
# skeleton of consonants that both share. scripts/verse_test.py settled the
# lesson's source with this comparison; the pipeline uses the same one to
# pick, among one search's results, the passage that really quotes the verse.

_NOT_CONSONANTS = frozenset("ءآأؤإئاويىـی")
_SAME_CONSONANT = {"ة": "ه", "ک": "ك"}

MIN_STRETCH = 8  # a shorter match is treated as chance
FULL_STRETCH = 25  # this many consonants in a row is a quotation (about seven words)
QUOTED_SHARE = 0.6  # ...or this share of the verse found in stretches


def consonants(text: str) -> tuple[str, list[int]]:
    """The consonants of an Arabic text, in order, and where each one sits."""
    found: list[str] = []
    places: list[int] = []
    for place, char in enumerate(unicodedata.normalize("NFC", text or "")):
        char = _SAME_CONSONANT.get(char, char)
        if "ء" <= char <= "ي" and char not in _NOT_CONSONANTS:
            found.append(char)
            places.append(place)
    return "".join(found), places


def quotes_verse(verse_text: str, text: str) -> bool:
    """True when ``text`` quotes the verse: most of it, or a long unbroken part.

    The verse counts as quoted with FULL_STRETCH of its consonants in a row
    (the whole verse, if it is shorter), or QUOTED_SHARE of it in stretches
    of MIN_STRETCH or more.
    """
    from difflib import SequenceMatcher

    verse, _ = consonants(verse_text)
    other, _ = consonants(text)
    if not verse or not other:
        return False
    floor = min(len(verse), MIN_STRETCH)
    covered = longest = 0
    for block in SequenceMatcher(None, verse, other, autojunk=False).get_matching_blocks():
        if block.size >= floor:
            covered += block.size
            longest = max(longest, block.size)
    return longest >= min(len(verse), FULL_STRETCH) or covered / len(verse) >= QUOTED_SHARE


@dataclass(frozen=True)
class Opening:
    """Where a text quotes the opening words of a verse."""

    consonants: int  # how many of the verse's first consonants stand there in a row
    start: int  # the character where the quotation starts
    end: int  # the character after its last consonant


def opening_matches(verse_text: str, text: str, minimum: int = MIN_STRETCH) -> list[Opening]:
    """Every place where ``text`` quotes the verse from its first word on.

    A book of occasions heads a report with the first few words of its
    verse, not the whole of it. A place counts when at least ``minimum`` of
    the verse's first consonants (all of them, if the verse is shorter)
    stand there in a row.
    """
    verse, _ = consonants(verse_text)
    other, places = consonants(text)
    if not verse or not other:
        return []
    floor = min(len(verse), minimum)
    found: list[Opening] = []
    at = other.find(verse[:floor])
    while at >= 0:
        size = floor
        while size < len(verse) and at + size < len(other) and other[at + size] == verse[size]:
            size += 1
        found.append(Opening(size, places[at], places[at + size - 1] + 1))
        at = other.find(verse[:floor], at + size)
    return found


_WESTERN_DIGITS = "0123456789"
_DIGIT_SETS = (
    "".join(chr(0x0660 + n) for n in range(10)),  # Arabic-Indic digits
    "".join(chr(0x06F0 + n) for n in range(10)),  # their Persian and Urdu forms
    _WESTERN_DIGITS,
)
_ANY_DIGIT = frozenset("".join(_DIGIT_SETS))


def number_places(text: str, number: int) -> list[tuple[int, int]]:
    """Where ``text`` holds ``number`` as a whole number, in any of the three digit sets."""
    text = text or ""
    found: list[tuple[int, int]] = []
    for digits in _DIGIT_SETS:
        wanted = str(number).translate(str.maketrans(_WESTERN_DIGITS, digits))
        at = text.find(wanted)
        while at >= 0:
            before = text[at - 1] if at else ""
            after = text[at + len(wanted) : at + len(wanted) + 1]
            if before not in _ANY_DIGIT and after not in _ANY_DIGIT:
                found.append((at, at + len(wanted)))
            at = text.find(wanted, at + 1)
    return sorted(found)


def has_number(text: str, number: int) -> bool:
    """True when ``text`` holds ``number`` as a whole number, in any of the three digit sets."""
    return bool(number_places(text, number))


#: What stands before and after a verse number in a printed book: [177],
#: (177), the ornate pair, or "surah: 177]". A report's own running number is
#: printed otherwise (in guillemets, or before a dash) and is not a verse number.
_OPENS_A_REFERENCE = "[(﴿:"
_CLOSES_A_REFERENCE = "])﴾"


def verse_number_end(text: str, number: int) -> int | None:
    """Where the first reference to verse ``number`` ends in ``text``, or None.

    The number counts only inside brackets, as a book prints a verse's
    number: a bracket or a colon before it and a bracket after it.
    """
    text = text or ""
    for start, end in number_places(text, number):
        before = text[:start].rstrip()[-1:]
        after_text = text[end:].lstrip()
        if before and before in _OPENS_A_REFERENCE and after_text[:1] and after_text[0] in _CLOSES_A_REFERENCE:
            return end + (len(text[end:]) - len(after_text)) + 1
    return None


_DIGITS_CLASS = "[" + "".join(sorted(_ANY_DIGIT)) + "]+"
_NUMBER_IN_BRACKETS = re.compile(
    r"\[\s*" + _DIGITS_CLASS + r"\s*\]|﴿\s*" + _DIGITS_CLASS + r"\s*﴾"
)


def next_bracketed_number(text: str, start: int = 0) -> int | None:
    """Where the next number alone in square or ornate brackets starts, at or after ``start``.

    The two printings of the occasions book seen on Qaf set a verse's
    number this way in an entry's heading, and nothing else.
    """
    match = _NUMBER_IN_BRACKETS.search(text or "", start)
    return match.start() if match else None
