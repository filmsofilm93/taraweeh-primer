"""Find du'a and dhikr for the last ten nights in the pinned books, and save them.

Run it from the project folder, with the virtual environment on:

    python scripts/build_last_ten.py
    python scripts/build_last_ten.py --saved-searches

Qasim picked this on 13 Dec 2026 ("Du'a and adhkar from Qaf"). What it does:

1. Sends the searches below (at most ``len(SEARCHES)``), each filtered to one
   of the books in data/sources.json ``qaf.last_ten_books``, and drops any
   result from another book.
2. Reads the first few passages of each (a passage read is not a search) and
   asks Prompt 12 (app/pipeline/last_ten.py) whether it gives the words of a
   du'a or a dhikr tied to Ramadan's last nights, and which sentences.
3. Puts each chosen quote into Urdu with Prompt 7, as for every book quote.
4. Writes data/last_ten.json (the passages as Qaf sent them, the quotes'
   sentence numbers and their translations) and data/review_last_ten.md (the
   list for Qasim: Arabic cut by code from the passage, the app's English and
   Urdu, the source and its link).

Nothing shows until Qasim adds a quote's ID to data/approved.txt. Running it
again writes the file afresh: an approved ID that the new run does not find
again simply matches nothing. Model replies and Qaf answers are saved in the
git-ignored data/cache/, so a second run asks again only what changed.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlalchemy import select  # noqa: E402

from app import approvals, db, quotes  # noqa: E402
from app import last_ten as store  # noqa: E402
from app.config import DATA_DIR  # noqa: E402
from app.models import EventLog  # noqa: E402
from app.pipeline import arabic, costs, translate  # noqa: E402
from app.pipeline import last_ten as pipeline  # noqa: E402
from app.pipeline.quoting import NEIGHBOUR_RADIUS, Report, not_pinned, passage_row  # noqa: E402
from app.pipeline.review import _citation, _quote_lines  # noqa: E402
from app.providers import get_llm, get_qaf, get_qaf_offline  # noqa: E402
from app.sources import get_sources  # noqa: E402

REVIEW_FILE = DATA_DIR / "review_last_ten.md"

#: (book number in ``last_ten_books``, what to search for). Descriptions of
#: what is wanted, never the words of a du'a: the books give those.
SEARCHES = (
    (0, "ما يقوله في ليلة القدر من الدعاء"),
    (0, "الإكثار من الدعاء والذكر في العشر الأواخر من رمضان"),
    (0, "الأذكار في الصيام وعند الفطر"),
    (1, "الدعاء بالعفو في ليلة القدر"),
    (1, "الاجتهاد في العشر الأواخر من رمضان بالذكر والدعاء"),
    (1, "وظائف العشر الأواخر من رمضان وإحياء الليل"),
)
SEARCH_LIMIT = 10
#: Passages of each search that Prompt 12 reads, in Qaf's order.
PASSAGES_PER_SEARCH = 4


def _arabic_of(row, numbers) -> str:
    return quotes.slice_quote(list(row.sentences), list(numbers)).text


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--saved-searches", action="store_true", help="send no search: use the saved answers")
    args = parser.parse_args()

    sources = get_sources()
    books = list(sources.last_ten_books)
    if not books:
        print("data/sources.json names no qaf.last_ten_books: nothing to do.")
        return 1

    db.init_engine()
    db.create_all()
    started = datetime.now(timezone.utc)
    qaf = get_qaf_offline() if args.saved_searches else get_qaf()
    llm = get_llm()
    report = Report()
    label = "last-ten"

    # 1 and 2: search, read, choose.
    rows: dict[str, object] = {}
    found: list[pipeline.Found] = []
    read: set[str] = set()
    for book_number, query in SEARCHES:
        book = books[book_number]
        try:
            results = qaf.search(query, book_ids=[book.book_id], limit=SEARCH_LIMIT, label=label)
        except Exception as exc:  # noqa: BLE001 - one failed search leaves the others
            report.note(pipeline.STAGE, f"a search in {book.book_name} failed ({type(exc).__name__})")
            continue
        report.searches[pipeline.STAGE] = report.searches.get(pipeline.STAGE, 0) + 1
        taken = 0
        for hit in results:
            if taken == PASSAGES_PER_SEARCH:
                break
            if not_pinned(hit.book_id, [book.book_id]) or hit.id in read:
                continue
            read.add(hit.id)
            taken += 1
            try:
                row = passage_row(qaf.get_passage(hit.id, radius=NEIGHBOUR_RADIUS))
            except Exception as exc:  # noqa: BLE001
                report.note(pipeline.STAGE, f"passage {hit.id} could not be read ({type(exc).__name__})")
                continue
            if not_pinned(row.book_id, [book.book_id]):
                report.drop(pipeline.STAGE, hit.id, "the passage is not from the book searched")
                continue
            rows[row.passage_id] = row
            choice = pipeline.choose(llm, row, label=label, report=report)
            if choice is not None:
                found.append(choice)

    # The same words found twice (the same report in both books, or one
    # passage met by two searches): the shorter quote is kept.
    kept: list[pipeline.Found] = []
    for choice in sorted(found, key=lambda c: c.chars):
        letters = arabic.bare(_arabic_of(rows[choice.passage_id], choice.sentences))
        if any(
            letters in arabic.bare(_arabic_of(rows[k.passage_id], k.sentences))
            or arabic.bare(_arabic_of(rows[k.passage_id], k.sentences)) in letters
            for k in kept
        ):
            report.note(pipeline.STAGE, f"{choice.id}: the same words as a shorter quote, left out")
            continue
        kept.append(choice)
    order = {c.id: n for n, c in enumerate(found)}
    kept.sort(key=lambda c: order[c.id])

    # 3: Urdu, from the Arabic, with the English for reference.
    entries = []
    for choice in kept:
        row = rows[choice.passage_id]
        urdu = translate.translate_quote(
            llm, language="ur", passage=row, sentences=list(choice.sentences),
            english=choice.english, label=label, report=report, item=choice.id,
        )
        if not urdu:
            report.drop(pipeline.STAGE, choice.id, "no Urdu translation passed its checks")
            continue
        entries.append(
            {
                "id": choice.id,
                "passage_id": choice.passage_id,
                "sentences": list(choice.sentences),
                "topic": choice.topic,
                "translations": {"en": choice.english, "ur": urdu},
            }
        )

    # 4: the file and the review list.
    quoted = sorted({e["passage_id"] for e in entries})
    data = {
        "format": store.FORMAT,
        "_note": (
            "Written by scripts/build_last_ten.py; never edit by hand. Every passage is as Qaf "
            "sent it; each quote is sentence numbers into it, cut out by code. A quote shows "
            "only once its id is in data/approved.txt."
        ),
        "version": pipeline.VERSION,
        "model": llm.model,
        "made_at": started.isoformat(timespec="seconds"),
        "books": [{"book_id": b.book_id, "book_name": b.book_name, "author": b.name} for b in books],
        "quotes": entries,
        "passages": [
            {name: getattr(rows[pid], name) for name in store.PASSAGE_FIELDS} for pid in quoted
        ],
        "report": report.as_dict(),
    }
    store.LAST_TEN_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    store.reset()
    REVIEW_FILE.write_text(review_markdown(entries, rows), encoding="utf-8")

    with db.session_scope() as session:
        events = list(
            session.scalars(
                select(EventLog).where(EventLog.kind == EventLog.LLM_CALL, EventLog.created_at >= started)
            )
        )
        spent = costs.total(costs.summarise(events).values())
    print(f"Searches: {report.searches.get(pipeline.STAGE, 0)}; passages read: {len(read)}; "
          f"chosen: {len(found)}; kept: {len(entries)}.")
    print(f"Model calls this run: {spent.calls}; cost ${spent.dollars:.2f}.")
    print(f"Wrote {store.LAST_TEN_FILE.relative_to(ROOT)} and {REVIEW_FILE.relative_to(ROOT)}.")
    return 0


def review_markdown(entries: list[dict], rows: dict) -> str:
    approved = approvals.approved_ids()
    stamp = datetime.now(timezone.utc).strftime("%d %b %Y, %H:%M UTC")
    lines = [
        "# Review list: du'a and dhikr for the last ten nights",
        "",
        f"Written by `scripts/build_last_ten.py` on {stamp}. Do not edit by hand.",
        "",
        "Each item is saved hidden. To show one on nights 21 to 30, copy its ID onto a line of "
        "its own in `data/approved.txt`. To reject one, do nothing: it stays hidden.",
        "",
        "The Arabic is copied by code from the passage on Qaf, exactly as Qaf returned it. The "
        "English and Urdu are this app's own translations, made by AI. Check the Arabic against "
        "the linked source before approving.",
        "",
    ]
    for number, entry in enumerate(entries, start=1):
        row = rows[entry["passage_id"]]
        passage = {name: getattr(row, name) for name in store.PASSAGE_FIELDS}
        quote = quotes.slice_quote(list(row.sentences), entry["sentences"])
        status = "approved" if entry["id"] in approved else "waiting for approval (hidden)"
        lines += [
            f"## {number}. {'Du' + chr(39) + 'a' if entry['topic'] == 'dua' else 'Dhikr'}",
            "",
            f"- ID: `{entry['id']}`",
            f"- Status: {status}",
            f"- Source: {_citation(passage)}",
            f"- On Qaf: {passage.get('url') or 'no link'}",
        ]
        if passage.get("turath_url"):
            lines.append(f"- Printed page: {passage['turath_url']}")
        lines += ["", "Arabic (copied from Qaf):", "", _quote_lines(quote.display), ""]
        for language, name in (("en", "English"), ("ur", "Urdu")):
            lines += [f"{name} (translated by this app):", "", _quote_lines(entry["translations"][language]), ""]
    if not entries:
        lines += ["Nothing was found that passed every check.", ""]
    return "\n".join(lines).rstrip() + "\n"


if __name__ == "__main__":
    raise SystemExit(main())
