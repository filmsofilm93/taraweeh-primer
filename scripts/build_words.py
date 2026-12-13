"""Build the Words pages' data (data/words/) from files already in the repository.

Nothing in data/words/ is typed by hand or written by a model. This script
reads:

  - data/qac/quranic-corpus-morphology-0.4.txt: the Quranic Arabic Corpus
    (Kais Dukes, corpus.quran.com), a verbatim copy: each word's lemma, root,
    part of speech and the small pieces joined to it (and, so, with, the ...).
    Its terms allow use in any app that names it and links to corpus.quran.com.
  - data/qul/english-wbw-translation.json: QUL's English word-by-word meanings.
  - data/qul/qpc-hafs.json: the Uthmani text, split into words for display.
  - data/qf/word-data.json: each word's transliteration, Urdu meaning and its
    time in the reciter's recording, from the Quran Foundation API
    (scripts/fetch_word_data.py).

and writes:

  - data/words/lexicon.json: every lemma ranked by how many of the Quran's
    words it accounts for, with its root, a meaning and a sound taken from one
    real occurrence; and for every verse, each word's lemma and joined pieces.
  - data/words/phrases.json: runs of words the Quran repeats word for word,
    with every place each run occurs.

Words are counted the way the Quran Foundation API numbers them (the same
numbers as QUL's word-by-word file), 77,429 in all.

Usage:
    python scripts/build_words.py
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

QAC = ROOT / "data" / "qac" / "quranic-corpus-morphology-0.4.txt"
WBW = ROOT / "data" / "qul" / "english-wbw-translation.json"
HAFS = ROOT / "data" / "qul" / "qpc-hafs.json"
QF = ROOT / "data" / "qf" / "word-data.json"
OUT = ROOT / "data" / "words"

#: Extended Buckwalter, as the Quranic Arabic Corpus writes Arabic (corpus.quran.com/java/buckwalter.jsp).
BUCKWALTER = {
    "'": "ء", ">": "أ", "&": "ؤ", "<": "إ", "}": "ئ", "A": "ا",
    "b": "ب", "p": "ة", "t": "ت", "v": "ث", "j": "ج", "H": "ح",
    "x": "خ", "d": "د", "*": "ذ", "r": "ر", "z": "ز", "s": "س",
    "$": "ش", "S": "ص", "D": "ض", "T": "ط", "Z": "ظ", "E": "ع",
    "g": "غ", "_": "ـ", "f": "ف", "q": "ق", "k": "ك", "l": "ل",
    "m": "م", "n": "ن", "h": "ه", "w": "و", "Y": "ى", "y": "ي",
    "F": "ً", "N": "ٌ", "K": "ٍ", "a": "َ", "u": "ُ", "i": "ِ",
    "~": "ّ", "o": "ْ", "^": "ٓ", "#": "ٔ", "`": "ٰ", "{": "ٱ",
    ":": "ۜ", "@": "۟", '"': "۠", "[": "ۢ", ";": "ۣ", ",": "ۥ",
    ".": "ۦ", "!": "ۨ", "-": "۪", "+": "۫", "%": "۬", "]": "ۭ",
}
#: The Buckwalter letters (no vowel or Quranic mark), for comparing words by their letters.
LETTERS = set("'><&}AbptvjHxd*rzs$SDTZEg_fqklmnhwYy{")
LETTERS.discard("_")

#: Parts of speech that are "content": the words a passage is about.
CONTENT = {"N", "V", "ADJ", "PN"}

#: The small pieces that join a word, by the corpus's prefix and suffix tags.
PREFIXES = {
    "w:CONJ+": "wa", "w:REM+": "wa", "w:CIRC+": "wa", "w:SUP+": "wa", "w:COM+": "wa",
    "w:P+": "wa_oath",
    "f:REM+": "fa", "f:CONJ+": "fa", "f:RSLT+": "fa", "f:SUP+": "fa", "f:CAUS+": "fa",
    "bi+": "bi", "ta+": "ta_oath",
    "l:P+": "li", "l:PRP+": "li", "l:IMPV+": "li_imp", "l:EMPH+": "la",
    "ka+": "ka", "Al+": "al", "A:INTG+": "a", "A:EQ+": "a", "sa+": "sa",
    "ya+": "ya", "ha+": "ha",
}
SUFFIXES = {
    "PRON:3MS": "hu", "PRON:3FS": "ha", "PRON:3MP": "hum", "PRON:3FP": "hunna",
    "PRON:3D": "huma", "PRON:3MD": "huma", "PRON:3FD": "huma",
    "PRON:2MS": "ka", "PRON:2FS": "ki", "PRON:2MP": "kum", "PRON:2FP": "kunna",
    "PRON:2D": "kuma", "PRON:2MD": "kuma", "PRON:2FD": "kuma",
    "PRON:1S": "i", "PRON:1P": "na",
}

#: How the corpus writes each piece, counted, to show its commonest form.
PIECE_FORMS: dict[str, Counter] = defaultdict(Counter)

#: A phrase is at least this many words, and is said at least this many times.
PHRASE_MIN_WORDS = 3
PHRASE_MIN_COUNT = 2


#: Pause marks that tell the reciter he may (or must) stop there (QPC Hafs).
STOP_MARKS = {"\u06d6", "\u06d7", "\u06d8", "\u06da", "\u06db"}


def strip_stop(word: str) -> str:
    """A word shown out of its verse, without a pause mark at its end."""
    return word.rstrip("".join(STOP_MARKS) + "\u06d9")


def arabic(bw: str) -> str:
    return "".join(BUCKWALTER.get(c, c) for c in bw)


def letters(bw: str) -> str:
    return "".join(c for c in bw if c in LETTERS)


def load_qac() -> dict[tuple[int, int], dict[int, list[tuple[str, str, list[str]]]]]:
    """{(surah, ayah): {word: [(form, tag, features), ...]}} in the corpus's own numbering."""
    out: dict[tuple[int, int], dict[int, list]] = defaultdict(lambda: defaultdict(list))
    for line in QAC.read_text(encoding="utf-8").splitlines():
        if not line.startswith("("):
            continue
        loc, form, tag, features = line.split("\t")
        s, a, w, _seg = (int(x) for x in loc.strip("()").split(":"))
        out[(s, a)][w].append((form, tag, features.split("|")))
    return out


