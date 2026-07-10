# Code

Runnable, sanitized components extracted from a private production trading system. Each is
**self-contained**, ships with tests and a demo/benchmark, and contains no strategy logic or
infrastructure identifiers. The first two are **standard library only**; `rust_data_plane` is a
**Python-Rust hybrid** (needs a Rust toolchain + `maturin`).

| Component | What it is | Run |
|-----------|-----------|-----|
| [rust_data_plane/](rust_data_plane/) | **Python-Rust hybrid engine**: a Rust JSON parser (GIL released, no per-tick Python dict), a bit-for-bit decimal round, an **O(chunk) streaming merge**, and process/GC metrics — all held to **byte-identity by differential fuzzing**. ~71× less Python-heap alloc/parse; peak RSS 350 MB → 53 MB. | `maturin build` → `pip install target/wheels/*.whl` · `python -m pytest tests -q` · `python benchmarks/bench_gc_churn.py` |
| [event_dispatch/](event_dispatch/) | Bounded, back-pressured async event dispatcher (error isolation + error-budget kill-switch + counted back-pressure) + segmented tail-latency benchmark. | `python benchmark.py` · `python -m unittest test_dispatcher.py` |
| [data_integrity/](data_integrity/) | Data-integrity toolkit: a **leakage gate** (timestamp causality + forbidden columns + value-level correlation) and **series checks** (ordering, gaps, bad-tick sanity). Makes corrupt or look-ahead data *fail to build*. | `python example.py` · `python -m unittest test_leakage_gate.py test_series_checks.py` |

Tested on CPython 3.12. MIT-licensed.
