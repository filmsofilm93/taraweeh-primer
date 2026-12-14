"""Everything a page needs for one night, ready to render.

The reader's cards, the large-print sheet and the imam's prep sheet all draw
from here. ``build_night`` takes a mosque, its schedule and a night number and
returns one plain object: the night's range and progress, the moon and ring,
the primer's own strings, and every verse and book quote resolved to its
stored text.

Rules from the build brief that live here:

- A stored primer holds verse keys and sentence numbers, never Arabic. Quran
  text comes from the ``verse`` table, book text from the ``passage`` table,
  and a quote is cut out by ``quotes.slice_quote``, with an ellipsis at each
  end where the passage continues.
- A translation beside a verse is the named, published translation exactly as
  stored; its footnotes are split off, never reworded.
- Lead-in lines ("[Author] writes in [Book]:") and citations are built by
  code from the passage's own citation fields.
- The dictionary quote and every occasion report stay hidden until approved
  (data/approved.txt); occasions also need the mosque's switch.
- Anything missing is left out quietly: no primer, no lesson, a passage or
  verse row that is not stored, a verse without words or audio, a surah
  without details. Nothing here raises because data is thin.
- Quran words that a quote's translation keeps in Arabic are marked as
  Arabic (``mark_arabic``), so a page can give them ``lang``, ``dir`` and
  ``translate="no"`` like every other piece of Quran text.
- The large-print sheet is one sheet, two sides at most. ``plan_print``
  estimates its length and says what to leave out when a night is too long.
- The in-depth summary and the quiz are optional parts of a primer. Each is
  shown whole or not at all: a part that is not exactly the agreed shape is
  left out. A quiz question is asked only when the verses behind its answer
  can be shown with the named translation, copied from the stored text.
- A quiz question whose id is in data/hidden.txt is never shown, and neither
  the count on the last card nor the quiz's key knows of it. When hiding
  leaves fewer than three questions, the night has no quiz (``app/hidden.py``).
  A paragraph of the in-depth summary whose id is listed there is not shown,
  a section left with no paragraph goes with it, and the parts are numbered
  from what is shown; when too little is left, or the summary's range is
  listed itself, the summary is not offered at all.
- The same list can name a night's lesson, one quote "From the scholars" and
  one verse's place on the du'a list (``app/hidden.py`` says how). Each is
  taken out before anything is built from it, so no card, sheet, count,
  "Read on in Arabic" link or audio line ever knows of it. A dictionary
  quote or an occasion report named there stays hidden even when approved.
- It can also name one sentence of the short summary and one theme's gist,
  by ids built from the words in the page's own language. A listed
  sentence is left out of its paragraph and a listed gist leaves its theme
  without a gist line, before the cards, the large-print sheet's plan or
  the prep sheet see them. A summary no line names is the stored
  paragraphs, untouched. The word of the night's one line is named the
  same way, and a listed line leaves the word, its meaning and its verse
  without it.
- Every one of these decisions is made in the page's language
  (``hidden.scoped``): a line that begins "ar:" (or "en:", "ur:") hides its
  id on that language's pages only.
- The du'a stage stores verse keys. Verses of that list that follow one
  another in one surah (ayah n, n+1, ...) are shown as one du'a: one entry
  with one reference for the span, each verse still on its own with its
  own stored translation. The heading's count, "and N more" and the limit
  of seven all count entries (``DuaEntry``, ``dua_runs``).

- An Arabic page (``BOOK_LANGUAGE``) shows each verse alone on its panel
  when the language's translation in data/sources.json has id 0 or none:
  no translation line, no translation name, no footnotes. A book quote on
  it is the quote's own Arabic sentences, cut from the stored passage by
  sentence number, with no translation (an Arabic primer stores none). A
  quiz question there needs only its verses' Arabic, which is the answer's
  evidence on such a page. Surahs, books and authors are named in Arabic,
  as on an Urdu page (``ARABIC_NAMES``).

There is no request handling in this module.
"""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import approvals, generation, hidden, last_ten, moon, quran_inline, quotes
from . import schedule as schedule_rules
from .i18n import pick_language, t, text_dir
from .models import Chapter, Mosque, Passage, Primer, Verse, VerseTranslation
from .nights import Night
from .quran_meta import QUARTER_COUNT, QUARTERS_PER_JUZ, QuranMeta, get_meta
from .schedule import Schedule
from .sources import get_sources
from .translations import split_footnotes
from .versions import SOURCE_LANGUAGE

# The states a night's page can be in.
BEFORE = "before"  # taraweeh has not started at this mosque
TONIGHT = "tonight"  # tonight's primer, ready to read
PAST = "past"  # another night's primer, ready to read: an earlier night, or on the demo a later one
COMPLETE = "complete"  # the khatm is done; there is no tonight
PREPARING = "preparing"  # the primer is queued or being generated
FAILED = "failed"  # the primer failed, or there is none

MAX_DUAS_SHOWN = 7  # then "and N more"
MAX_THEME_QUOTES = 2  # "up to two quotes" under each theme
NEIGHBOURS_SHOWN = 2  # passages each side in "Read on in Arabic"...
NEIGHBOURS_MAX = 5  # ...and how far the "more" button goes
JUZ_COUNT = QUARTER_COUNT // QUARTERS_PER_JUZ
QUIZ_OPTIONS = 3  # "exactly three, all different"
QUIZ_MAX_VERSES = 3  # an answer's verse, "or a run of at most three verses"
READING_WORDS_A_MINUTE = 200

#: The language the books are written in. A page in it shows a book quote as
#: the book's own sentences, with no translation of them.
BOOK_LANGUAGE = "ar"
#: Pages in these languages name a surah, a book and its author in Arabic.
ARABIC_NAMES = ("ur", "ar")


# -- The shapes a template receives ------------------------------------------


@dataclass(frozen=True)
class VerseRef:
    """A verse key with its surah's name, when the surah's details are stored."""

    key: str
    chapter: int
    number: int
    surah_name: str = ""  # transliterated on English pages, Arabic on Urdu pages
    surah_name_lang: str = "en"  # the language of ``surah_name``: "en" or "ar"

    @property
    def label(self) -> str:
        return f"{self.surah_name} {self.key}" if self.surah_name else self.key


@dataclass(frozen=True)
class RangeView:
    start: VerseRef
    end: VerseRef
    verse_count: int

    @property
    def keys(self) -> tuple[str, str]:
        return self.start.key, self.end.key


@dataclass(frozen=True)
class Progress:
    """Where the night sits in the khatm."""

    juz_first: int
    juz_last: int
    quarters_before: float  # recited before this night
    quarters_after: float  # recited once this night is done
    percent: int  # of the Quran, once this night is done
    #: "Juz 8 of 30" when the night is exactly that juz (or "Juz 8–9 of 30",
    #: exactly those); "In juz 8 of 30" when it is only part of what it names.
    label: str
    whole_juz: bool = True  # the night starts on a juz's first verse and ends on a juz's last


@dataclass(frozen=True)
class TranslationView:
    """A stored translation, split at its footnotes. Nothing is reworded."""

    name: str
    language: str
    #: ("text", "...") and ("note", 1) in reading order
    parts: tuple[tuple[str, str | int], ...]
    footnotes: tuple[str, ...]
    plain: str


@dataclass(frozen=True)
class Citation:
    book: str
    author: str
    pages: str  # "vol. 2, pp. 429–430", or ""
    line: str  # the whole citation, ready to print
    qaf_url: str  # the passage on Qaf, or ""
    print_url: str  # the printed page, or ""
    #: the same line as (text, language) pieces: "ar" or "en" for a name kept in
    #: that language, "" for the page's own words. A page marks each piece.
    line_parts: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Sentence:
    text: str  # as shown: the stored sentence without the edition's marks
    quoted: bool
    #: the same text as (text, is_heading) pieces, see ``edition_pieces``
    parts: tuple[tuple[str, bool], ...] = ()


@dataclass(frozen=True)
class Neighbour:
    text: str  # as shown: the stored passage without the edition's marks
    extra: bool  # beyond the nearest two: shown by the "more" button
    parts: tuple[tuple[str, bool], ...] = ()


@dataclass(frozen=True)
class ReadOn:
    """A quoted passage with the passages around it, in Arabic.

    The author's words are untouched; the printed edition's footnote marks
    are not shown and its heading lines are marked as headings
    (``edition_pieces``).
    """

    before: tuple[Neighbour, ...]
    sentences: tuple[Sentence, ...]
    after: tuple[Neighbour, ...]

    @property
    def has_more(self) -> bool:
        return any(n.extra for n in self.before + self.after)


@dataclass(frozen=True)
class QuoteView:
    """A book quote: the Arabic copied by code, the app's translation, the citation."""

    id: str  # the primer's quote id (what the approval list refers to)
    dom_id: str  # safe to use in an HTML id: "q1", "q2", ...
    #: As shown: the stored sentences without the edition's marks, with an
    #: ellipsis at each end where the passage continues.
    arabic: str
    arabic_exact: str  # the stored sentences alone, byte for byte
    translation: str  # the app's own translation, as shown
    lead_in: str  # "[Author] writes in [Book]:"
    reported_by: str  # "Reported by [author] in [book]"
    book: str
    author: str
    citation: Citation
    read_on: ReadOn
    #: The translation as (text, is_arabic) pieces: the Quran words a quote
    #: carries stay in Arabic, and a page marks those pieces as Arabic.
    translation_parts: tuple[tuple[str, bool], ...] = ()
    #: ``arabic`` as (text, is_heading) pieces: a heading line of the book is
    #: shown as a heading (``edition_pieces``).
    arabic_parts: tuple[tuple[str, bool], ...] = ()


@dataclass
class VerseView:
    ref: VerseRef
    #: The verse as a page shows it first: the QPC Hafs text when it is stored
    #: (``hafs``), otherwise the stored Uthmani (or simple) text.
    arabic: str
    translation: TranslationView | None = None
    audio_url: str | None = None
    why: str = ""  # the primer's one-line reason (listen-for verses)
    occasion: QuoteView | None = None  # "Why it was revealed", when shown
    #: Whether ``arabic`` is the QPC Hafs text, which is drawn in its own font.
    hafs: bool = False
    #: The verse in the IndoPak script, shown instead when a reader picks it ("" if not stored).
    indopak: str = ""


@dataclass(frozen=True)
class ThemeView:
    number: int
    title: str
    gist: str
    start: VerseRef | None
    end: VerseRef | None
    quotes: tuple[QuoteView, ...]


@dataclass(frozen=True)
class LessonView:
    ref: VerseRef | None
    quote: QuoteView


