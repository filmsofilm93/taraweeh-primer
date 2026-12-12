"""Builders for the reader tests: a mosque, a schedule, stored rows and a primer.

Nothing here is scripture typed from memory. Verse, translation and model
strings are obvious placeholders in square brackets; the one real book passage
and the surah names are read from the saved API responses in tests/fixtures.
"""

from __future__ import annotations

import json
from datetime import date
from html.parser import HTMLParser
from pathlib import Path

from app import approvals, generation, quotes, versions
from app.models import Chapter, Mosque, Passage, Primer, Verse, VerseTranslation
from app.nights import compute_nights
from app.quran_meta import get_meta
from app.schedule import ACTIVE, Schedule
from app.sources import get_sources

FIXTURES = Path(__file__).parent / "fixtures"

NIGHT_1 = ("1:1", "2:141")  # night 1 of the one-juz preset
PLACEHOLDER_PASSAGE = "placeholder-passage"
LISTEN_KEYS = ("1:5", "2:2", "2:21")


def fixture_json(relative: str) -> dict:
    return json.loads((FIXTURES / relative).read_text(encoding="utf-8"))


# -- mosque and schedule -------------------------------------------------------


def make_mosque(session, slug: str = "test", **fields) -> Mosque:
    values = dict(
        slug=slug,
        name="Test Masjid",
        city="Testville",
        timezone="America/Edmonton",
        pin_hash="not-a-real-hash",
        preset="juz",
        first_night=date(2026, 12, 1),
        show_occasions=False,
        fixed_night=1,
    )
    values.update(fields)
    mosque = Mosque(**values)
    session.add(mosque)
    session.commit()
    return mosque


def make_schedule(mosque: Mosque, tonight: int = 1, state: str = ACTIVE) -> Schedule:
    """A schedule built straight from the night rules, without the clock."""
    return Schedule(
        mosque_id=mosque.id or 0,
        tonight=tonight,
        state=state,
        nights=tuple(compute_nights(mosque.preset)),
    )


# -- stored text ---------------------------------------------------------------


def add_verses(session, keys, *, words: bool = True, audio: bool = True) -> None:
    """Placeholder verses: three bracketed "words" each, plus a verse-end mark."""
    meta = get_meta()
    for key in keys:
        chapter, number = meta.parse(key)
        tokens = [f"[w{i}-{key}]" for i in (1, 2, 3)]
        word_rows = [
            {
                "position": i,
                "text": token,
                "char_type": "word",
                "translation": f"[meaning {i}]",
                "transliteration": f"[sound {i}]",
            }
            for i, token in enumerate(tokens, start=1)
        ]
        word_rows.append(
            {"position": 4, "text": "[end]", "char_type": "end", "translation": "", "transliteration": ""}
        )
        session.merge(
            Verse(
                verse_key=key,
                chapter=chapter,
                number=number,
                idx=meta.index(key),
                text_uthmani=" ".join(tokens),
                text_simple=f"[simple {key}]",
                words=word_rows if words else None,
                audio_url=f"https://audio.example/{chapter:03d}{number:03d}.mp3" if audio else None,
                quarter=meta.quarter_of(key),
            )
        )
    session.commit()


def add_translations(session, keys, languages=("en", "ur")) -> None:
    """Placeholder translations; the English one carries a footnote, as Saheeh International does."""
    sources = get_sources()
    for language in languages:
        translation_id = sources.translation_id(language)
        for key in keys:
            text = f"[{language} translation of {key}]"
            if language == "en":
                text = f"[en translation of {key}],[[translator's note on {key}]] [end of {key}]"
            session.merge(VerseTranslation(verse_key=key, translation_id=translation_id, text=text))
    session.commit()


