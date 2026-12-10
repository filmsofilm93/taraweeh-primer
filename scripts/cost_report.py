"""What the model cost, per night and per stage, and the Qaf searches per night.

Run it from the project folder, with the virtual environment on:

    python scripts/cost_report.py
    python scripts/cost_report.py --nights 30

It reads the call log: the ``event_log`` rows the model client writes for
every real (uncached) call, and the rows the Qaf client writes for every
real search. A reply served from the disk cache cost nothing and is not in
the log.

It prints two things:

1. Everything in the log, by night, language and stage. This is what was
   really spent, including nights that were built more than once.
2. What ONE fresh build of each night costs. When a night was built again
   (after a prompt changed, say), each stage is counted once, from the
   build that asked the model the most for it (a rebuild that found its
   replies in the cache is not what a fresh build costs). The projection
   for a whole month is made from these.

Prices are Anthropic's published API prices (see app/pipeline/costs.py for
where and when they were read). They are not from memory.
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlalchemy import select  # noqa: E402

from app import db, nights  # noqa: E402
from app.models import EventLog, Primer  # noqa: E402
from app.pipeline import costs  # noqa: E402

HEADER = f"{'calls':>5} {'input':>10} {'output':>10} {'cache read':>10} {'cache wrt':>10} {'dollars':>9}"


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Tokens and dollars per night and per stage.")
    parser.add_argument("--nights", type=int, default=30, help="nights to project for (default 30)")
    args = parser.parse_args(argv)

    db.init_engine()
    db.create_all()
    with db.session_scope() as session:
        def rows(*kinds):
            query = select(EventLog).where(EventLog.kind.in_(kinds)).order_by(EventLog.created_at, EventLog.id)
            found = list(session.scalars(query))
            session.expunge_all()
            return found

        model_calls = rows(EventLog.LLM_CALL)
        searches = rows(EventLog.QAF_SEARCH)
        markers = rows(costs.BUILT_EVENT, EventLog.GENERATION)
        asked = {}  # what the latest ready English primer of each range says it searched for
        for primer in session.scalars(
            select(Primer).where(Primer.language == "en", Primer.status == Primer.READY).order_by(Primer.updated_at)
        ):
            report = (primer.content or {}).get("report") or {}
            asked[f"{primer.from_key}-{primer.to_key}"] = dict(report.get("searches") or {})

    usage = costs.summarise(model_calls)
    search_counts = searches_by_night(searches)

    print("Prices, US dollars per million tokens (input / output / cache write / cache read):")
    for model in sorted({(e.data or {}).get("model") or "" for e in model_calls} or {""}):
        price = costs.price_for(model)
        if price:
            print(f"  {model}: {price.input} / {price.output} / {price.cache_write} / {price.cache_read}")
        elif model:
            print(f"  {model}: no price in app/pipeline/costs.py, so its calls are counted but not priced")
    print(f"  Source: {costs.PRICES_SOURCE} (read {costs.PRICES_READ_ON}). Check it before relying on this.")

    if not usage:
        print("\nThe call log is empty: no real model call has been made with this database.")
        return 0

    night_numbers = {f"{n.from_key}-{n.to_key}": n.number for n in nights.compute_nights("juz", {}, {})}

    def name(night: str) -> str:
        return f"night {night_numbers[night]} ({night})" if night in night_numbers else night

    def order(item):
        (night, language), _ = item
        return (night_numbers.get(night, 999), night, language != "en", language)

    # -- 1. everything that was spent --------------------------------------
    by_night: dict[tuple[str, str], dict[str, costs.Usage]] = defaultdict(dict)
    for (night, language, stage), stage_usage in usage.items():
        by_night[(night, language)][stage] = stage_usage

    print("\n1. Everything in the log (what was really spent, rebuilds included)")
    print(f"{'':34}{HEADER}")
    for (night, language), stages in sorted(by_night.items(), key=order):
        print(f"{name(night) + ' ' + language:<34}{_tokens(costs.total(stages.values()))}")
        for stage, stage_usage in sorted(stages.items()):
            print(f"    {stage:<30}{_tokens(stage_usage)}")
    grand = costs.total(usage.values())
    print(f"{'All calls in the log':<34}{_tokens(grand)}")
    if grand.unpriced_calls:
        print(f"  ({grand.unpriced_calls} call(s) could not be priced)")

    # -- 2. one fresh build of each night ------------------------------------
    fresh = costs.fresh_builds(model_calls, costs.build_ends(markers))
    print("\n2. One fresh build of each night (each stage counted once, from its fullest real run)")
    print(f"{'':34}{HEADER}")
    per_language: dict[str, list[float]] = defaultdict(list)
    for (night, language), stages in sorted(fresh.items(), key=order):
        night_total = costs.total(stages.values())
        print(f"{name(night) + ' ' + language:<34}{_tokens(night_total)}")
        for stage, stage_usage in sorted(stages.items()):
            print(f"    {stage:<30}{_tokens(stage_usage)}")
        # Only a whole night counts towards the average: one whose outline (English)
        # or strings (a translation) were really asked for at some point.
        if night in night_numbers and ("outline" in stages or "translate" in stages):
            per_language[language].append(night_total.dollars)

    # -- Qaf --------------------------------------------------------------------
    print("\nQaf searches")
    print("  Really sent, by night (a rebuilt night sends again only for a search phrase that changed):")
    for night, features in sorted(search_counts.items(), key=lambda kv: night_numbers.get(kv[0], 999)):
        detail = ", ".join(f"{feature} {count}" for feature, count in sorted(features.items()))
        print(f"    {name(night)}: {sum(features.values())} ({detail})")
    print(f"    All searches in the log: {len(searches)}")
    builds_asked = {night: counts for night, counts in asked.items() if night in night_numbers and counts}
    if builds_asked:
        print("  Asked for by one build of each night (the brief's ceiling is 12):")
        for night, counts in sorted(builds_asked.items(), key=lambda kv: night_numbers[kv[0]]):
            detail = ", ".join(f"{feature} {count}" for feature, count in counts.items())
            print(f"    {name(night)}: {sum(counts.values())} ({detail})")

    # -- the projection -------------------------------------------------------------
    if per_language:
        print(f"\nAverage for one build of a night, and the projection for {args.nights} nights")
        projected = 0.0
        for language, dollars in sorted(per_language.items(), key=lambda kv: kv[0] != "en"):
            average = sum(dollars) / len(dollars)
            projected += average * args.nights
            print(f"  {language}: ${average:.3f} a night over {len(dollars)} night(s) "
                  f"-> ${average * args.nights:.2f} for {args.nights} nights")
        print(f"  All languages: about ${projected:.2f} for {args.nights} nights, each built once.")
        if builds_asked:
            average = sum(sum(c.values()) for c in builds_asked.values()) / len(builds_asked)
            print(f"  Qaf: {average:.1f} searches a night -> about {average * args.nights:.0f} for "
                  f"{args.nights} nights, and at most {12 * args.nights} (Qaf allows 2,500 a week).")
        print("  A projection from so few nights is rough: later nights differ in length and content,")
        print("  and every rebuild after a prompt change costs again.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
