"""Builders for the reader tests: a mosque, a schedule, stored rows and a primer.

Nothing here is scripture typed from memory. Verse, translation and model
strings are obvious placeholders in square brackets; the one real book passage
and the surah names are read from the saved API responses in tests/fixtures.
"""

from __future__ import annotations

import json
from datetime import date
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


def seed_night_one(session, languages=("en", "ur")) -> None:
    """Everything night 1 needs: verses, translations, surahs, a passage, ready primers."""
    keys = sorted({*LISTEN_KEYS, "1:6", "2:127", "2:128"})
    add_verses(session, keys)
    add_translations(session, keys)
    add_chapters(session)
    add_passage(session)
    for language in languages:
        add_primer(session, full_content(language), language=language)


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
