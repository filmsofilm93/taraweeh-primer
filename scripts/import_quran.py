"""Load the stored Quran, then say in plain words what is there and what is missing.

Run it from the project folder, with the virtual environment on:

    python scripts/import_quran.py
    python scripts/import_quran.py --from 1:1 --to 2:286
    python scripts/import_quran.py --no-api

What it does:

1. Imports the files in data/qul/ (described by data/qul/manifest.json) into
   the database the app is set up to use: every verse, both translations and
   the quarter numbers. Running it again changes nothing.
2. Asks the Quran Foundation API for what the files lack, for surahs 1 and 2
   unless another range is given: the Uthmani script, the words of each
   verse, the audio links and the surah names. With pre-live credentials the
   API only holds surahs 1 and 2. --no-api skips this step.
3. Prints what is stored and what is still missing.

It never prints a key. The app itself runs step 1 every time it starts.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlalchemy import func, select  # noqa: E402

from app import db, quran_store  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.models import Chapter, Verse, VerseTranslation  # noqa: E402
from app.quran_meta import get_meta  # noqa: E402
from app.sources import get_sources  # noqa: E402

STEP = 50  # verses per API request, and per saved step


def surah_list(numbers: list[int]) -> str:
    """Surah numbers as short ranges: [1, 2, 3, 7] -> "1-3, 7"."""
    if not numbers:
        return "none"
    runs: list[list[int]] = []
    for n in sorted(numbers):
        if runs and n == runs[-1][1] + 1:
            runs[-1][1] = n
        else:
            runs.append([n, n])
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in runs)


def fill_from_api(from_key: str, to_key: str) -> None:
    meta = get_meta()
    low, high = meta.index(from_key), meta.index(to_key)
    for start in range(low, high + 1, STEP):
        end = min(start + STEP - 1, high)
        with db.session_scope() as session:  # each step is saved on its own
            quran_store.ensure_range(session, meta.key(start), meta.key(end))
        print(f"  asked for {meta.key(start)} to {meta.key(end)}")


def report() -> list[str]:
    meta = get_meta()
    sources = get_sources()
    lines: list[str] = []
    with db.session_scope() as session:
        total = session.scalar(select(func.count()).select_from(Verse)) or 0
        rows = session.execute(
            select(Verse.chapter, Verse.text_simple, Verse.text_uthmani, Verse.words, Verse.audio_url, Verse.quarter)
        ).all()
        translations = dict(
            session.execute(
                select(VerseTranslation.translation_id, func.count()).group_by(VerseTranslation.translation_id)
            ).all()
        )
        chapters = {c.number: c for c in session.scalars(select(Chapter))}

    lines.append(f"Verses stored: {total:,} of {meta.total_verses:,}.")
    checks = (
        ("simple Arabic text (used for Qaf searches)", lambda r: bool(r.text_simple)),
        ("quarter number", lambda r: r.quarter is not None),
        ("Uthmani script (shown on the page)", lambda r: bool(r.text_uthmani)),
        ("the words of the verse (word of the night)", lambda r: bool(r.words)),
        ("audio link", lambda r: bool(r.audio_url)),
    )
    surahs = len(meta.verse_counts)
    for label, has in checks:
        have = sum(1 for r in rows if has(r))
        per_surah: dict[int, int] = {}
        for r in rows:
            if has(r):
                per_surah[r.chapter] = per_surah.get(r.chapter, 0) + 1
        complete = [n for n in range(1, surahs + 1) if per_surah.get(n) == meta.verse_counts[n - 1]]
        partly = [n for n in per_surah if n not in complete]
        line = f"- {label}: {have:,} verses."
        if have == meta.total_verses:
            line += " Complete."
        elif have:
            line += f" Complete for surahs {surah_list(complete)}"
            line += f"; partly there for surahs {surah_list(partly)}." if partly else "."
        lines.append(line)

    lines.append("Translations:")
    named = {s.id: (language, s.name) for language, s in sources.translations.items()}
    for translation_id in sorted(set(translations) | set(named)):
        language, name = named.get(translation_id, ("", "not named in data/sources.json"))
        have = translations.get(translation_id, 0)
        note = "complete" if have == meta.total_verses else f"{meta.total_verses - have:,} verses missing"
        lines.append(f"- {name} (id {translation_id}{', ' + language if language else ''}): {have:,} verses, {note}.")

    with_names = [n for n, c in chapters.items() if c.name_arabic and c.name_simple]
    both = [n for n in with_names if all((chapters[n].meanings or {}).get(lang) for lang in ("en", "ur"))]
    lines.append(
        f"Surah names stored: {len(with_names)} of {surahs} (surahs {surah_list(with_names)}); "
        f"with the meaning of the name in English and Urdu: {len(both)}."
    )

    lines.append("")
    lines.append("What is still missing, and where it would come from:")
    missing = False
    if total < meta.total_verses:
        missing = True
        lines.append(f"- {meta.total_verses - total:,} verses are not stored at all: check data/qul/.")
    uthmani = sum(1 for r in rows if r.text_uthmani)
    if uthmani < meta.total_verses:
        missing = True
        lines.append(
            f"- The Uthmani script for {meta.total_verses - uthmani:,} verses. Until then those verses "
            "are shown in the simple script. Source: a QUL Uthmani script file added to data/qul/, "
            "or the Quran Foundation API with production credentials."
        )
    words = sum(1 for r in rows if r.words)
    if words < meta.total_verses:
        missing = True
        lines.append(
            f"- The words of {meta.total_verses - words:,} verses (needed for word of the night). "
            "Source: a QUL word-by-word script file, or the API with production credentials."
        )
    audio = sum(1 for r in rows if r.audio_url)
    if audio < meta.total_verses:
        missing = True
        lines.append(
            f"- Audio links for {meta.total_verses - audio:,} verses. Source: the API with production credentials."
        )
    if len(both) < surahs:
        missing = True
        lines.append(
            f"- Names (and their meanings) for {surahs - len(both)} surahs. Source: the API with "
            "production credentials, or a QUL surah-names file for the names alone."
        )
    if not missing:
        lines.append("- Nothing.")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Load the stored Quran and report what is there.")
    parser.add_argument("--from", dest="from_key", default="1:1", help="first verse to fill from the API")
    parser.add_argument("--to", dest="to_key", default="2:286", help="last verse to fill from the API")
    parser.add_argument("--no-api", action="store_true", help="only import the local files")
    args = parser.parse_args(argv)

    meta = get_meta()
    try:
        from_key, to_key = meta.normalize(args.from_key), meta.normalize(args.to_key)
        if meta.index(from_key) > meta.index(to_key):
            raise ValueError(f"the range runs backwards: {from_key} to {to_key}")
    except ValueError as exc:
        print(f"Not a usable range: {exc}")
        return 2

    settings = get_settings()
    db.init_engine()
    db.create_all()

    print("Step 1: the files in data/qul/")
    started = time.monotonic()
    with db.session_scope() as session:
        written = quran_store.load_local(session)
    if written:
        print(f"  imported {written:,} rows in {time.monotonic() - started:.1f} seconds")
    else:
        print("  already loaded: nothing to do")
    for note in quran_store.read_local().notes:
        print(f"  note: {note}")

    print()
    if args.no_api:
        print("Step 2: skipped (--no-api)")
    elif not (settings.qf_client_id and settings.qf_client_secret):
        print("Step 2: skipped. The Quran Foundation API is not set up (QF_CLIENT_ID and QF_CLIENT_SECRET).")
    else:
        where = "pre-live: surahs 1 and 2 only" if settings.qf_env == "prelive" else "production"
        print(f"Step 2: the Quran Foundation API ({where}), {from_key} to {to_key}")
        fill_from_api(from_key, to_key)

    print()
    print("Step 3: what is stored now")
    for line in report():
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
