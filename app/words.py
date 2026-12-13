"""The Words pages (Qasim, 12 Dec 2026): the Quran's words, taught in tonight's verses.

Everything here is counted from files, never written by a model:

- ``data/words/lexicon.json`` (scripts/build_words.py): every word's lemma, root
  and joined pieces from the Quranic Arabic Corpus 0.4 (corpus.quran.com, used
  under its terms: named and linked on every page that shows it), every lemma
  ranked by how many of the Quran's 77,429 words it accounts for, with a meaning
  (QUL's English word by word, the Quran Foundation's Urdu) and a sound (the
  Quran Foundation's transliteration) taken from one real occurrence.
- ``data/words/phrases.json``: runs of words the Quran repeats word for word.
- ``data/words/find.json``: every distinct sound of a word, for "Find a word".
- ``data/qf/word-data.json`` (scripts/fetch_word_data.py): each word's sound,
  Urdu meaning, and its start and end in the reciter's recording.
- ``data/qul/english-wbw-translation.json``: each word's English meaning.

Words are numbered as the Quran Foundation API numbers them (QUL's word-by-word
file uses the same numbers). The verse text a page shows is the stored verse
(``verse.text_hafs``, ``verse.indopak_words``) cut into those words; where a
script has a different number of words than the data (seven verses in the QPC
Hafs text), that verse is shown whole and no word in it is marked or lit.
"""

from __future__ import annotations

import json
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Verse
from .quran_meta import QuranMeta, get_meta

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "words"
WORD_DATA = ROOT / "data" / "qf" / "word-data.json"
WBW = ROOT / "data" / "qul" / "english-wbw-translation.json"

#: Where a single word's recording is played from: the host the Quran.com site
#: itself uses for word-by-word audio (quran/quran.com-frontend-next,
#: src/utils/audio.ts, getWordByWordAudioUrl), read 12 Dec 2026. The API
#: sends the path ("wbw/001_002_001.mp3") without a host.
WORD_AUDIO_BASE = "https://audio.qurancdn.com/"

#: The common words: the lemmas that account for the most of the Quran's words.
COMMON_COUNT = 100
#: Words shown on each side of a common word, in its example from the verses.
EXAMPLE_AROUND = 4
#: "The ten words that carry it".
KEY_COUNT = 10
#: Parts of speech that are a passage's content (the corpus's tags): noun, verb,
#: adjective, proper noun. Particles and pronouns are the common words' work.
CONTENT = frozenset({"N", "V", "ADJ", "PN"})

#: The joined pieces a page teaches, in the order shown, and the meaning key for each.
PIECES = (
    "wa", "fa", "bi", "li", "la", "ka", "al", "a", "sa", "ya",
    "~hu", "~ha", "~hum", "~huma", "~hunna", "~ka", "~ki", "~kum", "~kuma", "~kunna",
)

#: Marks in the QPC Hafs text that tell the reciter he may (or must) stop, and the
#: "do not stop" mark: taken off the end of a word or phrase shown out of its verse.
_STOP_MARKS = "ۖۗۘۙۚۛ"

#: The corpus's name and link, as its terms ask them shown: on the Credits page
#: (``routes/credits.py``), which every reader page reaches from its language menu.
CORPUS_NAME = "Quranic Arabic Corpus"
CORPUS_URL = "https://corpus.quran.com"


# -- the data -------------------------------------------------------------------


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def lexicon() -> dict:
    return _load(DATA / "lexicon.json")


@lru_cache(maxsize=1)
def word_data() -> dict:
    return _load(WORD_DATA)


@lru_cache(maxsize=1)
def english() -> dict[str, str]:
    """QUL's English word by word, without the verse-end marks."""
    data = _load(WBW)
    lex = lexicon()
    out = {}
    for key, words in lex["verses"].items():
        count = len(words)
        # A verse whose words QUL numbers differently has no meanings here (three verses).
        if f"{key}:{count + 2}" in data:
            continue
        for p in range(1, count + 1):
            out[f"{key}:{p}"] = data.get(f"{key}:{p}", "")
    return out


