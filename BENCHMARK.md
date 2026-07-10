# Benchmarks

Two dimensions this repo measures, **tail-focused** (average latency is meaningless — a single spike is
what a latency race loses on, so p99 / p99.9 / max and jitter are the metrics): **latency** (the async
dispatcher) and **memory** (the Rust data plane). All numbers below are runnable from this repo; measured
on a dev box (Windows, CPython 3.12) — re-run for your own hardware.

---

## Latency — bounded async dispatcher (`code/event_dispatch`)

Segmented so you know *which* stage a tail comes from. `perf_counter_ns` (not `monotonic`, whose Windows
resolution is ~15 ms). Reproduce: `python code/event_dispatch/benchmark.py`.

| Segment | p50 | p99 | p99.9 | max | stdev |
|---|---|---|---|---|---|
| **Decode / compute** (per-event CPU step) | 0.20 µs | 0.40 µs | 0.50 µs | 24.6 µs | 0.15 µs |
| **Enqueue → dispatch** (submit → handler actually invoked) | 4.20 µs | 7.70 µs | 25.5 µs | 206 µs | 2.69 µs |

**Reading it.** The compute step is a rounding error (~0.2 µs); the dispatch cost is the **async plumbing**
(enqueue → event-loop wake → handler), ~4 µs p50. The **tail** (p99.9 25 µs, max 206 µs) is where the
signal is: those spikes are asyncio event-loop scheduling and GC stop-the-world pauses — the thing a
latency-sensitive path must watch, not the mean.

---

## Memory — Rust data plane (`code/rust_data_plane`)

### 1. GC churn — Python dict path vs Rust parse

The exchange `/ticker/price` response carries **every** symbol (hundreds). The Python path `json.loads`-es
the whole dict tree each poll and keeps three; the Rust path parses the raw text **off the Python heap**
(GIL released) and returns only the wanted tuples. Measured as **transient Python-heap allocation per
parse** (the driver of GC frequency). Reproduce: `python benchmarks/bench_gc_churn.py --symbols 400`.

| Parser | Python-heap alloc / parse |
|---|---|
| Python (`json.loads` + dict tree) | **120,025 B** |
| Rust (`parse_ticks`, GIL released) | **1,686 B** |
| | **~71× less** |

Why *transient allocation* and not GC-collection counts: in a tight synchronous loop CPython refcounting
frees the garbage immediately, so gen0's threshold is never crossed and the collection counter barely
moves — it does not reflect the allocation VOLUME. That volume is what drives GC in a real interleaved
service (async loop + workers): parsing off the Python heap collapses it.

### 2. Peak RSS — whole-batch vs O(chunk) streaming merge

Merging several ts-sorted streams naively materializes everything (O(total)); the windowed merge holds
only the current chunk. The source is a lazy generator (retains nothing), so the whole-batch peak reflects
the full series while the streaming peak is O(chunk) — **independent of the total**. Both emit the identical
merged sequence (a unit test). Reproduce (isolated processes):
`python benchmarks/bench_peak_rss.py --only {whole|stream} --items 500000 --chunk 20000`.

| Driver (3 keys × 500k = 1.5M rows) | Peak RSS |
|---|---|
| whole-batch (materialize + sort) | **354 MB** |
| streaming, O(chunk = 20k) | **53 MB** |
| | **~6.7× lower, and O(chunk)** |

---

## Method notes (so the numbers are honest)

- **Tail, not mean** — `p50/p99/p99.9/max/stdev`; a spike loses the race, so the tail is the metric.
- **Segmented** — each stage measured independently, so a regression is localized (compute vs plumbing).
- **Transient allocation** for GC — a tight refcount-freed loop never trips gen0, so the collection
  counter understates the churn; the transient Python-heap high-water mark is the honest volume signal.
- **Process isolation** for RSS — each driver runs in its OWN process (`--only`), because a prior driver's
  freed-but-retained heap otherwise inflates the next one's RSS reading (a real measurement trap).
- **`byte-identity` is a separate gate** — correctness (Rust == Python bit-for-bit) is proven by the
  differential fuzz in `code/rust_data_plane/tests`, not asserted here; these measure cost, not correctness.

See `code/rust_data_plane/BENCHMARK.md` for the memory details + the parent system's live-shadow figures
(~150× fewer gen0 GC collections, gen2 stop-the-world pauses gone).
