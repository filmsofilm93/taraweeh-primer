"""Is every piece of Quran inside a shown book quote the Quran as stored?

Run it from the project folder, with the virtual environment on:

    python scripts/check_quotes.py                 # the bundles in data/primers/
    python scripts/check_quotes.py --primers DIR   # the bundles in another folder
    python scripts/check_quotes.py --all           # also list every piece found, with its verse
    python scripts/check_quotes.py --context       # also print, whole, each quote that holds a difference
    python scripts/check_quotes.py --read-on       # also read each quote's whole passage and its neighbours

Why
---
The app shows sentences from classical books (the lesson, the quotes "From
the scholars", the reports on why a verse was revealed and the dictionary
quote once approved). Their Arabic is copied by code from the book as Qaf
holds it, and the app's translation keeps the Quran words inside them in
Arabic. Those sentences quote the Quran, and the copy of the book can be
wrong: on night 19 a reader found a verse shown with the last letter of
its last word missing. This script compares every such quotation with the
Quran text the app stores.

It is a report. It changes no file, calls no outside service, needs no key
and no database, and never fails a build: exit code 0, unless it cannot run
at all (no bundle, or no stored Quran text), which is exit code 2. What
should not be shown is hidden by a person, by id, in data/hidden.txt.

What it reads
-------------
Every bundle in data/primers/ through the app's own reader
(``app.pipeline.bundles.read_bundles``), English and Urdu. For every quote a
page could show (``app.pipeline.checks.iter_quotes``: each theme's quotes,
the lesson, the word's dictionary quote, the occasion reports) it takes the
Arabic of the chosen sentences as the page shows it (the edition's footnote
references hidden by ``app.viewmodel.edition_pieces``) and the app's
translation in each language. The stored Quran is the script file that
data/qul/manifest.json lists, read by ``app.quran_store.read_local`` (which
checks the file against the manifest's sha256).

How a piece of quoted Quran is found
------------------------------------
The books mark the Quran in three ways, and a piece is found in three:

1. Ornate brackets (U+FD3F, U+FD3E). Everything between them is a piece,
   whatever it holds. One that matches no stored verse, even nearly, is
   listed as "not found" so that a person reads it. A single letter quoted
   alone (a particle such as "and") is counted and not compared.
2. Round brackets: one printing of Ibn Kathir sets the Quran between them.
   They also hold honorifics and asides, so what stands between them is a
   piece only when it matches the stored Quran or nearly does (no more than
   one letter in eight differing), and is either written with vowel marks
   (two words or more) or four words long.
3. No bracket at all: the dictionary and the book of occasions quote that
   way. Outside the brackets above, a stretch of three words or more (ten
   letters or more) that is written with vowel marks and stands in the
   stored Quran as whole words is a piece. It is then followed outwards,
   word by word, for as long as the next word is the stored next word or is
   one letter away from it, so a miswritten word inside or at the end of
   an unbracketed quotation is seen. A difference in the very first or last
   word of such a stretch is listed apart ("at the edge"): that word may
   simply be the author's own.

"Written with vowel marks" means that half of the words or more carry one:
that is how these books write the Quran, and not how the two commentaries
write their own prose. Words of a verse that an author weaves into his own
unmarked sentence are not taken for a quotation: they are his words there,
and he changes them freely (a pronoun, a tense).

A reference a book prints after a quotation ("[name of surah: number]") is
not a piece. Its number helps choose between verses that hold the same
words, and is reported when no verse of that number holds them. When the
same words stand in several verses, the verse listed is, in this order: the
one such a reference names; one beside a verse the same quote quotes
without doubt; one in the verses the quote is shown under; one in the
quote's night; the first.

How a piece is compared
-----------------------
By letters, against whole stored words. A piece matches when its letters,
in order, are exactly the letters of a run of whole words of one surah of
the stored text: the run begins where a stored word begins and ends where a
stored word ends. That anchoring is what catches a last word that has lost
its final letter (as a plain substring it would still be found). A piece
that does not match is laid beside the nearest stored words (the cheapest
letter-by-letter alignment, again from a word's start to a word's end) and
every letter that is missing, added or changed is named by its Unicode
name. "Nearly" means that no more than one letter in three differs; beyond
that the piece is "not found".

The normalisation: every rule, and why it is there
--------------------------------------------------
Each rule is a kind of fault this script can no longer see. They are as
few as the quotes of the 30 nights (December 2026) allow.

1. Marks are not compared: the vowel marks, shadda, sukun, the dagger alef
   and the small Quranic marks (Unicode categories Mn and Me), and the
   invisible format characters (Cf). Why: the stored Imlaei text holds no
   mark at all, while the books write the Quran with its marks.
   SO VOWEL MARKS ARE NOT CHECKED: a wrong vowel on a Quran word passes,
   and so does a reading that differs from the stored one only in vowels.
2. The stretching stroke (tatweel, U+0640) and the two small letters a
   Quran script sets beside a word (small waw U+06E5, small yeh U+06E6) are
   not compared (category Lm). Why: printing ornaments, not letters of the
   Imlaei spelling.
3. The forms of alef are one letter: alef with madda (U+0622), with hamza
   above (U+0623), with hamza below (U+0625) and alef wasla (U+0671) count
   as plain alef (U+0627). Why: the stored text writes every alef plain; it
   has none of these four forms anywhere, and nearly every piece has one.
4. Where one word ends and the next begins is not compared, only that the
   piece as a whole starts and ends on stored word boundaries. Why: three
   pieces (nights 18 and 24) write as one word what the stored text, which
   keeps the Quran's own word division there, writes as two, or the other
   way round. Such pieces are counted and listed in the notes; a space is
   not a letter.
5. Whatever is not an Arabic letter or one of the marks above only parts
   words: spaces, punctuation, digits, brackets, an asterisk, an edition's
   footnote or page mark inside a quotation, a verse number. Why: printed
   editions set such marks inside quotations (nights 17, 19 and 30). A
   piece that matches but still shows one on the page is listed in the
   notes.
6. An ellipsis inside a quotation parts it into two pieces.
7. At the end of a word, alef + hamza on a waw + alef (U+0627 U+0624
   U+0627) counts as alef + hamza on the line (U+0627 U+0621). Why: one
   piece (60:4, night 28) is printed in the Quran's own older spelling of
   that word, and the stored text spells it the modern way. No stored word
   ends in those three letters.
8. A piece whose one difference is that it begins after the waw that opens
   a stored word matches, and is listed in the notes. Why: Arabic writes
   "and" onto the next word, and a book quotes a word without it (one
   piece, 4:171, night 6). What this hides: a first word that has lost a
   waw of its own; the notes list every such piece so that it is still
   read.

Not rules, on purpose: hamza on its other seats (waw, yeh, the line), alef
maksura and yeh, teh marbuta, heh and teh are different letters here. The
stored text keeps them apart and so do the cards' quotes. A difference of
that kind is printed, and a person decides.

The edition's footnote
----------------------
A printed edition sets a footnote's number in round brackets after the word
it is about, and a passage is stored with its footnotes. A page shows the
number and never the footnote. When such a number follows a piece that
differs, the footnote of that number is printed under it, as stored: it is
where an editor says that a manuscript has another word there, or what kind
of reading a quoted one is.

The translations
----------------
The app's translation keeps Quran words in Arabic, and code copied them
from the quote's Arabic when the night was built. Here every stretch of
Arabic in a translation is held to its own quote again, word for word and
mark for mark: in English every stretch of Arabic script; in Urdu what
stands between ornate brackets and every stretch of words written with two
vowel marks or more (as Quran text is written and Urdu is not). A stretch
that is not a run of words of the quote's own Arabic is listed: the model
retyped it.

What this cannot see
--------------------
- Vowel marks (rule 1), and so a reading that differs only in its vowels.
- A space lost or added inside a quotation (rule 4).
- A quotation with no bracket that has no vowel marks, or is shorter than
  three words, or whose every stretch of three sound words is broken by a
  fault; and one or two words in round brackets without vowel marks.
- A quotation that is a sound run of words of a different verse than the
  author meant, and a whole verse left out between two that are quoted.
- A single word in ornate brackets is only held to "a word of the stored
  Quran": a word swapped for another real word passes, unless the quote's
  own verses hold a word one letter away (listed in the notes).
- A paraphrase, and a verse given by its meaning.
- In Urdu, Arabic left in a translation without brackets and without vowel
  marks cannot be told from Urdu.
- Whether a difference is a miswriting or a reading the book names: a
  person reads the passage and decides.
- "Read on in Arabic" shows the whole passage and its neighbours. They are
  read only with --read-on, and the rules above were chosen for the cards:
  that list is long, mostly the Quran's own older spellings, and unsorted.
"""

from __future__ import annotations

