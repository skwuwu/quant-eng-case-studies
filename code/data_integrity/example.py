"""Demo: the data-integrity toolkit accepts clean data and rejects corrupt data.

    python example.py
"""
from __future__ import annotations

from leakage_gate import FeatureDefinition, LeakageError, assert_no_leakage
from series_checks import SeriesIntegrityError, assert_series_integrity

# --- 1. Leakage gate (causality + label leakage) ---
FEATURES = (FeatureDefinition("momentum", source_ts_column="feat_ts"),)
causal = [
    {"row_ts": 100, "momentum": 1.0, "feat_ts": 90, "label": 0.2},
    {"row_ts": 200, "momentum": 1.5, "feat_ts": 180, "label": -0.1},
    {"row_ts": 300, "momentum": 0.7, "feat_ts": 280, "label": 0.05},
    {"row_ts": 400, "momentum": 1.2, "feat_ts": 390, "label": 0.3},
]
leaky = [dict(r) for r in causal]
leaky[1]["feat_ts"] = 260  # feature timestamp in the future

# --- 2. Series integrity (ordering, gaps, bad ticks) ---
clean_series = [{"ts": t, "price": p} for t, p in zip((100, 200, 300, 400), (10.0, 10.2, 10.1, 10.3))]
corrupt_series = [
    {"ts": 100, "price": 10.0},
    {"ts": 200, "price": -1.0},   # non-positive price (bad tick)
    {"ts": 500, "price": 10.1},   # 300 gap (missing bars), expected 100
]


def _try(label, fn):
    try:
        fn()
        print(f"{label:22s} PASSED")
    except (LeakageError, SeriesIntegrityError) as exc:
        print(f"{label:22s} REJECTED -> {exc}")


def main() -> None:
    _try("leakage / causal:", lambda: assert_no_leakage(causal, FEATURES, label_column="label"))
    _try("leakage / leaky:", lambda: assert_no_leakage(leaky, FEATURES, label_column="label"))
    _try("series / clean:", lambda: assert_series_integrity(
        clean_series, ts_column="ts", value_columns=("price",), expected_interval=100, max_relative_jump=0.5))
    _try("series / corrupt:", lambda: assert_series_integrity(
        corrupt_series, ts_column="ts", value_columns=("price",), expected_interval=100, max_relative_jump=0.5))


if __name__ == "__main__":
    main()