@lru_cache(maxsize=1)
def phrases() -> tuple[tuple[int, tuple[str, ...]], ...]:
    """(number of words, places as "surah:ayah:first word"), most said first."""
    return tuple((int(n), tuple(at)) for n, at in _load(DATA / "phrases.json")["phrases"])


@lru_cache(maxsize=1)
def _phrases_by_verse() -> dict[str, tuple[int, ...]]:
    out: dict[str, list[int]] = defaultdict(list)
    for i, (_n, at) in enumerate(phrases()):
        for place in at:
            key = place.rsplit(":", 1)[0]
            if not out[key] or out[key][-1] != i:
                out[key].append(i)
    return {k: tuple(v) for k, v in out.items()}


@lru_cache(maxsize=1)
def find_index() -> list[list]:
    return _load(DATA / "find.json")["entries"]


def word_count(key: str) -> int:
    """How many words the verse has (the Quran Foundation's numbering), or 0."""
    return len(lexicon()["verses"].get(key, ()))


def word_audio(loc: str) -> str:
    """The recording of one word: "2:255:1" -> .../wbw/002_255_001.mp3."""
    s, a, p = (int(x) for x in loc.split(":"))
    return f"{WORD_AUDIO_BASE}wbw/{s:03d}_{a:03d}_{p:03d}.mp3"


def sound(loc: str) -> str:
    key, p = loc.rsplit(":", 1)
    sounds = (word_data()["verses"].get(key) or {}).get("translit") or []
    i = int(p) - 1
    return sounds[i] if 0 <= i < len(sounds) else ""


def meaning(loc: str, language: str) -> tuple[str, str]:
    """A word's meaning where it stands, and the language it is in.

    English pages: QUL's English. Urdu pages: the Quran Foundation's Urdu, or the
    English when it has none. Arabic pages: the English (no Arabic word-by-word
    source is stored), marked as English by the page.
    """
    if language == "ur":
        key, p = loc.rsplit(":", 1)
        urdu = (word_data()["verses"].get(key) or {}).get("ur") or []
        i = int(p) - 1
        if 0 <= i < len(urdu) and urdu[i].strip():
            return urdu[i].strip(), "ur"
    text = english().get(loc, "").strip()
    return (text, "en") if text else ("", language)


def timings(key: str) -> tuple[str, tuple[tuple[int, int, int], ...]]:
    """The verse's recording and, for each word, (position, start ms, end ms)."""
    row = word_data()["verses"].get(key) or {}
    return row.get("audio") or "", tuple(tuple(s) for s in row.get("segments") or ())


def recitation() -> dict:
    return word_data().get("recitation") or {}


def bare(text: str) -> str:
    """Arabic letters only (vowels and Quranic marks taken off), for a root or a short sign."""
    return "".join(c for c in text if unicodedata.category(c) == "Lo")


def root_letters(root: str) -> str:
    """A root as its letters with spaces between: "رحم" -> "ر ح م"."""
    return " ".join(bare(root))


def strip_stop(text: str) -> str:
    """A word or phrase shown out of its verse: no quarter sign before it, no pause mark after it."""
    if text.startswith("\u06de"):
        text = text[1:]
    return text.strip().rstrip(_STOP_MARKS + " ")


def _has_letter(token: str) -> bool:
    return any(unicodedata.category(c).startswith("L") for c in token)


def units(text: str | None, count: int, given: list[str] | None = None) -> tuple[str, ...] | None:
    """A stored verse cut into its words, numbered as the word data numbers them.

    ``given`` is the script's own words in order, when stored (IndoPak); otherwise
    the text is cut at its spaces. A piece with no letter (a pause sign, the
    quarter sign, the verse's number) stays with the word beside it. The verse's
    number, joined by a no-break space, is left off. None when the script has a
    different number of words.
    """
    if not text and not given:
        return None
    tokens = list(given) if given else text.replace(" ", " ").split(" ")
    words: list[str] = []
    waiting = ""
    for token in tokens:
        token = token.strip()
        if not token:
            continue
        if not _has_letter(token):
            if any(c.isdigit() for c in token):
                continue  # the verse's number (in IndoPak, after its end sign)
            if words:
                words[-1] += " " + token
            else:
                waiting += token + " "
            continue
        words.append(waiting + token)
        waiting = ""
    return tuple(words) if len(words) == count and count else None