import argparse
import bisect
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Mapping, Sequence

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# --------------------------------------------------------------------------
# Letters

ALEF = "\N{ARABIC LETTER ALEF}"
#: Rule 3: the four other forms of alef count as plain alef.
ALEF_FORMS = {
    "\N{ARABIC LETTER ALEF WITH MADDA ABOVE}": ALEF,
    "\N{ARABIC LETTER ALEF WITH HAMZA ABOVE}": ALEF,
    "\N{ARABIC LETTER ALEF WITH HAMZA BELOW}": ALEF,
    "\N{ARABIC LETTER ALEF WASLA}": ALEF,
}

WAW = "\N{ARABIC LETTER WAW}"
_HAMZA, _WAW_WITH_HAMZA = "\N{ARABIC LETTER HAMZA}", "\N{ARABIC LETTER WAW WITH HAMZA ABOVE}"
#: Rule 7: at the end of a word, alef + hamza on a waw + a silent alef is alef + hamza on the line.
_OLDER_FINAL_HAMZA = ALEF + _WAW_WITH_HAMZA + ALEF

ORNATE_OPEN, ORNATE_CLOSE = "\N{ORNATE RIGHT PARENTHESIS}", "\N{ORNATE LEFT PARENTHESIS}"
_ELLIPSIS = re.compile(r"\N{HORIZONTAL ELLIPSIS}|\.\.\.+")

#: The short vowels, tanween, shadda and sukun (U+064B to U+0652).
_VOWEL_MARKS = frozenset(chr(code) for code in range(0x064B, 0x0653))


#: The blocks of Arabic script: Arabic, its supplement and extended-A, and the two blocks of presentation forms.
_ARABIC_BLOCKS = ((0x0600, 0x06FF), (0x0750, 0x077F), (0x08A0, 0x08FF), (0xFB50, 0xFDFF), (0xFE70, 0xFEFF))


def _arabic(char: str) -> bool:
    return any(low <= ord(char) <= high for low, high in _ARABIC_BLOCKS)


def is_skipped(char: str) -> bool:
    """Rules 1 and 2: a mark, an invisible sign or a printing ornament. Never compared, never parts a word."""
    category = unicodedata.category(char)
    return category in ("Mn", "Me", "Cf") or (category == "Lm" and _arabic(char))


def is_letter(char: str) -> bool:
    """An Arabic letter. Everything else that is not skipped parts words (rule 5)."""
    return unicodedata.category(char) == "Lo" and _arabic(char)


def letter_name(char: str) -> str:
    """ "ARABIC LETTER ALEF (U+0627)": how a letter is named in the report."""
    return f"{unicodedata.name(char, 'UNNAMED CHARACTER')} (U+{ord(char):04X})"


@dataclass(frozen=True)
class Word:
    """One word of a text: where it stands (marks included) and its compared letters."""

    start: int
    end: int
    letters: str


def words_of(text: str, start: int = 0, end: int | None = None) -> list[Word]:
    """The Arabic words of a stretch of text, in order, each with its compared letters.

    A word starts on a letter and runs on over letters and skipped marks;
    anything else ends it (rule 5).
    """
    text = text or ""
    end = len(text) if end is None else min(end, len(text))
    found: list[Word] = []
    begun = -1
    last = -1  # after the word's last letter or mark
    letters: list[str] = []

    def close() -> None:
        word = "".join(letters)
        if word.endswith(_OLDER_FINAL_HAMZA):  # rule 7
            word = word[: -len(_OLDER_FINAL_HAMZA)] + ALEF + _HAMZA
        found.append(Word(begun, last, word))

    for place in range(max(start, 0), end):
        char = text[place]
        if is_letter(char):
            if begun < 0:
                begun = place
            letters.append(ALEF_FORMS.get(char, char))
            last = place + 1
        elif begun >= 0 and is_skipped(char):
            last = place + 1
        elif begun >= 0:
            close()
            begun, letters = -1, []
    if begun >= 0:
        close()
    return found


def vowel_marks(word: str) -> int:
    return sum(1 for char in word if char in _VOWEL_MARKS)


def written_with_marks(text: str, words: Sequence[Word]) -> bool:
    """Whether a stretch is written as these books write the Quran: half its words or more carry a vowel mark."""
    marked = sum(1 for word in words if vowel_marks(text[word.start : word.end]))
    return bool(words) and 2 * marked >= len(words)


# --------------------------------------------------------------------------
# The stored Quran


@dataclass(frozen=True)
class StoredWord:
    text: str  # as the stored file has it
    key: str  # its verse
    start: int  # where its letters start in the surah's letters
    end: int


@dataclass
class Surah:
    number: int
    letters: str = ""
    words: list[StoredWord] = field(default_factory=list)
    starts: list[int] = field(default_factory=list)  # letter offsets where a word starts, in order
    ends: set[int] = field(default_factory=set)


@dataclass(frozen=True)
class Place:
    """A run of whole stored words: words ``first`` up to (not including) ``last`` of one surah."""

    surah: int
    first: int
    last: int


@dataclass(frozen=True)
class Step:
    """One step of an alignment: a letter of the piece and the stored letter it stands against."""

    kind: str  # "same", "changed", "added" (the piece has it, the stored text does not) or "missing"
    piece: int | None  # which letter of the piece (None when the stored letter is missing)
    stored: int | None  # which letter of the surah's letters (None when the piece's letter is added)


@dataclass(frozen=True)
class Near:
    """The nearest stored words to a piece that does not match, with what differs."""

    place: Place
    cost: int
    steps: tuple[Step, ...]


def parse_key(key: str) -> tuple[int, int]:
    surah, ayah = key.split(":")
    return int(surah), int(ayah)


