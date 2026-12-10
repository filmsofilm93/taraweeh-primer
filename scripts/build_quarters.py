"""Build data/quarters.json from a published Quran metadata file.

The numbers in data/quarters.json are never typed by hand. This script reads
the "info.json" file of the open dataset fawazahmed0/quran-api
(https://github.com/fawazahmed0/quran-api) and writes:

  - verse_counts: the number of verses in each of the 114 surahs
  - quarters: the first verse key of each of the 240 quarters of a hizb

Usage:
    python scripts/build_quarters.py /path/to/info.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "quarters.json"


def build(info_path: Path) -> dict:
    info = json.loads(info_path.read_text(encoding="utf-8"))

    chapters = sorted(info["chapters"], key=lambda c: c["chapter"])
    verse_counts = [len(c["verses"]) for c in chapters]
    assert len(verse_counts) == 114, "expected 114 surahs"
    assert sum(verse_counts) == info["verses"]["count"], "verse total does not match"

    refs = sorted(info["maqras"]["references"], key=lambda r: r["maqra"])
    quarters = [f'{r["start"]["chapter"]}:{r["start"]["verse"]}' for r in refs]
    assert len(quarters) == 240, "expected 240 quarters"
    assert quarters[0] == "1:1"

    # Cross-check inside the same file: every 8th quarter must start a juz.
    juz_starts = [
        f'{r["start"]["chapter"]}:{r["start"]["verse"]}'
        for r in sorted(info["juzs"]["references"], key=lambda r: r["juz"])
    ]
    assert len(juz_starts) == 30
    assert [quarters[i] for i in range(0, 240, 8)] == juz_starts, "juz starts do not line up"

    return {
        "source": "fawazahmed0/quran-api info.json (maqras = quarters of a hizb)",
        "source_url": "https://github.com/fawazahmed0/quran-api",
        "verse_counts": verse_counts,
        "quarters": quarters,
    }


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    data = build(Path(sys.argv[1]))
    OUT.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    print(f"Wrote {OUT}: {len(data['quarters'])} quarters, {sum(data['verse_counts'])} verses")


if __name__ == "__main__":
    main()