def add_chapters(session, numbers=(1, 2)) -> None:
    """Surahs 1 and 2 from the saved Quran Foundation responses (names as the API has them)."""
    english = {c["id"]: c for c in fixture_json("qf/chapters_en.json")["chapters"]}
    urdu = {c["id"]: c for c in fixture_json("qf/chapters_ur.json")["chapters"]}
    for number in numbers:
        c = english[number]
        session.merge(
            Chapter(
                number=number,
                name_arabic=c["name_arabic"],
                name_simple=c["name_simple"],
                meanings={
                    "en": c["translated_name"]["name"],
                    "ur": urdu[number]["translated_name"]["name"],
                },
                revelation_place=c["revelation_place"],
                verses_count=c["verses_count"],
            )
        )
    session.commit()


def placeholder_sentences(count: int = 5) -> list[str]:
    return [f"[sentence {i} of the placeholder passage, long enough]. " for i in range(1, count + 1)]


#: Neutral, non-religious Arabic for tests that need Arabic script: two plain
#: sentences about a book on a table and a pen in a house. Not scripture.
NEUTRAL_ARABIC = "هذا كتاب جديد على الطاولة في البيت الكبير. القلم بجانب الكتاب في البيت الكبير."
NEUTRAL_ARABIC_WORDS = "كتاب جديد"  # two words that stand together in the first sentence


def add_passage(
    session,
    passage_id: str = PLACEHOLDER_PASSAGE,
    *,
    sentences: int = 5,
    neighbours: int = 5,
    text: str | None = None,
) -> Passage:
    """A passage of placeholder sentences (or ``text``) with placeholder neighbours each side."""
    text = text if text is not None else "".join(placeholder_sentences(sentences))
    passage = Passage(
        passage_id=passage_id,
        text=text,
        sentences=quotes.split_sentences(text),
        title_en="[Book] — [Author], vol. 2, p. 429",
        url=f"https://qaf.ai/passages/{passage_id}",
        turath_url="https://app.turath.io/book/0?print_page=2%2C429",
        book_title="[Book]",
        book_title_ar="[كتاب]",
        author_name="[Author]",
        author_name_ar="[مؤلف]",
        pages=[{"vol": "2", "page": 429}, {"vol": "2", "page": 430}],
        neighbours={
            "before": [
                {"id": f"b{i}", "text": f"[passage {i} before]"} for i in range(neighbours, 0, -1)
            ],
            "after": [{"id": f"a{i}", "text": f"[passage {i} after]"} for i in range(1, neighbours + 1)],
        },
    )
    session.merge(passage)
    session.commit()
    return passage


def add_fixture_passage(session) -> Passage:
    """The saved real Qaf passage, stored the way the pipeline stores one."""
    raw = fixture_json("qaf/passage_radius2.json")
    passage = Passage(
        passage_id=raw["id"],
        text=raw["text"],
        sentences=quotes.split_sentences(raw["text"]),
        title_en=raw["title"],
        url=raw["url"],
        turath_url=raw["turathUrl"],
        book_id=raw["book"]["id"],
        book_title=raw["book"]["title"],
        book_title_ar=raw["book"]["titleArabic"],
        author_id=raw["author"]["id"],
        author_name=raw["author"]["name"],
        author_name_ar=raw["author"]["nameArabic"],
        pages=raw["pages"],
        neighbours={
            "before": [{"id": n["id"], "text": n["text"]} for n in raw["before"]],
            "after": [{"id": n["id"], "text": n["text"]} for n in raw["after"]],
        },
    )
    session.merge(passage)
    session.commit()
    return passage


# -- primers -------------------------------------------------------------------


def quote(quote_id: str, passage_id: str = PLACEHOLDER_PASSAGE, sentences=(2, 3), language: str = "en") -> dict:
    return {
        "id": quote_id,
        "passage_id": passage_id,
        "sentences": list(sentences),
        "quote_translation": f"[{language} translation of quote {quote_id}]",
    }