class Stored:
    """The stored Quran, ready to have runs of its whole words found by their letters."""

    GRAM = 4  # the length of the letter runs a piece that does not match is searched by
    OPENING = 8  # how many letters at a word's start the search for unbracketed stretches goes by
    LARGEST_TABLE = 300_000  # letters of a piece times letters of a stretch

    def __init__(self, verses: Mapping[str, str]) -> None:
        self.surahs: dict[int, Surah] = {}
        self.verses = 0
        self.with_marks = 0
        for key in sorted(verses, key=parse_key):
            number = parse_key(key)[0]
            surah = self.surahs.setdefault(number, Surah(number))
            text = verses[key]
            self.verses += 1
            if any(is_skipped(char) and not char.isspace() for char in text):
                self.with_marks += 1
            parts: list[str] = [surah.letters]
            at = len(surah.letters)
            for word in words_of(text):
                surah.words.append(StoredWord(text[word.start : word.end], key, at, at + len(word.letters)))
                surah.starts.append(at)
                at += len(word.letters)
                surah.ends.add(at)
                parts.append(word.letters)
            surah.letters = "".join(parts)
        self._first_letters: dict[str, list[tuple[int, int]]] | None = None
        self._grams: dict[str, list[tuple[int, int]]] | None = None
        self._verse_words: dict[str, tuple[int, int, int]] | None = None

    # .. places ..

    def keys(self, place: Place) -> tuple[str, str]:
        words = self.surahs[place.surah].words
        return words[place.first].key, words[place.last - 1].key

    def label(self, place: Place) -> str:
        first, last = self.keys(place)
        return first if first == last else f"{first} to {last}"

    def text(self, place: Place) -> str:
        """The stored words of a place, copied from the stored file."""
        return " ".join(word.text for word in self.surahs[place.surah].words[place.first : place.last])

    def letters(self, place: Place) -> str:
        surah = self.surahs[place.surah]
        return surah.letters[surah.words[place.first].start : surah.words[place.last - 1].end]

    def within(self, place: Place, from_key: str, to_key: str) -> bool:
        """Whether any verse of the place lies inside the range (both ends included)."""
        low, high = parse_key(from_key), parse_key(to_key)
        first, last = (parse_key(key) for key in self.keys(place))
        return first <= high and last >= low

    def verse_place(self, key: str) -> Place | None:
        if self._verse_words is None:
            spans: dict[str, tuple[int, int, int]] = {}
            for surah in self.surahs.values():
                for index, word in enumerate(surah.words):
                    number, first, _ = spans.get(word.key, (surah.number, index, index))
                    spans[word.key] = (number, first, index + 1)
            self._verse_words = spans
        found = self._verse_words.get(key)
        return Place(*found) if found else None

    def _place(self, surah: Surah, start: int, end: int) -> Place:
        return Place(surah.number, bisect.bisect_left(surah.starts, start), bisect.bisect_left(surah.starts, end))

    # .. matching ..

    def find(self, letters: str) -> list[Place]:
        """Every run of whole stored words whose letters are exactly these, in the order of the Quran."""
        found: list[Place] = []
        if not letters:
            return found
        for surah in self.surahs.values():
            at = surah.letters.find(letters)
            while at >= 0:
                if (at == 0 or at in surah.ends) and at + len(letters) in surah.ends:
                    found.append(self._place(surah, at, at + len(letters)))
                at = surah.letters.find(letters, at + 1)
        return found

    def same_division(self, place: Place, words: Sequence[Word]) -> bool:
        """Whether a matching piece divides its words where the stored text does."""
        stored = [word.end - word.start for word in self.surahs[place.surah].words[place.first : place.last]]
        return stored == [len(word.letters) for word in words]

    def stretches(self, words: Sequence[Word], least_words: int, least_letters: int) -> list[tuple[int, int, Place]]:
        """Stretches of consecutive words that stand in the stored text as whole words.

        Returns ``(first word, word after the last, place)`` for the longest
        stretches that do not overlap, each of at least ``least_words``
        words and ``least_letters`` letters.
        """
        if self._first_letters is None:
            index: dict[str, list[tuple[int, int]]] = defaultdict(list)
            for surah in self.surahs.values():
                for start in surah.starts:
                    index[surah.letters[start : start + self.OPENING]].append((surah.number, start))
            self._first_letters = index
        offsets = [0]
        for word in words:
            offsets.append(offsets[-1] + len(word.letters))
        joined = "".join(word.letters for word in words)
        ends = {offset: number for number, offset in enumerate(offsets)}
        found: list[tuple[int, int, int, Place]] = []  # (letters, first, after, place)
        for first in range(len(words)):
            begin = offsets[first]
            for number, start in self._first_letters.get(joined[begin : begin + self.OPENING], ()):
                surah = self.surahs[number]
                size = 0
                limit = min(len(joined) - begin, len(surah.letters) - start)
                while size < limit and joined[begin + size] == surah.letters[start + size]:
                    size += 1
                while size > 0 and not (begin + size in ends and start + size in surah.ends):
                    size -= 1
                after = ends.get(begin + size, first)
                if size >= least_letters and after - first >= least_words:
                    found.append((size, first, after, self._place(surah, start, start + size)))
        chosen: list[tuple[int, int, Place]] = []
        taken: set[int] = set()
        ranked = sorted(found, key=lambda item: (-item[0], item[1], item[3].surah, item[3].first))
        for _, first, after, place in ranked:
            if taken.isdisjoint(range(first, after)):
                taken.update(range(first, after))
                chosen.append((first, after, place))
        return sorted(chosen, key=lambda item: item[0])

    def _window(self, surah: Surah, low: int, high: int) -> tuple[int, int]:
        """Letter offsets widened to whole stored words."""
        low = max(low, 0)
        high = min(high, len(surah.letters))
        first = max(bisect.bisect_right(surah.starts, low) - 1, 0)
        last = bisect.bisect_left(surah.starts, high)
        start = surah.starts[first]
        end = surah.starts[last] if last < len(surah.starts) else len(surah.letters)
        return start, end

    def _candidates(self, letters: str) -> list[tuple[int, int, int]]:
        """Where a piece that does not match may belong: stretches sharing the most four-letter runs with it."""
        if len(letters) < self.GRAM + 2:
            return []
        if self._grams is None:
            grams: dict[str, list[tuple[int, int]]] = defaultdict(list)
            for surah in self.surahs.values():
                for at in range(len(surah.letters) - self.GRAM + 1):
                    grams[surah.letters[at : at + self.GRAM]].append((surah.number, at))
            self._grams = grams
        votes: Counter[tuple[int, int]] = Counter()
        for at in range(len(letters) - self.GRAM + 1):
            for number, place in self._grams.get(letters[at : at + self.GRAM], ()):
                votes[(number, (place - at) >> 4)] += 1
        margin = 16 + len(letters) // 4
        found = []
        for (number, bucket), _ in votes.most_common(8):
            surah = self.surahs[number]
            start, end = self._window(surah, (bucket << 4) - margin, (bucket << 4) + 16 + len(letters) + margin)
            found.append((number, start, end))
        return found

    def nearest(self, letters: str, around: Iterable[Place] = (), *, everywhere: bool = True) -> Near | None:
        """The stored words nearest to a piece, with the letters that differ.

        ``around`` names places to look at whatever the piece's length (the
        verses the quote is about); with ``everywhere`` the whole stored
        text is searched as well. Among equally near places, one from
        ``around`` wins.
        """
        if not letters:
            return None
        windows: list[tuple[int, int, int, bool]] = []
        margin = 16 + len(letters) // 4
        for place in around:
            surah = self.surahs[place.surah]
            start, end = self._window(
                surah, surah.words[place.first].start - margin, surah.words[place.last - 1].end + margin
            )
            # A long piece beside a long stretch is slow to lay out letter by letter, and
            # needless: the search by four-letter runs below finds where a long piece belongs.
            if everywhere and len(letters) * (end - start) > self.LARGEST_TABLE:
                continue
            windows.append((place.surah, start, end, True))
        if everywhere:
            windows += [(number, start, end, False) for number, start, end in self._candidates(letters)]
        best: Near | None = None
        best_rank: tuple[int, int] | None = None
        seen: set[tuple[int, int, int]] = set()
        for number, start, end, close in windows:
            if (number, start, end) in seen:
                continue
            seen.add((number, start, end))
            surah = self.surahs[number]
            cost, steps = align(letters, surah.letters[start:end], start, surah.starts, surah.ends)
            if steps is None:
                continue
            rank = (cost, 0 if close else 1)
            if best_rank is None or rank < best_rank:
                touched = [step.stored for step in steps if step.stored is not None]
                if not touched:
                    continue
                best_rank = rank
                best = Near(self._place(surah, self._window(surah, touched[0], touched[0] + 1)[0], touched[-1] + 1), cost, steps)
        return best


def align(
    piece: str, window: str, offset: int, starts: Sequence[int], ends: set[int]
) -> tuple[int, tuple[Step, ...] | None]:
    """The cheapest way to lay a piece's letters beside a run of whole stored words of a window.

    ``window`` is a stretch of a surah's letters that begins at letter
    ``offset`` of the surah; ``starts`` and ``ends`` say where the surah's
    words begin and end. The run may begin at any word's start and end at
    any word's end inside the window; a letter changed, a letter the piece
    adds and a stored letter the piece lacks each cost one.
    """
    rows, columns = len(piece), len(window)
    begin_ok = [False] * (columns + 1)
    lo = bisect.bisect_left(starts, offset)
    hi = bisect.bisect_right(starts, offset + columns)
    for start in starts[lo:hi]:
        begin_ok[start - offset] = True
    big = rows + columns + 1
    table = [[big] * (columns + 1) for _ in range(rows + 1)]
    top = table[0]
    for column in range(columns + 1):
        best = 0 if begin_ok[column] else big
        if column and top[column - 1] + 1 < best:
            best = top[column - 1] + 1
        top[column] = best
    for row in range(1, rows + 1):
        above, here = table[row - 1], table[row]
        letter = piece[row - 1]
        here[0] = above[0] + 1
        for column in range(1, columns + 1):
            best = above[column - 1] + (0 if letter == window[column - 1] else 1)
            if above[column] + 1 < best:
                best = above[column] + 1
            if here[column - 1] + 1 < best:
                best = here[column - 1] + 1
            here[column] = best
    final = table[rows]
    close = [column for column in range(columns + 1) if offset + column in ends and final[column] < big]
    if not close:
        return big, None
    column = min(close, key=lambda c: (final[c], c))
    cost = final[column]
    steps: list[Step] = []
    row = rows
    while row > 0 or (column > 0 and not (begin_ok[column] and table[0][column] == 0)):
        here = table[row][column]
        if row > 0 and column > 0:
            same = piece[row - 1] == window[column - 1]
            if table[row - 1][column - 1] + (0 if same else 1) == here:
                steps.append(Step("same" if same else "changed", row - 1, offset + column - 1))
                row, column = row - 1, column - 1
                continue
        if row > 0 and table[row - 1][column] + 1 == here:
            steps.append(Step("added", row - 1, None))
            row -= 1
            continue
        steps.append(Step("missing", None, offset + column - 1))
        column -= 1
    steps.reverse()
    return cost, tuple(steps)


def one_letter_apart(first: str, second: str) -> bool:
    """Whether two different words differ by exactly one letter changed, added or missing."""
    if first == second or abs(len(first) - len(second)) > 1:
        return False
    if len(first) == len(second):
        return sum(1 for a, b in zip(first, second) if a != b) == 1
    short, long = (first, second) if len(first) < len(second) else (second, first)
    return any(short == long[:cut] + long[cut + 1 :] for cut in range(len(long)))


