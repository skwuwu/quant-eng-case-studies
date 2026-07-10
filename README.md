# Trading infrastructure components — Python / Rust

Self-contained, runnable building blocks for a high-throughput, latency-sensitive trading runtime:
a **Python-Rust data plane**, a **bounded async event dispatcher**, and a **data-integrity gate** —
each with tests and a demo or benchmark.

> **What this is.** Generic, **sanitized reconstructions** of parts of a private production
> quant-trading system's infrastructure, rewritten for public sharing. The proprietary trading
> strategies (alpha), infrastructure identifiers, and credentials are **not** included — these
> show the systems engineering, not the edge.

## Components

### [rust-data-plane](code/rust_data_plane/) — a Python-Rust hybrid engine
Parse and merge high-frequency market data in **Rust** (JSON parsed with the GIL released, no
per-tick Python dict; a correctly-rounded decimal that matches Python bit-for-bit), keep the
control logic in Python, and hold the Rust reimplementation to **byte-identity with differential
fuzzing** — the fuzz caught a real 1-ULP `-0.0` bug. An **O(chunk) streaming merge** bounds peak
memory to the chunk, not the total. Benchmarks: **~71× less Python-heap allocation per parse**,
**peak RSS 350 MB → 53 MB**; the parent system's live-shadow measurement was **~150× fewer gen0 GC
collections with the gen2 stop-the-world pauses gone**.
Needs a Rust toolchain + `maturin`. `maturin build && pytest tests && python benchmarks/bench_gc_churn.py`

### [event-dispatch](code/event_dispatch/) — a bounded, back-pressured async dispatcher
A single consumer drains a **bounded** queue with the three properties a naive
`while True: await handler(await q.get())` lacks: **back-pressure** (a full queue applies a counted
`block`/`drop`/`reject` policy, no unbounded growth), **per-event error isolation** (one bad event
doesn't tear down the loop), and an **error-budget kill-switch** (a clean, observable stop). Ships
with a segmented, tail-focused latency benchmark (`perf_counter_ns`, p50/p99/p99.9/max/jitter —
because average latency is meaningless). Standard library only. `python benchmark.py`

### [data-integrity](code/data_integrity/) — a leakage gate + series checks
A **leakage gate** (timestamp causality + forbidden-column + value-level correlation checks) and
**series checks** (ordering, gaps, bad-tick sanity) that make corrupt or look-ahead data *fail to
build* rather than silently poison a model. Standard library only. `python example.py`

## Benchmarks

Tail-focused, runnable — see **[BENCHMARK.md](BENCHMARK.md)**. Headline: dispatch latency **~4 µs p50 /
25 µs p99.9** (segmented, `perf_counter_ns`); Rust parse **~71× less Python-heap allocation per parse**;
streaming merge peak RSS **354 MB → 53 MB** (O(chunk)).

## Engineering discipline shown here

- **Byte-identity by differential fuzzing** — a Rust reimplementation is proven equal to the Python
  reference at the **bit level** (`struct.pack`), on a golden set + a fuzz over the value space, so a
  1-ULP float divergence is caught, not hidden by `round(x, 9)`.
- **Tail-focused measurement** — latency and GC are judged by p99/p99.9/max and stop-the-world pause,
  not averages; benchmarks isolate each stage and each driver runs in its own process.
- **Fail-safe by construction** — bounded queues + counted back-pressure + error-budget kill-switch;
  bad data trips a gate instead of trading on it.
- **Memory control** — O(chunk) streaming keeps peak memory independent of the total.

## Tech

Python · asyncio · Rust (PyO3 / maturin) · numpy/pyarrow · standard-library-only where it can be.