def full_content(language: str = "en", passage_id: str = PLACEHOLDER_PASSAGE) -> dict:
    """A primer with one of everything, in the shape the pipeline saves."""
    tag = f"[{language}"
    return {
        "range": {"from": NIGHT_1[0], "to": NIGHT_1[1]},
        "summary": f"{tag} summary paragraph one]\n\n{tag} summary paragraph two]",
        "themes": [
            {
                "title": f"{tag} theme one]",
                "from_key": "1:1",
                "to_key": "1:7",
                "gist": f"{tag} gist one]",
                "deeper": [
                    quote("deeper-1a", passage_id, (1,), language),
                    quote("deeper-1b", passage_id, (4, 5), language),
                ],
            },
            {
                "title": f"{tag} theme two]",
                "from_key": "2:1",
                "to_key": "2:74",
                "gist": f"{tag} gist two]",
                "deeper": [],
            },
            {"title": f"{tag} theme three]", "from_key": "2:75", "to_key": "2:141", "gist": f"{tag} gist three]"},
        ],
        "listen_for": [{"verse_key": key, "why": f"{tag} why {key}]"} for key in LISTEN_KEYS],
        "lesson": {"verse_key": "2:21", **quote("lesson-1", passage_id, (2, 3), language)},
        "duas": ["1:6", "2:127", "2:128"],
        "new_surahs": [1, 2],
        "word": {
            "verse_key": "2:2",
            "position": 2,
            "why": f"{tag} why this word]",
            **quote("word-1", passage_id, (1,), language),
        },
        "occasions": [{"verse_key": "2:21", **quote("occasion-1", passage_id, (3, 4, 5), language)}],
        "report": {"notes": ["ignored by pages"]},
    }


#: The in-depth summary's parts for night 1: together they cover 1:1 to 2:141 exactly.
DETAIL_SPANS = (("1:1", "1:7"), ("2:1", "2:74"), ("2:75", "2:141"))
#: The quiz's verses for night 1: one verse, one verse, a run of two. ``seed_night_one`` stores them all.
QUIZ_RUNS = (("1:5", "1:5"), ("2:2", "2:2"), ("2:127", "2:128"))


def detail_content(language: str = "en", spans=DETAIL_SPANS) -> dict:
    """An in-depth summary in the agreed shape; every string is a placeholder."""
    tag = f"[{language}"
    return {
        "sections": [
            {
                "from_key": from_key,
                "to_key": to_key,
                "heading": f"{tag} detail heading {number}]",
                "paragraphs": [f"{tag} detail {number} paragraph one]", f"{tag} detail {number} paragraph two]"],
            }
            for number, (from_key, to_key) in enumerate(spans, start=1)
        ]
    }


def quiz_content(language: str = "en", runs=QUIZ_RUNS) -> list[dict]:
    """A quiz in the agreed shape; every string is a placeholder. The right option rotates: 2, 3, 1."""
    tag = f"[{language}"
    return [
        {
            "id": f"quiz-{from_key.replace(':', '-')}-{number:08x}",
            "question": f"{tag} question {number}]",
            "options": [f"{tag} option {number}a]", f"{tag} option {number}b]", f"{tag} option {number}c]"],
            "answer": (number % 3) + 1,
            "from_key": from_key,
            "to_key": to_key,
            "explain": f"{tag} explanation {number}]",
        }
        for number, (from_key, to_key) in enumerate(runs, start=1)
    ]


def with_extras(content: dict, language: str = "en") -> dict:
    """The same primer with an in-depth summary and a quiz."""
    return {**content, "detail": detail_content(language), "quiz": quiz_content(language)}


def add_primer(
    session,
    content: dict | None,
    *,
    language: str = "en",
    span: tuple[str, str] = NIGHT_1,
    status: str = Primer.READY,
) -> Primer:
    sources = get_sources()
    translation_id = sources.translation_id(language) or 0
    authors = versions.author_set_string(sources.tafsir_author_ids)
    primer = Primer(
        primer_key=versions.primer_key(span[0], span[1], language, translation_id, authors),
        from_key=span[0],
        to_key=span[1],
        language=language,
        translation_id=translation_id,
        author_set=authors,
        stage_versions=versions.stage_versions_string(),
        status=status,
        content=content,
        model="test",
    )
    session.add(primer)
    session.commit()
    return primer