# -- shapes a page receives -------------------------------------------------------


@dataclass(frozen=True)
class Written:
    """A word as the page shows it: the QPC Hafs form, and the IndoPak one when stored."""

    hafs: str
    indopak: str = ""


@dataclass(frozen=True)
class Place:
    """A verse that holds the word, as "surah:ayah" and a reference to show."""

    key: str
    ref: object  # viewmodel.VerseRef


@dataclass(frozen=True)
class KeyWord:
    rank: int  # its place among all the Quran's lemmas, from 1
    lemma: str
    root: str  # "ر ح م", or "" for a word with no root
    count: int  # times tonight
    total: int  # times in the Quran
    written: Written  # where it first comes tonight
    sound: str
    meaning: str
    meaning_lang: str
    audio: str
    loc: str
    places: tuple[Place, ...] = ()
    more_places: int = 0


@dataclass(frozen=True)
class CommonWord:
    rank: int
    lemma: str
    root: str
    meaning: str
    meaning_lang: str
    sound: str
    total: int
    count: int  # times tonight
    #: Where it first comes tonight: the verse cut around it, (text, marked) pieces.
    example: tuple[tuple[str, bool], ...] = ()
    example_indopak: tuple[tuple[str, bool], ...] = ()
    example_ref: object = None
    example_meaning: str = ""
    example_meaning_lang: str = ""
    audio: str = ""


@dataclass(frozen=True)
class Piece:
    code: str
    sign: str  # its letters, e.g. "و" or "ال"
    suffix: bool
    count: int  # tonight
    total: int  # in the Quran
    example: Written | None = None
    example_ref: object = None


@dataclass(frozen=True)
class PhraseWord:
    written: Written
    meaning: str
    meaning_lang: str


@dataclass(frozen=True)
class Phrase:
    words: tuple[PhraseWord, ...]
    #: The words' meanings in order, a meaning that several words share said once
    #: (the word-by-word source gives an idiom's meaning to each of its words).
    meaning: str
    meaning_lang: str
    total: int  # times in the Quran
    count: int  # times tonight
    here: tuple[Place, ...]
    elsewhere: tuple[Place, ...]
    more: int  # places elsewhere not listed
    whole: bool  # the words could be cut from the verse (else it is not shown)


@dataclass
class NightWords:
    total: int = 0  # words in the range
    keys: tuple[KeyWord, ...] = ()
    keys_share: int = 0  # percent of the range's words the key words account for
    common: tuple[CommonWord, ...] = ()
    common_count: int = 0  # words in the range that are one of the common words
    common_share: int = 0
    common_quran_share: int = 0  # percent of the whole Quran
    common_known: int = 0  # of the 100, how many occur in the range
    pieces: tuple[Piece, ...] = ()
    pieces_count: int = 0  # words in the range with a piece joined to them
    phrases: tuple[Phrase, ...] = ()
    #: The range's distinct sounds, for "Find a word" (the page holds them, so a
    #: search of tonight's words needs nothing more).
    find: list = field(default_factory=list)


# -- building a range's view --------------------------------------------------------


def _percent(part: int, whole: int) -> int:
    return round(100 * part / whole) if whole else 0


