"""Pre-generate primers for the one-juz-a-night preset.

Run it from the project folder, with the virtual environment on:

    python scripts/generate.py --nights 1,2
    python scripts/generate.py --nights 1-5 --languages en
    python scripts/generate.py --nights all --qasim-approved-cost
    python scripts/generate.py --nights 1-8 --saved-searches
    python scripts/generate.py --nights all --languages ar --dry-run

What it does, in batches of five nights:

1. Builds each night in English, then in every other language, through the
   same pipeline the app uses. A night that is already ready is left alone
   unless --force is given. Each primer has two optional parts, the in-depth
   summary and the quiz: a night whose summary or quiz could not be made is
   still ready, and the flag report says which part is missing.
2. Writes each primer to data/primers/ as a bundle the app loads at start-up.
3. After each batch, prints a flag report: failed checks, dropped items,
   term-filter hits and items waiting for approval.
4. Rewrites data/review.md: every occasion report and dictionary entry with
   its id, Arabic, translations and citation, for Qasim to approve by adding
   ids to data/approved.txt. The file is left alone when nothing in it but
   its date would change.
5. Prints the Qaf searches used and the model cost so far.

--dry-run shows the plan and the projected cost, then stops. It writes
nothing at all: no file, no table and no row (the database is opened
read-only, and one that does not exist yet is not created). It needs no key.
It prints two figures: the one checked against the 20-dollar limit (a cautious
estimate, until this database holds a run of its own), and beside it what the
same nights would cost at the average measured so far, read from
data/cost_report.md.

--languages ar builds only the Arabic primers, each translated from the
English primer already stored for its night (shipped in data/primers/ and
loaded first), and never builds English or Urdu again. An Arabic primer asks
the model for its strings, its in-depth summary and its quiz (Prompts 3, 11
and 10) and sends no Qaf search: its book quotes are shown as the books write
them, so Prompt 7 is not asked.

--bundles-dir writes the bundles, and the review list made from them, into
another folder instead of data/primers/ and data/review.md: for a trial run
whose primers must not ship.

--saved-searches builds with the Qaf answers already saved in data/cache/ and
can send no search: it needs no Qaf key. It is for building nights again after
a change that needs no new search (a new stage that reads only the
translation, say). The model is still asked for whatever is not saved, so
this costs model money but no searches. A search that is not saved counts as
failed, and the part that needed it is left out as it would be on a night
when Qaf cannot be reached.

A night that failed can be tried again by running the same command once more:
nights that are ready are skipped, and a failed night leaves none of its
model replies in the cache, so the model is asked afresh (app/pipeline/build.py).

It refuses to start a run whose projected model cost is over 20 US dollars
unless --qasim-approved-cost is given, and it stops at once if the weekly
Qaf stop (2,000 searches) is reached.
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlalchemy import func, select  # noqa: E402

from app import db, generation, nights, versions  # noqa: E402
from app.config import DATA_DIR  # noqa: E402
from app.models import EventLog, Primer  # noqa: E402
from app.pipeline import build_range, bundles, costs, find_current, review  # noqa: E402
from app.providers.types import QafBudgetReached  # noqa: E402
from scripts import _readonly  # noqa: E402

BATCH_SIZE = 5
COST_LIMIT_DOLLARS = 20.0
SEARCHES_PER_NIGHT_AT_MOST = 12
REVIEW_FILE = DATA_DIR / "review.md"
COST_REPORT_FILE = DATA_DIR / "cost_report.md"

#: What one night is assumed to cost in each language when this database holds
#: no real run to measure from. It is the figure checked against the 20-dollar
#: limit, and it is cautious on purpose. Measured on 10 Dec 2026 with
#: claude-sonnet-5-5, nights 1 to 8, as data/cost_report.md shows: the parts
#: older than the in-depth summary and the quiz cost about $0.29 a night in
#: English and $0.06 in Urdu. The summary and the quiz, built that night with
#: their final rules (a second reader for the summary, one mending, and the
#: whole night's translation given to the quiz's second reader), cost about
#: $0.30 to $0.40 more in English and $0.05 to $0.08 more in Urdu. The cost
#: report, which takes each stage from its fullest run, says $0.66 and $0.14
#: for a night. Nights 9 to 30 were measured on 11 Dec 2026, when they were
#: written: about $0.78 a night for both languages, and over all 30 nights the
#: cost report says $0.64 and $0.14. The two figures below stay above that on
#: purpose and come to $0.90 a night, so nights 9 to 30 in both languages come
#: to $19.80, just under the limit; all thirty at once come to $27.00, over it,
#: and are to be built in two runs. Once a real run is in this database's call
#: log, its measured average is used instead.
#: Arabic (12 Dec 2026) is asked what Urdu is asked but for Prompt 7, the
#: translation of each book quote, so it costs less than Urdu. Night 8, the
#: trial build of 12 Dec 2026, cost $0.085 in five calls (Prompt 3 once, the
#: in-depth summary twice, the quiz and its second pass); the summary's two
#: requests are most of it. It keeps Urdu's cautious figure until a run of
#: Arabic nights is in the call log.
ESTIMATED_DOLLARS = {"en": 0.72, "ur": 0.18, "ar": 0.18}

#: One line of "Average for one build of a night" in data/cost_report.md, as
#: scripts/cost_report.py writes it: "  en: $0.288 a night over 8 night(s) -> ...".
_REPORTED_AVERAGE = re.compile(r"^[ \t]*([a-z]{2}): \$(\d+(?:\.\d+)?) a night over (\d+) night", re.MULTILINE)


def parse_nights(text: str, last: int) -> list[int]:
    """ "1,2", "1-5", "3,7-9" or "all" as a sorted list of night numbers."""
    if text.strip().lower() == "all":
        return list(range(1, last + 1))
    chosen: set[int] = set()
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        first, _, end = part.partition("-")
        low, high = int(first), int(end or first)
        if not 1 <= low <= high <= last:
            raise ValueError(f"nights run from 1 to {last}; got {part!r}")
        chosen.update(range(low, high + 1))
    if not chosen:
        raise ValueError("no nights were named")
    return sorted(chosen)


def model_events(session, since: datetime | None = None) -> list[EventLog]:
    query = select(EventLog).where(EventLog.kind == EventLog.LLM_CALL)
    if since is not None:
        query = query.where(EventLog.created_at >= since)
    return list(session.scalars(query))


def search_count(session, since: datetime | None = None) -> int:
    query = select(func.count()).select_from(EventLog).where(EventLog.kind == EventLog.QAF_SEARCH)
    if since is not None:
        query = query.where(EventLog.created_at >= since)
    return int(session.scalar(query) or 0)


#: Printed under the list of failed nights. True since a failed build forgets the
#: model replies it used (app/pipeline/build.py); before that, a second run was
#: served the same replies and failed the same way.
RETRY_HINT = (
    "To try a failed night again, run the same command once more. Nights that are ready are\n"
    "skipped. The model is asked afresh for the failed night (its saved replies were cleared),\n"
    "which costs at most about what one new night costs. Qaf answers stay saved, so a search\n"
    "that was already answered is not sent again."
)


def cost_per_night(session, juz_labels: set[str]) -> dict[str, float]:
    """Average dollars for one fresh build of a night, by language, from this database's real runs.

    Only complete nights of the one-juz preset count (their outline or their
    strings were really asked for), and a night built several times counts
    once: see app/pipeline/costs.py.
    """
    markers = list(session.scalars(
        select(EventLog)
        .where(EventLog.kind.in_((costs.BUILT_EVENT, EventLog.GENERATION)))
        .order_by(EventLog.created_at, EventLog.id)
    ))
    fresh = costs.fresh_builds(model_events(session), costs.build_ends(markers))
    dollars: dict[str, list[float]] = {}
    for (night, language), stages in fresh.items():
        if night in juz_labels and ("outline" in stages or "translate" in stages):
            dollars.setdefault(language, []).append(costs.total(stages.values()).dollars)
    return {language: sum(values) / len(values) for language, values in dollars.items()}


def reported_averages(path: Path | None = None) -> dict[str, tuple[float, int]]:
    """What one fresh build of a night has cost on average, by language, as data/cost_report.md says.

    ``{language: (dollars a night, the nights it was measured over)}``. Empty
    when the file is missing, cannot be read or holds no such line. The figure
    is printed beside the projection and nothing is decided from it, so a file
    this cannot read costs one line of output and no more.
    """
    try:
        text = (path or COST_REPORT_FILE).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return {}
    found: dict[str, tuple[float, int]] = {}
    for language, dollars, nights_measured in _REPORTED_AVERAGE.findall(text):
        if language in versions.LANGUAGES and int(nights_measured) > 0:
            found[language] = (float(dollars), int(nights_measured))
    return found


def measured_line(todo: list[tuple[int, str]], averages: dict[str, tuple[float, int]]) -> str:
    """The dry run's second cost line: the same primers at the average measured so far."""
    where = _shown(COST_REPORT_FILE)
    languages = sorted({language for _, language in todo})
    if not languages:
        return ""
    if any(language not in averages for language in languages):
        return f"At the measured average: not known ({where} gives no average for every language asked for)."
    total = sum(averages[language][0] for _, language in todo)
    each = ", ".join(
        f"{k} ${averages[k][0]:.3f} over {averages[k][1]} night{'' if averages[k][1] == 1 else 's'}"
        for k in languages
    )
    return f"At the measured average: about ${total:.2f}\n  (per night: {each}; from {where})."


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pre-generate primers for the one-juz-a-night preset.")
    parser.add_argument("--nights", default="1,2", help='which nights: "1,2", "1-5" or "all" (default: 1,2)')
    parser.add_argument("--languages", default=",".join(versions.LANGUAGES),
                        help=f"which languages, English first (default: {','.join(versions.LANGUAGES)}); "
                             "ar alone translates the stored English primers into Arabic")
    parser.add_argument("--bundles-dir", type=Path, default=None,
                        help="write bundles and their review list here, not to data/primers/ (a trial run)")
    parser.add_argument("--force", action="store_true", help="build again even when a night is ready")
    parser.add_argument("--qasim-approved-cost", action="store_true",
                        help=f"Qasim has approved a run projected over {COST_LIMIT_DOLLARS:.0f} US dollars")
    parser.add_argument("--query-style", choices=["verse", "verse+surah"], default=None,
                        help="how the lesson search is worded (default: as data/sources.json says)")
    parser.add_argument("--dry-run", action="store_true", help="show the plan and the projected cost, then stop")
    parser.add_argument("--saved-searches", action="store_true",
                        help="use only the Qaf answers saved in data/cache/; send no search (needs no Qaf key)")
    args = parser.parse_args(argv)

    all_nights = nights.compute_nights("juz", {}, {})
    numbers = {(n.from_key, n.to_key): n.number for n in all_nights}
    try:
        chosen = [all_nights[n - 1] for n in parse_nights(args.nights, len(all_nights))]
    except ValueError as exc:
        parser.error(str(exc))
    languages = tuple(code.strip() for code in args.languages.split(",") if code.strip())
    unknown = [code for code in languages if code not in versions.LANGUAGES]
    if unknown:
        parser.error(f"unknown language(s): {', '.join(unknown)}")
    if versions.SOURCE_LANGUAGE not in languages:
        print("Note: a translation is made from the English primer, which must already be ready.")

    readable = True
    if args.dry_run:
        # A dry run writes nothing: the database is opened read-only, and neither
        # a missing database nor a missing table is created.
        url = _readonly.readonly_url()
        if url is not None:
            db.init_engine(url)
        readable = url is not None and {Primer.__tablename__, EventLog.__tablename__} <= _readonly.tables(
            db.get_engine()
        )
        if not readable:
            print("Dry run: there is no database with primers yet, so every night counts as not built.")
    else:
        db.init_engine()
        db.create_all()
        # A night shipped in data/primers/ is ready in the app from its first
        # start, and it must be ready here too. In a folder where the app has
        # never been started this database is new: without this step every
        # shipped night would count as not built and be written again, at full
        # cost, over a bundle that was read and checked.
        with db.session_scope() as session:
            shipped = generation.load_seeds(session)
        if shipped:
            print(f"Loaded {shipped} primer(s) shipped in data/primers/ into this database.")
    started = datetime.now(timezone.utc)

    # -- the plan and its projected cost --------------------------------------
    measured: dict[str, float] = {}
    todo: list[tuple[int, str]] = [(night.number, language) for night in chosen for language in languages]
    if readable:
        with db.session_scope() as session:
            measured = cost_per_night(session, {f"{n.from_key}-{n.to_key}" for n in all_nights})
            todo = []
            for night in chosen:
                for language in languages:
                    row = find_current(session, night.from_key, night.to_key, language)
                    ready = row is not None and row.status == Primer.READY and row.content
                    if args.force or not ready:
                        todo.append((night.number, language))
    # The cautious figure is never below the average the cost report measured.
    averages = reported_averages()
    cautious = {k: max(v, averages.get(k, (0.0, 0))[0]) for k, v in ESTIMATED_DOLLARS.items()}
    per_night = {**cautious, **measured}
    projected = sum(per_night.get(language, max(per_night.values())) for _, language in todo)
    english_nights = len({n for n, language in todo if language == versions.SOURCE_LANGUAGE})
    if not measured:
        basis = "a cautious estimate: this database holds no earlier run"
    elif set(ESTIMATED_DOLLARS) <= set(measured):
        basis = "measured on this database's earlier runs"
    else:
        basis = "measured on this database's earlier runs where it has them, a cautious estimate otherwise"
    print(f"Nights: {', '.join(str(n.number) for n in chosen)}   Languages: {', '.join(languages)}")
    print(f"To build: {len(todo)} primer(s); {len(chosen) * len(languages) - len(todo)} already ready.")
    print(
        f"Projected model cost: about ${projected:.2f}, the figure checked against the "
        f"${COST_LIMIT_DOLLARS:.0f} limit\n"
        f"  (per night: {', '.join(f'{k} ${v:.2f}' for k, v in sorted(per_night.items()))}; {basis})."
    )
    second = measured_line(todo, averages)
    if second:
        print(second)
    if args.saved_searches:
        print("Qaf searches: none can be sent (--saved-searches); only answers saved in data/cache/ are read.")
    else:
        print(f"Qaf searches: at most {english_nights * SEARCHES_PER_NIGHT_AT_MOST} "
              f"({SEARCHES_PER_NIGHT_AT_MOST} a night); answers already cached cost none.")
    if projected > COST_LIMIT_DOLLARS and not args.qasim_approved_cost:
        print(
            f"\nSTOPPED before starting: the projected cost is over ${COST_LIMIT_DOLLARS:.0f}.\n"
            "Ask Qasim. If he approves, run the same command again with --qasim-approved-cost."
        )
        return 2
    if args.dry_run:
        print("Dry run: nothing was built and nothing was written." if todo else "Nothing to build.")
        return 0
    out_dir, review_file = bundles.PRIMERS_DIR, REVIEW_FILE
    if args.bundles_dir is not None and args.bundles_dir.resolve() != bundles.PRIMERS_DIR.resolve():
        out_dir = args.bundles_dir.resolve()
        review_file = out_dir / "review.md"
        print(f"Bundles go to {_shown(out_dir)}, and their review list to {_shown(review_file)}.")
    if not todo:
        print("Nothing to build.")
        write_review(numbers, out_dir, review_file)
        return 0

    from app.providers import get_llm, get_qaf, get_qaf_offline

    qaf, llm = (get_qaf_offline() if args.saved_searches else get_qaf()), get_llm()
    print(f"Model: {llm.model}.  Qaf searches in the last week (this database): {qaf.searches_this_week()}")

    # -- the run, in batches of five nights -----------------------------------
    failures: list[str] = []
    stopped = False
    for start in range(0, len(chosen), BATCH_SIZE):
        batch = chosen[start : start + BATCH_SIZE]
        print(f"\n=== Batch: nights {batch[0].number} to {batch[-1].number} ===")
        batch_bundles: list[dict] = []
        for night in batch:
            print(f"\nNight {night.number}: {night.from_key} to {night.to_key}")
            try:
                with db.session_scope() as session:
                    build_range(
                        session, night.from_key, night.to_key, qaf=qaf, llm=llm,
                        languages=languages, force=args.force, query_style=args.query_style,
                        progress=lambda stage: print(f"  {stage} ...", flush=True),
                    )
            except QafBudgetReached as exc:
                print(f"\nSTOPPED: {generation.safe_error(exc)}\nTell Qasim. Nothing more was generated.")
                stopped = True
            except Exception as exc:  # noqa: BLE001 - one night must not end the whole run
                # safe_error cuts any configured key out of the line before it is shown.
                failures.append(f"night {night.number}: {generation.safe_error(exc)}")
                print(f"  FAILED: {generation.safe_error(exc)}")

            # Whatever is ready for this night is written out, even if a later language failed.
            with db.session_scope() as session:
                written = []
                for language in languages:
                    primer = find_current(session, night.from_key, night.to_key, language)
                    if primer is not None and primer.status == Primer.READY and primer.content:
                        path = bundles.write_bundle(session, primer, out_dir)
                        batch_bundles.append(bundles.export_bundle(session, primer))
                        written.append(language)
                        print(f"  wrote {_shown(path)}")
                session.add(EventLog(
                    kind=EventLog.GENERATION, scope="script",
                    data={"night": night.number, "range": f"{night.from_key}-{night.to_key}",
                          "languages": written},
                ))
            if stopped:
                break

        print(f"\n--- Flag report: nights {batch[0].number} to {batch[-1].number} ---")
        print(review.flag_report(batch_bundles, numbers))
        with db.session_scope() as session:
            spent = costs.total(costs.summarise(model_events(session, started)).values())
            print(
                f"\nSo far this run: {search_count(session, started)} Qaf search(es) really sent, "
                f"{spent.calls} model call(s), ${spent.dollars:.2f}."
            )
        if stopped:
            break

    write_review(numbers, out_dir, review_file)
    with db.session_scope() as session:
        spent = costs.total(costs.summarise(model_events(session, started)).values())
        sent = search_count(session, started)
    print("\n=== Done ===")
    print(f"Qaf searches really sent this run: {sent}.  In the last week (this database): {qaf.searches_this_week()}.")
    print(f"Model calls this run: {spent.calls}; cost ${spent.dollars:.2f} "
          f"(prices: {costs.PRICES_SOURCE}, read {costs.PRICES_READ_ON}).")
    if spent.unpriced_calls:
        print(f"  {spent.unpriced_calls} call(s) used a model with no price in app/pipeline/costs.py.")
    if failures:
        print("Failed:")
        for line in failures:
            print(f"  - {line}")
        print(RETRY_HINT)
    print("Next: read data/review.md, add approved ids to data/approved.txt, "
          "and run scripts/cost_report.py for the cost per night.")
    return 1 if failures or stopped else 0