def seed_night_one(session, languages=("en", "ur"), *, extras: bool = False) -> None:
    """Everything night 1 needs: verses, translations, surahs, a passage, ready primers.

    ``extras`` adds the in-depth summary and the quiz to each primer.
    """
    keys = sorted({*LISTEN_KEYS, "1:6", "2:127", "2:128"})
    add_verses(session, keys)
    add_translations(session, keys)
    add_chapters(session)
    add_passage(session)
    for language in languages:
        content = full_content(language)
        add_primer(session, with_extras(content, language) if extras else content, language=language)


# -- stand-ins for other slices ------------------------------------------------


def simple_find_primer(session, from_key: str, to_key: str, language: str) -> Primer | None:
    """What generation.find_primer promises, without depending on how it is built."""
    rows = (
        session.query(Primer)
        .filter_by(from_key=from_key, to_key=to_key, language=language)
        .order_by(Primer.id.desc())
        .all()
    )
    ready = [p for p in rows if p.status == Primer.READY]
    return (ready or rows or [None])[0]


def use_simple_find(monkeypatch) -> None:
    monkeypatch.setattr(generation, "find_primer", simple_find_primer)


def approve(monkeypatch, *quote_ids: str) -> None:
    """Pretend these quote ids are in data/approved.txt."""
    monkeypatch.setattr(approvals, "approved_ids", lambda: frozenset(quote_ids))


# -- accessibility checks that need no browser ------------------------------------

_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
_HEADINGS = ("h1", "h2", "h3", "h4", "h5", "h6")