class _Range:
    """The stored verses of one range, cut into words."""

    def __init__(self, session: Session, from_key: str, to_key: str, meta: QuranMeta):
        self.meta = meta
        self.keys = meta.keys(from_key, to_key)
        rows = {
            v.verse_key: v
            for v in session.scalars(
                select(Verse).where(Verse.idx.between(meta.index(from_key), meta.index(to_key)))
            )
        }
        self.rows = rows
        self.hafs: dict[str, tuple[str, ...] | None] = {}
        self.indopak: dict[str, tuple[str, ...] | None] = {}
        for key in self.keys:
            row = rows.get(key)
            count = word_count(key)
            self.hafs[key] = units(row.text_hafs, count) if row is not None and row.text_hafs else None
            self.indopak[key] = (
                units(row.text_indopak, count, row.indopak_words)
                if row is not None and (row.indopak_words or row.text_indopak)
                else None
            )

    def written(self, loc: str, *, out_of_verse: bool = True) -> Written | None:
        key, p = loc.rsplit(":", 1)
        i = int(p) - 1
        hafs = self.hafs.get(key)
        if not hafs:
            return None
        indopak = self.indopak.get(key)
        cut = strip_stop if out_of_verse else (lambda x: x)
        return Written(cut(hafs[i]), cut(indopak[i]) if indopak else "")

    def marked(self, loc: str, script: str = "hafs", around: int = EXAMPLE_AROUND) -> tuple[tuple[str, bool], ...]:
        """The words round the word at ``loc``, cut from its verse: (text, marked) pieces.

        At most ``around`` words on each side; where the verse goes on, an
        ellipsis says so. The words are the stored verse's own.
        """
        key, p = loc.rsplit(":", 1)
        i = int(p) - 1
        words = (self.hafs if script == "hafs" else self.indopak).get(key)
        if not words:
            return ()
        start, stop = max(0, i - around), min(len(words), i + around + 1)
        before = ("\u2026 " if start > 0 else "") + " ".join(words[start:i])
        after = " ".join(words[i + 1:stop]) + (" \u2026" if stop < len(words) else "")
        return tuple(
            (text.strip(), mark)
            for text, mark in ((before, False), (words[i], True), (after, False))
            if text.strip()
        )


