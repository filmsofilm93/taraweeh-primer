"""Fetch the word data the Words pages need from the Quran Foundation API, once.

The Words pages (app/words.py) work from files, so a page never waits on the
API and the test copy needs no network. This script asks the Quran
Foundation Content API (the same production credentials as the app) for
every verse of the Quran, surah by surah, and keeps three things it sends
for each word, exactly as sent:

  - its transliteration (``transliteration.text``),
  - its Urdu meaning (``translation.text`` with ``language=ur``),
  - when the reciter in data/sources.json says it (``audio.segments``),
    the time in the verse's recording at which each word starts and ends.

It writes data/qf/word-data.json. Nothing in it is typed by hand or written
by a model. English meanings come from the QUL file already in data/qul/.

Usage:
    python scripts/fetch_word_data.py            # needs QF_CLIENT_ID, QF_CLIENT_SECRET
    python scripts/fetch_word_data.py --check    # compare the file with data/qul/ word counts
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

OUT = ROOT / "data" / "qf" / "word-data.json"
PER_PAGE = 50


def _pages(provider, chapter: int, params: dict):
    page = 1
    while page:
        data = provider._get(f"/verses/by_chapter/{chapter}", {**params, "page": page, "per_page": PER_PAGE})
        if not data:
            return
        yield from data.get("verses") or []
        nxt = (data.get("pagination") or {}).get("next_page")
        page = int(nxt) if nxt and int(nxt) > page else None


def fetch() -> dict:
    from app.providers import get_quran_provider
    from app.providers.quran import absolute_audio_url
    from app.sources import get_sources

    provider = get_quran_provider()
    recitation = get_sources().reciter.id
    verses: dict[str, dict] = {}
    for chapter in range(1, 115):
        english = {
            "words": "true",
            "language": "en",
            "word_fields": "text_uthmani",
            "audio": recitation,
        }
        for raw in _pages(provider, chapter, english):
            words = sorted(
                (w for w in raw.get("words") or [] if (w.get("char_type_name") or "word") == "word"),
                key=lambda w: int(w["position"]),
            )
            audio = raw.get("audio") or {}
            entry = {
                "translit": [((w.get("transliteration") or {}).get("text") or "") for w in words],
                "audio": absolute_audio_url(audio.get("url")),
                # [index, word position, start ms, end ms] as sent; kept as [position, start, end].
                "segments": [
                    [int(s[1]), int(s[2]), int(s[3])]
                    for s in (audio.get("segments") or [])
                    if isinstance(s, list) and len(s) >= 4
                ],
            }
            verses[raw["verse_key"]] = entry
        urdu = {"words": "true", "language": "ur", "word_fields": "location"}
        for raw in _pages(provider, chapter, urdu):
            words = sorted(
                (w for w in raw.get("words") or [] if (w.get("char_type_name") or "word") == "word"),
                key=lambda w: int(w["position"]),
            )
            got = [
                ((w.get("translation") or {}).get("text") or "")
                if ((w.get("translation") or {}).get("language_name") or "").lower() == "urdu"
                else ""
                for w in words
            ]
            verses.setdefault(raw["verse_key"], {})["ur"] = got
        print(f"surah {chapter}: {sum(1 for k in verses if k.startswith(f'{chapter}:'))} verses", flush=True)
    return {
        "_note": (
            "Word data from the Quran Foundation Content API (production), fetched by "
            "scripts/fetch_word_data.py. Each list is by word position (the first item is word 1); "
            "the verse-end mark is left out. translit and ur are the API's transliteration and Urdu "
            "word meaning exactly as sent; segments are [word position, start ms, end ms] in the "
            "verse's recording by the reciter named here. Nothing was typed or written by a model."
        ),
        "source": "Quran Foundation Content API v4, /verses/by_chapter",
        "fetched": date.today().isoformat(),
        "recitation": {"id": recitation, "name": get_sources().reciter.name},
        "verses": verses,
    }


def check(data: dict) -> int:
    hafs = json.loads((ROOT / "data" / "qul" / "qpc-hafs.json").read_text(encoding="utf-8"))
    problems = 0
    for key, row in hafs.items():
        got = data["verses"].get(key)
        if not got:
            print("missing", key)
            problems += 1
            continue
        words = row["text"].replace(" ", " ").split()[:-1]  # the last token is the verse number
        if len(words) != len(got.get("translit", [])):
            print("word count differs", key, len(words), len(got.get("translit", [])))
            problems += 1
        if len(got.get("ur", [])) != len(got.get("translit", [])):
            print("urdu count differs", key)
            problems += 1
    print(f"{len(data['verses'])} verses, {problems} problems")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="only compare the stored file with data/qul/")
    args = parser.parse_args()
    if args.check:
        return 1 if check(json.loads(OUT.read_text(encoding="utf-8"))) else 0
    data = fetch()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True), encoding="utf-8")
    print("wrote", OUT.relative_to(ROOT))
    return 1 if check(data) else 0


if __name__ == "__main__":
    raise SystemExit(main())
