"""A throwaway database for looking at the reader pages before real primers exist.

    .venv/bin/python scripts/dev_preview.py            # build /tmp/r-primer.db
    .venv/bin/python scripts/dev_preview.py --serve    # build it, then serve on port 5002
    .venv/bin/python scripts/dev_preview.py --serve --port 5022 --database /tmp/mine.db

For layout work only. It never touches the real database, starts no
generation and calls no outside service.

What goes in, and where it comes from:

- Every verse in the simple script and the two named translations, read from
  the QUL files in data/qul/.
- Uthmani text, word data and audio links for 1:1 to 1:7 and 2:1 to 2:5, and
  the details of surahs 1 and 2, read from the real Quran Foundation responses
  saved in tests/fixtures/qf/.
- One real book passage with its neighbours, read from the real Qaf response
  saved in tests/fixtures/qaf/, plus one passage of bracketed placeholders
  with five neighbours each side (to see the "more" button).
- Primers whose model-written strings are obvious placeholders. Their verse
  keys, sentence numbers and structure are real, but the keys were picked to
  exercise the layout: they say nothing about which verses are du'as, what a
  passage is about, or what a word means. Nothing here is content.
- The in-depth summary and the quiz are placeholders too: bracketed headings,
  questions, options and explanations. The verse shown under a quiz answer is
  the stored verse; the "right" option is right only in the sense that the
  placeholder says so.

Mosques it makes (open /m/<slug>/tonight):

    preview   night 1, one of every feature, English and Urdu; night 2 in English only
              (night 2 has no in-depth summary and no quiz: nothing should show for them)
    second    night 2 (the thin English primer); its night 1 is a past night that shows
              the same full primer as "preview", in-depth summary and quiz included
    late      night 23 (an odd night in the last ten), a thin primer with an in-depth
              summary and a quiz over surahs that have no stored names, 22 past nights
    plan27    night 10 of "finish on the 27th": a part-filled ring segment
    soon      taraweeh has not started yet
    done      the khatm is complete
    waiting   tonight's primer is being prepared
    failed    tonight's primer failed
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DATABASE = "/tmp/r-primer.db"
PORT = 5002
FIXTURES = ROOT / "tests" / "fixtures"
QUL = ROOT / "data" / "qul"

#: Quote ids the preview treats as approved (the real list is data/approved.txt).
PREVIEW_APPROVED = frozenset({"preview-word", "preview-occasion"})

EN_FILLER = (
    "This is placeholder text standing in for the summary the model writes, so the page can be "
    "judged at a realistic length. It says nothing about the passage itself."
)
UR_FILLER = (
    "یہ جگہ دار متن ہے جو خلاصے کی جگہ رکھا گیا ہے تاکہ صفحے کی ترتیب اصل لمبائی پر دیکھی جا سکے۔ "
    "اس کا تلاوت کے مضمون سے کوئی تعلق نہیں۔"
)
EN_DETAIL_FILLER = (
    "This is placeholder text standing in for one paragraph of the longer summary the model writes, "
    "so the sheet can be judged at a realistic length. It says nothing about the passage itself, "
    "and it is repeated in every part."
)
UR_DETAIL_FILLER = (
    "یہ جگہ دار متن ہے جو تفصیلی خلاصے کے ایک پیراگراف کی جگہ رکھا گیا ہے تاکہ صفحہ اصل لمبائی پر دیکھا جا سکے۔ "
    "اس کا تلاوت کے مضمون سے کوئی تعلق نہیں، اور یہ ہر حصے میں دہرایا گیا ہے۔"
)


def _json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


# -- stored text ---------------------------------------------------------------


def load_quran(session) -> None:
    """Every verse (simple script) and both named translations, from the QUL files."""
    from sqlalchemy import insert

    from app.models import Verse, VerseTranslation
    from app.quran_meta import get_meta
    from app.sources import get_sources

    meta = get_meta()
    script = _json(QUL / "imlaei-simple.json")
    verses = []
    for key, row in script.items():
        chapter, number = meta.parse(key)
        verses.append(
            dict(
                verse_key=key,
                chapter=chapter,
                number=number,
                idx=meta.index(key),
                text_uthmani="",
                text_simple=row["text"],
                quarter=meta.quarter_of(key),
            )
        )
    session.execute(insert(Verse), verses)
    for language, named in get_sources().translations.items():
        if not named.file or named.id is None:
            continue
        rows = [
            dict(verse_key=key, translation_id=named.id, text=value["t"])
            for key, value in _json(QUL / named.file).items()
        ]
        session.execute(insert(VerseTranslation), rows)
    session.commit()


def load_fixture_verses(session) -> None:
    """Uthmani text, words and audio for the verses in the saved API responses."""
    from app.models import Verse
    from app.providers.quran import verse_from_json

    for name in ("verses_by_range_1-1_1-7.json", "verses_by_range_2-1_2-5.json"):
        for raw in _json(FIXTURES / "qf" / name)["verses"]:
            data = verse_from_json(raw)
            verse = session.get(Verse, data.verse_key)
            verse.text_uthmani = data.text_uthmani
            verse.audio_url = data.audio_url
            verse.words = [
                {
                    "position": w.position,
                    "text": w.text,
                    "char_type": w.char_type,
                    "translation": w.translation,
                    "transliteration": w.transliteration,
                }
                for w in data.words
            ]
    session.commit()


def load_chapters(session) -> None:
    """Surahs 1 and 2 from the saved API responses. Later surahs stay without details."""
    from app.models import Chapter

    english = {c["id"]: c for c in _json(FIXTURES / "qf" / "chapters_en.json")["chapters"]}
    urdu = {c["id"]: c for c in _json(FIXTURES / "qf" / "chapters_ur.json")["chapters"]}
    for number, c in english.items():
        session.add(
            Chapter(
                number=number,
                name_arabic=c["name_arabic"],
                name_simple=c["name_simple"],
                meanings={"en": c["translated_name"]["name"], "ur": urdu[number]["translated_name"]["name"]},
                revelation_place=c["revelation_place"],
                verses_count=c["verses_count"],
            )
        )
    session.commit()


def load_passages(session) -> tuple[str, str]:
    """The saved real passage, and a placeholder passage with five neighbours each side."""
    from app import quotes
    from app.models import Passage

    raw = _json(FIXTURES / "qaf" / "passage_radius2.json")
    session.add(
        Passage(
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
    )
    text = "".join(f"[sentence {i} of a placeholder passage, long enough to stand alone]. " for i in range(1, 6))
    placeholder = "preview-placeholder-passage"
    session.add(
        Passage(
            passage_id=placeholder,
            text=text,
            sentences=quotes.split_sentences(text),
            title_en="[Book] — [Author], vol. 1, p. 10",
            url="https://qaf.ai/",
            turath_url="",
            book_title="[Book]",
            author_name="[Author]",
            pages=[{"vol": "1", "page": 10}],
            neighbours={
                "before": [{"id": f"b{i}", "text": f"[placeholder passage {i} before the quoted one]"} for i in range(5, 0, -1)],
                "after": [{"id": f"a{i}", "text": f"[placeholder passage {i} after the quoted one]"} for i in range(1, 6)],
            },
        )
    )
    session.commit()
    return raw["id"], placeholder


# -- primers -------------------------------------------------------------------


def _quote(quote_id: str, passage_id: str, sentences: list[int], language: str) -> dict:
    words = (
        "[The app's own translation of the quoted sentences would stand here, at about this length, "
        "so the panel can be judged.]"
        if language == "en"
        else "[یہاں اقتباس کے جملوں کا وہ ترجمہ ہوگا جو ایپ خود کرتی ہے، تقریباً اتنی ہی لمبائی کا، تاکہ پینل دیکھا جا سکے۔]"
    )
    return {"id": quote_id, "passage_id": passage_id, "sentences": sentences, "quote_translation": words}


def full_content(language: str, passage_id: str, span: tuple[str, str]) -> dict:
    """Night 1 with one of every feature. Keys chosen for layout, not for meaning."""
    en = language == "en"
    filler = EN_FILLER if en else UR_FILLER

    def said(english: str, urdu: str) -> str:
        return english if en else urdu

    return {
        "range": {"from": span[0], "to": span[1]},
        "summary": (
            f"{said('[summary placeholder, paragraph one]', '[خلاصے کی جگہ، پہلا پیراگراف]')} {filler} {filler}"
            f"\n\n{said('[summary placeholder, paragraph two]', '[خلاصے کی جگہ، دوسرا پیراگراف]')} {filler}"
        ),
        "themes": [
            {
                "title": said("[Theme one title placeholder]", "[پہلے موضوع کا عنوان]"),
                "from_key": "1:1",
                "to_key": "1:7",
                "gist": said("[One-line gist placeholder for this theme]", "[اس موضوع کا ایک سطری خلاصہ]"),
                "deeper": [
                    _quote("preview-deeper-1", passage_id, [1], language),
                    _quote("preview-deeper-2", passage_id, [5], language),
                ],
            },
            {
                "title": said("[Theme two title placeholder]", "[دوسرے موضوع کا عنوان]"),
                "from_key": "2:1",
                "to_key": "2:39",
                "gist": said("[One-line gist placeholder for this theme]", "[اس موضوع کا ایک سطری خلاصہ]"),
                "deeper": [_quote("preview-deeper-3", passage_id, [2, 3], language)],
            },
            {
                "title": said("[Theme three, a longer title here]", "[تیسرے موضوع کا کچھ لمبا عنوان]"),
                "from_key": "2:40",
                "to_key": "2:103",
                "gist": said("[One-line gist placeholder for this theme]", "[اس موضوع کا ایک سطری خلاصہ]"),
                "deeper": [],
            },
            {
                "title": said("[Theme four title placeholder]", "[چوتھے موضوع کا عنوان]"),
                "from_key": "2:104",
                "to_key": "2:141",
                "gist": said("[One-line gist placeholder for this theme]", "[اس موضوع کا ایک سطری خلاصہ]"),
            },
        ],
        "listen_for": [
            {"verse_key": "1:2", "why": said("[why placeholder one]", "[وجہ کی جگہ، ایک]")},
            {"verse_key": "2:2", "why": said("[why placeholder two]", "[وجہ کی جگہ، دو]")},
            {"verse_key": "2:5", "why": said("[why placeholder three]", "[وجہ کی جگہ، تین]")},
        ],
        "lesson": {"verse_key": "2:2", **_quote("preview-lesson", passage_id, [2, 3], language)},
        # Nine keys, to see "and 2 more". Layout only: not a claim about these verses.
        "duas": ["1:1", "1:2", "1:3", "1:4", "1:5", "1:6", "1:7", "2:1", "2:2"],
        "new_surahs": [1, 2],
        "word": {
            "verse_key": "2:2",
            "position": 2,
            "why": said("[why this word, placeholder of about sixty characters]", "[اس لفظ کے انتخاب کی وجہ، تقریباً ساٹھ حروف کی جگہ]"),
            **_quote("preview-word", passage_id, [1], language),
        },
        "occasions": [{"verse_key": "2:2", **_quote("preview-occasion", passage_id, [3, 4], language)}],
        # The parts follow the four themes' spans; the questions sit on one verse, two and three.
        "detail": detail_part(language, [("1:1", "1:7"), ("2:1", "2:39"), ("2:40", "2:103"), ("2:104", span[1])]),
        "quiz": quiz_part(language, [("1:5", "1:5"), ("2:2", "2:3"), ("2:30", "2:30"), ("2:127", "2:129")]),
        "report": {},
    }


def detail_part(language: str, spans: list[tuple[str, str]]) -> dict:
    """A placeholder in-depth summary: one part for each span, two or three paragraphs each.

    The spans must cover the night's range exactly and in order, as the
    contract asks; the text is filler and says nothing about the verses.
    """
    en = language == "en"
    filler = EN_DETAIL_FILLER if en else UR_DETAIL_FILLER
    sections = []
    for number, (from_key, to_key) in enumerate(spans, start=1):
        count = 3 if number % 2 else 2
        sections.append(
            {
                "from_key": from_key,
                "to_key": to_key,
                "heading": f"[Part {number} heading placeholder]" if en else f"[حصہ {number} کا عنوان]",
                "paragraphs": [
                    (f"[in-depth summary placeholder, part {number}, paragraph {i}] " if en
                     else f"[تفصیلی خلاصے کی جگہ، حصہ {number}، پیراگراف {i}] ") + filler
                    for i in range(1, count + 1)
                ],
            }
        )
    return {"sections": sections}


def quiz_part(language: str, runs: list[tuple[str, str]]) -> list[dict]:
    """A placeholder quiz: one question for each verse or short run of verses.

    Questions, options and explanations are bracketed placeholders. The ids
    have the shape the pipeline builds; the answer positions simply rotate.
    """
    en = language == "en"
    quiz = []
    for number, (from_key, to_key) in enumerate(runs, start=1):
        surah, ayah = from_key.split(":")
        about = from_key if from_key == to_key else f"{from_key} - {to_key}"
        options = (
            ["[option one, placeholder]", "[option two, a longer placeholder that runs on to a second line]", "[option three]"]
            if en
            else ["[پہلا جواب، جگہ دار]", "[دوسرا جواب، کچھ لمبا جگہ دار متن جو دوسری سطر تک جاتا ہے]", "[تیسرا جواب]"]
        )
        quiz.append(
            {
                "id": f"quiz-{surah}-{ayah}-{number:08x}",
                "question": (
                    f"[question {number} about verse {about}, a placeholder of about this length?]" if en
                    else f"[آیت {about} کے بارے میں سوال {number}، تقریباً اتنی لمبائی کی جگہ؟]"
                ),
                "options": options,
                "answer": (number % 3) + 1,
                "from_key": from_key,
                "to_key": to_key,
                "explain": (
                    f"[one-sentence explanation placeholder for question {number}.]" if en
                    else f"[سوال {number} کی ایک جملے کی وضاحت کی جگہ۔]"
                ),
            }
        )
    return quiz


def thin_content(span: tuple[str, str], listen: list[str], language: str = "en") -> dict:
    """A primer with no lesson, word, occasions, du'as or scholars' quotes."""
    en = language == "en"
    filler = EN_FILLER if en else UR_FILLER
    summary = "[summary placeholder]" if en else "[خلاصے کی جگہ]"
    gist = "[One-line gist placeholder]" if en else "[ایک سطری خلاصے کی جگہ]"
    return {
        "range": {"from": span[0], "to": span[1]},
        "summary": f"{summary} {filler}\n\n{summary} {filler}",
        "themes": [
            {
                "title": "[Theme one title placeholder]" if en else "[پہلے موضوع کا عنوان]",
                "from_key": span[0],
                "to_key": listen[0],
                "gist": gist,
            },
            {
                "title": "[Theme two title placeholder]" if en else "[دوسرے موضوع کا عنوان]",
                "from_key": listen[1],
                "to_key": span[1],
                "gist": gist,
            },
        ],
        "listen_for": [{"verse_key": key, "why": "[why placeholder]" if en else "[وجہ کی جگہ]"} for key in listen],
    }


def add_primer(session, span: tuple[str, str], language: str, content: dict | None, status: str = "ready"):
    from app import versions
    from app.models import Primer
    from app.sources import get_sources

    sources = get_sources()
    translation_id = sources.translation_id(language) or 0
    try:
        from app.pipeline.keys import current_primer_key

        key = current_primer_key(span[0], span[1], language)
    except Exception:  # noqa: BLE001  (the pipeline may not be importable yet)
        key = versions.primer_key(
            span[0], span[1], language, translation_id, versions.author_set_string(sources.tafsir_author_ids)
        )
    primer = Primer(
        primer_key=key,
        from_key=span[0],
        to_key=span[1],
        language=language,
        translation_id=translation_id,
        author_set="",
        stage_versions=versions.stage_versions_string(),
        status=status,
        content=content,
        model="preview",
        error="[preview: a failed run]" if status == "failed" else None,
    )
    session.add(primer)
    session.commit()
    return primer


def add_mosque(session, slug: str, name: str, **fields):
    from app.models import Mosque

    values = dict(
        slug=slug,
        name=name,
        city="Sample data",
        timezone="America/Edmonton",
        pin_hash="preview-no-pin",
        preset="juz",
        first_night=date.today(),
        show_occasions=False,
        fixed_night=None,
    )
    values.update(fields)
    mosque = Mosque(**values)
    session.add(mosque)
    session.commit()
    return mosque


def build() -> None:
    """Fill the (new, empty) database."""
    from app import db
    from app.nights import compute_nights

    juz = compute_nights("juz")
    plan27 = compute_nights("finish27")

    def span(nights, number: int) -> tuple[str, str]:
        return nights[number - 1].from_key, nights[number - 1].to_key

    with db.session_scope() as session:
        load_quran(session)
        load_fixture_verses(session)
        load_chapters(session)
        real_passage, placeholder_passage = load_passages(session)

        # preview: night 1 with everything, in both languages; night 2 in English only.
        add_mosque(
            session,
            "preview",
            "Preview Masjid",
            fixed_night=1,
            show_occasions=True,
            range_set_at=datetime.now(timezone.utc) - timedelta(minutes=50),
        )
        for language in ("en", "ur"):
            add_primer(session, span(juz, 1), language, full_content(language, real_passage, span(juz, 1)))
        night2 = thin_content(span(juz, 2), ["2:153", "2:186"])
        night2["lesson"] = {"verse_key": "2:153", **_quote("preview-lesson-2", placeholder_passage, [3], "en")}
        add_primer(session, span(juz, 2), "en", night2)

        # second: the same two primers seen one night later, so night 1 is a past night.
        add_mosque(session, "second", "Second Night Masjid", fixed_night=2, show_occasions=True)

        # late: night 23, a thin primer (five cards), surahs without details.
        add_mosque(session, "late", "Late Nights Masjid", fixed_night=23)
        late = span(juz, 23)
        for language in ("en", "ur"):
            content = thin_content(late, ["36:58", "37:100", "38:35"], language)
            content["detail"] = detail_part(
                language, [(late[0], "36:58"), ("36:59", "37:100"), ("37:101", late[1])]
            )
            content["quiz"] = quiz_part(language, [("36:58", "36:58"), ("37:100", "37:101"), ("38:35", "38:35")])
            add_primer(session, late, language, content)

        # plan27: night 10 of "finish on the 27th".
        add_mosque(session, "plan27", "Twenty-Seventh Masjid", preset="finish27", fixed_night=10)
        tenth = span(plan27, 10)
        middle = compute_nights("finish27")[9]
        add_primer(session, tenth, "en", thin_content(tenth, [middle.from_key, middle.to_key]))

        # soon, done: driven by today's date.
        add_mosque(session, "soon", "Soon Masjid", first_night=date.today() + timedelta(days=5))
        add_mosque(session, "done", "Khatm Masjid", first_night=date.today() - timedelta(days=45))

        # waiting, failed.
        add_mosque(session, "waiting", "Waiting Masjid", fixed_night=4)
        add_mosque(session, "failed", "Failed Masjid", fixed_night=5)
        for language in ("en", "ur"):
            add_primer(session, span(juz, 4), language, None, status="queued")
            add_primer(session, span(juz, 5), language, None, status="failed")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--serve", action="store_true", help=f"serve the pages on port {PORT}")
    parser.add_argument("--keep", action="store_true", help="serve the database as it is, without rebuilding")
    parser.add_argument("--port", type=int, default=PORT, help=f"the port to serve on (default {PORT})")
    parser.add_argument("--database", default=DATABASE, help=f"the SQLite file to build (default {DATABASE})")
    args = parser.parse_args()
    database, port = args.database, args.port

    os.environ["DATABASE_URL"] = f"sqlite:///{database}"
    if not args.keep:  # start from nothing, before the app opens the file
        for suffix in ("", "-journal", "-wal", "-shm"):
            Path(database + suffix).unlink(missing_ok=True)
    from app import approvals, create_app

    app = create_app(
        {
            "DATABASE_URL": f"sqlite:///{database}",
            "LOAD_QURAN": False,
            "LOAD_SEEDS": False,
            "START_WORKER": False,
        }
    )
    if not args.keep:
        build()
        print(f"Built {database}")
    if args.serve:
        # The preview's own approvals; data/approved.txt is left alone.
        approvals.approved_ids = lambda: PREVIEW_APPROVED
        app.jinja_env.auto_reload = True  # template edits show without a restart
        print(f"Open http://localhost:{port}/m/preview/tonight")
        app.run(host="127.0.0.1", port=port, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