def analyse(segments: list[tuple[str, str, list[str]]]) -> dict:
    """One word: its main lemma and root, part of speech, joined pieces and letters."""
    stems = [(form, tag, f) for form, tag, f in segments if f and f[0] == "STEM"]
    main = next((s for s in stems if s[1] in CONTENT), stems[0] if stems else None)
    lemma = root = pos = ""
    if main:
        pos = main[1]
        for item in main[2]:
            if item.startswith("LEM:"):
                lemma = item[4:]
            elif item.startswith("ROOT:"):
                root = item[5:]
    pieces = []
    for form, tag, f in segments:
        if f and f[0] == "PREFIX" and len(f) > 1 and f[1] in PREFIXES:
            pieces.append(PREFIXES[f[1]])
            PIECE_FORMS[PREFIXES[f[1]]][form] += 1
        elif f and f[0] == "SUFFIX" and len(f) > 1 and f[1] in SUFFIXES and letters(form)[:1] in ("h", "k"):
            # Only the pronouns that mean "him, her, them, you" (object or owner), which
            # begin with h or k. The corpus tags a verb's subject ending (they did, we
            # did) with the same PRON tag, so endings that may be either are left out.
            pieces.append("~" + SUFFIXES[f[1]])
            PIECE_FORMS["~" + SUFFIXES[f[1]]][form] += 1
    return {
        "lemma": lemma,
        "root": root,
        "pos": pos,
        "pieces": pieces,
        "letters": letters("".join(form for form, _, _ in segments)),
        "bare": not any(f and f[0] in ("PREFIX", "SUFFIX") for _, _, f in segments),
    }


def hafs_words(text: str) -> list[str]:
    """A QPC Hafs verse's words for display: without the quarter sign or the verse's number."""
    return [t for t in text.replace(" ", " ").split()[:-1] if t != "۞"]