class _Accessibility(HTMLParser):
    """Reads a page once and keeps what the checks in ``a11y_problems`` need."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack: list[dict] = []  # open elements: tag, attrs, the text inside so far
        self.root: dict = {}
        self.headings: list[tuple[int, str]] = []
        self.controls: list[dict] = []
        self.pictures: list[tuple[str, dict, bool]] = []  # tag, attrs, hidden from assistive technology
        self.ids: list[str] = []
        self.points_to: list[tuple[str, str]] = []  # (attribute, id it names)
        self.labelled: set[str] = set()  # ids a <label for> names
        self.tabindex: list[str] = []
        self.languages: list[tuple[str, dict]] = []

    def _hidden(self) -> bool:
        return any(el["attrs"].get("aria-hidden") == "true" for el in self.stack)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "html":
            self.root = attrs
        if attrs.get("id"):
            self.ids.append(attrs["id"])
        for name in ("aria-labelledby", "aria-describedby"):
            for target in (attrs.get(name) or "").split():
                self.points_to.append((name, target))
        if tag == "label" and attrs.get("for"):
            self.points_to.append(("for", attrs["for"]))
            self.labelled.add(attrs["for"])
        if "tabindex" in attrs:
            self.tabindex.append(attrs["tabindex"] or "")
        if "lang" in attrs and tag != "html":
            self.languages.append((tag, attrs))
        hidden = self._hidden() or attrs.get("aria-hidden") == "true"
        if tag in ("img", "svg"):
            self.pictures.append((tag, attrs, hidden))
        if tag == "img" and attrs.get("alt"):  # an image's alt text names the link or button around it
            for el in self.stack:
                el["text"] += attrs["alt"]
        in_label = any(el["tag"] == "label" for el in self.stack)
        el = {"tag": tag, "attrs": attrs, "text": "", "hidden": hidden, "in_label": in_label}
        if tag == "input" and attrs.get("type") != "hidden":
            self.controls.append(el)
        if tag not in _VOID:
            self.stack.append(el)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in _VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i]["tag"] == tag:
                for el in self.stack[i:]:
                    self._closed(el)
                del self.stack[i:]
                break

    def _closed(self, el: dict) -> None:
        tag, attrs = el["tag"], el["attrs"]
        if tag in _HEADINGS and not el["hidden"]:
            self.headings.append((int(tag[1]), " ".join(el["text"].split())))
        if tag in ("button", "select", "textarea", "summary") or (tag == "a" and "href" in attrs):
            self.controls.append(el)

    def handle_data(self, data):
        for el in self.stack:
            if el["tag"] not in ("script", "style"):
                el["text"] += data


def a11y_problems(html: str) -> list[str]:
    """Everything wrong with a page that can be told without a browser (an empty list when all is well).

    One h1 and no skipped heading level; ``lang`` and ``dir`` on the page and on
    every part in another language; a name on every link, button and field; a
    name or ``aria-hidden`` on every picture; no positive ``tabindex``; no id
    used twice, and none pointed to that is not there.
    """
    page = _Accessibility()
    page.feed(html)
    problems: list[str] = []

    lang, direction = page.root.get("lang"), page.root.get("dir")
    if lang not in ("en", "ar", "ur"):
        problems.append(f"html lang is {lang!r}")
    if direction != ("rtl" if lang in ("ar", "ur") else "ltr"):
        problems.append(f"html dir is {direction!r} on a page in {lang!r}")
    for tag, attrs in page.languages:
        if attrs.get("lang") != lang and attrs.get("dir") not in ("ltr", "rtl"):
            problems.append(f"<{tag} lang={attrs.get('lang')!r}> has no dir")
        if attrs.get("lang") in ("ar", "ur") and attrs.get("dir") == "ltr":
            problems.append(f"<{tag} lang={attrs.get('lang')!r}> is set left to right")
        if attrs.get("lang") == "ar" and attrs.get("translate") != "no":
            problems.append(f"<{tag} lang='ar'> lacks translate=\"no\"")

    levels = [level for level, _ in page.headings]
    if levels.count(1) != 1:
        problems.append(f"{levels.count(1)} h1 headings")
    if levels and levels[0] != 1:
        problems.append(f"the first heading is an h{levels[0]}")
    for (before, _), (after, text) in zip(page.headings, page.headings[1:]):
        if after > before + 1:
            problems.append(f"h{after} {text!r} follows an h{before}")
    for level, text in page.headings:
        if not text:
            problems.append(f"an empty h{level}")

    for el in page.controls:
        tag, attrs = el["tag"], el["attrs"]
        if el["hidden"]:
            problems.append(f"<{tag}> is a control inside aria-hidden")
        name = (attrs.get("aria-label") or "").strip() or " ".join(el["text"].split())
        if tag == "input":
            name = name or attrs.get("aria-labelledby") or attrs.get("title") or ""
            if attrs.get("type") in ("submit", "button"):
                name = name or attrs.get("value") or ""
            if not name and (el["in_label"] or attrs.get("id") in page.labelled):
                name = "labelled"
        if tag in ("select", "textarea") and (el["in_label"] or attrs.get("id") in page.labelled):
            name = "labelled"
        if not name:
            problems.append(f"<{tag} class={attrs.get('class')!r}> has no accessible name")

    for tag, attrs, hidden in page.pictures:
        if hidden:
            continue
        if tag == "img" and "alt" not in attrs:
            problems.append("<img> without alt")
        if tag == "svg" and not (attrs.get("role") == "img" and (attrs.get("aria-label") or "").strip()):
            problems.append(f"<svg class={attrs.get('class')!r}> has neither a name nor aria-hidden")

    for value in page.tabindex:
        if value.strip().lstrip("-").isdigit() and int(value) > 0:
            problems.append(f"positive tabindex {value}")
    seen: set[str] = set()
    for element_id in page.ids:
        if element_id in seen:
            problems.append(f"id {element_id!r} is used twice")
        seen.add(element_id)
    for attribute, target in page.points_to:
        if target not in seen:
            problems.append(f"{attribute} names {target!r}, which is not on the page")
    return problems