def build(session: Session, from_key: str, to_key: str, language: str, builder) -> NightWords:
    """Everything the Words page shows for a range of verses.

    ``builder`` is a ``viewmodel._Builder`` for the page's language (for verse
    references with their surah names).
    """
    meta = get_meta()
    lex = lexicon()
    lemmas = lex["lemmas"]
    rng = _Range(session, from_key, to_key, meta)

    counts: Counter = Counter()
    first: dict[int, list[str]] = defaultdict(list)  # lemma -> its first places (locs)
    #: lemma -> sound -> [times, first place], for words with nothing joined to them
    plain_forms: dict[int, dict[str, list]] = defaultdict(dict)
    verses_with: dict[int, list[str]] = defaultdict(list)
    piece_counts: Counter = Counter()
    piece_first: dict[str, str] = {}
    joined = 0
    total = 0
    for key in rng.keys:
        ranks = lex["verses"].get(key) or []
        pieces = lex["pieces"].get(key) or []
        for p, rank in enumerate(ranks, start=1):
            total += 1
            loc = f"{key}:{p}"
            if rank >= 0:
                counts[rank] += 1
                # Its first place in a verse that the shown script cuts into these words.
                if not first[rank] and rng.hafs.get(key):
                    first[rank].append(loc)
                if not verses_with[rank] or verses_with[rank][-1] != key:
                    verses_with[rank].append(key)
            joined_here = pieces[p - 1] if p - 1 < len(pieces) else ""
            if rank >= 0 and not joined_here:
                heard = sound(loc)
                if heard:
                    form = plain_forms[rank].setdefault(heard, [0, loc])
                    form[0] += 1
            codes = [c for c in (joined_here.split(".") if joined_here else []) if c in PIECES]
            if codes:
                joined += 1
            for code in codes:
                piece_counts[code] += 1
                if rng.hafs.get(key):
                    piece_first.setdefault(code, loc)

    view = NightWords(total=total)
    if not total:
        return view

    def places(rank: int, limit: int = 3) -> tuple[tuple[Place, ...], int]:
        keys = verses_with[rank]
        shown = tuple(Place(k, builder.ref(k)) for k in keys[:limit])
        return shown, max(0, len(keys) - limit)

    # The ten words that carry the range: its commonest content words.
    content = [r for r in counts if lemmas[r][2] in CONTENT]
    content.sort(key=lambda r: (-counts[r], lemmas[r][3], r))
    keys: list[KeyWord] = []
    for rank in content:
        if len(keys) == KEY_COUNT:
            break
        # Shown as it is said most often tonight with nothing joined to it, else as it first comes.
        forms = sorted(plain_forms[rank].values(), key=lambda f: -f[0])
        written, loc = None, ""
        for candidate in [f[1] for f in forms] + list(first.get(rank, ())):
            written = rng.written(candidate)
            if written is not None:
                loc = candidate
                break
        if written is None:
            continue  # every place of it is in a verse the script cuts differently
        text, text_lang = meaning(loc, language)
        shown, more = places(rank)
        keys.append(
            KeyWord(
                rank=rank + 1,
                lemma=lemmas[rank][0],
                root=root_letters(lemmas[rank][1]),
                count=counts[rank],
                total=lemmas[rank][3],
                written=written,
                sound=sound(loc),
                meaning=text,
                meaning_lang=text_lang,
                audio=word_audio(loc),
                loc=loc,
                places=shown,
                more_places=more,
            )
        )
    view.keys = tuple(keys)
    view.keys_share = _percent(sum(k.count for k in keys), total)

    # The Quran's hundred commonest words, with what tonight holds of each.
    common: list[CommonWord] = []
    for rank in range(min(COMMON_COUNT, len(lemmas))):
        lemma, root, _pos, quran_total, en, ur, lemma_sound, _at = lemmas[rank]
        if language == "ur" and ur:
            text, text_lang = ur, "ur"
        else:
            text, text_lang = en, "en"
        example: tuple = ()
        example_indopak: tuple = ()
        example_ref = None
        example_meaning, example_lang = "", ""
        audio = ""
        if first.get(rank):
            loc = first[rank][0]
            example = rng.marked(loc)
            example_indopak = rng.marked(loc, "indopak") if example else ()
            example_ref = builder.ref(loc.rsplit(":", 1)[0])
            example_meaning, example_lang = meaning(loc, language)
            audio = word_audio(loc)
        common.append(
            CommonWord(
                rank=rank + 1,
                lemma=lemma,
                root=root_letters(root),
                meaning=text,
                meaning_lang=text_lang,
                sound=lemma_sound,
                total=quran_total,
                count=counts.get(rank, 0),
                example=example,
                example_indopak=example_indopak,
                example_ref=example_ref,
                example_meaning=example_meaning,
                example_meaning_lang=example_lang,
                audio=audio,
            )
        )
    view.common = tuple(common)
    view.common_count = sum(c.count for c in common)
    view.common_share = _percent(view.common_count, total)
    view.common_quran_share = _percent(sum(c.total for c in common), lex["total_words"])
    view.common_known = sum(1 for c in common if c.count)

    # The small pieces joined to words: and, so, with, the, him, them ...
    forms = lex.get("piece_forms") or {}
    quran_counts = lex.get("piece_counts") or {}
    pieces: list[Piece] = []
    for code in PIECES:
        if not piece_counts.get(code):
            continue
        loc = piece_first.get(code)
        pieces.append(
            Piece(
                code=code,
                sign=bare(forms.get(code, "")),
                suffix=code.startswith("~"),
                count=piece_counts[code],
                total=int(quran_counts.get(code, 0)),
                example=rng.written(loc) if loc else None,
                example_ref=builder.ref(loc.rsplit(":", 1)[0]) if loc else None,
            )
        )
    pieces.sort(key=lambda piece: -piece.count)
    view.pieces = tuple(pieces)
    view.pieces_count = joined

    view.phrases = tuple(_phrases(rng, language, builder))
    view.find = _find_entries(rng, language)
    return view


#: The most phrases a page lists, and the most other places listed under each.
MAX_PHRASES = 12
MAX_ELSEWHERE = 6


