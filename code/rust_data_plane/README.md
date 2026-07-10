# rust-data-plane — a Python-Rust hybrid engine for high-throughput time-series

A small, runnable core showing the pattern behind a production trading runtime's **data plane**:
parse and merge high-frequency market data in **Rust** (no per-tick Python object, GIL released),
keep the **control/business logic in Python**, and prove the Rust reimplementation is **byte-identical**
to a Python reference with **differential fuzzing** — then measure the win (GC churn, peak RSS).

> **What this is.** A **generic, sanitized reconstruction** of parts of a private production system's
> infrastructure, rewritten for public sharing. The proprietary strategies, exchange integration, risk
> logic, and identifiers are **not** included — this shows the systems engineering (Rust/PyO3 boundary,
> streaming memory control, and the byte-identity test discipline), not the edge.

## Why a hybrid engine

The live tick path was Python + asyncio: every tick allocated Python objects (`dict`, event objects), so
the CPython **GC ran on the hot path** — and a stop-the-world pause is a tick-to-trade tail spike. I/O and
parsing are repetitive, CPU-bound, fixed work (where Rust dominates); strategy logic is frequently-edited
business rules (where Python's productivity wins). So the seam is: **Rust owns ingress→bars, Python owns
the rules.**

## What's here

| Piece | File | What it shows |
|---|---|---|
| **Rust parser** (JSON→tuples, **GIL released**) | `src/lib.rs` `parse_ticks` | a data-plane parse with no per-tick Python dict — `py.allow_threads` |
| **Correctly-rounded decimal** | `src/lib.rs` `round_decimal` | matches Python `Decimal`/`float()` bit-for-bit (avoids a `rust_decimal::to_f64` 1-ULP error > ~4e6) |
| **Byte-identity harness** | `python/canonical.py`, `python/differential.py` | `CanonicalTick` (bit-exact via `struct.pack`) + `assert_parsers_match` + `fuzz_parsers` — a 1-ULP diff is CAUGHT |
| **O(chunk) streaming merge** | `python/streaming_merge.py` | k-way windowed merge; peak memory O(chunk), byte-identical to materialize-then-sort |
| **Process/GC metrics** | `python/process_metrics.py` | RSS + per-gen GC counts + **stop-the-world pause** (via `gc.callbacks`) + churn proxy |
| **Benchmarks** | `benchmarks/` | GC gen0/1/2 churn (Python-dict parse vs Rust) + peak-RSS (whole-batch vs streaming) |

## Build & run

Needs a Rust toolchain + `maturin` (`pip install maturin`).

```bash
cd code/rust_data_plane
maturin build --release                                  # -> target/wheels/rdp_core-*.whl
pip install --force-reinstall --no-deps target/wheels/rdp_core-*.whl

python -m pytest tests -q                                # differential + fuzz + streaming byte-identity
python benchmarks/bench_gc_churn.py                      # GC churn: Python parse vs Rust parse
python benchmarks/bench_peak_rss.py                      # peak RSS: whole-batch vs O(chunk) streaming
```

The tests skip the Rust-vs-Python differential if `rdp_core` isn't installed (the invariants + streaming
tests are stdlib-only and always run).

## Headline results

Measured on the parent system's live shadow feed (see `BENCHMARK.md` for the reproducible local versions):

- **GC churn: ~150× fewer gen0 collections** parsing the same feed (Python `json.loads` + dict tree → Rust
  parse with the GIL released), and the **gen2 stop-the-world pauses (~13 ms max) effectively disappear**.
- **Peak RSS: O(chunk)** — the streaming merge holds the chunk, not the whole series, so peak memory stops
  scaling with the total.
- **Byte-identical throughout** — the differential fuzz gates every step at the bit level.

MIT-licensed. See `BENCHMARK.md` for numbers and how to reproduce them.
