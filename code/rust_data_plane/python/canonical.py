"""Canonical parsed-tick contract + the two parsers (Python reference, Rust) under one signature.

`CanonicalTick.price_bits` is the IEEE-754 float64 (struct.pack), so a would-be 1-ULP parse difference
between Python and Rust is CAUGHT, not hidden by `==` on floats. `assert_tick_invariants` is the
permanent spec oracle (independent of any reference). See differential.py for the gate.
"""
from __future__ import annotations

import json
import struct
from typing import NamedTuple, Sequence


class CanonicalTick(NamedTuple):
    symbol: str
    price_bits: bytes   # struct.pack("<d", price) -> byte-exact, so 1-ULP diffs surface
    ts_ns: int

    @classmethod
    def of(cls, symbol: str, price: float, ts_ns: int) -> "CanonicalTick":
        return cls(symbol, struct.pack("<d", float(price)), int(ts_ns))

    @property
    def price(self) -> float:
        return struct.unpack("<d", self.price_bits)[0]


def parse_ticks_python(raw_json: str, want: frozenset[str], ts_ns: int) -> tuple[CanonicalTick, ...]:
    """Reference parser: `json.loads` + a Python loop building a dict tree, then filter. This is the
    'per-tick Python dict' path the Rust data plane replaces — kept as the differential oracle."""
    payload = json.loads(raw_json)
    items = payload if isinstance(payload, list) else [payload]
    out: list[CanonicalTick] = []
    for item in items:
        symbol = str(item.get("symbol", "")).upper()
        if symbol not in want:
            continue
        price = float(item.get("price", 0.0) or 0.0)
        if price <= 0:
            continue
        out.append(CanonicalTick.of(symbol, price, ts_ns))
    return tuple(out)


def parse_ticks_rust(raw_json: str, want: frozenset[str], ts_ns: int) -> tuple[CanonicalTick, ...]:
    """Rust parser: `rdp_core.parse_ticks` parses the raw JSON in Rust with the GIL released — no Python
    dict tree, no per-tick allocation — and returns (symbol, price, ts) tuples."""
    import rdp_core

    return tuple(
        CanonicalTick.of(symbol, price, ts)
        for symbol, price, ts in rdp_core.parse_ticks(raw_json, sorted(want), int(ts_ns))
    )


def rust_available() -> bool:
    try:
        import rdp_core
        return hasattr(rdp_core, "parse_ticks")
    except ImportError:
        return False


def assert_tick_invariants(ticks: Sequence[CanonicalTick], want: frozenset[str]) -> None:
    """The PERMANENT spec oracle: every emitted tick is well-formed, independent of any reference
    parser (so it still gates the Rust path after the Python reference is retired)."""
    for i, t in enumerate(ticks):
        assert t.symbol in want, f"tick[{i}] symbol {t.symbol!r} not in the wanted set"
        assert t.price > 0.0, f"tick[{i}] price must be > 0 (got {t.price})"
        assert t.price == t.price, f"tick[{i}] price is NaN"
        assert t.ts_ns > 0, f"tick[{i}] ts_ns must be > 0 (got {t.ts_ns})"