def _phrases(rng: _Range, language: str, builder) -> list[Phrase]:
    meta = rng.meta
    inside = set(rng.keys)
    seen: set[int] = set()
    found: list[tuple[int, int, int, int]] = []  # (-total, -here, -length, index)
    for key in rng.keys:
        for i in _phrases_by_verse().get(key, ()):
            if i in seen:
                continue
            seen.add(i)
            n, at = phrases()[i]
            here = [p for p in at if p.rsplit(":", 1)[0] in inside]
            found.append((-len(at), -len(here), -n, i))
    found.sort()
    out: list[Phrase] = []
    for _neg_total, _neg_here, _neg_n, i in found:
        if len(out) == MAX_PHRASES:
            break
        n, at = phrases()[i]
        here = [p for p in at if p.rsplit(":", 1)[0] in inside]
        start = here[0]
        key, p = start.rsplit(":", 1)
        p = int(p)
        hafs = rng.hafs.get(key)
        if not hafs:
            continue
        indopak = rng.indopak.get(key)
        words = []
        for j in range(p, p + n):
            loc = f"{key}:{j}"
            text, text_lang = meaning(loc, language)
            last = j == p + n - 1
            cut = strip_stop if last else (lambda x: x)
            words.append(
                PhraseWord(
                    Written(cut(hafs[j - 1]), cut(indopak[j - 1]) if indopak else ""),
                    text,
                    text_lang,
                )
            )
        glosses: list[str] = []
        for w in words:
            if w.meaning and (not glosses or glosses[-1] != w.meaning):
                glosses.append(w.meaning)
        langs = {w.meaning_lang for w in words if w.meaning}
        here_keys = list(dict.fromkeys(x.rsplit(":", 1)[0] for x in here))
        other_keys = list(dict.fromkeys(x.rsplit(":", 1)[0] for x in at if x.rsplit(":", 1)[0] not in inside))
        out.append(
            Phrase(
                words=tuple(words),
                meaning=" ".join(glosses),
                meaning_lang=langs.pop() if len(langs) == 1 else "en",
                total=len(at),
                count=len(here),
                here=tuple(Place(k, builder.ref(k)) for k in here_keys),
                elsewhere=tuple(Place(k, builder.ref(k)) for k in other_keys[:MAX_ELSEWHERE]),
                more=max(0, len(other_keys) - MAX_ELSEWHERE),
                whole=True,
            )
        )
    del meta
    return out


def _find_entries(rng: _Range, language: str) -> list[list]:
    """The range's distinct sounds: [sound, letters, written, meaning, meaning's language, times here, first place, times in the Quran].

    The last is looked up in the whole Quran's index.
    """
    totals = {e[0]: e[5] for e in find_index()}
    plain = {e[0]: e[1] for e in find_index()}
    out: dict[str, list] = {}
    for key in rng.keys:
        sounds = (word_data()["verses"].get(key) or {}).get("translit") or []
        for p, s in enumerate(sounds, start=1):
            if not s:
                continue
            if s in out:
                out[s][5] += 1
                continue
            loc = f"{key}:{p}"
            written = rng.written(loc)
            text, text_lang = meaning(loc, language)
            out[s] = [s, plain.get(s, ""), written.hafs if written else "", text, text_lang, 1, loc, totals.get(s, 1)]
    return sorted(out.values(), key=lambda e: -e[5])


def find_entries(language: str) -> list[list]:
    """The whole Quran's distinct sounds, in the same shape as a range's."""
    out = []
    for s, letters, written, en, ur, count, loc in find_index():
        if language == "ur" and ur:
            text, text_lang = ur, "ur"
        else:
            text, text_lang = en, "en"
        out.append([s, letters, written, text, text_lang, count, loc, count])
    return out


def parse_range(from_key: str | None, to_key: str | None) -> tuple[str, str] | None:
    """A range a page without a mosque may show (``/words``, ``/listen``), or None.

    Both keys must be real verses, in reading order, and the range may run no
    further than a night may (``nights.max_end``: twelve quarters from its start).
    """
    from .nights import max_end

    meta = get_meta()
    if not from_key or not to_key or not meta.is_valid(from_key) or not meta.is_valid(to_key):
        return None
    start, end = meta.normalize(from_key), meta.normalize(to_key)
    if meta.index(start) > meta.index(end) or meta.index(end) > meta.index(max_end(start, meta)):
        return None
    return start, end
