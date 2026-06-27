"""Token + USD cost telemetry for Claude calls.

Pricing is per 1,000,000 tokens, current Anthropic list prices. Cache reads bill
at ~0.1x the input rate and 5-minute cache writes at ~1.25x; we account for both
so the running estimate stays honest even though this pipeline rarely caches.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field

# input $/1M, output $/1M
PRICING: dict[str, tuple[float, float]] = {
    "claude-sonnet-4-6": (3.00, 15.00),
    "claude-haiku-4-5": (1.00, 5.00),
    "claude-opus-4-8": (5.00, 25.00),
}

_CACHE_READ_MULTIPLIER = 0.10
_CACHE_WRITE_MULTIPLIER = 1.25


@dataclass
class CostTracker:
    """Thread-safe accumulator for token usage and USD spend across all calls."""

    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    usd: float = 0.0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def record(self, model: str, usage, discount: float = 1.0) -> float:
        """Record one Claude response's `usage` object. Returns the USD cost of this call.

        `discount` scales the cost — pass 0.5 for Batch API calls (50% off), since
        the usage object still reports full-price token counts.
        """
        in_price, out_price = PRICING.get(model, PRICING["claude-sonnet-4-6"])

        # `usage` is the SDK usage object; cache fields may be absent / None.
        input_tokens = getattr(usage, "input_tokens", 0) or 0
        output_tokens = getattr(usage, "output_tokens", 0) or 0
        cache_read = getattr(usage, "cache_read_input_tokens", 0) or 0
        cache_write = getattr(usage, "cache_creation_input_tokens", 0) or 0

        cost = discount * (
            input_tokens / 1_000_000 * in_price
            + output_tokens / 1_000_000 * out_price
            + cache_read / 1_000_000 * in_price * _CACHE_READ_MULTIPLIER
            + cache_write / 1_000_000 * in_price * _CACHE_WRITE_MULTIPLIER
        )

        with self._lock:
            self.calls += 1
            self.input_tokens += input_tokens
            self.output_tokens += output_tokens
            self.cache_read_tokens += cache_read
            self.cache_write_tokens += cache_write
            self.usd += cost

        return cost

    @property
    def total_tokens(self) -> int:
        return (
            self.input_tokens
            + self.output_tokens
            + self.cache_read_tokens
            + self.cache_write_tokens
        )

    def summary_lines(self) -> list[str]:
        return [
            f"Claude calls : {self.calls}",
            f"Input tokens : {self.input_tokens:,}",
            f"Output tokens: {self.output_tokens:,}",
            f"Cache r/w    : {self.cache_read_tokens:,} / {self.cache_write_tokens:,}",
            f"Total tokens : {self.total_tokens:,}",
            f"Est. USD     : ${self.usd:,.2f}",
        ]
