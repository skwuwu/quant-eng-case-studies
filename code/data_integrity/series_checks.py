"""Time-series data-integrity checks: ordering, gaps, and value sanity (bad ticks).

Complements the leakage gate: where `leakage_gate` stops *look-ahead*, these checks stop a
malformed *series* from silently corrupting a backtest — a bar that arrived out of order, a
missing stretch of bars that shrinks realized volume/volatility, or a bad print (zero/negative
price, NaN/inf, an implausible jump) that detonates a rolling z-score or vol estimate across
many downstream bars.

All checks operate on a time-ordered sequence of row mappings. Standard library only.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any, Mapping, Sequence


class SeriesIntegrityError(ValueError):
    """A series failed an integrity check. A build path raises this rather than proceed."""


@dataclass(frozen=True)
class SeriesIssue:
    kind: str  # missing_ts | non_monotonic | gap | non_finite | non_positive | jump
    row_index: int
    column: str | None
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def check_monotonic_timestamps(
    rows: Sequence[Mapping[str, Any]], *, ts_column: str, allow_equal: bool = True
) -> tuple[SeriesIssue, ...]:
    """Flag any row whose timestamp is not strictly increasing (or non-decreasing when
    ``allow_equal``). Out-of-order rows from an overlapping re-download are a silent corruption."""
    issues: list[SeriesIssue] = []
    prev: int | None = None
    for i, row in enumerate(rows):
        ts = row.get(ts_column)
        if ts is None:
            issues.append(SeriesIssue("missing_ts", i, ts_column, "missing timestamp"))
            continue
        ts = int(ts)
        if prev is not None and (ts < prev or (ts == prev and not allow_equal)):
            issues.append(SeriesIssue("non_monotonic", i, ts_column, f"timestamp {ts} not after previous {prev}"))
        prev = ts
    return tuple(issues)


def check_time_gaps(
    rows: Sequence[Mapping[str, Any]], *, ts_column: str, expected_interval: int, tolerance: float = 0.5
) -> tuple[SeriesIssue, ...]:
    """Flag gaps larger than ``expected_interval * (1 + tolerance)`` — missing bars that would
    understate volume and realized volatility if left unnoticed."""
    if expected_interval <= 0:
        raise SeriesIntegrityError("expected_interval must be positive")
    issues: list[SeriesIssue] = []
    prev: int | None = None
    for i, row in enumerate(rows):
        ts = row.get(ts_column)
        if ts is None:
            continue
        ts = int(ts)
        if prev is not None:
            delta = ts - prev
            if delta > expected_interval * (1 + tolerance):
                missing = round(delta / expected_interval) - 1
                issues.append(SeriesIssue("gap", i, ts_column,
                                          f"gap of {delta} (~{missing} missing bar(s)) after {prev}"))
        prev = ts
    return tuple(issues)


def check_value_sanity(
    rows: Sequence[Mapping[str, Any]],
    *,
    columns: Sequence[str],
    require_positive: bool = True,
    require_finite: bool = True,
    max_relative_jump: float | None = None,
) -> tuple[SeriesIssue, ...]:
    """Bad-tick guard: flag non-finite (NaN/inf) values, non-positive prices, and — when
    ``max_relative_jump`` is set — a move vs the previous value larger than that fraction
    (e.g. 0.2 = a >20% single-step jump). A bad print flagged here never reaches the features."""
    issues: list[SeriesIssue] = []
    prev: dict[str, float | None] = {c: None for c in columns}
    for i, row in enumerate(rows):
        for col in columns:
            raw = row.get(col)
            if raw is None:
                continue
            v = float(raw)
            if require_finite and not math.isfinite(v):
                issues.append(SeriesIssue("non_finite", i, col, f"{col}={raw!r}"))
                continue  # do not carry a bad value forward as the jump baseline
            if require_positive and v <= 0:
                issues.append(SeriesIssue("non_positive", i, col, f"{col}={v}"))
                continue  # a bad price is not a valid jump baseline either
            p = prev[col]
            if max_relative_jump is not None and p is not None and p != 0 and math.isfinite(p):
                rel = abs(v - p) / abs(p)
                if rel > max_relative_jump:
                    issues.append(SeriesIssue("jump", i, col, f"{col} moved {rel:.1%} vs previous {p}"))
            prev[col] = v
    return tuple(issues)


def validate_series(
    rows: Sequence[Mapping[str, Any]],
    *,
    ts_column: str,
    value_columns: Sequence[str] = (),
    expected_interval: int | None = None,
    max_relative_jump: float | None = None,
    require_positive: bool = True,
) -> tuple[SeriesIssue, ...]:
    """Run every applicable check and return all issues (does not raise)."""
    rows = list(rows)
    issues: list[SeriesIssue] = list(check_monotonic_timestamps(rows, ts_column=ts_column))
    if expected_interval is not None:
        issues.extend(check_time_gaps(rows, ts_column=ts_column, expected_interval=expected_interval))
    if value_columns:
        issues.extend(check_value_sanity(
            rows, columns=value_columns, require_positive=require_positive, max_relative_jump=max_relative_jump))
    return tuple(issues)


def assert_series_integrity(rows: Sequence[Mapping[str, Any]], **kwargs: Any) -> None:
    """The gate. Raises SeriesIntegrityError if the series fails any check, so a build path
    that calls it cannot proceed on a corrupt series. See ``validate_series`` for parameters."""
    issues = validate_series(rows, **kwargs)
    if issues:
        head = "; ".join(f"[{i.kind}] {i.detail}" for i in issues[:5])
        raise SeriesIntegrityError(f"{len(issues)} integrity issue(s): {head}" + (" ..." if len(issues) > 5 else ""))