def read_stored(directory: Path | None = None) -> Stored:
    """The stored Quran as the app imports it: the script file data/qul/manifest.json lists."""
    from app import quran_store

    local = quran_store.read_local(directory, kinds={"script"})
    # The simple script has every verse; a display script is used only if it is all there is.
    verses = local.scripts.get("text_simple") or local.scripts.get("text_uthmani") or {}
    return Stored(verses)


# --------------------------------------------------------------------------
# Finding the pieces of quoted Quran in a text

#: The one other pair of brackets whose whole content may be a quotation: one printing of
#: Ibn Kathir sets the Quran between round brackets. Square brackets (the editor's own
#: words, references) and quotation marks (hadith, speech) are read as unbracketed text.
ROUND = "round brackets"
NO_BRACKETS = "no brackets"
ORNATE = "ornate brackets"

#: A reference after a quotation: "[name: 12]" or "(name: 12)", the number in any digits.
_DIGITS = "0-9" + f"{chr(0x0660)}-{chr(0x0669)}" + f"{chr(0x06F0)}-{chr(0x06F9)}"  # Western, Arabic-Indic, Urdu
_REFERENCE = re.compile(rf"\s*[\[(][^\[\]()\d{_DIGITS}]{{2,30}}:\s*([{_DIGITS}]{{1,3}})\s*[\])]")

LEAST_WORDS, LEAST_LETTERS = 3, 10  # an unbracketed stretch shorter than this is not taken for a quotation
ROUND_PLAIN_WORDS = 4  # words between round brackets with no vowel marks: fewer are not taken for one
MATCHED, DIFFERS, NOT_FOUND = "matches", "differs", "not found"
PARTICLE = "one letter"  # a particle quoted alone ("and", "so"): never a whole stored word, not compared


@dataclass
class Piece:
    """One piece of quoted Quran in a text, and what the comparison found."""

    start: int
    end: int
    mark: str  # ORNATE, "round brackets", ..., NO_BRACKETS
    words: list[Word]
    status: str = NOT_FOUND
    place: Place | None = None  # the stored words it is, or is nearest to
    places: int = 0  # how many runs of stored words it matches exactly
    all_places: list[Place] = field(default_factory=list)
    steps: tuple[Step, ...] = ()
    cost: int = 0
    edge: bool = False  # an unbracketed stretch whose only difference is its first or last word
    divided_differently: bool = False
    reference: int | None = None  # the verse number a reference after it gives
    reference_agrees: bool | None = None
    one_letter_from: str = ""  # a short piece: the verse of the quote's own that holds a word one letter away
    after_and: bool = False  # it matches, but begins after the first letter (WAW) of a stored word (rule 8)

    @property
    def letters(self) -> str:
        return "".join(word.letters for word in self.words)


def _spans(text: str, opener: str, closer: str) -> list[tuple[int, int]]:
    """The inside of every pair of these brackets that holds no bracket of its own kind."""
    pattern = re.escape(opener) + "([^" + re.escape(opener + closer) + "]*)" + re.escape(closer)
    return [match.span(1) for match in re.finditer(pattern, text)]


def _reference_after(text: str, end: int) -> int | None:
    """The verse number of a reference that follows a piece (after its closing bracket), or None."""
    rest = text[end : end + 60]
    rest = rest.lstrip(ORNATE_CLOSE + ") ")
    match = _REFERENCE.match(rest)
    if not match:
        return None
    return _number(match.group(1))


_WESTERN = {0x0660 + n: str(n) for n in range(10)} | {0x06F0 + n: str(n) for n in range(10)}


def _number(digits: str) -> int:
    return int(unicodedata.normalize("NFKC", digits).translate(_WESTERN))


_NUMBER_AFTER = re.compile(rf"[\s){re.escape(ORNATE_CLOSE)}]*\(([{_DIGITS}]{{1,3}})\)")
_NUMBERED = re.compile(rf"\s*\(([{_DIGITS}]{{1,3}})\)")


def footnotes_after(text: str, end: int, footnotes: Sequence[str]) -> list[str]:
    """The edition's footnotes that a number in round brackets right after a piece points to.

    The printed editions set a footnote's number in round brackets after the
    word it is about, and a passage is stored with its footnotes. A page
    shows the number and never the footnote, yet the footnote is where an
    editor says that a manuscript has another word there, or what kind of
    reading a quoted one is. Returned as stored, in order; more than one when
    the passage runs over pages that each count their footnotes from one.
    """
    match = _NUMBER_AFTER.match(text, end)
    if not match:
        return []
    number = _number(match.group(1))
    return [
        note for note in footnotes
        if (numbered := _NUMBERED.match(note)) and _number(numbered.group(1)) == number
    ]


@dataclass(frozen=True)
class About:
    """What a quote is about, for choosing between verses that hold the same words."""

    spans: tuple[tuple[str, str], ...] = ()  # verse ranges, nearest first: the quote's own, then the night's

    def rank(self, stored: Stored, place: Place) -> int:
        for number, (from_key, to_key) in enumerate(self.spans):
            if stored.within(place, from_key, to_key):
                return number
        return len(self.spans)


