"""Compare the stored Quran with the Quran Foundation API and print every difference.

Run it from the project folder, with the virtual environment on:

    python scripts/cross_check.py                      # surahs 1 and 2
    python scripts/cross_check.py --from 2:255 --to 2:255
    python scripts/cross_check.py --fresh              # ask the API again, not the saved answers

The stored text comes from the QUL files in data/qul/. The API is a second,
independent copy. For every verse both hold, this compares the simple Arabic
text letter for letter, the Uthmani text when one is stored, the quarter
number, and the number of words against the QUL word-by-word file.
Translations are not compared: the API's editions and ids differ.

With pre-live credentials the API holds surahs 1 and 2 only; anything else is
listed as "not compared". It changes nothing in the database except loading
the local files if they are not loaded yet. It never prints a key.

Exit code: 0 when everything compared agrees, 1 when a difference was found
or nothing could be compared.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import db, providers, quran_store  # noqa: E402
from app.quran_meta import get_meta  # noqa: E402

STEP = 300  # verses per comparison, to keep each API read modest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare the stored Quran with the Quran Foundation API.")
    parser.add_argument("--from", dest="from_key", default="1:1")
    parser.add_argument("--to", dest="to_key", default="2:286")
    parser.add_argument("--fresh", action="store_true", help="do not use saved API answers")
    args = parser.parse_args(argv)

    meta = get_meta()
    try:
        from_key, to_key = meta.normalize(args.from_key), meta.normalize(args.to_key)
        low, high = meta.index(from_key), meta.index(to_key)
        if low > high:
            raise ValueError(f"the range runs backwards: {from_key} to {to_key}")
    except ValueError as exc:
        print(f"Not a usable range: {exc}")
        return 2

    if args.fresh:
        providers.set_cache_enabled(False)
    db.init_engine()
    db.create_all()
    with db.session_scope() as session:
        quran_store.load_local(session)

    compared = 0
    differences: list[str] = []
    notes: list[str] = []
    for start in range(low, high + 1, STEP):
        end = min(start + STEP - 1, high)
        with db.session_scope() as session:
            result = quran_store.cross_check_report(session, meta.key(start), meta.key(end))
        compared += result.compared
        differences += result.differences
        notes += [note for note in result.notes if note not in notes]

    print(f"Cross-check of {from_key} to {to_key} ({high - low + 1:,} verses) against the Quran Foundation API")
    print(f"Verses compared: {compared:,}")
    print(f"Differences found: {len(differences)}")
    for line in differences:
        print(f"  - {line}")
    for line in notes:
        print(f"  note: {line}")
    if compared and not differences:
        print("Every verse compared has the same simple Arabic text, quarter number and word count in both sources.")
    return 0 if compared and not differences else 1


if __name__ == "__main__":
    sys.exit(main())
