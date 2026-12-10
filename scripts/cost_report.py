"""What the model cost, per night and per stage, and the Qaf searches per night.

Run it from the project folder, with the virtual environment on:

    python scripts/cost_report.py
    python scripts/cost_report.py --nights 30

It reads the call log: the ``event_log`` rows the model client writes for
every real (uncached) call, and the rows the Qaf client writes for every
real search. A reply served from the disk cache cost nothing and is not in
the log, so a night's cost is the cost of its first real run.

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
from app.models import EventLog  # noqa: E402
from app.pipeline import costs  # noqa: E402


def _tokens(usage: costs.Usage) -> str:
    return (
        f"{usage.calls:>5} {usage.input_tokens:>10,} {usage.output_tokens:>10,} "
        f"{usage.cache_read_input_tokens:>10,} {usage.cache_creation_input_tokens:>10,} "
        f"{usage.dollars:>9.4f}"
    )


HEADER = f"{'calls':>5} {'input':>10} {'output':>10} {'cache read':>10} {'cache wrt':>10} {'dollars':>9}"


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
        model_calls = list(session.scalars(select(EventLog).where(EventLog.kind == EventLog.LLM_CALL)))
        searches = list(session.scalars(select(EventLog).where(EventLog.kind == EventLog.QAF_SEARCH)))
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

    by_night: dict[tuple[str, str], list] = defaultdict(list)
    for (night, language, stage), stage_usage in usage.items():
        by_night[(night, language)].append((stage, stage_usage))

    print("\nPer night, language and stage")
    print(f"{'':34}{HEADER}")
    totals_by_language: dict[str, list[costs.Usage]] = defaultdict(list)
    for (night, language), stages in sorted(by_night.items(), key=lambda kv: (night_numbers.get(kv[0][0], 999), kv[0])):
        night_total = costs.total(u for _, u in stages)
        print(f"{name(night) + ' ' + language:<34}{_tokens(night_total)}")
        for stage, stage_usage in sorted(stages):
            print(f"    {stage:<30}{_tokens(stage_usage)}")
        # Only a whole night counts towards the average: one whose outline (English)
        # or strings (a translation) were really asked for, not served from the cache.
        if night in night_numbers and any(stage in ("outline", "translate") for stage, _ in stages):
            totals_by_language[language].append(night_total)

    grand = costs.total(usage.values())
    print(f"\n{'All calls in the log':<34}{_tokens(grand)}")
    if grand.unpriced_calls:
        print(f"  ({grand.unpriced_calls} call(s) could not be priced)")

    print("\nQaf searches really sent (cached answers are free and not counted)")
    for night, features in sorted(search_counts.items(), key=lambda kv: night_numbers.get(kv[0], 999)):
        detail = ", ".join(f"{feature} {count}" for feature, count in sorted(features.items()))
        print(f"  {name(night)}: {sum(features.values())} ({detail})")
    print(f"  All searches in the log: {len(searches)}")

    if totals_by_language:
        print(f"\nAverage per night, and the projection for {args.nights} nights")
        projected = 0.0
        for language, items in sorted(totals_by_language.items()):
            average = sum(u.dollars for u in items) / len(items)
            projected += average * args.nights
            print(f"  {language}: ${average:.3f} a night over {len(items)} night(s) "
                  f"-> ${average * args.nights:.2f} for {args.nights} nights")
        print(f"  All languages: about ${projected:.2f} for {args.nights} nights.")
        juz_searches = [sum(f.values()) for night, f in search_counts.items() if night in night_numbers]
        if juz_searches:
            average = sum(juz_searches) / len(juz_searches)
            print(f"  Qaf: {average:.1f} searches a night -> about {average * args.nights:.0f} for "
                  f"{args.nights} nights (the brief's ceiling is 12 a night; Qaf allows 2,500 a week).")
        print("  A projection from so few nights is rough: later nights differ in length and content.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