@dataclass(frozen=True)
class DuaEntry:
    """One du'a on the list: a verse, or verses that follow one another in one surah.

    Each verse keeps its own Arabic, its own stored translation and its own
    recording; nothing of two verses is ever joined into one string. The
    entry only says that they are read as one, and names the span.
    """

    verses: tuple[VerseView, ...]  # one or more, in recitation order

    @property
    def start(self) -> VerseRef:
        return self.verses[0].ref

    @property
    def end(self) -> VerseRef:
        return self.verses[-1].ref

    @property
    def is_run(self) -> bool:
        """True when the entry is more than one verse."""
        return len(self.verses) > 1


@dataclass(frozen=True)
class DuasView:
    """The du'a list of a night. Every number here counts entries, not verses."""

    entries: tuple[DuaEntry, ...]  # at most seven on the reader's sheet; all of them on the prep sheet
    total: int  # entries in all: those listed and those behind "and N more"
    more: int  # how many entries are not listed

    @property
    def verses(self) -> tuple[VerseView, ...]:
        """Every verse of the listed entries, in order."""
        return tuple(verse for entry in self.entries for verse in entry.verses)


@dataclass(frozen=True)
class SurahView:
    number: int
    name: str  # for this page's language; "" without details
    name_lang: str
    name_arabic: str
    name_simple: str
    meaning: str
    meaning_lang: str
    place: str  # "makkah", "madinah" or ""
    verses_count: int
    has_details: bool


@dataclass(frozen=True)
class WordView:
    """The word of the night, read from the verse's word data by position."""

    text: str
    transliteration: str
    meaning: str  # the source's short meaning
    why: str
    ref: VerseRef
    #: the verse as (text, is_the_word) pieces; one piece when the word cannot be placed
    verse_parts: tuple[tuple[str, bool], ...]
    quote: QuoteView | None  # the dictionary quote, only when approved
    #: The language the short meaning is in. The word-by-word file is English
    #: only, so an Urdu page shows it as English and says so.
    meaning_lang: str = "en"
    #: Whether ``verse_parts`` is the QPC Hafs text (drawn in its own font).
    hafs: bool = False
    #: The verse in the IndoPak script, cut the same way; empty when it is not stored.
    indopak_parts: tuple[tuple[str, bool], ...] = ()


@dataclass(frozen=True)
class DetailSection:
    """One part of the in-depth summary: a heading, the verses it covers, its paragraphs."""

    number: int
    heading: str
    start: VerseRef
    end: VerseRef
    paragraphs: tuple[str, ...]
    #: The night's listen-for verses that fall inside this part. The app has no
    #: page for an arbitrary verse, so these are the verses a reader can open.
    verses: tuple[VerseView, ...] = ()


@dataclass(frozen=True)
class DetailView:
    """The in-depth summary: parts in recitation order that cover the night's range exactly."""

    sections: tuple[DetailSection, ...]
    minutes: int  # how long it takes to read, from its length


@dataclass(frozen=True)
class QuizQuestion:
    """One question with its three options and the verses whose translation shows the answer."""

    id: str  # the primer's id for the question
    number: int  # as shown, from 1
    question: str
    options: tuple[str, ...]  # exactly three, in the stored order
    answer: int  # which option is right, from 1
    explain: str
    start: VerseRef
    end: VerseRef
    verses: tuple[VerseView, ...]  # one to three, each with its Arabic and the named translation

    @property
    def answer_text(self) -> str:
        return self.options[self.answer - 1]


@dataclass(frozen=True)
class QuizView:
    questions: tuple[QuizQuestion, ...]
    #: Names this set of questions (the same in English and Urdu), so a page can
    #: remember, for the tab's session only, how far the reader had got.
    key: str


@dataclass(frozen=True)
class MosqueView:
    slug: str
    name: str
    city: str
    is_demo: bool


@dataclass(frozen=True)
class LanternNight:
    number: int
    label: str  # "Night 3", or its Urdu or Arabic ordinal
    opens: bool  # the reader can open this night's page


@dataclass(frozen=True)
class LanternsView:
    """The plan's nights as a row of lanterns (``reader/_lanterns.html``).

    Which nights are lit is known only to the reader's own browser; the page
    says how many there are, which ones open and which one is tonight.
    """

    nights: tuple[LanternNight, ...]  # every night of the plan, from night 1
    tonight: int | None  # tonight's number while taraweeh is on, else None
    current: int | None = None  # the night this page shows (a night's page only)


@dataclass
class NightView:
    """One night, ready to render. Fields past ``trust_line`` need a ready primer."""

    state: str
    language: str
    direction: str
    mosque: MosqueView
    last_night: int
    night: int | None = None
    night_label: str = ""
    is_tonight: bool = False
    #: A night after tonight, which the mosque has not reached. Only the demo
    #: opens one (its night is fixed; a real mosque's page answers 404), and
    #: the page then says "a later night", never "a past night".
    is_later: bool = False
    range: RangeView | None = None
    progress: Progress | None = None
    moon: moon.MoonRing | None = None
    last_ten_odd: bool = False
    first_night_date: str = ""  # for the "before" state
    trust_line: str = ""
    #: another language whose primer is ready when this one's is not
    offer_language: str | None = None
    #: demo only, when this night has no primer to read: the nearest night that has one
    ready_night: int | None = None
    ready_night_label: str = ""
    primer_id: int | None = None
    primer_status: str | None = None  # the primer row's own status; None when there is no row

    summary: tuple[str, ...] = ()
    themes: tuple[ThemeView, ...] = ()
    listen_for: tuple[VerseView, ...] = ()
    lesson: LessonView | None = None
    duas: DuasView | None = None
    new_surahs: tuple[SurahView, ...] = ()
    word: WordView | None = None
    detail: DetailView | None = None  # the in-depth summary, when the primer has one
    quiz: QuizView | None = None  # the self-test, when the primer has one
    next_range: RangeView | None = None
    next_label: str = ""  # the closing line with tomorrow's range
    quotes: tuple[QuoteView, ...] = ()  # every quote shown, for the Arabic sheets
    #: Nights 21 to 30: the du'a and dhikr from the books that Qasim approved (app/last_ten.py).
    last_ten: tuple[QuoteView, ...] = ()
    has_audio: bool = False

    translation_name: str = ""  # the translation beside the verses; "" when there is none
    #: False on a page whose verses stand alone, with no translation beside them
    #: (the language's translation id is 0 or missing in data/sources.json).
    shows_translation: bool = True
    #: False on a page in ``BOOK_LANGUAGE``: a book quote is its own sentences.
    translates_quotes: bool = True
    translation_source: str = ""  # where it was imported from: "qul" or "quran_foundation"
    ai_source_name: str = ""  # the translation the summary was written from
    #: True while the printed edition's marks are left out of book passages
    #: (``HIDE_EDITION_MARKS``): the pages then say so.
    hides_edition_marks: bool = False
    ai_label: str = ""
    quiz_ai_label: str = ""  # the quiz's own AI line
    reciter_name: str = ""
    cards: tuple[str, ...] = ()
    lanterns: LanternsView | None = None  # the Share card's row of the plan's nights

    @property
    def is_ready(self) -> bool:
        return self.state in (TONIGHT, PAST)


@dataclass(frozen=True)
class NightRow:
    number: int
    label: str
    range: RangeView
    progress: Progress
    ready: bool  # a primer in this language is ready


@dataclass(frozen=True)
class NightsView:
    """The past nights list."""

    language: str
    direction: str
    mosque: MosqueView
    complete: bool  # "Khatm complete" goes above the list
    before: bool  # taraweeh has not started
    tonight: int | None
    rows: tuple[NightRow, ...] = ()  # newest first
    moon: moon.MoonRing | None = None
    lanterns: LanternsView | None = None  # the row of the plan's nights above the list


# -- Arabic inside a translation ------------------------------------------------
#
# "Quran words inside a book quote stay in Arabic in the app's translation"
# (build brief). The pipeline copies those words from the stored passage; a
# page has to mark them, because Quran text always carries lang="ar",
# dir="rtl" and translate="no".

_ARABIC_SCRIPT = "\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF"
_ARABIC_STRETCH = re.compile(rf"[{_ARABIC_SCRIPT}]+(?:[\s\u200c-\u200f]+[{_ARABIC_SCRIPT}]+)*")
_ORNATE_BRACKETS = re.compile("\uFD3F[^\uFD3E\uFD3F]*\uFD3E")  # Quran words in a book: between these


def mark_arabic(text: str, language: str, source: str = "") -> tuple[tuple[str, bool], ...]:
    """Split a translation into (text, is_arabic) pieces, in order.

    In English every stretch of Arabic script is Arabic. Urdu is written in
    the same script, so there only two things are marked: words between the
    ornate brackets a book puts round Quran words, and two or more words
    standing together exactly as they stand in ``source`` (the quoted Arabic).
    Nothing is added, removed or reordered: joining the pieces gives ``text``.
    """
    text = text or ""
    if not text:
        return ()
    if language in ARABIC_NAMES:  # written in the Arabic script itself
        spans = [match.span() for match in _ORNATE_BRACKETS.finditer(text)]
        spans += _source_stretches(text, source, spans)
    else:
        spans = [match.span() for match in _ARABIC_STRETCH.finditer(text)]
    parts: list[tuple[str, bool]] = []
    last = 0
    for start, end in sorted(spans):
        if start < last:  # inside a stretch already marked
            continue
        if start > last:
            parts.append((text[last:start], False))
        parts.append((text[start:end], True))
        last = end
    if last < len(text):
        parts.append((text[last:], False))
    return tuple(parts)