def _shown(path: Path) -> str:
    """A path as it is printed: from the project folder when it is inside it."""
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def write_review(
    numbers: dict[tuple[str, str], int], directory: Path | None = None, review_file: Path | None = None
) -> bool:
    """Rewrite data/review.md from every bundle in data/primers/. False when it was left as it was.

    ``directory`` and ``review_file`` name another folder of bundles and the
    review list made from it (``--bundles-dir``).

    The file carries the moment it was written. When nothing else would
    change it is not written again, so a run that built nothing leaves no
    change behind for git to show.
    """
    directory = directory or bundles.PRIMERS_DIR
    review_file = review_file or REVIEW_FILE
    found = [bundle for _, bundle in bundles.read_bundles(directory)]
    text = review.review_markdown(found, numbers)
    try:
        current = review_file.read_text(encoding="utf-8")
    except OSError:
        current = None
    if current is not None and review.without_date(current) == review.without_date(text):
        print(f"\n{_shown(review_file)} already says what the {len(found)} bundle(s) in {_shown(directory)}/ "
              "hold: left as it was.")
        return False
    review_file.write_text(text, encoding="utf-8")
    print(f"\nWrote {_shown(review_file)} from {len(found)} bundle(s) in {_shown(directory)}/.")
    return True


if __name__ == "__main__":
    raise SystemExit(main())
