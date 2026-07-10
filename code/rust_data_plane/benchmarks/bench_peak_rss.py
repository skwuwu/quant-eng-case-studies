"""Peak-RSS benchmark: merge a large multi-key stream via materialize-then-sort (whole-batch) vs the
O(chunk) windowed merge, and measure peak resident memory.

The source is a LAZY generator (it retains nothing), so the whole-batch path's peak reflects
materializing the full series, while the streaming path holds only ~O(chunk). Both produce the identical
merged sequence (see tests) — the point is the memory PROFILE. Run each driver in its OWN process
(`--only`) so a prior driver's freed-but-retained heap doesn't inflate the next one's RSS.

Run:  python benchmarks/bench_peak_rss.py --only whole   --items 2000000
      python benchmarks/bench_peak_rss.py --only stream  --items 2000000 --chunk 20000
"""
from __future__ import annotations

import argparse
import gc
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python"))

from streaming_merge import stream_merge_chunks, whole_batch_merge  # noqa: E402


def _lazy_source(key: str, n: int, batch: int, seed: int):
    """Generator of ts-ascending (ts, value) BATCHES — retains nothing (mimics a streamed feed)."""
    def gen():
        s = seed
        for i in range(0, n, batch):
            out = []
            for j in range(i, min(i + batch, n)):
                s = (1103515245 * s + 12345) & 0x7FFFFFFF
                out.append((j, s))          # ts = j (ascending), value = a cheap int
            yield out
    return gen()


def _peak(fn):
    try:
        import psutil
    except ImportError:
        return fn(), None
    proc = psutil.Process()
    gc.collect()
    pk = [proc.memory_info().rss]
    stop = threading.Event()

    def sample():
        while not stop.is_set():
            pk[0] = max(pk[0], proc.memory_info().rss)
            time.sleep(0.01)

    t = threading.Thread(target=sample, daemon=True)
    t.start()
    try:
        r = fn()
    finally:
        stop.set(); t.join(timeout=1)
    return r, pk[0] / 1e6


def _sources(keys, per_key, batch):
    return {k: _lazy_source(k, per_key, batch, 100 + i) for i, k in enumerate(keys)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--items", type=int, default=2_000_000, help="items PER key")
    ap.add_argument("--keys", type=int, default=3)
    ap.add_argument("--chunk", type=int, default=20_000)
    ap.add_argument("--batch", type=int, default=16_384)
    ap.add_argument("--only", choices=("whole", "stream"), required=True)
    args = ap.parse_args()
    keys = [f"K{i}" for i in range(args.keys)]
    print(f"{args.keys} keys x {args.items:,} items ({args.keys*args.items:,} total)  only={args.only}")

    if args.only == "whole":
        n = [0]
        def run():
            n[0] = len(whole_batch_merge(_sources(keys, args.items, args.batch)))
            return n[0]
        _, pk = _peak(run)
        print(f"whole-batch (materialize+sort) peak = {pk:8,.0f} MB   rows={n[0]:,}" if pk else f"rows={n[0]:,} (psutil missing)")
    else:
        n = [0]
        def run():
            for ch in stream_merge_chunks(_sources(keys, args.items, args.batch), args.chunk):
                n[0] += len(ch)
            return n[0]
        _, pk = _peak(run)
        print(f"streaming O(chunk={args.chunk//1000}k) peak = {pk:8,.0f} MB   rows={n[0]:,}" if pk else f"rows={n[0]:,} (psutil missing)")


if __name__ == "__main__":
    main()