def _source_stretches(text: str, source: str, taken: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Where two or more words of ``text`` stand together exactly as in ``source``."""
    if not source:
        return []
    try:
        from .pipeline import arabic as arabic_text

        index = arabic_text.Source(source)
        found: list[tuple[int, int]] = []
        for run in arabic_text.token_runs(text):
            first = 0
            while first + 2 <= len(run):
                span = len(run) - first
                while span >= 2 and index.find([w.text for w in run[first : first + span]], loosest=0) is None:
                    span -= 1
                if span < 2:
                    first += 1
                    continue
                start, end = run[first].start, run[first + span - 1].end
                if not any(a < end and start < b for a, b in taken):
                    found.append((start, end))
                first += span
        return found
    except Exception:  # noqa: BLE001  (marking is a courtesy; a page never fails on it)
        return []


# -- The printed edition's marks inside a book passage ---------------------------
#
# A passage is stored exactly as Qaf returned it, and that text carries the
# printed edition's own apparatus: footnote references such as "[¬٣]" (a "¬",
# U+00AC, with a number) and heading lines that begin with "# ". They are the
# edition's marks, not the author's words. The ``passage`` table, the bundles
# and the sentence numbering keep them, byte for byte; only what a page shows
# (and so what "Copy with citation" copies from the page) changes, here.
#
# Narrow on purpose. Only these two shapes are touched. A bracket that holds
# words, a verse number in ornate brackets, a number in round brackets (in
# these books that is sometimes a footnote reference and sometimes a verse or
# surah number) and a "#" in the middle of a line are all left as stored.

#: Qasim's switch. False shows every passage exactly as stored, marks and all.
HIDE_EDITION_MARKS = True

_DIGITS = "0-9٠-٩۰-۹"  # Western, Arabic-Indic and Urdu digits
_FOOTNOTE_REF = rf"(?:\[¬[{_DIGITS}]+\]|¬[{_DIGITS}]+)"  # "[¬٣]", or bare "¬٣"
#: Marks that belong to the word before them: a stop, a comma, a closing bracket.
_CLOSING_MARKS = re.escape(".,:;!?،؛؟۔…)]}»”’\ufd3e\u2998")
#: What must come after a reference (and any reference right behind it) for the
#: space before it to go as well: white space, a closing mark, or the line's end.
_WORD_STILL_ENDS = rf"(?={_FOOTNOTE_REF}*(?:\s|[{_CLOSING_MARKS}]|$))"
#: A reference goes together with the space before it ("word [¬٣]:" becomes
#: "word:"); one that opens a line goes with the space after it instead. But
#: when a word, a number or an opening bracket follows the reference directly
#: ("word [¬٣]next"), that space is all that keeps two words apart: the
#: reference then goes alone and the space stays ("word next").
_FOOTNOTE_REF_AND_SPACE = re.compile(
    rf"^{_FOOTNOTE_REF}[ \t]*|[ \t]*{_FOOTNOTE_REF}{_WORD_STILL_ENDS}|{_FOOTNOTE_REF}"
)
_HEADING_MARK = "# "  # at the very start of a line: the rest of that line is a heading


def edition_pieces(text: str, start: int = 0, end: int | None = None) -> tuple[tuple[str, bool], ...]:
    """A stretch of a stored passage as a page shows it: (text, is_heading) pieces.

    ``text`` is the whole stored passage and ``start``/``end`` the stretch
    wanted (a sentence, a quote; by default all of it), so that "the start of
    a line" and "the rest of the heading's line" are judged on the passage
    itself, wherever the stretch begins and ends.

    Two things change, and nothing else: a footnote reference ("¬" with a
    number, in square brackets or bare) is left out with the space beside it
    (the space stays when it is the only thing between two words), and a
    line that begins with "# " loses that mark and comes back with
    ``is_heading`` True. Every other character, line breaks included, is
    returned as stored and in order; nothing is ever added. With
    ``HIDE_EDITION_MARKS`` off the stretch comes back whole, as one piece.
    """
    text = text or ""
    end = len(text) if end is None else min(end, len(text))
    start = max(start, 0)
    if start >= end:
        return ()
    if not HIDE_EDITION_MARKS:
        return ((text[start:end], False),)

    pieces: list[tuple[str, bool]] = []

    def add(piece: str, heading: bool) -> None:
        if not piece:
            return
        if pieces and pieces[-1][1] == heading:
            pieces[-1] = (pieces[-1][0] + piece, heading)
        else:
            pieces.append((piece, heading))

    line = 0  # where the current line begins
    while line < end:
        newline = text.find("\n", line)
        line_end = len(text) if newline < 0 else newline
        heading = text.startswith(_HEADING_MARK, line)
        body = line + len(_HEADING_MARK) if heading else line
        if line_end > start:  # this line reaches into the stretch
            shown = text[max(body, start) : min(line_end, end)]
            add(_FOOTNOTE_REF_AND_SPACE.sub("", shown), heading)
        if start <= newline < end:
            add("\n", False)  # a line break is never part of the heading
        if newline < 0:
            break
        line = newline + 1
    return tuple(pieces)


def _pieces_text(pieces: tuple[tuple[str, bool], ...]) -> str:
    return "".join(text for text, _ in pieces)


def _trim_pieces(pieces: tuple[tuple[str, bool], ...]) -> tuple[tuple[str, bool], ...]:
    """The pieces without white space at either end (as ``quotes.slice_quote`` trims a quote)."""
    trimmed = list(pieces)
    while trimmed and not trimmed[0][0].lstrip():
        del trimmed[0]
    while trimmed and not trimmed[-1][0].rstrip():
        del trimmed[-1]
    if trimmed:
        trimmed[0] = (trimmed[0][0].lstrip(), trimmed[0][1])
        trimmed[-1] = (trimmed[-1][0].rstrip(), trimmed[-1][1])
    return tuple(trimmed)


def hide_mirrored_refs(translation: str) -> str:
    """The app's translation of a quote without a footnote reference carried over from the Arabic.

    Left out: a "¬" with a number, in square brackets or bare, by the same
    rule as in the passage itself (``edition_pieces``). Nothing else. A
    number in brackets without that sign ("[3]", "(3)") stays, even when the
    quoted Arabic holds the footnote reference "[¬3]": it may just as well be
    a verse number or the number of a point, and a number wrongly taken out
    of a translation is worse than a stray one left in. The stored
    translation is not changed; this is for display.
    """
    if not HIDE_EDITION_MARKS or not translation:
        return translation
    return _FOOTNOTE_REF_AND_SPACE.sub("", translation)


# -- Words, dates and times ---------------------------------------------------

#: Urdu ordinals for the thirty nights, written as words the way people say them.
_UR_NIGHT_ORDINALS = (
    "پہلی", "دوسری", "تیسری", "چوتھی", "پانچویں", "چھٹی", "ساتویں", "آٹھویں", "نویں", "دسویں",
    "گیارہویں", "بارہویں", "تیرہویں", "چودہویں", "پندرہویں", "سولہویں", "سترہویں", "اٹھارہویں",
    "انیسویں", "بیسویں", "اکیسویں", "بائیسویں", "تئیسویں", "چوبیسویں", "پچیسویں", "چھبیسویں",
    "ستائیسویں", "اٹھائیسویں", "انتیسویں", "تیسویں",
)  # fmt: skip
#: Arabic ordinals for the thirty nights ("the eighth night"), as words.
_AR_NIGHT_ORDINALS = (
    "الأولى", "الثانية", "الثالثة", "الرابعة", "الخامسة", "السادسة", "السابعة", "الثامنة",
    "التاسعة", "العاشرة", "الحادية عشرة", "الثانية عشرة", "الثالثة عشرة", "الرابعة عشرة",
    "الخامسة عشرة", "السادسة عشرة", "السابعة عشرة", "الثامنة عشرة", "التاسعة عشرة", "العشرون",
    "الحادية والعشرون", "الثانية والعشرون", "الثالثة والعشرون", "الرابعة والعشرون",
    "الخامسة والعشرون", "السادسة والعشرون", "السابعة والعشرون", "الثامنة والعشرون",
    "التاسعة والعشرون", "الثلاثون",
)  # fmt: skip
_AR_DAYS = ("الإثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد")
_AR_MONTHS = (
    "يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو",
    "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر",
)  # fmt: skip
_EN_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_UR_DAYS = ("پیر", "منگل", "بدھ", "جمعرات", "جمعہ", "ہفتہ", "اتوار")
_EN_MONTHS = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)  # fmt: skip
_UR_MONTHS = (
    "جنوری", "فروری", "مارچ", "اپریل", "مئی", "جون",
    "جولائی", "اگست", "ستمبر", "اکتوبر", "نومبر", "دسمبر",
)  # fmt: skip


def night_label(number: int, language: str) -> str:
    """"Night 8", or its Urdu or Arabic ordinal."""
    if language == "ar" and 1 <= number <= len(_AR_NIGHT_ORDINALS):
        return f"الليلة {_AR_NIGHT_ORDINALS[number - 1]}"
    if language == "ur":
        if 1 <= number <= len(_UR_NIGHT_ORDINALS):
            return f"{_UR_NIGHT_ORDINALS[number - 1]} رات"
        return f"{number}ویں رات"
    return t(language, "reader_night", n=number)


def format_date(day: date, language: str) -> str:
    """"Friday 11 December 2026" (the year matters for a first night that is far off)."""
    if language == "ur":
        return f"{_UR_DAYS[day.weekday()]}، {day.day} {_UR_MONTHS[day.month - 1]} {day.year}"
    if language == "ar":
        return f"{_AR_DAYS[day.weekday()]}، {day.day} {_AR_MONTHS[day.month - 1]} {day.year}"
    return f"{_EN_DAYS[day.weekday()]} {day.day} {_EN_MONTHS[day.month - 1]} {day.year}"


def format_time(moment: datetime, language: str) -> str:
    """A clock time as people say it: "6:42 PM", or the Urdu part of the day."""
    hour12 = moment.hour % 12 or 12
    clock = f"{hour12}:{moment.minute:02d}"
    if language == "ur":
        hour = moment.hour
        part = (
            "رات" if hour < 4 or hour >= 19
            else "صبح" if hour < 12
            else "دوپہر" if hour < 16
            else "شام"
        )  # fmt: skip
        return f"{part} {clock} بجے"
    if language == "ar":
        return f"{clock} {'ص' if moment.hour < 12 else 'م'}"
    return f"{clock} {'AM' if moment.hour < 12 else 'PM'}"


def _zone(mosque: Mosque) -> ZoneInfo | timezone:
    try:
        return ZoneInfo(mosque.timezone)
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        return timezone.utc


def _local(moment: datetime, mosque: Mosque) -> datetime:
    """A stored moment in the mosque's time zone (SQLite hands back naive UTC)."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(_zone(mosque))


def trust_line(
    mosque: Mosque,
    language: str,
    *,
    is_tonight: bool = True,
    is_later: bool = False,
    now_utc: datetime | None = None,
) -> str:
    """The cover's trust line: "Range set by the mosque today, [time]".

    Set on an earlier day, it gives the date; never set, it names the
    mosque's plan; for a past night it says the range is the one the mosque
    set for that night. A later night has not been set by anyone: its range
    is what the plan gives, and the line names the plan.
    """
    if is_later:
        plan = t(language, f"reader_preset_{mosque.preset}")
        return t(language, "reader_trust_plan", plan=plan)
    if not is_tonight:
        return t(language, "reader_trust_past")
    set_at = mosque.range_set_at
    if set_at is None:
        plan = t(language, f"reader_preset_{mosque.preset}")
        return t(language, "reader_trust_plan", plan=plan)
    local = _local(set_at, mosque)
    now = _local(now_utc or datetime.now(timezone.utc), mosque)
    clock = format_time(local, language)
    if local.date() == now.date():
        return t(language, "reader_trust_today", time=clock)
    return t(language, "reader_trust_earlier", date=format_date(local.date(), language), time=clock)


# -- Reading the primer safely -------------------------------------------------


def _text(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def _items(value) -> list:
    return value if isinstance(value, list) else []


def _record(value) -> dict:
    return value if isinstance(value, dict) else {}


def _web_link(value) -> str:
    """A stored link, kept only when it is an ordinary web address."""
    link = _text(value)
    return link if link.startswith(("https://", "http://")) else ""


def find_primer(session: Session, from_key: str, to_key: str, language: str) -> Primer | None:
    """The primer to show for a range and language, in any status, or None.

    ``generation.find_primer`` decides: the primer made with today's sources
    and prompts, or an older ready one while that is still being written.
    """
    return generation.find_primer(session, from_key, to_key, language)


def _primer_state(primer: Primer | None) -> str:
    """"ready", PREPARING or FAILED for a primer row (or the lack of one)."""
    if primer is None:
        return FAILED
    if primer.status in (Primer.QUEUED, Primer.GENERATING):
        return PREPARING
    if primer.status == Primer.READY and isinstance(primer.content, dict):
        return "ready"
    return FAILED


# -- Building the pieces -------------------------------------------------------


def _pages_label(pages, language: str) -> str:
    """"vol. 2, pp. 429–430" from a passage's page list."""
    spots = []
    for item in _items(pages):
        item = _record(item)
        page = item.get("page")
        if page in (None, ""):
            continue
        vol = item.get("vol")
        spots.append(("" if vol in (None, "") else str(vol), str(page)))
    if not spots:
        return ""
    (first_vol, first_page), (last_vol, last_page) = spots[0], spots[-1]

    def one(vol: str, page: str) -> str:
        if vol:
            return t(language, "reader_cite_vol_page", vol=vol, page=page)
        return t(language, "reader_cite_page", page=page)

    if (first_vol, first_page) == (last_vol, last_page):
        return one(first_vol, first_page)
    if first_vol == last_vol:
        if first_vol:
            return t(language, "reader_cite_vol_pages", vol=first_vol, first=first_page, last=last_page)
        return t(language, "reader_cite_pages", first=first_page, last=last_page)
    return f"{one(first_vol, first_page)} – {one(last_vol, last_page)}"


class _Builder:
    """Holds the stored rows for one night and turns primer items into views."""

    def __init__(self, session: Session, language: str, meta: QuranMeta):
        self.session = session
        self.language = language
        self.meta = meta
        self.sources = get_sources()
        self.chapters: dict[int, Chapter] = {c.number: c for c in session.scalars(select(Chapter))}
        self.verses: dict[str, Verse] = {}
        self.translations: dict[str, str] = {}
        self.passages: dict[str, Passage] = {}
        self._quote_count = 0
        self.shown_quotes: list[QuoteView] = []
        named = self.sources.translations.get(language)
        # An id of 0 (or none) names no translation: the verses stand alone.
        self.translation_id = named.id if named and named.id else None
        self.translation_name = named.name if self.translation_id is not None else ""
        #: A page in the books' own language shows a quote as its own sentences.
        self.quotes_in_own_words = language == BOOK_LANGUAGE

    # .. loading ..

    def load(self, verse_keys: set[str], passage_ids: set[str]) -> None:
        keys = sorted(k for k in verse_keys if self.meta.is_valid(k))
        if keys:
            for verse in self.session.scalars(select(Verse).where(Verse.verse_key.in_(keys))):
                self.verses[verse.verse_key] = verse
            if self.translation_id is not None:
                rows = self.session.scalars(
                    select(VerseTranslation).where(
                        VerseTranslation.verse_key.in_(keys),
                        VerseTranslation.translation_id == self.translation_id,
                    )
                )
                for row in rows:
                    self.translations[row.verse_key] = row.text
        ids = sorted(i for i in passage_ids if i)
        if ids:
            for passage in self.session.scalars(select(Passage).where(Passage.passage_id.in_(ids))):
                self.passages[passage.passage_id] = passage

    # .. verses ..

    def ref(self, key) -> VerseRef | None:
        if not isinstance(key, str) or not self.meta.is_valid(key):
            return None
        chapter_no, number = self.meta.parse(key)
        chapter = self.chapters.get(chapter_no)
        name, name_lang = "", "en"
        if chapter is not None:
            if self.language in ARABIC_NAMES and chapter.name_arabic:
                name, name_lang = chapter.name_arabic, "ar"
            else:
                name = chapter.name_simple or ""
        return VerseRef(self.meta.normalize(key), chapter_no, number, name, name_lang)

    def range(self, from_key: str, to_key: str) -> RangeView | None:
        start, end = self.ref(from_key), self.ref(to_key)
        if start is None or end is None:
            return None
        return RangeView(start, end, self.meta.count(start.key, end.key))

    def translation(self, key: str) -> TranslationView | None:
        stored = self.translations.get(key)
        if not stored or not stored.strip():
            return None
        split = split_footnotes(stored)
        parts: list[tuple[str, str | int]] = []
        for i, segment in enumerate(split.segments):
            if segment:
                parts.append(("text", segment))
            if i < len(split.footnotes):
                parts.append(("note", i + 1))
        return TranslationView(
            name=self.translation_name,
            language=self.language,
            parts=tuple(parts),
            footnotes=split.footnotes,
            plain=split.plain,
        )

    def verse(self, key, why: str = "") -> VerseView | None:
        ref = self.ref(key)
        stored = self.verses.get(ref.key) if ref else None
        if ref is None or stored is None or not stored.display_text:
            return None
        return VerseView(
            ref=ref,
            arabic=stored.text_hafs or stored.display_text,
            hafs=bool(stored.text_hafs),
            indopak=stored.text_indopak or "",
            translation=self.translation(ref.key),
            audio_url=_web_link(stored.audio_url) or None,
            why=why,
        )

    # .. book quotes ..

    def _citation(self, passage: Passage) -> tuple[str, str, Citation]:
        arabic_names = self.language in ARABIC_NAMES

        def name(arabic: str | None, latin: str | None) -> tuple[str, str]:
            """The name to show and the language it is in: Arabic on an Urdu or Arabic page."""
            arabic, latin = _text(arabic), _text(latin)
            if arabic and (arabic_names or not latin):
                return arabic, "ar"
            return latin, ("en" if latin else "")

        (book, book_lang) = name(passage.book_title_ar, passage.book_title)
        (author, author_lang) = name(passage.author_name_ar, passage.author_name)
        pages = _pages_label(passage.pages, self.language)
        comma = "، " if self.language in ARABIC_NAMES else ", "
        who = " — ".join(part for part in (book, author) if part)
        line = comma.join(part for part in (who, pages) if part)
        parts: list[tuple[str, str]] = []
        if book:
            parts.append((book, book_lang))
        if book and author:
            parts.append((" — ", ""))
        if author:
            parts.append((author, author_lang))
        if who and pages:
            parts.append((comma + pages, ""))
        if not who:
            # No citation fields at all: fall back to the ready line Qaf gave.
            line, line_lang = _text(passage.title_ar if arabic_names else ""), "ar"
            if not line:
                line, line_lang = _text(passage.title_en), "en"
            parts = [(line, line_lang)] if line else []
        citation = Citation(
            book=book,
            author=author,
            pages=pages,
            line=line,
            qaf_url=_web_link(passage.url),
            print_url=_web_link(passage.turath_url),
            line_parts=tuple(parts),
        )
        return book, author, citation

    def _read_on(self, passage: Passage, sentences: list[str], numbers: list[int]) -> ReadOn:
        def texts(side: str) -> list[str]:
            neighbours = _record(passage.neighbours).get(side)
            return [_record(n).get("text") for n in _items(neighbours) if _text(_record(n).get("text"))]

        def neighbour(text: str, extra: bool) -> Neighbour:
            parts = quran_inline.pieces(edition_pieces(text))
            return Neighbour(_pieces_text(parts), extra=extra, parts=parts)

        before = texts("before")[-NEIGHBOURS_MAX:]  # reading order: the nearest is last
        after = texts("after")[:NEIGHBOURS_MAX]  # the nearest is first
        far = len(before) - NEIGHBOURS_SHOWN
        # Each sentence is cut from the whole passage, so a heading line keeps
        # its look in every sentence it runs through.
        whole, at, shown = "".join(sentences), 0, []
        for number, sentence in enumerate(sentences, start=1):
            parts = quran_inline.pieces(edition_pieces(whole, at, at + len(sentence)))
            shown.append(Sentence(_pieces_text(parts), quoted=(number in numbers), parts=parts))
            at += len(sentence)
        return ReadOn(
            before=tuple(neighbour(text, i < far) for i, text in enumerate(before)),
            sentences=tuple(shown),
            after=tuple(neighbour(text, i >= NEIGHBOURS_SHOWN) for i, text in enumerate(after)),
        )

    @staticmethod
    def _quote_pieces(
        sentences: list[str], numbers: list[int], sliced: quotes.Quote
    ) -> tuple[tuple[str, bool], ...]:
        """The quoted sentences as shown: edition marks hidden, an ellipsis where the passage goes on."""
        first, last = numbers[0], numbers[-1]
        begin = sum(len(s) for s in sentences[: first - 1])
        stop = begin + sum(len(s) for s in sentences[first - 1 : last])
        parts = list(_trim_pieces(edition_pieces("".join(sentences), begin, stop)))
        if not parts:  # nothing but marks: show the stored words rather than nothing
            return ((sliced.display, False),)
        # The ellipsis joins the piece beside it, so it never stands on a line of its own.
        if sliced.continues_before:
            parts[0] = (quotes.ELLIPSIS + " " + parts[0][0], parts[0][1])
        if sliced.continues_after:
            parts[-1] = (parts[-1][0] + " " + quotes.ELLIPSIS, parts[-1][1])
        return tuple(parts)

    def quote(self, raw, *, needs_attribution: bool = False) -> QuoteView | None:
        """A primer's quote resolved against its stored passage, or None if it cannot be shown.

        ``needs_attribution`` is for the reports on why a verse was revealed:
        one is "never shown without its attribution and caution lines"
        (feature 7), so a passage with neither an author nor a book to name
        gives no quote at all.
        """
        raw = _record(raw)
        passage = self.passages.get(raw.get("passage_id")) if raw.get("passage_id") else None
        numbers = raw.get("sentences")
        # On a page in the books' own language the quote is its own sentences:
        # nothing is translated, and a translation the primer may carry is not shown.
        translation = "" if self.quotes_in_own_words else _text(raw.get("quote_translation"))
        if passage is None or not isinstance(numbers, list):
            return None
        if not translation and not self.quotes_in_own_words:
            return None
        sentences = _items(passage.sentences) or quotes.split_sentences(passage.text or "")
        if quotes.sentences_problem(sentences, numbers, max_count=max(len(sentences), 1)):
            return None
        sliced = quotes.slice_quote(sentences, numbers)
        # The Quran inside the quote is shown vowelled, from the stored text (quran_inline).
        arabic_parts = quran_inline.pieces(self._quote_pieces(sentences, numbers, sliced))
        if translation:
            translation = hide_mirrored_refs(translation).strip() or translation
        book, author, citation = self._citation(passage)
        if author and book:
            lead_in = t(self.language, "reader_lead_in", author=author, book=book)
            reported_by = t(self.language, "reader_reported_by", author=author, book=book)
        elif book or author:
            lead_in = t(self.language, "reader_lead_in_source", source=book or author)
            reported_by = t(self.language, "reader_reported_in", source=book or author)
        else:
            lead_in = reported_by = ""
        if needs_attribution and not reported_by:
            return None
        self._quote_count += 1
        view = QuoteView(
            id=_text(raw.get("id")),
            dom_id=f"q{self._quote_count}",
            arabic=_pieces_text(arabic_parts),
            arabic_parts=arabic_parts,
            arabic_exact=sliced.text,
            translation=translation,
            translation_parts=quran_inline.islands(mark_arabic(translation, self.language, sliced.text)),
            lead_in=lead_in,
            reported_by=reported_by,
            book=book,
            author=author,
            citation=citation,
            read_on=self._read_on(passage, sentences, numbers),
        )
        self.shown_quotes.append(view)
        return view

    # .. surahs ..

    def surah(self, number: int) -> SurahView:
        chapter = self.chapters.get(number)
        count = self.meta.verse_counts[number - 1]
        if chapter is None:
            return SurahView(number, "", "en", "", "", "", "en", "", count, has_details=False)
        meanings = _record(chapter.meanings)
        meaning, meaning_lang = _text(meanings.get(self.language)), self.language
        if not meaning:
            meaning, meaning_lang = _text(meanings.get("en")), "en"
        if self.language in ARABIC_NAMES and chapter.name_arabic:
            name, name_lang = chapter.name_arabic, "ar"
        else:
            name, name_lang = chapter.name_simple or "", "en"
        return SurahView(
            number=number,
            name=name,
            name_lang=name_lang,
            name_arabic=chapter.name_arabic or "",
            name_simple=chapter.name_simple or "",
            meaning=meaning,
            meaning_lang=meaning_lang,
            place=(chapter.revelation_place or "").lower(),
            verses_count=chapter.verses_count or count,
            has_details=True,
        )

    # .. the word of the night ..

    def word(self, raw) -> WordView | None:
        raw = _record(raw)
        ref = self.ref(raw.get("verse_key"))
        stored = self.verses.get(ref.key) if ref else None
        position = raw.get("position")
        if ref is None or stored is None or not isinstance(position, int):
            return None
        words = [w for w in _items(stored.words) if isinstance(w, dict)]
        entry = next(
            (
                w
                for w in words
                if w.get("position") == position
                and (w.get("char_type") or w.get("char_type_name")) == "word"
            ),
            None,
        )
        text = _text(_record(entry).get("text"))
        if not text:
            return None  # no word data, or the position is a verse-end mark
        quote = None
        quote_id = _text(raw.get("id"))
        # Shown only once approved, and never while data/hidden.txt names it.
        if approvals.is_approved(quote_id) and not hidden.is_hidden(quote_id):
            quote = self.quote(raw)
        return WordView(
            text=text,
            transliteration=_text(entry.get("transliteration")),
            meaning=_text(entry.get("translation")),
            why=hidden.shown_why(_text(raw.get("why")), ref.key, position),
            ref=ref,
            verse_parts=(
                _mark_at(stored.text_hafs, words, position)
                if stored.text_hafs
                else _mark_word(stored.display_text, words, position, text)
            ),
            hafs=bool(stored.text_hafs),
            indopak_parts=(
                _mark_at(stored.text_indopak, words, position, stored.indopak_words)
                if stored.text_indopak
                else ()
            ),
            quote=quote,
        )


def _mark_word(
    verse_text: str, words: list[dict], position: int, word_text: str
) -> tuple[tuple[str, bool], ...]:
    """The verse cut into pieces around the chosen word, so the page can mark it.

    The word data and the display text may come from different scripts, so the
    word is marked only when the very same letters stand in the verse (the
    n-th time for a word that repeats). Otherwise the verse comes back whole.
    """
    earlier = sum(
        1 for w in words if _text(w.get("text")) == word_text and (w.get("position") or 0) < position
    )
    tokens = verse_text.split(" ")
    hits = [i for i, token in enumerate(tokens) if token == word_text]
    if earlier >= len(hits):
        return ((verse_text, False),)
    at = hits[earlier]
    parts = [
        (" ".join(tokens[:at]), False),
        (tokens[at], True),
        (" ".join(tokens[at + 1 :]), False),
    ]
    return tuple((text, marked) for text, marked in parts if text)


def _has_letter(token: str) -> bool:
    return any(unicodedata.category(c).startswith("L") for c in token)


def _mark_at(
    verse_text: str, words: list[dict], position: int, given: list[str] | None = None
) -> tuple[tuple[str, bool], ...]:
    """The verse cut around the word at ``position`` (counted in the verse's word data).

    For a script whose letters differ from the word data's (QPC Hafs, IndoPak),
    the word is found by its place, not its letters. ``given`` is the script's
    own words in order, when stored; otherwise the text is cut at its spaces,
    and a piece with no letter (a pause sign, the verse's number) stays with the
    word before it. The word is marked only when the script has as many words
    as the word data; otherwise the verse comes back whole. Each piece after
    the first begins with the space before it when that space is part of the
    text (a no-break space before the verse's number), so the page joins the
    pieces with a space only where a piece does not begin with one.
    """
    count = sum(1 for w in words if (w.get("char_type") or w.get("char_type_name")) == "word")
    index = sum(
        1
        for w in words
        if (w.get("char_type") or w.get("char_type_name")) == "word" and (w.get("position") or 0) < position
    )
    units: list[list[str]] = []  # [the word, what stays with it after it]
    for token in list(given or []) or verse_text.split(" "):
        if units and not _has_letter(token):
            units[-1][1] += f" {token}"
            continue
        cut = -1 if given else token.find("\u00a0")  # a number joined by a no-break space
        units.append([token[:cut], token[cut:]] if cut > 0 else [token, ""])
    if len(units) != count or not 0 <= index < count:
        return ((verse_text, False),)
    word, rest = units[index]
    following = " ".join(w + r for w, r in units[index + 1 :])
    after = rest + (" " if rest and following else "") + following
    parts = [(" ".join(w + r for w, r in units[:index]), False), (word, True), (after, False)]
    return tuple((text, marked) for text, marked in parts if text)


def _is_whole_juz(meta: QuranMeta, from_key: str, to_key: str) -> bool:
    """True when a range is exactly one juz, or exactly several one after another.

    That is: it starts on the first verse of the juz it starts in and ends on
    the last verse of the juz it ends in (both read from the quarters file).
    """
    first, last = meta.juz_of(from_key), meta.juz_of(to_key)
    starts = meta.normalize(from_key) == meta.quarter_start((first - 1) * QUARTERS_PER_JUZ + 1)
    ends = meta.normalize(to_key) == meta.quarter_end(last * QUARTERS_PER_JUZ)
    return starts and ends


def _progress(meta: QuranMeta, from_key: str, to_key: str, language: str) -> Progress:
    """Where a range sits in the khatm, with the line that names its juz.

    "Juz 8 of 30" says the night *is* juz 8, so it is kept for a night that
    is exactly one juz ("Juz 8–9 of 30": exactly those two). A range the lead
    set, or a plan of nine quarters a night, is often only part of the juz it
    touches; the line then says where the night lies and no more: "In juz 8
    of 30", "In juz 8–9 of 30".
    """
    previous = meta.prev_key(from_key)
    before = meta.quarters_done(previous) if previous else 0.0
    after = meta.quarters_done(to_key)
    first, last = meta.juz_of(from_key), meta.juz_of(to_key)
    whole = _is_whole_juz(meta, from_key, to_key)
    kind = "reader_juz" if whole else "reader_juz_in"
    if first == last:
        label = t(language, f"{kind}_one", n=first, total=JUZ_COUNT)
    else:
        label = t(language, f"{kind}_span", first=first, last=last, total=JUZ_COUNT)
    return Progress(first, last, before, after, round(100 * after / QUARTER_COUNT), label, whole)


def lanterns_view(
    mosque: Mosque, schedule: Schedule, language: str, current: int | None = None
) -> LanternsView:
    """Every night of the mosque's plan, and which of them a reader can open.

    A night opens as its route allows: the demo opens every night; another
    mosque opens the nights up to tonight once taraweeh has begun (every night
    once the khatm is complete) and none before the first night.
    """
    count = schedule.last_night
    if mosque.is_demo:
        opens_to = count
    elif schedule.state == schedule_rules.BEFORE:
        opens_to = 0
    else:
        opens_to = min(schedule.tonight, count)
    return LanternsView(
        nights=tuple(
            LanternNight(number=n, label=night_label(n, language), opens=n <= opens_to)
            for n in range(1, count + 1)
        ),
        tonight=schedule.tonight if schedule.state == schedule_rules.ACTIVE else None,
        current=current,
    )


def _mosque_view(mosque: Mosque) -> MosqueView:
    return MosqueView(mosque.slug, mosque.name, mosque.city or "", mosque.is_demo)


def _shows_dots(mosque: Mosque) -> bool:
    """Odd-night dots sit on the ring only where a segment equals a night."""
    return mosque.preset == "juz"


# -- The in-depth summary and the quiz ------------------------------------------
#
# Two optional parts of a primer (round four). Both are written by the model
# from the named translation and checked by the pipeline before they are
# stored. A page still trusts nothing: each part is read here against the
# night's own range, and a part that is not exactly the agreed shape is left
# out whole. Half an in-depth summary would read as the whole night, and a
# question with a missing option or a wrong answer number would mislead.


def _detail_shape(raw, meta: QuranMeta, night: Night) -> list[dict] | None:
    """The in-depth summary's sections as stored, or None unless every one is sound.

    Sound means: each section has a heading, at least one paragraph of text
    and two real verse keys, and together the sections cover the night's
    range exactly, in recitation order (the first starts on the night's first
    verse, each next one on the verse after the one before, the last ends on
    the night's last verse). When a section carries the ids of its
    paragraphs there is one for each paragraph. (The hide list may then take
    paragraphs out: ``hidden.shown_detail``.)
    """
    sections = _record(raw).get("sections")
    if not isinstance(sections, list) or not sections:
        return None
    shaped: list[dict] = []
    expected: str | None = meta.normalize(night.from_key)
    for item in sections:
        if not isinstance(item, dict):
            return None
        heading = _text(item.get("heading"))
        paragraphs = item.get("paragraphs")
        start, end = item.get("from_key"), item.get("to_key")
        if not heading or not isinstance(paragraphs, list) or not paragraphs:
            return None
        if any(not isinstance(p, str) or not p.strip() for p in paragraphs):
            return None
        if not isinstance(start, str) or not isinstance(end, str) or not meta.is_valid(start):
            return None
        if expected is None or meta.normalize(start) != expected:
            return None  # a gap, an overlap, or out of order
        if not meta.in_range(end, start, night.to_key):
            return None
        # The id of each paragraph, beside it: what a line of data/hidden.txt
        # names. A summary stored without them is shown as it is (none of its
        # paragraphs can be hidden alone); ids that do not pair with the
        # paragraphs are not the agreed shape.
        ids = item.get("paragraph_ids")
        if ids is None:
            ids = ()
        elif (
            not isinstance(ids, list)
            or len(ids) != len(paragraphs)
            or any(not isinstance(own_id, str) or not own_id.strip() for own_id in ids)
        ):
            return None
        shaped.append(
            {
                "heading": heading,
                "from_key": meta.normalize(start),
                "to_key": meta.normalize(end),
                "paragraphs": tuple(p.strip() for p in paragraphs),
                "paragraph_ids": tuple(own_id.strip() for own_id in ids),
            }
        )
        expected = meta.next_key(end)
    if shaped[-1]["to_key"] != meta.normalize(night.to_key):
        return None  # the night's last verses are not covered
    return shaped


def _quiz_shape(raw, meta: QuranMeta, night: Night) -> list[dict] | None:
    """The quiz's questions as stored, or None unless every one is sound.

    Sound means: a question, exactly three options that all differ, an answer
    number from 1 to 3, one sentence of explanation, and a verse or a run of
    at most three verses inside the night's range.
    """
    if not isinstance(raw, list) or not raw:
        return None
    shaped: list[dict] = []
    for item in raw:
        if not isinstance(item, dict):
            return None
        question, explain = _text(item.get("question")), _text(item.get("explain"))
        options, answer = item.get("options"), item.get("answer")
        start, end = item.get("from_key"), item.get("to_key")
        if not question or not explain:
            return None
        if not isinstance(options, list) or len(options) != QUIZ_OPTIONS:
            return None
        if any(not isinstance(o, str) or not o.strip() for o in options):
            return None
        texts = tuple(o.strip() for o in options)
        if len({o.casefold() for o in texts}) != QUIZ_OPTIONS:
            return None
        if isinstance(answer, bool) or not isinstance(answer, int) or not 1 <= answer <= QUIZ_OPTIONS:
            return None
        if not isinstance(start, str) or not isinstance(end, str):
            return None
        if not meta.in_range(start, night.from_key, night.to_key) or not meta.in_range(end, start, night.to_key):
            return None
        if meta.count(start, end) > QUIZ_MAX_VERSES:
            return None
        shaped.append(
            {
                "id": _text(item.get("id")),
                "question": question,
                "options": texts,
                "answer": answer,
                "explain": explain,
                "keys": meta.keys(start, end),
            }
        )
    return shaped


def _quiz_key(questions: list[QuizQuestion]) -> str:
    """A short name for this set of questions: the same for the English and the Urdu primer."""
    spelled = "|".join(f"{q.id}/{q.start.key}/{q.end.key}/{q.answer}" for q in questions)
    return hashlib.sha1(spelled.encode("utf-8")).hexdigest()[:12]


# -- The du'a list -------------------------------------------------------------
#
# The du'a stage (Prompt 5) returns verse keys, one for each verse that holds
# words of supplication. One supplication often runs over several verses
# (a prayer of eleven verses came out as eleven "du'as"), so the pages show
# the listed verses that follow one another in one surah as one entry.
# Nothing stored changes: the grouping is made here, each time, from the keys
# that are left once data/hidden.txt has taken its verses out.


def dua_runs(keys: list[str], meta: QuranMeta) -> list[list[str]]:
    """The du'a list's verse keys as entries, in the order they are listed.

    A key joins the entry before it when it is the very next verse of the
    same surah (ayah n, then n+1). A verse of another surah, or one that is
    not the next ayah, starts a new entry; so does the verse after one that
    was hidden or could not be shown, because that one is no longer in
    ``keys``. Two surahs are never one entry, even when the first ends
    where the second begins.
    """
    runs: list[list[str]] = []
    for key in keys:
        chapter, number = meta.parse(key)
        if runs and meta.parse(runs[-1][-1]) == (chapter, number - 1):
            runs[-1].append(key)
        else:
            runs.append([key])
    return runs


def theme_id_keys(theme: dict, meta: QuranMeta) -> tuple[str, str]:
    """A stored theme's first and last verse as its gist's id spells them (``hidden.gist_id``).

    Evened out when it is a real verse key, else as it is written, so that
    the page and ``scripts/check_bundles.py`` always build the same id.
    """
    keys = []
    for name in ("from_key", "to_key"):
        key = _text(theme.get(name))
        keys.append(meta.normalize(key) if meta.is_valid(key) else key)
    return keys[0], keys[1]


# -- The night -----------------------------------------------------------------


def build_night(
    session: Session,
    mosque: Mosque,
    schedule: Schedule,
    night_number: int | None = None,
    language: str = "en",
    *,
    now_utc: datetime | None = None,
    max_duas: int | None = MAX_DUAS_SHOWN,
) -> NightView:
    """One night of one mosque, ready to render.

    ``night_number`` None means tonight. The result's ``state`` says what the
    page should show: BEFORE and COMPLETE have no night; PREPARING and FAILED
    have a night and a range but no primer; TONIGHT and PAST have it all.

    ``max_duas`` is how many du'as are listed before "and N more": seven on
    the reader's sheet, None (all of them) on the imam's prep sheet. It
    counts entries: verses that follow one another in one surah are one.
    """
    language = pick_language(language)
    meta = get_meta()
    view = NightView(
        state=FAILED,
        language=language,
        direction=text_dir(language),
        mosque=_mosque_view(mosque),
        last_night=schedule.last_night,
    )
    sources = get_sources()
    named = sources.translations.get(language)
    source_named = sources.translations.get(SOURCE_LANGUAGE)
    view.shows_translation = bool(named and named.id)
    view.translates_quotes = language != BOOK_LANGUAGE
    view.translation_name = named.name if view.shows_translation else ""
    view.translation_source = named.source if named else ""
    view.ai_source_name = source_named.name if source_named else ""
    view.hides_edition_marks = HIDE_EDITION_MARKS
    view.reciter_name = sources.reciter.name
    label_key = "reader_ai_label" if language == SOURCE_LANGUAGE else "reader_ai_label_translated"
    view.ai_label = t(language, label_key, translation=view.ai_source_name)
    quiz_key = "reader_quiz_ai" if language == SOURCE_LANGUAGE else "reader_quiz_ai_translated"
    view.quiz_ai_label = t(language, quiz_key, translation=view.ai_source_name)

    if night_number is None:
        if schedule.state == schedule_rules.BEFORE:
            view.state = BEFORE
            view.first_night_date = format_date(mosque.first_night, language)
            view.moon = moon.moon_ring(1, 0.0, 0.0)  # a new moon in an empty ring
            return view
        if schedule.state == schedule_rules.COMPLETE:
            view.state = COMPLETE
            return view
        night_number = schedule.tonight

    night: Night | None = schedule.night(night_number)
    if night is None:
        return view  # no such night: FAILED, with nothing to show

    builder = _Builder(session, language, meta)
    view.night = night.number
    view.night_label = night_label(night.number, language)
    view.is_tonight = schedule.state == schedule_rules.ACTIVE and night.number == schedule.tonight
    # A night the mosque has not reached (before the first night, every night is one).
    view.is_later = night.number > schedule.tonight
    view.range = builder.range(night.from_key, night.to_key)
    view.progress = _progress(meta, night.from_key, night.to_key, language)
    view.moon = moon.moon_ring(
        night.number,
        view.progress.quarters_before,
        view.progress.quarters_after,
        show_dots=_shows_dots(mosque),
    )
    view.last_ten_odd = moon.is_last_ten_odd(night.number)
    view.trust_line = trust_line(
        mosque, language, is_tonight=view.is_tonight, is_later=view.is_later, now_utc=now_utc
    )

    primer = find_primer(session, night.from_key, night.to_key, language)
    status = _primer_state(primer)
    view.primer_status = primer.status if primer is not None else None
    if status != "ready":
        view.state = status
        for other in (SOURCE_LANGUAGE,):
            if other != language and _primer_state(
                find_primer(session, night.from_key, night.to_key, other)
            ) == "ready":
                view.offer_language = other
        if mosque.is_demo and view.offer_language is None:
            # The demo never starts a generation, so "look again later" would
            # not be true: point to a night that can be read instead.
            view.ready_night = nearest_ready_night(session, schedule, night.number, language)
            if view.ready_night is not None:
                view.ready_night_label = night_label(view.ready_night, language)
        return view

    view.state = TONIGHT if view.is_tonight else PAST
    view.primer_id = primer.id
    view.lanterns = lanterns_view(mosque, schedule, language, night.number)
    # Every hide decision for the page is made in here, in the page's language:
    # a line of data/hidden.txt such as "ar:quiz-..." hides on Arabic pages only.
    with hidden.scoped(view.language):
        _fill_from_primer(view, builder, primer.content, mosque, night, max_duas)

    following = schedule.night(night.number + 1)
    if following is not None:
        view.next_range = builder.range(following.from_key, following.to_key)
    view.next_label = _next_label(view, language)
    return view


def nearest_ready_night(
    session: Session, schedule: Schedule, number: int, language: str
) -> int | None:
    """The night closest to ``number`` whose primer in ``language`` is ready to read.

    An earlier night wins a tie. None when no night of this schedule has one.
    """
    ready = {
        (from_key, to_key)
        for from_key, to_key in session.execute(
            select(Primer.from_key, Primer.to_key).where(
                Primer.language == language, Primer.status == Primer.READY
            )
        )
    }
    having = [n.number for n in schedule.nights if (n.from_key, n.to_key) in ready]
    if not having:
        return None
    return min(having, key=lambda other: (abs(other - number), other))


def _next_label(view: NightView, language: str) -> str:
    """The Share card's closing line: tomorrow's range, or that the khatm ends here."""
    if view.next_range is None:
        if view.is_tonight:
            key = "reader_closing_last_tonight"
        else:
            # A later night has not completed anything yet: "completes", not "completed".
            key = "reader_closing_last_later" if view.is_later else "reader_closing_last"
        return t(language, key)
    return t(language, "reader_closing_tomorrow" if view.is_tonight else "reader_closing_next")


def _fill_from_primer(
    view: NightView,
    builder: _Builder,
    content: dict,
    mosque: Mosque,
    night: Night,
    max_duas: int | None = MAX_DUAS_SHOWN,
) -> None:
    """Resolve a primer's keys and sentence numbers into text, hiding what is missing."""
    meta = builder.meta
    themes_raw = [_record(x) for x in _items(content.get("themes"))]
    listen_raw = [_record(x) for x in _items(content.get("listen_for"))]
    word_raw = _record(content.get("word"))

    # What data/hidden.txt names is taken out here, before anything is built
    # from it: no page, count, key, sheet or link downstream ever sees it.
    #
    # The lesson: a hidden one leaves the night as a night without a lesson.
    lesson_raw = _record(hidden.shown_lesson(_record(content.get("lesson"))))
    # The quotes "From the scholars": a theme keeps the ones that are left.
    deeper_raw = [
        [_record(q) for q in hidden.shown_quotes(_items(theme.get("deeper")))] for theme in themes_raw
    ]
    # Occasion reports: one named there stays hidden even if it is approved.
    occasions_raw = [
        x for x in (_record(x) for x in _items(content.get("occasions"))) if not hidden.is_hidden(_text(x.get("id")))
    ]
    # The du'a list: a hidden verse loses its place on it, and only that.
    dua_keys = [
        meta.normalize(k)
        for k in _items(content.get("duas"))
        if isinstance(k, str) and meta.in_range(k, night.from_key, night.to_key)
    ]
    dua_keys = hidden.shown_duas(list(dict.fromkeys(dua_keys)))  # keep order, drop repeats

    # A summary, one of its paragraphs or a question marked there goes the same
    # way. A section whose every paragraph is hidden goes with them, and the
    # parts are numbered below from what is left.
    detail_shape = hidden.shown_detail(
        _detail_shape(content.get("detail"), meta, night),
        meta.normalize(night.from_key),
        meta.normalize(night.to_key),
    )
    quiz_shape = hidden.shown_questions(_quiz_shape(content.get("quiz"), meta, night))

    # Every du'a verse is loaded, not only the first seven: the entries are
    # made from the verses that can be shown, and the count from the entries.
    verse_keys = {x.get("verse_key") for x in listen_raw} | set(dua_keys)
    verse_keys.add(word_raw.get("verse_key"))
    for question in quiz_shape or ():
        verse_keys.update(question["keys"])
    passage_ids = {lesson_raw.get("passage_id"), word_raw.get("passage_id")}
    passage_ids |= {x.get("passage_id") for x in occasions_raw}
    for quotes_raw in deeper_raw:
        passage_ids |= {q.get("passage_id") for q in quotes_raw}
    builder.load(
        {k for k in verse_keys if isinstance(k, str)},
        {i for i in passage_ids if isinstance(i, str)},
    )

    # Summary: two short paragraphs, split at the blank line. A sentence that
    # data/hidden.txt names is left out of its paragraph; with none named the
    # paragraphs are the stored ones, untouched (``hidden.shown_brief``).
    view.summary = tuple(
        hidden.shown_brief(
            hidden.brief_paragraphs(_text(content.get("summary"))),
            meta.normalize(night.from_key),
            meta.normalize(night.to_key),
        )
    )

    # Themes, each with up to two quotes "From the scholars".
    themes = []
    for raw, quotes_raw in zip(themes_raw, deeper_raw):
        title = _text(raw.get("title"))
        if not title:
            continue
        found = (builder.quote(q) for q in quotes_raw)
        shown = tuple(q for q in found if q is not None)[:MAX_THEME_QUOTES]
        start, end = builder.ref(raw.get("from_key")), builder.ref(raw.get("to_key"))
        if start is None or end is None:
            start = end = None
        # The gist, unless data/hidden.txt names it: the theme then keeps its
        # title, its verses and its quotes, and has no gist line anywhere.
        gist = hidden.shown_gist(_text(raw.get("gist")), *theme_id_keys(raw, meta))
        themes.append(ThemeView(len(themes) + 1, title, gist, start, end, shown))
    view.themes = tuple(themes)

    # Occasion reports: only with the mosque's switch on, and only once approved.
    occasions: dict[str, QuoteView] = {}
    if mosque.show_occasions:
        for raw in occasions_raw:
            ref = builder.ref(raw.get("verse_key"))
            if ref is None or ref.key in occasions or not approvals.is_approved(_text(raw.get("id"))):
                continue
            # Only a report that has a listen-for verse to sit under is built.
            if not any(builder.ref(x.get("verse_key")) == ref for x in listen_raw):
                continue
            quote = builder.quote(raw, needs_attribution=True)
            if quote is not None:
                occasions[ref.key] = quote

    # Listen-for verses.
    listen = []
    for raw in listen_raw:
        verse = builder.verse(raw.get("verse_key"), why=_text(raw.get("why")))
        if verse is None or any(v.ref.key == verse.ref.key for v in listen):
            continue
        verse.occasion = occasions.get(verse.ref.key)
        listen.append(verse)
    view.listen_for = tuple(listen)

    # The lesson.
    lesson_quote = builder.quote(lesson_raw) if lesson_raw else None
    if lesson_quote is not None:
        view.lesson = LessonView(builder.ref(lesson_raw.get("verse_key")), lesson_quote)

    # Du'as. A verse that is not stored cannot be shown, so it is left off the
    # list like a hidden one; what is left is grouped into entries (verses that
    # follow one another in one surah are one du'a). At most seven entries are
    # listed on the reader's sheet, then "and N more": every number counts entries.
    dua_verses = {key: verse for key in dua_keys if (verse := builder.verse(key)) is not None}
    runs = dua_runs([key for key in dua_keys if key in dua_verses], meta)
    listed_runs = runs if max_duas is None else runs[: max(max_duas, 0)]
    if listed_runs:
        entries = tuple(DuaEntry(tuple(dua_verses[key] for key in run)) for run in listed_runs)
        view.duas = DuasView(entries, total=len(runs), more=len(runs) - len(entries))

    # Surahs that begin tonight. Worked out from the range when the primer has no list.
    starting = meta.surahs_starting_in(night.from_key, night.to_key)
    listed = content.get("new_surahs")
    if isinstance(listed, list):
        starting = [n for n in starting if n in listed]
    view.new_surahs = tuple(builder.surah(n) for n in starting)

    # Word of the night.
    view.word = builder.word(word_raw) if word_raw else None

    # The in-depth summary: every section the hide list left, or none of it.
    if detail_shape:
        sections = []
        for number, item in enumerate(detail_shape, start=1):
            start, end = builder.ref(item["from_key"]), builder.ref(item["to_key"])
            inside = tuple(v for v in view.listen_for if meta.in_range(v.ref.key, start.key, end.key))
            sections.append(DetailSection(number, item["heading"], start, end, item["paragraphs"], inside))
        words = sum(len(text.split()) for s in sections for text in (s.heading, *s.paragraphs))
        minutes = max(1, int(words / READING_WORDS_A_MINUTE + 0.5))
        view.detail = DetailView(tuple(sections), minutes)

    # The quiz. A question is asked only when every verse behind its answer can
    # be shown with the named translation: that text is what the reader checks
    # the answer against.
    if quiz_shape:
        questions: list[QuizQuestion] = []
        for item in quiz_shape:
            verses = [builder.verse(key) for key in item["keys"]]
            # Where verses stand alone (no translation named), their Arabic is the evidence.
            needs_translation = builder.translation_id is not None
            if any(v is None or (needs_translation and v.translation is None) for v in verses):
                continue
            questions.append(
                QuizQuestion(
                    id=item["id"],
                    number=len(questions) + 1,
                    question=item["question"],
                    options=item["options"],
                    answer=item["answer"],
                    explain=item["explain"],
                    start=verses[0].ref,
                    end=verses[-1].ref,
                    verses=tuple(verses),
                )
            )
        if questions:
            view.quiz = QuizView(tuple(questions), _quiz_key(questions))

    # The last ten nights: du'a and dhikr quoted from the books, once approved.
    if moon.is_last_ten(night.number):
        for passage_id, passage in last_ten.passages().items():
            builder.passages.setdefault(passage_id, passage)
        shown = (builder.quote(raw, needs_attribution=True) for raw in last_ten.shown(builder.language))
        view.last_ten = tuple(q for q in shown if q is not None)

    view.quotes = tuple(builder.shown_quotes)
    view.has_audio = any(v.audio_url for v in view.listen_for) or any(
        v.audio_url for v in (view.duas.verses if view.duas else ())
    )
    cards = ["cover"]
    if view.summary:
        cards.append("summary")
    if view.themes:
        cards.append("themes")
    if view.listen_for or view.duas:
        cards.append("listen")
    if view.lesson:
        cards.append("lesson")
    cards.append("share")
    view.cards = tuple(cards)


# -- Past nights ---------------------------------------------------------------


def build_nights(
    session: Session, mosque: Mosque, schedule: Schedule, language: str = "en"
) -> NightsView:
    """The past nights list, newest first, with "Khatm complete" once it is."""
    language = pick_language(language)
    meta = get_meta()
    builder = _Builder(session, language, meta)
    ready = {
        (from_key, to_key)
        for from_key, to_key in session.execute(
            select(Primer.from_key, Primer.to_key).where(
                Primer.language == language, Primer.status == Primer.READY
            )
        )
    }
    rows = []
    for night in reversed(schedule.past_nights):
        span = builder.range(night.from_key, night.to_key)
        if span is None:
            continue
        rows.append(
            NightRow(
                number=night.number,
                label=night_label(night.number, language),
                range=span,
                progress=_progress(meta, night.from_key, night.to_key, language),
                ready=(night.from_key, night.to_key) in ready,
            )
        )
    complete = schedule.state == schedule_rules.COMPLETE
    ring = None
    if complete and schedule.nights:
        ring = moon.moon_ring(schedule.last_night, QUARTER_COUNT, QUARTER_COUNT, show_dots=False)
    return NightsView(
        language=language,
        direction=text_dir(language),
        mosque=_mosque_view(mosque),
        complete=complete,
        before=schedule.state == schedule_rules.BEFORE,
        tonight=schedule.tonight if schedule.state == schedule_rules.ACTIVE else None,
        rows=tuple(rows),
        moon=ring,
        lanterns=lanterns_view(mosque, schedule, language),
    )


# -- The large-print sheet --------------------------------------------------------
#
# Feature 13: one sheet, two sides at most, body text 16 pt or larger and
# Arabic 22 pt or larger. At those sizes a full night is often longer than two
# sides, and type cannot shrink to make room. So the sheet's length is
# estimated before it is drawn and, when it would run to a third side, parts
# are left out in a fixed order: the translator's footnotes, then the lesson
# quote, then the one-line gist under each theme, then the text of whichever
# listen-for verses do not fit (their references and reasons stay). The sheet
# says what was left out and gives the page's address.
#
# The numbers below describe app/static/css/print.css on US Letter, the
# shorter of the two common papers (A4 then has room to spare). They lean a
# little towards over-estimating, so a sheet that is said to fit does fit.


@dataclass(frozen=True)
class _SheetType:
    """How much one language's text takes on paper (points; characters per line)."""

    body_chars: int
    body_line: float
    small_chars: int
    small_line: float
    head: float  # mosque, night and range, with the rule under them
    heading: float  # a section heading and the space above it


_SHEET_TYPE = {
    "en": _SheetType(body_chars=72, body_line=21.6, small_chars=100, small_line=16.8, head=84.0, heading=37.0),
    "ur": _SheetType(body_chars=82, body_line=33.6, small_chars=110, small_line=25.2, head=127.0, heading=52.0),
    # Noto Sans Arabic (drawn at 88%) at 16 pt with the line height print.css gives
    # Arabic. Its lines run about 5% wider than Amiri's, for which 76 and 104 were set.
    "ar": _SheetType(body_chars=72, body_line=30.4, small_chars=99, small_line=22.4, head=112.0, heading=48.0),
}
_QURAN_CHARS, _QURAN_LINE = 51, 41.8  # Amiri Quran, 22 pt
#: The KFGQPC Hafs font drawn at 108% (fonts.css): 5% wider than Amiri Quran.
_HAFS_CHARS = 48
#: Digital Khatt IndoPak at 22 pt. A reader's choice of script is not known
#: when the sheet is planned, so a verse takes the room of the longer of the two.
_INDOPAK_CHARS = 46
_BOOK_CHARS, _BOOK_LINE = 59, 38.5  # Noto Sans Arabic at 88%, 22 pt (62 for Amiri)
_INLINE_ARABIC_WIDTH = 1.4  # a 22 pt Arabic letter inside 16 pt text

#: Two sides of US Letter inside the stylesheet's 10 mm margins, in points,
#: less the room lost where a block moves whole to the next side.
PRINT_BUDGET = 2 * (792 - 2 * 28.35) - 110


@dataclass(frozen=True)
class PrintPlan:
    """What the large-print sheet shows so that it fits on two sides."""

    show_notes: bool = True  # the translator's footnotes under each verse
    show_lesson: bool = True  # the lesson quote (when the night has one)
    show_gists: bool = True  # the one-line gist under each theme
    #: Which listen-for verses (counted from 0) print with their Arabic and
    #: translation; None means all of them. The others print as a reference.
    verse_texts: frozenset[int] | None = None
    points: float = 0.0  # estimated length of the sheet as planned
    budget: float = PRINT_BUDGET

    @property
    def fits(self) -> bool:
        return self.points <= self.budget

    def prints_text(self, index: int) -> bool:
        """Whether the listen-for verse at this place (from 0) prints with its text."""
        return self.verse_texts is None or index in self.verse_texts


def _printed_width(text: str) -> int:
    """Characters that take room on a line: vowel marks and invisible signs take none."""
    return sum(1 for c in text or "" if unicodedata.category(c)[0] != "M" and unicodedata.category(c) != "Cf")


def _printed_lines(text: str, per_line: int, extra: float = 0.0) -> int:
    return max(1, math.ceil((_printed_width(text) + extra) / per_line))


def _quran_lines(verse: VerseView) -> int:
    """The lines a verse takes on the sheet in whichever script the reader picked."""
    lines = _printed_lines(verse.arabic, _HAFS_CHARS if verse.hafs else _QURAN_CHARS)
    if verse.indopak:
        lines = max(lines, _printed_lines(verse.indopak, _INDOPAK_CHARS))
    return lines


def _has_notes(view: NightView) -> bool:
    return any(v.translation and v.translation.footnotes for v in view.listen_for)


def estimate_print(
    view: NightView,
    *,
    notes: bool = True,
    lesson: bool = True,
    gists: bool = True,
    verse_texts: frozenset[int] | None = None,
) -> dict[str, float]:
    """The printed length of each part of the sheet, in points (an estimate that leans long)."""
    kind = _SHEET_TYPE.get(view.language, _SHEET_TYPE["en"])

    def body(text: str, extra: float = 0.0) -> float:
        return _printed_lines(text, kind.body_chars, extra) * kind.body_line

    def small(text: str) -> float:
        return _printed_lines(text, kind.small_chars) * kind.small_line

    parts = {"head": kind.head, "summary": 0.0, "themes": 0.0, "listen": 0.0, "lesson": 0.0}
    if view.summary:
        parts["summary"] = kind.heading + sum(body(p) for p in view.summary) + 5 * (len(view.summary) - 1)
    if view.themes:
        parts["themes"] = kind.heading + sum(
            body(f"{theme.title} (000:000 - 000:000)") + (body(theme.gist) if gists and theme.gist else 0) + 2
            for theme in view.themes
        )
    if view.listen_for:
        total = kind.heading + kind.small_line + 3  # the heading, and the translation's name
        for index, verse in enumerate(view.listen_for):
            total += body(f"{verse.ref.label} - {verse.why}") + 14
            if verse_texts is not None and index not in verse_texts:
                continue
            total += _quran_lines(verse) * _QURAN_LINE
            if verse.translation:
                total += body(verse.translation.plain) + 2
                if notes and verse.translation.footnotes:
                    total += 3 + sum(small(note) for note in verse.translation.footnotes)
        parts["listen"] = total
    if view.lesson and lesson:
        q = view.lesson.quote
        arabic = sum(_printed_width(text) for text, is_arabic in q.translation_parts if is_arabic)
        label = t(view.language, "reader_app_translation")
        parts["lesson"] = (
            kind.heading
            + (body(q.lead_in) if q.lead_in else 0)
            + 4
            + _printed_lines(q.arabic, _BOOK_CHARS) * _BOOK_LINE
            + (body(f"{label}: {q.translation}", arabic * (_INLINE_ARABIC_WIDTH - 1)) if q.translation else 0)
            + (small(q.citation.line) + 3 if q.citation.line else 0)
            + kind.small_line
            + 3
        )
    made = t(view.language, print_made_key(view), translation=view.translation_name, source=view.ai_source_name)
    parts["foot"] = 14 + small(made) + kind.small_line + 3
    left_out = (
        (not notes and _has_notes(view))
        or (not lesson and view.lesson is not None)
        or (not gists and any(theme.gist for theme in view.themes))
        or (verse_texts is not None and len(verse_texts) < len(view.listen_for))
    )
    if left_out:
        parts["foot"] += 2 * kind.small_line
    return parts


def print_made_key(view: NightView) -> str:
    """The large-print sheet's line on how the night was made, for this page."""
    if view.language == SOURCE_LANGUAGE:
        return "reader_print_made"
    return "reader_print_made_translated" if view.shows_translation else "reader_print_made_alone"


def plan_print(view: NightView, budget: float = PRINT_BUDGET) -> PrintPlan:
    """Choose what the large-print sheet shows: everything, if it fits on two sides.

    Otherwise parts are left out one after another until it fits: the
    translator's footnotes, then the lesson quote, then the gist under each
    theme. If the night is still too long, the listen-for verses print with
    their text only as far as there is room, taken in order; the rest keep
    their reference and their reason (and whatever was left out earlier comes
    back if a long verse's going has made room for it). The summary, the theme
    titles and the verse references always print.
    """

    def planned(**choices) -> PrintPlan:
        plan = PrintPlan(**choices, budget=budget)
        points = sum(
            estimate_print(
                view,
                notes=plan.show_notes,
                lesson=plan.show_lesson,
                gists=plan.show_gists,
                verse_texts=plan.verse_texts,
            ).values()
        )
        return PrintPlan(**choices, points=round(points, 1), budget=budget)

    steps: list[dict] = [{}]
    if _has_notes(view):
        steps.append({"show_notes": False})
    if view.lesson:
        steps.append({**steps[-1], "show_lesson": False})
    if any(theme.gist for theme in view.themes):
        steps.append({**steps[-1], "show_gists": False})
    plan = planned()
    for step in steps:
        plan = planned(**step)
        if plan.fits:
            return plan
    if not view.listen_for:
        return plan
    # Still too long: give each verse its text only while there is room.
    choices = dict(steps[-1])
    kept: frozenset[int] = frozenset()
    plan = planned(**choices, verse_texts=kept)
    for index in range(len(view.listen_for)):
        with_this = planned(**choices, verse_texts=kept | {index})
        if with_this.fits:
            kept, plan = kept | {index}, with_this
    # A long verse that had to go may leave room for what went before it: put
    # back what fits, the most useful first.
    for part in ("show_gists", "show_lesson", "show_notes"):
        if choices.get(part) is False:
            with_part = planned(**{**choices, part: True}, verse_texts=kept)
            if with_part.fits:
                choices[part], plan = True, with_part
    return plan


def night_date(mosque: Mosque, number: int) -> date | None:
    """The calendar date of a night's evening, or None for the demo (its night is fixed)."""
    if mosque.is_demo:
        return None
    return mosque.first_night + timedelta(days=number - 1)


__all__ = [
    "BEFORE",
    "COMPLETE",
    "DetailView",
    "DuaEntry",
    "DuasView",
    "FAILED",
    "PAST",
    "PREPARING",
    "PRINT_BUDGET",
    "TONIGHT",
    "NightView",
    "NightsView",
    "PrintPlan",
    "QuizView",
    "QuoteView",
    "VerseView",
    "build_night",
    "build_nights",
    "dua_runs",
    "estimate_print",
    "find_primer",
    "format_date",
    "format_time",
    "mark_arabic",
    "nearest_ready_night",
    "night_label",
    "plan_print",
    "theme_id_keys",
    "trust_line",
]
