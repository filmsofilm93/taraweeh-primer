"""What the model cost, per night and per stage, and the Qaf searches per night.

Run it from the project folder, with the virtual environment on:

    python scripts/cost_report.py
    python scripts/cost_report.py --nights 30
    python scripts/cost_report.py --db /tmp/one.db --db /tmp/two.db
    python scripts/cost_report.py --db /tmp/one.db --db /tmp/two.db --write --note "what each log is"
    python scripts/cost_report.py --db /tmp/builds.db --tuning-db /tmp/tuning.db

It reads the call log: the ``event_log`` rows the model client writes for
every real (uncached) call, and the rows the Qaf client writes for every
real search. A reply served from the disk cache cost nothing and is not in
the log.

Without ``--db`` it reads the database the app is set up to use. With
``--db`` (once for each file) it reads those SQLite files instead and adds
them up. A call that is in more than one of them, because one database was
started as a copy of another, is counted once.

``--tuning-db`` (once for each file) names a log of prompt tuning: calls that
tried a prompt out on a night and belong to no build of it. They are money
spent, so they are in part 1. They are left out of part 2, because what a
night costs to build is not what it cost to get its prompts right. A call
that is also in a ``--db`` log counts as a build call.

It only reads. Every database is opened read-only, a database that does not
exist is not created, and nothing is written unless ``--write`` is given:
then the same text is also saved as data/cost_report.md, so that the
evidence of what was spent stays in the repository when the databases are
gone. The log holds numbers and labels only (no prompt, no reply, no key),
and so does this report.

It prints:

1. What was spent so far: every call and search in the log, in total, by
   stage, and by night, language and stage. Nights built more than once are
   all in it.
2. What ONE fresh build of each night costs. When a night was built again
   (after a prompt changed, say), each stage is counted once, from the
   build that asked the model the most for it (a rebuild that found its
   replies in the cache is not what a fresh build costs). The projection
   for a whole month is made from these. Tuning calls are not in it.

Prices are Anthropic's published API prices (see app/pipeline/costs.py for
where and when they were read). They are not from memory.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.engine import Engine  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app import nights  # noqa: E402
from app.config import DATA_DIR  # noqa: E402
from app.models import EventLog, Primer  # noqa: E402
from app.pipeline import costs  # noqa: E402
from scripts import _readonly  # noqa: E402

OUT = DATA_DIR / "cost_report.md"
HEADER = f"{'calls':>5} {'input':>10} {'output':>10} {'cache read':>10} {'cache wrt':>10} {'dollars':>9}"
KINDS = (EventLog.LLM_CALL, EventLog.QAF_SEARCH, costs.BUILT_EVENT, EventLog.GENERATION)


@dataclass(frozen=True)
class Row:
    """One event-log row, read out of its database."""

    kind: str
    scope: str
    data: dict
    created_at: datetime
    #: True for a call found only in a tuning log (``--tuning-db``).
    tuning: bool = False

    @property
    def same_as(self) -> tuple:
        """What makes two rows the same call: used to count a copied row once."""
        return (self.kind, self.scope, self.created_at, json.dumps(self.data, sort_keys=True))


@dataclass
class Logs:
    """The call logs of one or more databases, each call counted once."""

    rows: list[Row] = field(default_factory=list)
    #: range -> the searches its latest ready English primer says one build asked for
    asked: dict[str, dict] = field(default_factory=dict)
    #: one line of counts for each database read, as it was found
    sources: list[tuple[str, int, int]] = field(default_factory=list)

    def of(self, *kinds: str) -> list[Row]:
        return [row for row in self.rows if row.kind in kinds]


def _tokens(usage: costs.Usage) -> str:
    return (
        f"{usage.calls:>5} {usage.input_tokens:>10,} {usage.output_tokens:>10,} "
        f"{usage.cache_read_input_tokens:>10,} {usage.cache_creation_input_tokens:>10,} "
        f"{usage.dollars:>9.4f}"
    )


def searches_by_night(events) -> dict[str, dict[str, int]]:
    """Real Qaf searches by range and feature, from labels like "1:1-2:141|en|lesson"."""
    counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for event in events:
        parts = ((event.data or {}).get("label") or "").split("|")
        night = parts[0] or "(no label)"
        feature = parts[2] if len(parts) > 2 else "(other)"
        counts[night][feature] += 1
    return counts


# --------------------------------------------------------------------------
# Reading


def read_logs(engines: list[tuple[str, Engine]], tuning: frozenset[str] | set[str] = frozenset()) -> Logs:
    """Read the call log of each database and add them up, a copied row counted once.

    ``tuning`` names the databases (as they are named in ``engines``) that
    are logs of prompt tuning. A row found only in those is marked as tuning.
    """
    logs = Logs()
    merged: Counter = Counter()
    by_key: dict[tuple, Row] = {}
    in_a_build_log: set[tuple] = set()
    latest: dict[str, tuple] = {}
    for name, engine in engines:
        have = _readonly.tables(engine)
        found: Counter = Counter()
        with Session(engine) as session:
            if EventLog.__tablename__ in have:
                query = select(
                    EventLog.kind, EventLog.scope, EventLog.data, EventLog.created_at
                ).where(EventLog.kind.in_(KINDS))
                for kind, scope, data, created_at in session.execute(query):
                    row = Row(kind, scope or "", dict(data or {}), created_at)
                    found[row.same_as] += 1
                    by_key[row.same_as] = row
            if Primer.__tablename__ in have:
                query = select(Primer.from_key, Primer.to_key, Primer.content, Primer.updated_at).where(
                    Primer.language == "en", Primer.status == Primer.READY
                )
                for from_key, to_key, content, updated_at in session.execute(query):
                    night = f"{from_key}-{to_key}"
                    searches = dict(((content or {}).get("report") or {}).get("searches") or {})
                    stamp = (str(updated_at or ""), name)
                    if night not in latest or stamp >= latest[night][0]:
                        latest[night] = (stamp, searches)
        for key, count in found.items():
            merged[key] = max(merged[key], count)
        if name not in tuning:
            in_a_build_log.update(found)
        logs.sources.append((
            f"{name} (prompt tuning)" if name in tuning else name,
            sum(n for key, n in found.items() if key[0] == EventLog.LLM_CALL),
            sum(n for key, n in found.items() if key[0] == EventLog.QAF_SEARCH),
        ))
    for key, count in merged.items():
        row = by_key[key]
        if key not in in_a_build_log:
            row = Row(row.kind, row.scope, row.data, row.created_at, tuning=True)
        logs.rows.extend([row] * count)
    logs.rows.sort(key=lambda row: (row.created_at, row.kind, row.scope))
    logs.asked = {night: searches for night, (_, searches) in latest.items()}
    return logs


def open_sources(paths: list[str]) -> list[tuple[str, Engine]]:
    """The databases to read, each opened so that it cannot be changed."""
    if paths:
        return [(Path(path).name, _readonly.open_file(path)) for path in dict.fromkeys(paths)]
    url = _readonly.readonly_url()
    if url is None:
        return []
    return [("the app's database", create_engine(url, future=True))]


# --------------------------------------------------------------------------
# The report


def _moment(value) -> str:
    return value.strftime("%d %b %Y, %H:%M UTC") if isinstance(value, datetime) else str(value)


def report(logs: Logs, project_nights: int = 30) -> list[str]:
    """The whole report as lines of plain text."""
    model_calls = logs.of(EventLog.LLM_CALL)
    searches = logs.of(EventLog.QAF_SEARCH)
    markers = logs.of(costs.BUILT_EVENT, EventLog.GENERATION)
    usage = costs.summarise(model_calls)
    search_counts = searches_by_night(searches)
    lines: list[str] = []
    out = lines.append

    out("Read from:")
    for name, calls, sent in logs.sources:
        out(f"  {name}: {calls} model call(s), {sent} Qaf search(es)")
    if not logs.sources:
        out("  no database (there is none yet)")
    if len(logs.sources) > 1:
        out(f"  Counted once each: {len(model_calls)} model call(s), {len(searches)} Qaf search(es).")

    out("")
    out("Prices, US dollars per million tokens (input / output / cache write / cache read):")
    for model in sorted({(e.data or {}).get("model") or "" for e in model_calls} or {""}):
        price = costs.price_for(model)
        if price:
            out(f"  {model}: {price.input} / {price.output} / {price.cache_write} / {price.cache_read}")
        elif model:
            out(f"  {model}: no price in app/pipeline/costs.py, so its calls are counted but not priced")
    out(f"  Source: {costs.PRICES_SOURCE} (read {costs.PRICES_READ_ON}). Check it before relying on this.")

    if not usage and not searches:
        out("")
        out("The call log is empty: no real model call or Qaf search has been made with this database.")
        return lines

    night_numbers = {f"{n.from_key}-{n.to_key}": n.number for n in nights.compute_nights("juz", {}, {})}

    def name(night: str) -> str:
        return f"night {night_numbers[night]} ({night})" if night in night_numbers else night

    def order(item):
        (night, language), _ = item
        return (night_numbers.get(night, 999), night, language != "en", language)

    # -- what was spent so far ------------------------------------------------
    grand = costs.total(usage.values())
    moments = [row.created_at for row in model_calls + searches]
    out("")
    out("Spent so far (everything in the log, every round, rebuilds included)")
    out(f"  From {_moment(min(moments))} to {_moment(max(moments))}.")
    out(f"  Model: {grand.calls} call(s), ${grand.dollars:.2f} "
        f"({grand.input_tokens:,} input and {grand.output_tokens:,} output tokens).")
    if grand.unpriced_calls:
        out(f"  ({grand.unpriced_calls} call(s) could not be priced)")
    tuning_calls = [row for row in model_calls if row.tuning]
    if tuning_calls:
        tuned = costs.total(costs.summarise(tuning_calls).values())
        out(f"  Of that, prompt tuning that belongs to no build: {tuned.calls} call(s), ${tuned.dollars:.2f}. "
            "It is in part 1 and not in part 2.")
    out(f"  Qaf: {len(searches)} search(es) really sent. Qaf allows 2,500 a week; the app stops at 2,000.")

    by_stage: dict[str, list[costs.Usage]] = defaultdict(list)
    by_night: dict[tuple[str, str], dict[str, costs.Usage]] = defaultdict(dict)
    for (night, language, stage), stage_usage in usage.items():
        by_stage[stage].append(stage_usage)
        by_night[(night, language)][stage] = stage_usage

    out("")
    out("1a. By stage, all nights and languages together")
    out(f"{'':34}{HEADER}")
    for stage, usages in sorted(by_stage.items()):
        out(f"    {stage:<30}{_tokens(costs.total(usages))}")
    out(f"{'All calls in the log':<34}{_tokens(grand)}")

    out("")
    out("1b. By night, language and stage (what was really spent, rebuilds included)")
    out(f"{'':34}{HEADER}")
    for (night, language), stages in sorted(by_night.items(), key=order):
        out(f"{(name(night) + ' ' + language).strip():<34}{_tokens(costs.total(stages.values()))}")
        for stage, stage_usage in sorted(stages.items()):
            out(f"    {stage:<30}{_tokens(stage_usage)}")
    out(f"{'All calls in the log':<34}{_tokens(grand)}")

    # -- one fresh build of each night ---------------------------------------
    fresh = costs.fresh_builds(
        [row for row in model_calls if not row.tuning],
        costs.build_ends([row for row in markers if not row.tuning]),
    )
    out("")
    out("2. One fresh build of each night (each stage counted once, from its fullest real run)")
    out(f"{'':34}{HEADER}")
    per_language: dict[str, list[float]] = defaultdict(list)
    for (night, language), stages in sorted(fresh.items(), key=order):
        night_total = costs.total(stages.values())
        out(f"{(name(night) + ' ' + language).strip():<34}{_tokens(night_total)}")
        for stage, stage_usage in sorted(stages.items()):
            out(f"    {stage:<30}{_tokens(stage_usage)}")
        # Only a whole night counts towards the average: one whose outline (English)
        # or strings (a translation) were really asked for at some point.
        if night in night_numbers and ("outline" in stages or "translate" in stages):
            per_language[language].append(night_total.dollars)

    # -- Qaf -------------------------------------------------------------------
    out("")
    out("Qaf searches")
    out("  Really sent, by night (a rebuilt night sends again only for a search phrase that changed):")
    for night, features in sorted(search_counts.items(), key=lambda kv: (night_numbers.get(kv[0], 999), kv[0])):
        detail = ", ".join(f"{feature} {count}" for feature, count in sorted(features.items()))
        out(f"    {name(night)}: {sum(features.values())} ({detail})")
    out(f"    All searches in the log: {len(searches)}")
    builds_asked = {night: counts for night, counts in logs.asked.items() if night in night_numbers and counts}
    if builds_asked:
        out("  Asked for by one build of each night (the brief's ceiling is 12):")
        for night, counts in sorted(builds_asked.items(), key=lambda kv: night_numbers[kv[0]]):
            detail = ", ".join(f"{feature} {count}" for feature, count in counts.items())
            out(f"    {name(night)}: {sum(counts.values())} ({detail})")

    # -- the projection ----------------------------------------------------------
    if per_language:
        out("")
        out(f"Average for one build of a night, and the projection for {project_nights} nights")
        projected = 0.0
        for language, dollars in sorted(per_language.items(), key=lambda kv: kv[0] != "en"):
            average = sum(dollars) / len(dollars)
            projected += average * project_nights
            out(f"  {language}: ${average:.3f} a night over {len(dollars)} night(s) "
                f"-> ${average * project_nights:.2f} for {project_nights} nights")
        out(f"  All languages: about ${projected:.2f} for {project_nights} nights, each built once.")
        if builds_asked:
            average = sum(sum(c.values()) for c in builds_asked.values()) / len(builds_asked)
            out(f"  Qaf: {average:.1f} searches a night -> about {average * project_nights:.0f} for "
                f"{project_nights} nights, and at most {12 * project_nights} (Qaf allows 2,500 a week).")
        out("  A projection from so few nights is rough: later nights differ in length and content,")
        out("  and every rebuild after a prompt change costs again.")
    return lines


def markdown(lines: list[str], written: datetime, note: str = "") -> str:
    """The report as the tracked file data/cost_report.md."""
    head = [
        "# Cost report: what the model and the Qaf searches cost",
        "",
        f"Written by `scripts/cost_report.py --write` on {written.strftime('%d %b %Y, %H:%M UTC')}.",
        "",
        "This is the evidence of what was really spent. It is made from the call logs: one row for "
        "every real model call (its token counts) and one for every real Qaf search. Answers that "
        "came from the saved cache cost nothing and are not in a log. The logs hold numbers and "
        "labels only, and so does this file: no prompt, no reply and no key.",
        "",
        "Do not edit this file by hand. To bring it up to date, run the script again with the same "
        "`--db` and `--tuning-db` files and `--write`.",
        "",
    ]
    if note.strip():
        head += [f"Note given when it was written: {' '.join(note.split())}", ""]
    return "\n".join(head + ["```text"] + lines + ["```"]) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Tokens and dollars per night and per stage.")
    parser.add_argument("--nights", type=int, default=30, help="nights to project for (default 30)")
    parser.add_argument("--db", action="append", default=[], metavar="FILE",
                        help="a SQLite database file to read instead of the app's own (may be given several times)")
    parser.add_argument("--tuning-db", action="append", default=[], metavar="FILE",
                        help="a log of prompt tuning: in what was spent, not in what one build costs "
                             "(may be given several times)")
    parser.add_argument("--write", action="store_true",
                        help="also save the report as data/cost_report.md (nothing is written without this)")
    parser.add_argument("--note", default="", metavar="TEXT",
                        help="with --write: a sentence saved at the top of the file, such as what each log is")
    args = parser.parse_args(argv)

    try:
        engines = open_sources(args.db + args.tuning_db)
    except FileNotFoundError as exc:
        print(f"Cannot read a call log: {exc}.")
        return 2
    only_tuning = {Path(path).name for path in args.tuning_db} - {Path(path).name for path in args.db}
    try:
        logs = read_logs(engines, only_tuning)
    finally:
        for _, engine in engines:
            engine.dispose()

    lines = report(logs, args.nights)
    print("\n".join(lines))
    if args.write:
        if not logs.of(EventLog.LLM_CALL, EventLog.QAF_SEARCH):
            print(f"\nNothing to record: {OUT.name} was left as it was.")
            return 1
        OUT.write_text(markdown(lines, datetime.now(timezone.utc), args.note), encoding="utf-8")
        print(f"\nWritten to {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
