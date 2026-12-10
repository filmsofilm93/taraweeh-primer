"""What the model costs: prices per million tokens, and pricing the call log.

The prices are Anthropic's published API prices, read on 10 Dec 2026 from
https://platform.claude.com/docs/en/about-claude/pricing (the page's content
was dated 8 Dec 2026). They are not from memory. Check that page again
before relying on a projection: prices change.

The call log is the ``event_log`` rows the model provider writes for every
real (uncached) call: ``kind="llm_call"``, ``scope=<stage>``, and ``data``
holding the label (range and language), the model and the token counts.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

PRICES_SOURCE = "https://platform.claude.com/docs/en/about-claude/pricing"
PRICES_READ_ON = "10 Dec 2026"


@dataclass(frozen=True)
class Price:
    """US dollars per million tokens."""

    input: float
    output: float
    cache_write: float  # writing to the 5-minute prompt cache
    cache_read: float


#: Model id -> price. Only the models this app is likely to be pointed at.
PRICES: dict[str, Price] = {
    "claude-sonnet-5-5": Price(input=2.00, output=10.00, cache_write=2.50, cache_read=0.10),
    "claude-sonnet-5": Price(input=2.00, output=10.00, cache_write=2.50, cache_read=0.20),
    "claude-opus-5-5": Price(input=4.00, output=20.00, cache_write=5.00, cache_read=0.20),
    # Claude Haiku 5.5 at its price for prompts up to 100,000 tokens.
    "claude-haiku-5-5": Price(input=0.10, output=0.50, cache_write=0.125, cache_read=0.01),
}


def price_for(model: str) -> Price | None:
    """The price of a model id, or None when it is not in the table.

    The API may answer with a dated id ("<model>-20261101"); that is priced
    as its model. Nothing else is guessed.
    """
    name = (model or "").strip()
    if name in PRICES:
        return PRICES[name]
    base, _, stamp = name.rpartition("-")
    if len(stamp) == 8 and stamp.isdigit():
        return PRICES.get(base)
    return None


@dataclass
class Usage:
    """Token counts added up over some calls."""

    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0
    dollars: float = 0.0
    unpriced_calls: int = 0  # calls to a model with no price in the table

    def add(self, data: dict) -> None:
        tokens = {
            name: int(data.get(name) or 0)
            for name in (
                "input_tokens", "output_tokens",
                "cache_read_input_tokens", "cache_creation_input_tokens",
            )
        }
        self.calls += 1
        for name, count in tokens.items():
            setattr(self, name, getattr(self, name) + count)
        price = price_for(data.get("model") or "")
        if price is None:
            self.unpriced_calls += 1
            return
        self.dollars += (
            tokens["input_tokens"] * price.input
            + tokens["output_tokens"] * price.output
            + tokens["cache_creation_input_tokens"] * price.cache_write
            + tokens["cache_read_input_tokens"] * price.cache_read
        ) / 1_000_000


def split_label(label: str) -> tuple[str, str]:
    """``"1:1-2:141|en"`` -> ``("1:1-2:141", "en")``. Other labels keep an empty language."""
    night, _, language = (label or "").partition("|")
    return night, language


def summarise(events) -> dict[tuple[str, str, str], Usage]:
    """Add up ``llm_call`` rows by (range, language, stage).

    ``events`` is any iterable of objects with ``scope`` (the stage) and
    ``data`` (label, model, token counts), such as EventLog rows.
    """
    totals: dict[tuple[str, str, str], Usage] = defaultdict(Usage)
    for event in events:
        data = event.data or {}
        night, language = split_label(data.get("label") or "")
        totals[(night or "(no label)", language, event.scope or "")].add(data)
    return dict(totals)


def total(usages) -> Usage:
    """One Usage that is the sum of many."""
    out = Usage()
    for usage in usages:
        out.calls += usage.calls
        out.input_tokens += usage.input_tokens
        out.output_tokens += usage.output_tokens
        out.cache_read_input_tokens += usage.cache_read_input_tokens
        out.cache_creation_input_tokens += usage.cache_creation_input_tokens
        out.dollars += usage.dollars
        out.unpriced_calls += usage.unpriced_calls
    return out
