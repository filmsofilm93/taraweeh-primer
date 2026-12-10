"""Build data/quarters.json from the QUL metadata files in data/qul/.

The numbers in data/quarters.json are never typed by hand. This script reads
two files Qasim downloaded from the Quranic Universal Library (QUL,
https://qul.tarteel.ai/):

  - quran-metadata-rub.json: the 240 quarters of a hizb (rub el hizb)
  - imlaei-simple.json: every verse, used here only to count verses per surah

and writes:

  - verse_counts: the number of verses in each of the 114 surahs
  - quarters: the first verse key of each of the 240 quarters

Usage:
    python scripts/build_quarters.py
    python scripts/build_quarters.py --compare /path/to/other/info.json

``--compare`` prints where a second published file (the "info.json" of the
open dataset fawazahmed0/quran-api) disagrees with what the QUL files give.
It changes nothing: data/quarters.json is not written.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
QUL = ROOT / "data" / "qul"
OUT = ROOT / "data" / "quarters.json"


def _load(name: str):
    return json.loads((QUL / name).read_text(encoding="utf-8"))


def build() -> dict:
    verses = _load("imlaei-simple.json")
    counts: dict[int, int] = {}
    for key in verses:
        surah, ayah = (int(part) for part in key.split(":"))
        counts[surah] = max(counts.get(surah, 0), ayah)
    assert sorted(counts) == list(range(1, 115)), "expected surahs 1 to 114"
    verse_counts = [counts[s] for s in range(1, 115)]
    assert sum(verse_counts) == len(verses), "a surah has a gap in its verse numbers"

    rub = _load("quran-metadata-rub.json")
    assert len(rub) == 240, "expected 240 quarters"
    rows = [rub[str(n)] for n in range(1, 241)]
    quarters = [row["first_verse_key"] for row in rows]
    assert quarters[0] == "1:1"
    assert rows[-1]["last_verse_key"] == f"114:{verse_counts[113]}"
    assert sum(row["verses_count"] for row in rows) == len(verses), "quarters do not cover every verse"

    # Each quarter must end on the verse just before the next one starts.
    order = [f"{s}:{a}" for s in range(1, 115) for a in range(1, verse_counts[s - 1] + 1)]
    position = {key: i for i, key in enumerate(order)}
    for this, following in zip(rows, rows[1:]):
        assert position[this["last_verse_key"]] + 1 == position[following["first_verse_key"]], (
            f"quarter {this['rub_number']} does not meet quarter {following['rub_number']}"
        )

    return {
        "source": "Quranic Universal Library (QUL) by Tarteel: quran-metadata-rub.json and imlaei-simple.json",
        "source_url": "https://qul.tarteel.ai/",
        "verse_counts": verse_counts,
        "quarters": quarters,
    }


def compare(data: dict, info_path: Path) -> None:
    info = json.loads(info_path.read_text(encoding="utf-8"))
    refs = sorted(info["maqras"]["references"], key=lambda r: r["maqra"])
    other = [f'{r["start"]["chapter"]}:{r["start"]["verse"]}' for r in refs]
    differences = [
        (number, ours, theirs)
        for number, (ours, theirs) in enumerate(zip(data["quarters"], other), start=1)
        if ours != theirs
    ]
    print(f"Compared with {info_path}: {len(differences)} of 240 quarter starts differ")
    for number, ours, theirs in differences:
        print(f"  quarter {number}: QUL {ours}, other file {theirs}")


def main() -> None:
    args = sys.argv[1:]
    if args and not (len(args) == 2 and args[0] == "--compare"):
        raise SystemExit(__doc__)
    data = build()
    if args:
        # --compare only reads: data/quarters.json is left as it is.
        compare(data, Path(args[1]))
        return
    OUT.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    print(f"Wrote {OUT}: {len(data['quarters'])} quarters, {sum(data['verse_counts'])} verses")


if __name__ == "__main__":
    main()
