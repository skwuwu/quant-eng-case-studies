"""GC-churn benchmark: parse the SAME all-symbols ticker payload via the Python dict path vs the Rust
data plane, and measure the **transient Python-heap allocation per parse** — the driver of GC churn.

The exchange's `/ticker/price` response carries EVERY symbol (hundreds). The Python path `json.loads`-es
the whole thing into a dict tree every poll, then filters to a few wanted symbols -> a burst of transient
Python objects (dicts/strings/list). The Rust path parses the raw text in Rust (GIL released, OFF the
Python heap) and returns only the wanted tuples -> near-zero Python allocation.

Why transient allocation and not `gc.get_stats()` collections: in a tight synchronous loop CPython
refcounting frees the garbage immediately, so gen0's threshold is never crossed and the collection
counter barely moves — it does NOT reflect the allocation VOLUME. In the real interleaved service (async
loop + strategy + metrics) that volume is exactly what pushes gen0 over threshold; there the parent
system measured **~150x fewer gen0 collections** and the gen2 stop-the-world pauses disappearing. Here we
measure the volume directly with `tracemalloc` peak (Python-heap bytes allocated during one parse).

Run:  python benchmarks/bench_gc_churn.py [--symbols 400 --repeat 2000]
"""
from __future__ import annotations

import argparse
import gc
import json
import sys
import time
import tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python"))

from canonical import parse_ticks_python, parse_ticks_rust, rust_available  # noqa: E402


def _all_symbols_frame(n_symbols: int) -> str:
    items = [{"symbol": f"SYM{i}USDT", "price": f"{100.0 + i * 0.01:.8f}"} for i in range(n_symbols)]
    return json.dumps(items)


def _transient_bytes(parse, raw, want) -> int:
    """Peak Python-heap bytes allocated DURING one parse (the transient garbage each poll makes)."""
    gc.collect()
    tracemalloc.start()
    tracemalloc.reset_peak()
    parse(raw, want, 1)
    _cur, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return peak


def _speed(parse, raw, want, repeat) -> float:
    t0 = time.perf_counter()
    for _ in range(repeat):
        parse(raw, want, 1)
    return time.perf_counter() - t0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", type=int, default=400)
    ap.add_argument("--repeat", type=int, default=2000)
    args = ap.parse_args()
    raw = _all_symbols_frame(args.symbols)
    want = frozenset({"SYM1USDT", "SYM2USDT", "SYM3USDT"})
    print(f"parsing a {args.symbols}-symbol ticker frame; want={len(want)} symbols\n")

    py_b = _transient_bytes(parse_ticks_python, raw, want)
    py_t = _speed(parse_ticks_python, raw, want, args.repeat)
    print(f"{'Python (json.loads + dict)':30s} transient Python-heap alloc/parse = {py_b:>9,} B   {py_t:.2f}s")

    if rust_available():
        rs_b = _transient_bytes(parse_ticks_rust, raw, want)
        rs_t = _speed(parse_ticks_rust, raw, want, args.repeat)
        print(f"{'Rust (parse_ticks, GIL free)':30s} transient Python-heap alloc/parse = {rs_b:>9,} B   {rs_t:.2f}s")
        print(f"\nPython-heap allocation per parse: {py_b:,} B -> {rs_b:,} B  ({py_b/max(rs_b,1):.0f}x less)")
        print("-> in the real async service this volume is what triggers gen0/gen2 GC (parent: ~150x fewer")
        print("   gen0 collections, gen2 stop-the-world pauses gone). Rust parses OFF the Python heap.")
    else:
        print("\n(rdp_core not installed -> Rust row skipped; maturin build + pip install to compare)")


if __name__ == "__main__":
    main()
