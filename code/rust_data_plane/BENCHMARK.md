# Benchmarks — rust-data-plane

Reproducible numbers for the three claims: **byte-identity**, **GC-churn reduction**, and **O(chunk)
peak memory**. Two sources of numbers below: LOCAL (runnable from this repo) and the PARENT system's live
shadow feed (the production measurement these were reconstructed from).

> These reconstruct measurements from a private production system; the local scripts here are
> self-contained and produce the same *shape* of result on synthetic data.

## Setup

```bash
cd code/rust_data_plane
pip install maturin psutil
maturin build --release && pip install --force-reinstall --no-deps target/wheels/rdp_core-*.whl
```

## 1. Byte-identity (the gate)

```bash
python -m pytest tests -q     # 12 passed
```

- **Parser**: `RustDifferentialTest` runs Rust `parse_ticks` vs the Python reference on a golden frame +
  a **2000-case fuzz** spanning the value space (string/number prices, large/tiny magnitudes, drop cases),
  compared at the **bit level** (`struct.pack`).
- **`round_decimal`**: a **20 000-case fuzz** across `[1e-6, 1e8]` (incl. the `>4e6` band where
  `rust_decimal::to_f64()` is off by 1 ULP) against Python `Decimal(...).quantize(ROUND_HALF_UP)`, bit-exact.
- The fuzz has teeth: building it **caught a real `-0.0` vs `0.0` sign-of-zero divergence** in the Rust
  rounding, which was then fixed — exactly the class of bug `round(x, 9)` or `==`-on-floats would miss.

## 2. GC churn — Python dict path vs Rust data plane

```bash
python benchmarks/bench_gc_churn.py --symbols 400
```

**Local (this repo), transient Python-heap allocation per parse of a 400-symbol ticker frame:**

| Parser | Python-heap alloc / parse |
|---|---|
| Python (`json.loads` + dict tree) | **120,025 B** |
| Rust (`parse_ticks`, GIL released) | **1,686 B** |
| | **~71× less** |

Why *transient allocation* and not `gc.get_stats()` collections: in a tight synchronous loop CPython
refcounting frees the garbage immediately, so gen0's threshold is never crossed and the collection counter
barely moves — it does not reflect the allocation VOLUME. That volume is what drives GC in the real
service.

**Parent system (live shadow feed, 60 s `live_runtime_metrics` samples, same event rate):**

| Metric | Python parser | Rust parser | Δ |
|---|---|---|---|
| gen0 GC collections / 1000 events | 102.7 | 0.7 | **~150× fewer** |
| gen2 stop-the-world pause (total) | ~68 ms | ~0 ms | gone |
| gen2 pause max | ~13 ms | — | the tail spike removed |

The exchange `/ticker/price` response carries **every** symbol (hundreds); the Python path decodes the
whole dict tree each poll and keeps three. The Rust path parses off the Python heap → the churn collapses.

## 3. Peak RSS — whole-batch vs O(chunk) streaming merge

```bash
python benchmarks/bench_peak_rss.py --only whole  --items 500000 --chunk 20000
python benchmarks/bench_peak_rss.py --only stream --items 500000 --chunk 20000
```

**Local (this repo), 3 keys × 500 000 items = 1.5 M, lazy source (retains nothing):**

| Driver | Peak RSS |
|---|---|
| whole-batch (materialize + sort) | **350 MB** |
| streaming, O(chunk = 20k) | **53 MB** |
| | **~6.6× lower, and O(chunk) — independent of the total** |

Both emit the identical 1,500,000-row merge (byte-identity is a unit test). Run each driver in its OWN
process (`--only`): a prior driver's freed-but-retained heap otherwise inflates the next one's RSS — a
measurement trap worth knowing.

## Honesty notes

- The local GC number (71× transient allocation) and the parent's live number (~150× gen0 collections)
  measure the *same cause* (Python-heap allocation volume) two different ways; the live figure is larger
  because the real service interleaves the parse with the async loop/strategy/metrics, so the garbage
  actually accrues in gen0 instead of being refcount-freed in a tight loop.
- Raw parse *speed* at this small frame size is a wash (Rust FFI + list build vs C `json.loads`); the win
  is **allocation/GC/tail-latency**, not µs of parse time — which is the right thing to optimize for a
  latency-sensitive service, not a batch job.