def build() -> tuple[dict, dict]:
    qac = load_qac()
    wbw = json.loads(WBW.read_text(encoding="utf-8"))
    hafs = json.loads(HAFS.read_text(encoding="utf-8"))
    qf = json.loads(QF.read_text(encoding="utf-8"))["verses"]

    keys = sorted(hafs, key=lambda k: tuple(int(x) for x in k.split(":")))
    words: dict[str, list[dict]] = {}
    unaligned: list[str] = []
    for key in keys:
        s, a = (int(x) for x in key.split(":"))
        sounds = qf[key]["translit"]
        count = len(sounds)
        corpus = qac.get((s, a), {})
        aligned = len(corpus) == count
        if not aligned:
            unaligned.append(key)
        # QUL's word-by-word file numbers a few verses' words differently: no meanings there.
        wbw_count = sum(1 for p in range(1, count + 3) if f"{s}:{a}:{p}" in wbw) - 1
        english_ok = wbw_count == count
        row = []
        for p in range(1, count + 1):
            info = analyse(corpus[p]) if aligned and p in corpus else {
                "lemma": "", "root": "", "pos": "", "pieces": [], "letters": "", "bare": False,
            }
            info["en"] = wbw.get(f"{s}:{a}:{p}", "") if english_ok else ""
            ur = qf[key].get("ur") or []
            info["ur"] = ur[p - 1] if p - 1 < len(ur) else ""
            info["sound"] = sounds[p - 1]
            info["loc"] = f"{key}:{p}"
            row.append(info)
        words[key] = row

    # -- lemmas, ranked by how many words they account for --------------------------
    count = Counter(w["lemma"] for row in words.values() for w in row if w["lemma"])
    roots_of: dict[str, Counter] = defaultdict(Counter)
    pos_of: dict[str, Counter] = defaultdict(Counter)
    occurrences: dict[str, list[dict]] = defaultdict(list)
    for row in words.values():
        for w in row:
            if w["lemma"]:
                roots_of[w["lemma"]][w["root"]] += 1
                pos_of[w["lemma"]][w["pos"]] += 1
                occurrences[w["lemma"]].append(w)
    ranked = sorted(count, key=lambda lem: (-count[lem], lem))
    rank = {lem: i for i, lem in enumerate(ranked)}

    def pick(lem: str, occ: list[dict]) -> dict:
        """The occurrence whose meaning stands for the lemma.

        The commonest meaning among the words spelled like the lemma itself with
        nothing joined to them; else among the words with nothing joined; else any.
        """
        own = letters(lem)
        bare = (
            [w for w in occ if w["bare"] and w["en"] and w["letters"] == own]
            or [w for w in occ if w["bare"] and w["en"]]
            or [w for w in occ if w["en"]]
            or occ
        )
        glosses = Counter(w["en"] for w in bare)
        best = max(glosses, key=lambda g: (glosses[g], -bare.index(next(x for x in bare if x["en"] == g))))
        return next(w for w in bare if w["en"] == best)

    lemmas = []
    for lem in ranked:
        occ = occurrences[lem]
        chosen = pick(lem, occ)
        same = [w for w in occ if w["letters"] == chosen["letters"] and w["ur"]]
        ur = chosen["ur"] or (Counter(w["ur"] for w in same).most_common(1)[0][0] if same else "")
        lemmas.append([
            arabic(lem),
            arabic(roots_of[lem].most_common(1)[0][0]),
            pos_of[lem].most_common(1)[0][0],
            count[lem],
            chosen["en"],
            ur,
            chosen["sound"],
            chosen["loc"],
        ])
    roots = Counter()
    for row in words.values():
        for w in row:
            if w["root"]:
                roots[arabic(w["root"])] += 1

    lexicon = {
        "_note": (
            "Built by scripts/build_words.py from the Quranic Arabic Corpus 0.4 (corpus.quran.com: "
            "lemma, root, part of speech, joined pieces), QUL's English word-by-word file, and the "
            "Quran Foundation API's transliteration and Urdu word meanings (data/qf/word-data.json). "
            "Nothing typed by hand or written by a model. lemmas: [lemma, root, part of speech, words "
            "it accounts for, English meaning, Urdu meaning, sound, the word (surah:ayah:word) the "
            "meaning and sound are taken from], commonest first. verses: each word's lemma as its "
            "place in lemmas (-1 where the corpus numbers the verse's words differently). pieces: the "
            "small pieces joined to each word, '.'-separated, a suffix after '~'."
        ),
        "sources": {
            "morphology": "Quranic Arabic Corpus 0.4, Kais Dukes, https://corpus.quran.com",
            "english": "QUL English Word by Word Translation (resource 92)",
            "urdu_and_sound": "Quran Foundation Content API v4",
        },
        "total_words": sum(len(r) for r in words.values()),
        "unaligned": unaligned,
        "lemmas": lemmas,
        "piece_forms": {
            code: arabic(forms.most_common(1)[0][0]) for code, forms in sorted(PIECE_FORMS.items())
        },
        "piece_counts": dict(Counter(
            code for row in words.values() for w in row for code in w["pieces"]
        ).most_common()),
        "roots": dict(sorted(roots.items(), key=lambda kv: (-kv[1], kv[0]))),
        "verses": {k: [rank.get(w["lemma"], -1) if w["lemma"] else -1 for w in row] for k, row in words.items()},
        "pieces": {k: [".".join(w["pieces"]) for w in row] for k, row in words.items()},
    }
    phrases = build_phrases(words, keys)
    shown = {k: hafs_words(hafs[k]["text"]) for k in keys}
    kept = []
    for n, at in phrases["phrases"]:
        s, a, p = (int(x) for x in at[0].split(":"))
        display = shown[f"{s}:{a}"]
        if len(display) == len(words[f"{s}:{a}"]) and any(
            STOP_MARKS & set(w) for w in display[p - 1:p - 2 + n]
        ):
            continue  # it runs across a place the reciter may stop: not one phrase
        kept.append([n, at])
    phrases["phrases"] = kept
    return lexicon, phrases, build_find(words, shown)