def find_pieces(text: str, stored: Stored, about: About | None = None) -> list[Piece]:
    """Every piece of quoted Quran in a text, compared with the stored Quran."""
    text = text or ""
    about = about or About()
    pieces: list[Piece] = []
    covered: list[tuple[int, int]] = []

    # 1. Between ornate brackets: always a piece. An ellipsis parts it (rule 6).
    for start, end in _spans(text, ORNATE_OPEN, ORNATE_CLOSE):
        covered.append((start, end))
        at = start
        for gap in [*_ELLIPSIS.finditer(text, start, end), None]:
            stop = gap.start() if gap else end
            words = words_of(text, at, stop)
            if words:
                pieces.append(Piece(words[0].start, words[-1].end, ORNATE, words))
            at = gap.end() if gap else end
    for piece in pieces:
        if len(piece.letters) == 1:
            piece.status = PARTICLE
        else:
            _match(piece, stored)

    # 2. Between round brackets: a piece only when it matches, or nearly does, and is
    #    either written with vowel marks (two words or more) or four words long.
    for start, end in _spans(text, "(", ")"):
        if any(a < end and start < b for a, b in covered):
            continue
        words = words_of(text, start, end)
        if len(words) < (2 if written_with_marks(text, words) else ROUND_PLAIN_WORDS):
            continue
        piece = Piece(words[0].start, words[-1].end, ROUND, words)
        _match(piece, stored)
        if piece.status != MATCHED:
            near = stored.nearest(piece.letters, _about_places(stored, about))
            if near is None or near.cost > max(1, len(piece.letters) // 8) or len(piece.letters) < 8:
                continue
            piece.status, piece.place, piece.steps, piece.cost = DIFFERS, near.place, near.steps, near.cost
        pieces.append(piece)
        covered.append((start, end))

    # 3. Outside them: stretches of three or more whole stored words written with vowel
    #    marks, each followed outwards.
    free: list[list[Word]] = [[]]
    for word in words_of(text):
        if any(a <= word.start < b for a, b in covered):
            if free[-1]:
                free.append([])
        else:
            free[-1].append(word)
    for run in free:
        reached = 0  # the character after the last piece taken from this run
        for first, after, place in stored.stretches(run, LEAST_WORDS, LEAST_LETTERS):
            # A stretch that an earlier one already reached, by being followed across a
            # miswritten word, is the same quotation: it is not listed twice.
            if run[first].start < reached or not written_with_marks(text, run[first:after]):
                continue
            pieces.append(_followed(stored, run, first, after, place))
            reached = pieces[-1].end

    pieces.sort(key=lambda piece: piece.start)
    for piece in pieces:
        piece.reference = _reference_after(text, piece.end)
    _settle(pieces, stored, about)
    return pieces


def _match(piece: Piece, stored: Stored) -> None:
    piece.all_places = stored.find(piece.letters)
    piece.places = len(piece.all_places)
    if piece.all_places:
        piece.status = MATCHED


def _about_places(stored: Stored, about: About) -> list[Place]:
    """The verses a quote is about, when they are few enough to be searched one by one."""
    places: list[Place] = []
    for from_key, to_key in about.spans[:1]:
        first, last = stored.verse_place(from_key), stored.verse_place(to_key)
        if first and last and first.surah == last.surah and last.last - first.first <= 4000:
            places.append(Place(first.surah, first.first, last.last))
    return places


def _followed(stored: Stored, run: Sequence[Word], first: int, after: int, place: Place) -> Piece:
    """An unbracketed stretch, widened over neighbouring words that are one letter from the stored ones."""
    surah = stored.surahs[place.surah]
    low, high = place.first, place.last
    begin, end = first, after
    changed_inside = False
    edge_low = edge_high = False

    def stored_letters(index: int) -> str:
        word = surah.words[index]
        return surah.letters[word.start : word.end]

    # forwards
    trail = 0  # near-miss words taken at this end with no sound word after them yet
    while end < len(run) and high < len(surah.words):
        mine, theirs = run[end].letters, stored_letters(high)
        if mine == theirs and trail:
            trail = 0
            changed_inside = True
        elif mine != theirs and not trail and len(theirs) >= 3 and one_letter_apart(mine, theirs):
            trail = 1
        else:
            break
        end, high = end + 1, high + 1
    edge_high = bool(trail)
    # backwards
    trail = 0
    while begin > 0 and low > 0:
        mine, theirs = run[begin - 1].letters, stored_letters(low - 1)
        if mine == theirs and trail:
            trail = 0
            changed_inside = True
        elif mine != theirs and not trail and len(theirs) >= 3 and one_letter_apart(mine, theirs):
            trail = 1
        else:
            break
        begin, low = begin - 1, low - 1
    edge_low = bool(trail)

    words = list(run[begin:end])
    piece = Piece(words[0].start, words[-1].end, NO_BRACKETS, words)
    _match(piece, stored)
    if piece.status != MATCHED:
        wide = Place(place.surah, low, high)
        near = stored.nearest(piece.letters, [wide], everywhere=False)
        if near is not None:
            piece.status, piece.place, piece.steps, piece.cost = DIFFERS, near.place, near.steps, near.cost
            piece.edge = (edge_low or edge_high) and not changed_inside
    return piece


SHORT_PIECE = 24  # letters

#: A place this many stored words or fewer from a verse the same text quotes without doubt is "beside" it.
BESIDE = 80


def _settle(pieces: list[Piece], stored: Stored, about: About) -> None:
    """Choose each piece's verse, and lay the ones that do not match beside their nearest stored words."""
    # Verses that a piece of this text names without doubt: the words stand in one place only.
    sure = [piece.all_places[0] for piece in pieces if piece.places == 1]

    def distance(place: Place) -> int:
        return min((abs(place.first - other.first) for other in sure if other.surah == place.surah), default=10**9)

    def order(piece: Piece, place: Place) -> tuple[int, int, int, int]:
        # Among several places: the verse a reference after the piece names; then a place
        # beside a verse this text quotes without doubt; then the quote's own verses, then
        # its night's; then the nearest.
        first, last = (parse_key(key)[1] for key in stored.keys(place))
        named = piece.reference is not None and first <= piece.reference <= last
        return (0 if named else 1, 0 if distance(place) <= BESIDE else 1, about.rank(stored, place), distance(place))

    for piece in pieces:
        if piece.status == MATCHED:
            piece.place = min(piece.all_places, key=lambda place: order(piece, place))
            piece.divided_differently = not stored.same_division(piece.place, piece.words)
            if piece.reference is not None:
                piece.reference_agrees = order(piece, piece.place)[0] == 0
        elif piece.status == NOT_FOUND and piece.place is None:
            # A short piece cannot be searched for by its four-letter runs: it is laid beside
            # the verses the quote is about and the verses this text quotes without doubt.
            around = []
            if len(piece.letters) <= SHORT_PIECE:
                beside = sorted({_widened(stored, place) for place in sure}, key=lambda place: (place.surah, place.first))
                around = _about_places(stored, about) + beside[:12]
            near = stored.nearest(piece.letters, around)
            limit = max(1, len(piece.letters) // 3)
            if near is not None and near.cost <= limit:
                piece.status, piece.place, piece.steps, piece.cost = DIFFERS, near.place, near.steps, near.cost

    # Rule 8: a piece whose one difference is that it begins after the WAW that opens a
    # stored word (the "and" Arabic writes onto the next word) is the stored words.
    for piece in pieces:
        if piece.status != DIFFERS or piece.place is None or piece.cost != 1 or not piece.steps:
            continue
        first = piece.steps[0]
        surah = stored.surahs[piece.place.surah]
        if (
            first.kind == "missing"
            and surah.letters[first.stored] == WAW
            and first.stored == surah.words[piece.place.first].start
            and surah.words[piece.place.first].end - first.stored > 1
        ):
            piece.status, piece.after_and = MATCHED, True
            piece.all_places, piece.places, piece.edge = [piece.place], 1, False

    # A short piece that is a word of the Quran somewhere, but not in the verses this text
    # quotes at length, while one of those verses holds a word one letter away: worth a look.
    at_length = [other.all_places[0] for other in pieces if other.places == 1 and len(other.words) > 1]
    for piece in pieces:
        if piece.status != MATCHED or len(piece.words) != 1 or piece.mark != ORNATE or piece.after_and:
            continue
        mine = piece.letters
        if len(mine) < 3 or any(
            near.surah == place.surah and abs(near.first - place.first) <= BESIDE
            for place in piece.all_places for near in at_length
        ):
            continue
        for place in at_length:
            surah = stored.surahs[place.surah]
            for word in surah.words[max(place.first - 30, 0) : place.last + 30]:
                if one_letter_apart(mine, surah.letters[word.start : word.end]):
                    piece.one_letter_from = word.key
                    break
            if piece.one_letter_from:
                break


def _widened(stored: Stored, place: Place, by: int = 40) -> Place:
    surah = stored.surahs[place.surah]
    return Place(place.surah, max(place.first - by, 0), min(place.last + by, len(surah.words)))


def quoted(word: str) -> str:
    """A word between the angle marks the report sets round every word it copies."""
    return "\N{LEFT-POINTING DOUBLE ANGLE QUOTATION MARK}" + word + "\N{RIGHT-POINTING DOUBLE ANGLE QUOTATION MARK}"


def differences(piece: Piece, text: str, stored: Stored) -> list[str]:
    """What differs between a piece and its nearest stored words, letter by letter, in plain lines."""
    if piece.place is None or not piece.steps:
        return []
    surah = stored.surahs[piece.place.surah]
    letter_word: list[int] = []
    for number, word in enumerate(piece.words):
        letter_word += [number] * len(word.letters)
    letters = piece.letters

    def stored_word(offset: int) -> tuple[int, StoredWord]:
        index = bisect.bisect_right(surah.starts, offset) - 1
        return index, surah.words[index]

    def mine(number: int) -> str:
        word = piece.words[number]
        return f"word {number + 1} of the piece {quoted(text[word.start:word.end])}"

    def theirs(offset: int) -> str:
        _, word = stored_word(offset)
        place = offset - word.start + 1
        return f"letter {place} of {word.end - word.start} of the stored word {quoted(word.text)} ({word.key})"

    lines: list[str] = []
    last_stored: int | None = None
    for step in piece.steps:
        if step.kind == "same":
            last_stored = step.stored
        elif step.kind == "changed":
            lines.append(
                f"{mine(letter_word[step.piece])} has {letter_name(letters[step.piece])} "
                f"where the stored text has {letter_name(surah.letters[step.stored])}, {theirs(step.stored)}"
            )
            last_stored = step.stored
        elif step.kind == "missing":
            lines.append(
                f"the piece lacks {letter_name(surah.letters[step.stored])}, {theirs(step.stored)}"
            )
            last_stored = step.stored
        else:  # added
            where = f" (after {theirs(last_stored)})" if last_stored is not None else " (before the first stored letter)"
            lines.append(
                f"{mine(letter_word[step.piece])} has {letter_name(letters[step.piece])} "
                f"that the stored text does not have{where}"
            )
    return lines


# --------------------------------------------------------------------------
# The Arabic inside a translation


@dataclass
class Retyped:
    """A piece of Arabic in a translation that is not, mark for mark, a run of words of the quote's Arabic."""

    language: str
    text: str  # as the translation has it
    why: str


def _runs(text: str, start: int = 0, end: int | None = None) -> list[list[Word]]:
    """Words grouped into stretches with nothing but spaces and skipped marks between them."""
    runs: list[list[Word]] = []
    for word in words_of(text, start, end):
        gap = text[runs[-1][-1].end : word.start] if runs else "x"
        if runs and all(char.isspace() or is_skipped(char) for char in gap):
            runs[-1].append(word)
        else:
            runs.append([word])
    return runs


def translation_stretches(translation: str, language: str) -> list[list[Word]]:
    """The stretches of a translation that are Arabic kept from the quote.

    English: every stretch of Arabic script. Urdu (written in the same
    script): what stands between ornate brackets, and outside them every
    stretch of words written with two vowel marks or more.
    """
    translation = translation or ""
    if language != "ur":
        return _runs(translation)
    inside = _spans(translation, ORNATE_OPEN, ORNATE_CLOSE)
    found: list[list[Word]] = []
    for start, end in inside:
        found += _runs(translation, start, end)
    for run in _runs(translation):
        current: list[Word] = []
        for word in run:
            bracketed = any(a <= word.start < b for a, b in inside)
            if not bracketed and vowel_marks(translation[word.start : word.end]) >= 2:
                current.append(word)
            elif current:
                found.append(current)
                current = []
        if current:
            found.append(current)
    return found


def retyped_in(translation: str, language: str, arabic: str, stored: Stored | None = None) -> list[Retyped]:
    """Every stretch of kept Arabic in a translation that is not a run of words of the quote's Arabic."""
    translation = translation or ""
    source = words_of(arabic or "")
    exact = [arabic[word.start : word.end] for word in source]
    bare = [word.letters for word in source]
    found: list[Retyped] = []

    def stands(wanted: list[str], have: list[str]) -> bool:
        size = len(wanted)
        return any(have[at : at + size] == wanted for at in range(len(have) - size + 1))

    for run in translation_stretches(translation, language):
        shown = translation[run[0].start : run[-1].end]
        if stands([translation[word.start : word.end] for word in run], exact):
            continue
        letters = [word.letters for word in run]
        if stands(letters, bare):
            found.append(Retyped(language, shown, "its letters are the quote's, but its marks are not the quote's own"))
            continue
        joined = "".join(letters)
        whole = Stored({"1:1": arabic or ""})
        near = whole.nearest(joined, [Place(1, 0, len(whole.surahs[1].words))], everywhere=False) if source else None
        if near is not None and near.cost <= max(1, len(joined) // 4):
            piece = Piece(run[0].start, run[-1].end, "", run, DIFFERS, near.place, steps=near.steps, cost=near.cost)
            said = "; ".join(differences(piece, translation, whole)) or "the words are divided differently"
            said = said.replace("the stored text", "the quote's Arabic").replace("the stored word", "the quote's word").replace(" (1:1)", "")
            found.append(Retyped(language, shown, f"it differs from the quote's Arabic: {said}"))
            continue
        where = stored.find(joined) if stored is not None else []
        if where:
            found.append(Retyped(
                language, shown,
                f"it is not in the quote's Arabic; the same letters stand in the stored Quran at {stored.label(where[0])}",
            ))
        else:
            found.append(Retyped(language, shown, "it is not in the quote's Arabic"))
    return found


# --------------------------------------------------------------------------
# The quotes of the bundles


@dataclass
class Quote:
    """One quote a page could show, with everything this script says about it."""

    id: str
    kind: str  # "deeper", "lesson", "word" or "occasion"
    from_key: str  # the range of its bundle
    to_key: str
    night: int | None
    about: tuple[str, str]  # the verse, or the theme's verses, it is shown under
    book: str
    pages: str
    arabic: str  # the chosen sentences as the page shows them
    translations: dict[str, str] = field(default_factory=dict)
    needs_approval: bool = False
    approved: bool = False
    hidden: bool = False
    hidden_in: list[str] = field(default_factory=list)  # languages whose own line ("ar:<id>") hides it there alone
    pieces: list[Piece] = field(default_factory=list)
    retyped: list[Retyped] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    passage: str = ""  # the whole stored passage the sentences are cut from
    footnotes: tuple[str, ...] = ()  # the edition's footnotes stored with that passage; a page does not show them
    passage_pieces: list[Piece] = field(default_factory=list)  # read only when the quote itself names no verse of its night
    stretches: dict[str, int] = field(default_factory=dict)  # per language: stretches of Arabic checked in the translation
    rest: str = ""  # with --read-on: the passage and its neighbours
    rest_pieces: list[Piece] = field(default_factory=list)


def shown_text(whole: str, begin: int = 0, stop: int | None = None) -> str:
    """A stretch of a stored passage as a page shows it: the edition's footnote references hidden."""
    stop = len(whole) if stop is None else stop
    try:
        from app.viewmodel import edition_pieces

        shown = "".join(text for text, _ in edition_pieces(whole, begin, stop)).strip()
    except Exception:  # noqa: BLE001 - the stored words are still worth checking
        shown = ""
    return shown or whole[begin:stop].strip()


def shown_arabic(sentences: list[str], numbers: list[int]) -> str:
    """The chosen sentences as a page shows them."""
    first, last = numbers[0], numbers[-1]
    begin = sum(len(sentence) for sentence in sentences[: first - 1])
    stop = begin + sum(len(sentence) for sentence in sentences[first - 1 : last])
    return shown_text("".join(sentences), begin, stop)


def pages_label(pages) -> str:
    """ "vol. 10, p. 319" from a passage's stored pages."""
    parts = []
    for page in pages or []:
        if not isinstance(page, dict):
            continue
        volume, number = page.get("vol"), page.get("page")
        parts.append((f"vol. {volume}, " if volume else "") + f"p. {number}")
    return "; ".join(parts) or "(no page stored)"


def _about_of(kind: str, quote: dict, content: dict) -> tuple[str, str]:
    if kind == "deeper":
        for theme in content.get("themes") or []:
            if any(item is quote for item in theme.get("deeper") or []):
                return str(theme.get("from_key")), str(theme.get("to_key"))
    key = str(quote.get("verse_key") or "")
    return key, key


def read_quotes(directory: Path | None, read_on: bool = False) -> tuple[list[Quote], list[str]]:
    """Every quote of every bundle in a folder, English and Urdu joined by id. Compares nothing yet."""
    from app import hidden, nights
    from app.approvals import approved_ids
    from app.pipeline import bundles, checks

    number_of = {(night.from_key, night.to_key): night.number for night in nights.compute_nights("juz", {}, {})}
    approved = approved_ids()
    quotes: dict[tuple[str, str, str], Quote] = {}
    problems: list[str] = []
    for path, bundle in bundles.read_bundles(directory):
        try:
            raw = bundle["primer"]
            content = raw["content"]
            from_key, to_key, language = raw["from_key"], raw["to_key"], raw["language"]
            passages = {passage["passage_id"]: passage for passage in bundle.get("passages") or []}
        except (KeyError, TypeError):
            problems.append(f"{path.name}: could not be read as a bundle")
            continue
        for kind, raw_quote, _ in checks.iter_quotes(content):
            quote_id = str(raw_quote.get("id"))
            passage = passages.get(raw_quote.get("passage_id"))
            numbers = raw_quote.get("sentences")
            if passage is None or not isinstance(numbers, list) or not numbers:
                problems.append(f"{path.name}: quote {quote_id} has no stored passage or no sentences")
                continue
            sentences = list(passage.get("sentences") or [])
            if min(numbers) < 1 or max(numbers) > len(sentences):
                problems.append(f"{path.name}: quote {quote_id} names a sentence its passage does not have")
                continue
            arabic = shown_arabic(sentences, numbers)
            quote = quotes.get((from_key, to_key, quote_id))
            if quote is None:
                quote = Quote(
                    id=quote_id, kind=kind, from_key=from_key, to_key=to_key,
                    night=number_of.get((from_key, to_key)), about=_about_of(kind, raw_quote, content),
                    book=str(passage.get("book_title") or passage.get("title_en") or "(no book stored)"),
                    pages=pages_label(passage.get("pages")), arabic=arabic,
                    needs_approval=kind in ("word", "occasion"), approved=quote_id in approved,
                    hidden=hidden.is_hidden(quote_id), passage="".join(sentences),
                    footnotes=tuple(note for note in passage.get("footnotes") or [] if isinstance(note, str)),
                )
                if read_on:
                    around = passage.get("neighbours") or {}
                    texts = [str(item.get("text") or "") for item in around.get("before") or []]
                    texts.append("".join(sentences))
                    texts += [str(item.get("text") or "") for item in around.get("after") or []]
                    quote.rest = "\n\n".join(shown_text(text) for text in texts)
                quotes[(from_key, to_key, quote_id)] = quote
            elif quote.arabic != arabic:
                quote.notes.append(f"the {language} bundle chooses other sentences, or another passage, than the first one read")
            if not quote.hidden and language not in quote.hidden_in:
                with hidden.scoped(language):  # a line such as "ar:<id>" hides it on that language's pages alone
                    if hidden.is_hidden(quote_id):
                        quote.hidden_in.append(language)
            if raw_quote.get("quote_translation"):  # an Arabic primer carries none: the book's own words are shown
                quote.translations[language] = str(raw_quote["quote_translation"])
    ordered = sorted(
        quotes.values(),
        key=lambda quote: (parse_key(quote.from_key), parse_key(quote.to_key), _KIND_ORDER.get(quote.kind, 9), quote.id),
    )
    return ordered, problems


_KIND_ORDER = {"lesson": 0, "deeper": 1, "occasion": 2, "word": 3}
_KIND_NAMES = {
    "lesson": "the lesson", "deeper": "a quote \"From the scholars\"",
    "occasion": "an occasion report", "word": "the word's dictionary quote",
}


def check_quote(quote: Quote, stored: Stored) -> None:
    """Find and compare the pieces of one quote, in its Arabic and in its translations."""
    spans = tuple(span for span in (quote.about, (quote.from_key, quote.to_key)) if all(span))
    about = About(spans)
    quote.pieces = find_pieces(quote.arabic, stored, about)
    for language, translation in sorted(quote.translations.items()):
        quote.stretches[language] = len(translation_stretches(translation, language))
        quote.retyped += retyped_in(translation, language, quote.arabic, stored)
    if quote.passage and not any(tonight(quote, stored, piece) for piece in quote.pieces):
        quote.passage_pieces = find_pieces(quote.passage, stored, about)
    if quote.rest:
        seen = {piece.letters for piece in quote.pieces}
        quote.rest_pieces = [
            piece for piece in find_pieces(quote.rest, stored, about)
            if piece.status in (DIFFERS, NOT_FOUND) and piece.letters not in seen
        ]


def tonight(quote: Quote, stored: Stored, piece: Piece) -> bool:
    """Whether the verse chosen for a piece (its own, or the nearest) lies in the quote's own night."""
    return piece.place is not None and stored.within(piece.place, quote.from_key, quote.to_key)


def keys_of(pieces: Sequence[Piece], stored: Stored) -> list[str]:
    """The verses some pieces were found in, in order, each once."""
    labels: list[str] = []
    for piece in pieces:
        if piece.place is not None:
            label = stored.label(piece.place)
            if piece.status == MATCHED and piece.places > 1:
                label += f" (the same words stand in {piece.places - 1} other place{'s' if piece.places > 2 else ''})"
            if label not in labels:
                labels.append(label)
    return labels


def inner_marks(text: str, piece: Piece) -> list[str]:
    """What a matching piece still shows inside it that is neither a letter, a mark nor a space."""
    inside = text[piece.start : piece.end]
    found = []
    for match in re.finditer(r"[^\s]+", inside):
        token = "".join(char for char in match.group(0) if not (is_letter(char) or is_skipped(char)))
        token = token.strip("\N{ARABIC COMMA},.:;!?\N{ARABIC SEMICOLON}\N{ARABIC QUESTION MARK}")
        if token:
            found.append(token)
    return found


# --------------------------------------------------------------------------
# The report


def night_label(quote: Quote) -> str:
    night = f"night {quote.night}" if quote.night else "a range outside the one-juz plan"
    return f"{night} ({quote.from_key} to {quote.to_key})"


def quote_label(quote: Quote) -> str:
    state = []
    if quote.needs_approval:
        state.append("approved, so shown" if quote.approved else "not approved yet, so not shown")
    if quote.hidden:
        state.append("hidden by data/hidden.txt")
    elif quote.hidden_in:
        names = ", ".join(_LANGUAGES.get(language, language) for language in quote.hidden_in)
        state.append(f"hidden by data/hidden.txt in {names} only")
    about = quote.about[0] if quote.about[0] == quote.about[1] else f"{quote.about[0]} to {quote.about[1]}"
    return (
        f"{quote.id}: {_KIND_NAMES.get(quote.kind, quote.kind)} on {about}, {night_label(quote)}; "
        f"{quote.book}, {quote.pages}" + (f" [{'; '.join(state)}]" if state else "")
    )


def piece_lines(quote: Quote, text: str, piece: Piece, stored: Stored) -> list[str]:
    lines = [f"  the piece as the book has it ({piece.mark}): {text[piece.start:piece.end]}"]
    if piece.place is None:
        lines.append("  no stored verse is near it")
        return lines
    lines.append(f"  the nearest stored words, {stored.label(piece.place)}: {stored.text(piece.place)}")
    lines.append(f"  what differs ({piece.cost} letter{'s' if piece.cost != 1 else ''}):")
    lines += [f"    - {line}" for line in differences(piece, text, stored)]
    if not tonight(quote, stored, piece):
        lines.append("  (that verse is not in this night's range)")
    if text is quote.arabic:
        for note in footnotes_after(text, piece.end, quote.footnotes):
            lines.append(
                "  a number in round brackets follows the piece; the edition's footnote of that number, "
                f"stored with the passage and not shown on a page: {note}"
            )
    return lines


def report(quotes: list[Quote], stored: Stored, problems: list[str], *, show_all: bool, context: bool, read_on: bool) -> list[str]:
    out: list[str] = []
    say = out.append
    bundles_read = len({(quote.from_key, quote.to_key, language) for quote in quotes for language in quote.translations})
    say("Quran quoted inside the book quotes the app shows, compared with the stored Quran.")
    say("Nothing is changed: no file, no database, no outside service. This is a report, not a gate.")
    say(
        f"The stored Quran: {stored.verses} verses, {stored.with_marks} of them written with marks. "
        "The comparison is by letters: VOWEL MARKS ARE NOT CHECKED."
    )
    say(f"Read: {len(quotes)} quote(s) from {bundles_read} bundle(s).")
    for problem in problems:
        say(f"NOT READ: {problem}")
    say("")

    differing = [(q, p) for q in quotes for p in q.pieces if p.status == DIFFERS and not p.edge]
    edges = [(q, p) for q in quotes for p in q.pieces if p.status == DIFFERS and p.edge]
    lost = [(q, p) for q in quotes for p in q.pieces if p.status == NOT_FOUND]

    say(f"== 1. Pieces that differ from the stored Quran: {len(differing)} ==")
    say("Each is a miswriting, a reading the book names, or a spelling: a person reads the passage and decides.")
    for quote, piece in differing:
        say("")
        say(quote_label(quote))
        out.extend(piece_lines(quote, quote.arabic, piece, stored))
    say("")

    say(f"== 2. Between Quran brackets, but no stored verse is near: {len(lost)} ==")
    for quote, piece in lost:
        say("")
        say(quote_label(quote))
        out.extend(piece_lines(quote, quote.arabic, piece, stored))
    say("")

    say(f"== 3. At the edge of a quotation that has no brackets: {len(edges)} ==")
    say("The word before or after a stretch of stored words is one letter from the stored next word.")
    say("It may be a miswritten word of the verse, or simply the author's own next word.")
    for quote, piece in edges:
        say("")
        say(quote_label(quote))
        out.extend(piece_lines(quote, quote.arabic, piece, stored))
    say("")

    retyped = [(q, r) for q in quotes for r in q.retyped]
    say(f"== 4. Arabic in a translation that is not copied from its own quote: {len(retyped)} ==")
    say("The translation keeps Quran words in Arabic; each must be a run of the quote's own words, mark for mark.")
    for quote, item in retyped:
        say("")
        say(quote_label(quote))
        say(f"  in the {_LANGUAGES.get(item.language, item.language)} translation: {item.text}")
        say(f"  {item.why}")
    say("")

    say("== 5. Summary by night ==")
    say("night  range                quotes  with Quran  pieces  match  differ  not found  at edge  retyped")
    groups: dict[tuple, list[Quote]] = defaultdict(list)
    for quote in quotes:
        groups[(parse_key(quote.from_key), parse_key(quote.to_key))].append(quote)
    totals = Counter()
    for _, group in sorted(groups.items()):
        first = group[0]
        row = Counter()
        for quote in group:
            row["quotes"] += 1
            row["with"] += 1 if quote.pieces else 0
            row["pieces"] += len(quote.pieces)
            row["match"] += sum(1 for p in quote.pieces if p.status == MATCHED)
            row["differ"] += sum(1 for p in quote.pieces if p.status == DIFFERS and not p.edge)
            row["lost"] += sum(1 for p in quote.pieces if p.status == NOT_FOUND)
            row["edge"] += sum(1 for p in quote.pieces if p.status == DIFFERS and p.edge)
            row["retyped"] += len(quote.retyped)
        totals.update(row)
        say(
            f"{str(first.night or '-'):>5}  {first.from_key + ' to ' + first.to_key:<19}  {row['quotes']:>6}  {row['with']:>10}  "
            f"{row['pieces']:>6}  {row['match']:>5}  {row['differ']:>6}  {row['lost']:>9}  {row['edge']:>7}  {row['retyped']:>7}"
        )
    say(
        f"{'all':>5}  {'':<19}  {totals['quotes']:>6}  {totals['with']:>10}  {totals['pieces']:>6}  {totals['match']:>5}  "
        f"{totals['differ']:>6}  {totals['lost']:>9}  {totals['edge']:>7}  {totals['retyped']:>7}"
    )
    say("")

    # -- notes, none of them a fault -------------------------------------------
    def on(quote: Quote) -> str:
        about = quote.about[0] if quote.about[0] == quote.about[1] else f"{quote.about[0]} to {quote.about[1]}"
        return f"{quote.id} (night {quote.night or '-'}, {quote.kind} on {about})"

    def by_night(some: list[Quote]) -> str:
        counts = Counter(quote.night or 0 for quote in some)
        return ", ".join(f"night {night or '-'}: {count}" for night, count in sorted(counts.items())) or "none"

    elsewhere = [q for q in quotes if q.pieces and not any(tonight(q, stored, p) for p in q.pieces)]
    short_only = [
        q for q in quotes
        if q.pieces and q not in elsewhere
        and any(len(p.words) >= LEAST_WORDS for p in q.pieces)
        and not any(tonight(q, stored, p) for p in q.pieces if len(p.words) >= LEAST_WORDS)
    ]
    silent = [q for q in quotes if not q.pieces]
    silent_elsewhere = [q for q in silent if q.passage_pieces and not any(tonight(q, stored, p) for p in q.passage_pieces)]
    say("== 6. Notes (not faults) ==")
    say("")
    say(f"6a. Quotes none of whose pieces is from their own night's range: {len(elsewhere)} of {len(quotes) - len(silent)} that quote the Quran")
    say("    Such a quote explains, in its shown sentences, a verse of another night.")
    say(f"    By night: {by_night(elsewhere)}")
    for quote in elsewhere:
        say(f"  {on(quote)}: it quotes {', '.join(keys_of(quote.pieces, stored))}")
        if quote.passage_pieces:
            ours = [p for p in quote.passage_pieces if tonight(quote, stored, p)]
            say(
                "      the whole passage it is cut from "
                + (f"does quote this night: {', '.join(keys_of(ours, stored)[:6])}" if ours else "quotes nothing of this night either")
            )
    say("")
    say(f"6b. Quotes whose pieces of three words or more are all from another night, "
        f"while a shorter piece could be this night's: {len(short_only)}")
    say("    (One or two words stand in many verses; when one of them is in the night's range it is counted as the night's.)")
    for quote in short_only:
        say(f"  {on(quote)}: it quotes {', '.join(keys_of(quote.pieces, stored))}")
    say("")
    say(f"6c. Quotes in whose shown sentences no quoted Quran was found: {len(silent)}")
    say(f"    Of these, {len(silent_elsewhere)} are cut from a passage that quotes the Quran, but nothing of their night:")
    say(f"    By night: {by_night(silent_elsewhere)}")
    for quote in silent_elsewhere:
        say(f"  {on(quote)}: the passage quotes {', '.join(keys_of(quote.passage_pieces, stored)[:8])}")
    rest = [q for q in silent if q not in silent_elsewhere]
    say(f"    The other {len(rest)}: " + (", ".join(q.id for q in rest) or "none"))
    say("")
    divided = [(q, p) for q in quotes for p in q.pieces if p.status == MATCHED and p.divided_differently]
    say(f"6d. Pieces that match letter for letter but divide their words differently (rule 4): {len(divided)}")
    for quote, piece in divided:
        say(f"  {quote.id} (night {quote.night or '-'}), {stored.label(piece.place)}: "
            f"the book: {quote.arabic[piece.start:piece.end]} | stored: {stored.text(piece.place)}")
    say("")
    after = [(q, p) for q in quotes for p in q.pieces if p.after_and]
    say(f"6e. Pieces that match, but begin after the WAW (\"and\") that opens the stored word (rule 8): {len(after)}")
    for quote, piece in after:
        say(f"  {quote.id} (night {quote.night or '-'}), {stored.label(piece.place)}: "
            f"the book: {quote.arabic[piece.start:piece.end]} | stored: {stored.text(piece.place)}")
    say("")
    marked = [(q, p, inner_marks(q.arabic, p)) for q in quotes for p in q.pieces if p.status == MATCHED]
    marked = [item for item in marked if item[2]]
    say(f"6f. Pieces that match but show an edition's mark inside the quotation on the page (rule 5): {len(marked)}")
    for quote, piece, marks in marked:
        say(f"  {quote.id} (night {quote.night or '-'}), {stored.label(piece.place)}: {' '.join(marks)}")
    say("")
    refs = [(q, p) for q in quotes for p in q.pieces if p.reference is not None and p.reference_agrees is False]
    say(f"6g. Pieces followed by a reference whose verse number holds no such words: {len(refs)}")
    for quote, piece in refs:
        say(f"  {quote.id} (night {quote.night or '-'}): the book's reference says verse {piece.reference}; "
            f"the words stand at {stored.label(piece.place)}")
    say("")
    close = [(q, p) for q in quotes for p in q.pieces if p.one_letter_from]
    say(f"6h. Single words in Quran brackets that are a word of the stored Quran, but not near the verses "
        f"their quote quotes at length, while a word there is one letter away: {len(close)}")
    for quote, piece in close:
        say(f"  {quote.id} (night {quote.night or '-'}): {quote.arabic[piece.start:piece.end]} | "
            f"as written it stands at {stored.label(piece.place)}; one letter from a word of {piece.one_letter_from}")
    say("")
    checked = Counter()
    for quote in quotes:
        checked.update(quote.stretches)
    say("6i. Stretches of Arabic checked inside the translations: "
        + ", ".join(f"{_LANGUAGES.get(language, language)} {count}" for language, count in sorted(checked.items())))
    for quote in quotes:
        for note in quote.notes:
            say(f"6j. {quote.id}: {note}")

    if read_on:
        say("")
        groups: dict[tuple[str, str], list[tuple[Quote, Piece]]] = {}
        for quote in quotes:
            for piece in quote.rest_pieces:
                where = stored.label(piece.place) if piece.place else ""
                groups.setdefault((quote.rest[piece.start : piece.end], where), []).append((quote, piece))
        say(f"== 7. \"Read on in Arabic\": the whole passage of each quote and its neighbours: "
            f"{len(groups)} different piece(s) that do not match ==")
        say("These sentences are not on a card; the page shows them when a reader opens \"Read on in Arabic\".")
        say("Nobody has sorted these: the rules above were chosen for the cards, and many of these are the")
        say("Quran's own older spelling of a word that the stored text spells the modern way.")
        for members in groups.values():
            quote, piece = members[0]
            ids = sorted({f"{member.id} (night {member.night or '-'})" for member, _ in members})
            say("")
            say(f"under {', '.join(ids)}; {quote.book}")
            say(f"  ({'at the edge of an unbracketed stretch; ' if piece.edge else ''}{piece.status})")
            out.extend(piece_lines(quote, quote.rest, piece, stored))

    if show_all:
        say("")
        say("== Every piece ==")
        for quote in quotes:
            say("")
            say(quote_label(quote))
            if not quote.pieces:
                say("  (no quoted Quran found)")
            for piece in quote.pieces:
                where = stored.label(piece.place) if piece.place else "?"
                more = f", and {piece.places - 1} other place(s)" if piece.places > 1 else ""
                flags = "".join([
                    "; divided differently" if piece.divided_differently else "",
                    "; not this night's" if not tonight(quote, stored, piece) else "",
                    "; at the edge" if piece.edge else "",
                ])
                say(f"  [{piece.status}] {where}{more} ({piece.mark}{flags}): {quote.arabic[piece.start:piece.end]}")

    if context:
        say("")
        say("== The quotes that hold a difference, whole ==")
        for quote in quotes:
            if not (quote.retyped or any(p.status != MATCHED for p in quote.pieces)):
                continue
            say("")
            say(quote_label(quote))
            say(f"  Arabic as shown: {quote.arabic}")
            for language, translation in sorted(quote.translations.items()):
                say(f"  {_LANGUAGES.get(language, language)}: {translation}")
    return out


_LANGUAGES = {"en": "English", "ur": "Urdu", "ar": "Arabic"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Compare the Quran quoted inside every shown book quote with the stored Quran. Changes nothing."
    )
    parser.add_argument("--primers", type=Path, default=None, help="the folder of bundles to read (default: data/primers/)")
    parser.add_argument("--all", action="store_true", help="also list every piece, matching or not, with its verse")
    parser.add_argument("--context", action="store_true", help="also print, whole, each quote that holds a difference")
    parser.add_argument("--read-on", action="store_true",
                        help="also read the rest of each passage and its neighbours (what \"Read on in Arabic\" shows)")
    args = parser.parse_args(argv)

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    try:
        stored = read_stored()
        if not stored.verses:
            print("It cannot run: no stored Quran text was read from data/qul/.", file=sys.stderr)
            return 2
        quotes, problems = read_quotes(args.primers, read_on=args.read_on)
    except Exception as exc:  # noqa: BLE001 - "cannot run" is the one failure this script has
        print(f"It cannot run: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    if not quotes and not problems:
        print(f"It cannot run: no bundle with a quote was found in {args.primers or 'data/primers/'}.", file=sys.stderr)
        return 2
    for quote in quotes:
        check_quote(quote, stored)
    print("\n".join(report(quotes, stored, problems, show_all=args.all, context=args.context, read_on=args.read_on)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
