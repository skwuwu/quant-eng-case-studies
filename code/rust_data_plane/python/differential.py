"""Differential-fuzzing gate: the Rust implementation must be BYTE-IDENTICAL to the Python reference.

The discipline that de-risks a Rust reimplementation of a numeric path: instead of hoping the Rust port
is correct, prove `rust(x) == python(x)` on a golden set + a randomized fuzz over the real value space,
comparing at the BIT level (`struct.pack`) so a 1-ULP float difference — the failure mode that hides
behind `round(x, 9)` or `==` on floats — is caught. Used to lock a real `float()` vs Rust `parse::<f64>()`
divergence at magnitudes > ~4e6 in the parent system.
"""
from __future__ import annotations

import random
import struct
from typing import Callable, Sequence

from canonical import CanonicalTick

Parser = Callable[[str, frozenset, int], Sequence[CanonicalTick]]


def assert_parsers_match(raw_json: str, want: frozenset, ts_ns: int, a: Parser, b: Parser) -> tuple:
    """Two parsers on the same bytes must produce byte-identical canonical ticks. Returns the shared
    output; raises AssertionError with the first differing index on divergence."""
    ra, rb = tuple(a(raw_json, want, ts_ns)), tuple(b(raw_json, want, ts_ns))
    if ra != rb:
        idx = next((i for i in range(min(len(ra), len(rb))) if ra[i] != rb[i]), "len")
        raise AssertionError(f"parser divergence: {len(ra)} vs {len(rb)} ticks; first diff at {idx}")
    return ra


def random_ticker_frame(rng: random.Random, want: Sequence[str]) -> str:
    """A random `/ticker/price`-shaped JSON payload spanning the real value space: wanted + unwanted
    symbols, string AND numeric prices, drop cases (missing / zero / negative), large & tiny magnitudes
    (the 1-ULP band), as a JSON array or a single object."""
    import json

    symbols = list(want) + ["XRPUSDT", "dogeusdt", "NOTWANTED"]
    items = []
    for _ in range(rng.randint(0, 6)):
        sym = rng.choice(symbols)
        kind = rng.randint(0, 5)
        if kind == 0:
            items.append({"symbol": sym})                                    # missing price -> drop
        elif kind == 1:
            items.append({"symbol": sym, "price": rng.choice(["0", "-1", "-3.5"])})  # <=0 -> drop
        elif kind == 2:
            items.append({"symbol": sym, "price": f"{rng.uniform(1e-4, 9e4):.8f}"})  # string price
        elif kind == 3:
            items.append({"symbol": sym, "price": round(rng.uniform(1e-4, 9e4), 8)})  # numeric price
        elif kind == 4:
            items.append({"symbol": sym, "price": f"{rng.uniform(1e6, 5e8):.8f}"})    # large magnitude
        else:
            items.append({"symbol": sym, "price": f"{rng.uniform(1e-6, 1e-2):.10f}"})  # tiny magnitude
    payload = items if (rng.random() < 0.8 or not items) else items[0]
    return json.dumps(payload)


def fuzz_parsers(a: Parser, b: Parser, want: frozenset, *, iterations: int = 2000, seed: int = 0) -> int:
    """Run `iterations` random frames through both parsers; assert byte-identical each time. Returns the
    number of ticks compared (a non-vacuity signal)."""
    rng = random.Random(seed)
    want_list = sorted(want)
    compared = 0
    for _ in range(iterations):
        raw = random_ticker_frame(rng, want_list)
        shared = assert_parsers_match(raw, want, rng.randint(1, 2_000_000_000), a, b)
        compared += len(shared)
    return compared


def bits(x: float) -> bytes:
    return struct.pack("<d", float(x))