def build_find(words: dict[str, list[dict]], shown: dict[str, list[str]]) -> dict:
    """Every distinct sound of a word, for "Find a word you heard".

    Words that sound the same (the same transliteration) are one entry: the
    word as written where it first occurs, its letters without marks, its
    meanings there, how often it occurs and where it first does.
    """
    groups: dict[str, list[dict]] = defaultdict(list)
    for key, row in words.items():
        for w in row:
            if w["sound"]:
                groups[w["sound"]].append(w)
    entries = []
    for sound, occ in groups.items():
        first = occ[0]
        s, a, p = (int(x) for x in first["loc"].split(":"))
        display = shown[f"{s}:{a}"]
        written = display[p - 1] if len(display) == len(words[f"{s}:{a}"]) else ""
        entries.append([
            sound,
            arabic(first["letters"]),
            strip_stop(written),
            first["en"],
            first["ur"],
            len(occ),
            first["loc"],
        ])
    entries.sort(key=lambda e: -e[5])
    return {
        "_note": (
            "Built by scripts/build_words.py for Find a word you heard: one entry per distinct "
            "transliteration (Quran Foundation API): [sound, letters without marks (Quranic Arabic "
            "Corpus), the word as written where it first occurs (QUL QPC Hafs), its English meaning "
            "there (QUL word by word), its Urdu meaning there (Quran Foundation API), how many times "
            "it occurs, where it first occurs]. Commonest first."
        ),
        "entries": entries,
    }


def build_phrases(words: dict[str, list[dict]], keys: list[str]) -> dict:
    """Runs of words the Quran repeats word for word, inside one verse each time.

    Words are compared by their letters as the corpus writes them (no vowel or
    other mark), so a run is the same run only when every word is spelled the
    same. A run is kept when it is at least PHRASE_MIN_WORDS long, occurs at
    least PHRASE_MIN_COUNT times, and cannot be made a word longer on either
    side without losing one of its places (so "a b c" is not listed beside
    "a b c d" when it only ever occurs inside it).
    """
    seqs = {k: [w["letters"] for w in words[k]] for k in keys}
    # Places of every run of n words, grown from runs of n - 1 that repeat.
    places: dict[tuple, list[tuple[str, int]]] = defaultdict(list)
    for k, seq in seqs.items():
        for i in range(len(seq) - PHRASE_MIN_WORDS + 1):
            run = tuple(seq[i:i + PHRASE_MIN_WORDS])
            if all(run):
                places[run].append((k, i))
    current = {run: at for run, at in places.items() if len(at) >= PHRASE_MIN_COUNT}
    found: list[tuple[tuple, list]] = []
    n = PHRASE_MIN_WORDS
    while current:
        longer: dict[tuple, list] = defaultdict(list)
        for run, at in current.items():
            for k, i in at:
                seq = seqs[k]
                if i + n < len(seq) and seq[i + n]:
                    longer[run + (seq[i + n],)].append((k, i))
        longer = {run: at for run, at in longer.items() if len(at) >= PHRASE_MIN_COUNT}
        extended = Counter()
        for run, at in longer.items():
            extended[run[:-1]] = max(extended[run[:-1]], len(at))
        for run, at in current.items():
            if extended.get(run, 0) == len(at):
                continue  # every place of it goes on with the same next word
            # Left-maximal too: not every place is preceded by the same word.
            before = {seqs[k][i - 1] if i > 0 else None for k, i in at}
            if len(before) == 1 and None not in before:
                continue
            found.append((run, at))
        current = longer
        n += 1
    found.sort(key=lambda item: (-len(item[1]), -len(item[0]), item[1][0]))
    return {
        "_note": (
            "Built by scripts/build_words.py: runs of at least "
            f"{PHRASE_MIN_WORDS} words that occur, word for word (compared by letters, without "
            f"vowels or marks), at least {PHRASE_MIN_COUNT} times, each inside one verse, and that "
            "cannot be made longer on either side without losing a place. Each item: [number of "
            "words, places as 'surah:ayah:first word']."
        ),
        "phrases": [[len(run), [f"{k}:{i + 1}" for k, i in at]] for run, at in found],
    }


def main() -> int:
    lexicon, phrases, find = build()
    OUT.mkdir(parents=True, exist_ok=True)
    for name, data in (("lexicon.json", lexicon), ("phrases.json", phrases), ("find.json", find)):
        (OUT / name).write_text(
            json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
        )
        print("wrote", (OUT / name).relative_to(ROOT), f"{(OUT / name).stat().st_size:,} bytes")
    top = lexicon["lemmas"][:100]
    share = sum(row[3] for row in top) / lexicon["total_words"]
    print(f"{len(lexicon['lemmas'])} lemmas; the top 100 account for {share:.1%} of {lexicon['total_words']:,} words")
    print(f"{len(phrases['phrases'])} phrases; unaligned verses: {lexicon['unaligned']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
