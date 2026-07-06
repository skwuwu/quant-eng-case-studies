# Code

Runnable, sanitized components extracted from the system. Each is **self-contained**
(standard library only — no numpy/pandas/duckdb/third-party async), ships with tests and a
demo, and contains no strategy logic or infrastructure identifiers.

| Component | What it is | Run |
|-----------|-----------|-----|
| [data_integrity/](data_integrity/) | Data-integrity toolkit: a **leakage gate** (timestamp causality + forbidden columns + value-level correlation) and **series checks** (ordering, gaps, bad-tick sanity). Makes corrupt or look-ahead data *fail to build*. | `python example.py` · `python -m unittest test_leakage_gate.py test_series_checks.py` |
| [event_dispatch/](event_dispatch/) | Bounded, back-pressured async event dispatcher (error isolation + error-budget kill-switch + counted back-pressure) + segmented tail-latency benchmark. | `python benchmark.py` · `python -m unittest test_dispatcher.py` |

Tested on CPython 3.12. Each component maps to a case study in [../case-studies/](../case-studies/).

> This code was authored to be added to a fresh-history public repository. Add a `LICENSE`
> (MIT is typical for a portfolio) when publishing.
