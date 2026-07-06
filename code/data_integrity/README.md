# data-integrity

A dependency-free **data-integrity toolkit** for financial ML / backtest pipelines. It makes
corrupt or look-ahead data *fail to build* rather than silently poison results. Two layers:

## 1. Leakage gate (`leakage_gate.py`)
Stops the two ways a backtest lies to you:
- **Timestamp causality** — every feature's source timestamp must be `<=` the row's own
  timestamp (a feature cannot use the future).
- **Forbidden columns** — label / forward-looking columns can't be passed as features (by name
  or a `label_ / future_ / target_` prefix).
- **Value-level leakage** — a feature whose `|corr|` with the label exceeds a threshold
  (default 0.999, with a small-sample guard) is flagged as a likely leaked target.

`assert_no_leakage(rows, features, label_column=...)` raises on any issue.

## 2. Series integrity (`series_checks.py`)
Stops a malformed *series* from corrupting rolling features:
- **Ordering** — flags non-monotonic timestamps (out-of-order rows from overlapping re-downloads).
- **Gaps** — flags missing stretches larger than `expected_interval × (1+tolerance)` (missing bars
  understate volume and realized volatility).
- **Bad ticks** — flags non-finite (NaN/inf) values, non-positive prices, and single-step jumps
  larger than `max_relative_jump` (one bad print otherwise detonates a rolling z-score/vol).

`assert_series_integrity(rows, ts_column=..., value_columns=..., expected_interval=..., max_relative_jump=...)`
raises on any issue.

```bash
python example.py                       # accept clean data, reject leaky/corrupt data
python -m unittest test_leakage_gate.py test_series_checks.py
```

Standard library only (a pure-Python Pearson correlation; `math.isfinite` for sanity — no
numpy/pandas/duckdb).

> Sanitized from a production quant pipeline; the strategy's real feature set and storage backend
> are intentionally omitted. See the write-up
> [*A data pipeline that refuses to leak*](../../case-studies/02-leakage-gated-data-pipeline.md).
