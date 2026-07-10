# Trading infrastructure components — Python / Rust

Building blocks for a high-throughput, latency-sensitive trading runtime, built on one idea: **keep the
control logic in Python (fast to change), push the hot data path into Rust (fast to run), and prove the
two are byte-identical.** Three runnable components — a Python-Rust data plane, a bounded async
dispatcher, and a data-integrity gate.

> **What this is.** Generic, **sanitized reconstructions** of parts of a private production quant-trading
> system's infrastructure, rewritten for public sharing. Proprietary strategies (alpha), identifiers, and
> credentials are **not** included — these show the systems engineering, not the edge.

## Problem

Python is the productive language for trading research, but it fights you on the live path at scale:

- **Per-tick object allocation → GC pauses.** Every tick decoded into `dict`/event objects is garbage a
  moment later. In a latency-sensitive loop the CPython garbage collector runs on the hot path, and a
  gen-2 **stop-the-world pause is a tick-to-trade tail spike** (seen at ~13 ms in the parent system).
- **Linear memory growth → OOM.** Building a large backtest/merge by materializing the whole series makes
  peak RSS scale with the *total* — it hit **8.3 GB at ~21 M events** in the parent system, over the box.

Neither is a reason to abandon Python; both are reasons to move the **repetitive, CPU-bound, precision-
critical data path** off the Python heap, and keep the flexible business logic in Python.

## Architecture — asymmetric Data Plane / Control Plane

```
  exchange feed (raw bytes)
         │
         ▼
  ┌──────────────────── Rust · Data Plane  (~10% of LOC, the hot path) ────────────────────┐
  │  parse_ticks     JSON → (symbol, price, ts)   GIL released, no per-tick Python dict     │
  │  round_decimal   HALF_UP, bit-exact vs Python the precision-critical price/fill math    │
  │  streaming merge chunk boundaries              peak memory O(chunk), not O(total)        │
  └───────────────────────────────────────┬─────────────────────────────────────────────────┘
                                           │  structs / tuples  (off the Python heap)
                                           ▼
  ┌────────────── Python · Control Plane  (~90% of LOC, edited often) ─────────────────────┐
  │  asyncio dispatcher:  bounded queue → workers → risk / strategy → persistence           │
  │  back-pressure · per-event error isolation · error-budget kill-switch · orchestration   │
  └─────────────────────────────────────────────────────────────────────────────────────────┘
```

The split is by **hotness and determinism, not by size**: Rust owns the small surface that runs per-tick
and must be bit-exact; Python owns the large surface that is edited often or is off the volume path.

## Hard numbers

Reproducible **here** (dev box, CPython 3.12) — see [BENCHMARK.md](BENCHMARK.md); *parent* rows are the
private system's live/production-scale figures, labelled as such.

**Peak RSS — whole-batch vs O(chunk) streaming**

| Merge | Peak RSS | |
|---|---|---|
| whole-batch (materialize + sort), 1.5 M rows | **354 MB** | reproducible here |
| streaming, O(chunk) | **53 MB** | reproducible here |
| whole-batch, large scale (*parent*) | **8.3 GB @ 21 M events** | streaming caps the O(events) term at **O(chunk)** (~1 GB measured @ 4.8 M events) |

**GC gen0 collections — Python parser vs Rust parser** (same live feed, per 1000 events)

| Parser | gen0 / 1000 events | gen2 stop-the-world |
|---|---|---|
| Python (`json.loads` + dict) | **102.7** (*parent, live*) | ~13 ms max pause |
| Rust (`parse_ticks`, GIL free) | **0.7** (*parent, live*) | **gone** |
| | **~150× fewer** | |
| *local proxy:* transient Python-heap alloc / parse | **120 KB → 1.7 KB** | **~71× less** (reproducible here) |

**Throughput — honest framing**

| Path | Ticks/s | note |
|---|---|---|
| parser, raw parse (this repo) | Python ~2.9 M · Rust ~2.1 M symbols/s | *comparable* — `json.loads` is C; the Rust win is **allocation/GC/tail-latency, not µs of parse** |
| backtest execution engine (*parent*) | **60 k → 130 k ticks/s (~2×)** | Rust + columnar event replay |

The parser deliberately does **not** chase raw throughput — the live feed is I/O-bound, so parse µs are
free; the GC pause a per-tick dict allocation triggers is not. Optimizing the tail, not the mean, is the
point.

## Testing discipline — byte-identity by differential fuzzing

A Rust reimplementation of a numeric path is only safe if it is **provably equal** to the Python
reference. The gate:

- **`CanonicalTick` compares at the BIT level** (`struct.pack`), so a 1-ULP float difference is caught —
  the failure mode `round(x, 9)` or `==`-on-floats hides.
- **`assert_parsers_match` + `fuzz_parsers`** run Rust vs Python on a golden set **and** a randomized fuzz
  over the value space (string/number prices, large/tiny magnitudes, drop cases) — 2 000 parser cases +
  **20 000 `round_decimal` cases across `[1e-6, 1e8]`**, incl. the `>4e6` band where `rust_decimal::to_f64()`
  is off by 1 ULP.
- **The fuzz has teeth:** building it caught a real `-0.0` vs `0.0` sign-of-zero divergence in the Rust
  rounding, which was then fixed and locked.
- **Invariants are a permanent oracle** (price>0 / ts>0 / …), independent of the Python reference, so they
  still gate the Rust path after the reference is retired.
- Runs in CI on every push (`.github/workflows/rust-data-plane.yml`): build the Rust wheel, run the gate.

## Components

- **[rust-data-plane](code/rust_data_plane/)** — the Python-Rust hybrid engine above (parser, decimal,
  streaming merge, GC/RSS metrics, differential fuzz, benchmarks). Needs Rust + `maturin`.
- **[event-dispatch](code/event_dispatch/)** — the bounded, back-pressured async dispatcher (error
  isolation + kill-switch) + a segmented tail-latency benchmark. Standard library only.
- **[data-integrity](code/data_integrity/)** — a leakage gate + series checks that make corrupt or
  look-ahead data *fail to build*. Standard library only.

## Tech

Python · asyncio · Rust (PyO3 / maturin) · numpy/pyarrow · standard-library-only where it can be.
MIT-licensed.
