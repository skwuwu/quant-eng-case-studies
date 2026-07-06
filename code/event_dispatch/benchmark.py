"""Segmented, tail-focused latency benchmark for the event dispatcher.

**Measurement principle (per HFT practice):** average latency is meaningless — what matters is
the **tail (p50 / p99 / p99.9 / max) and jitter (stdev)** under load, because a single spike is
what loses a race. All timing uses `perf_counter_ns` (QueryPerformanceCounter / clock_gettime),
NOT `monotonic_ns`, whose Windows resolution is ~15.6 ms and reads sub-millisecond deltas as 0.

Two segments are measured independently (the point of *segmented* benchmarking — know which
stage owns the tail):
  1. **Decode/compute** — a synthetic per-event normalization step (pure CPU).
  2. **Enqueue -> dispatch** — submit an event to the bounded queue and measure the time until
     the consumer actually invokes the handler (the async plumbing: enqueue -> wake -> handler).

    python benchmark.py
"""
from __future__ import annotations

import asyncio
import statistics
import time

from dispatcher import BoundedEventDispatcher


def stats(us: list[float]) -> dict[str, float]:
    us = sorted(us)
    n = len(us)

    def p(q: float) -> float:
        return us[min(n - 1, int(q * n))]

    return dict(n=n, p50=p(0.5), p99=p(0.99), p999=p(0.999), maxv=us[-1],
                mean=statistics.mean(us), stdev=statistics.pstdev(us))


def show(name: str, us: list[float], unit: str = "us") -> None:
    s = stats(us)
    print(f"{name:24s} n={int(s['n']):6d}  p50={s['p50']:8.2f} p99={s['p99']:8.2f} "
          f"p99.9={s['p999']:9.2f} max={s['maxv']:9.2f} stdev={s['stdev']:7.2f} ({unit})")


def bench_compute(n: int = 50_000) -> list[float]:
    """A synthetic decode/normalize stage (pure CPU) — the 'strategy compute' analog."""
    out: list[float] = []
    acc = 0.0
    for i in range(n):
        t0 = time.perf_counter_ns()
        # Toy normalization: a few float ops, representative of per-event decode work.
        acc = (acc + i * 1.000001) % 1_000_000.0
        _ = (acc ** 0.5) - (i % 97)
        out.append((time.perf_counter_ns() - t0) / 1000.0)
    return out[100:]  # discard warmup


async def bench_dispatch(n: int = 20_000) -> list[float]:
    """Enqueue -> handler-invocation latency on an idle-drained queue."""
    lat: list[float] = []

    async def handler(submit_ns: int) -> None:
        lat.append((time.perf_counter_ns() - submit_ns) / 1000.0)

    d: BoundedEventDispatcher[int] = BoundedEventDispatcher(handler, maxsize=n + 100, full_policy="block")
    task = asyncio.create_task(d.run_forever())
    for _ in range(n):
        await d.submit(time.perf_counter_ns())
        await asyncio.sleep(0)  # yield so the consumer drains each event (idle-queue reaction)
    await d.drain()
    d.stop()
    await task
    return lat[100:]


async def main() -> None:
    print("=== Segmented dispatcher latency (perf_counter_ns; tail-focused) ===")
    show("Decode/compute", bench_compute())
    show("Enqueue -> dispatch", await bench_dispatch())
    print("\nReading it: the tail (p99.9/max), not the mean, is the metric - spikes are")
    print("async event-loop scheduling / GC, and that is what a latency race loses on.")


if __name__ == "__main__":
    asyncio.run(main())
