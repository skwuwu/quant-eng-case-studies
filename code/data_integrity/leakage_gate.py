"""A leakage gate for financial ML datasets.

Look-ahead (using data that would not yet have been available) and accidental label
leakage are the most expensive bugs in a trading backtest — they make results look
brilliant and are trivial to introduce with an innocent join. This gate makes a leaky
dataset *fail to build* rather than something to catch in review.

It checks three things:
  1. **Timestamp causality** — every feature's source timestamp must be <= the row's
     own timestamp (a feature cannot use information from the future).
  2. **Forbidden columns** — label / forward-looking columns must not be passed as
     features (by exact name or by a `label_ / future_ / target_` prefix).
  3. **Value-level leakage** — a feature whose absolute Pearson correlation with the
     label exceeds a threshold is flagged as a likely leaked target.

Model-agnostic, dependency-free (standard library only). This is a sanitized extract of
the gate wired into a production quant pipeline's feature-store build path; the strategy's
actual feature set is intentionally not included.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Iterable, Mapping, Sequence


DEFAULT_TIMESTAMP_COLUMN = "row_ts"
DEFAULT_FORBIDDEN_COLUMNS = frozenset({"label", "label_ts", "label_return", "barrier_touched"})
DEFAULT_FORBIDDEN_PREFIXES = ("label_", "future_", "target_")


class LeakageError(ValueError):
    """A dataset failed the gate. The build path raises this rather than return a leaky frame."""


@dataclass(frozen=True)
class FeatureDefinition:
    """A feature column and the timestamp column(s) that say when its value became known."""

    name: str
    # When the feature's underlying data was produced. Defaults to the row timestamp.
    source_ts_column: str | None = None
    # When the feature became *available* to act on (>= source). Defaults to source.
    available_ts_column: str | None = None
    ignore_null_values: bool = True

    def timestamp_columns(self, *, default: str) -> tuple[tuple[str, str], ...]:
        source = self.source_ts_column or default
        available = self.available_ts_column or source
        cols: list[tuple[str, str]] = [("source_ts", source)]
        if available != source:
            cols.append(("available_ts", available))
        return tuple(cols)


@dataclass(frozen=True)
class LeakageIssue:
    feature_name: str
    row_index: int
    row_ts: int | None
    feature_ts: int | None
    timestamp_column: str
    feature_ts_column: str | None
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def is_forbidden_feature_name(
    name: str,
    *,
    forbidden_columns: frozenset[str] = DEFAULT_FORBIDDEN_COLUMNS,
    forbidden_prefixes: Sequence[str] = DEFAULT_FORBIDDEN_PREFIXES,
) -> bool:
    return name in forbidden_columns or any(name.startswith(p) for p in forbidden_prefixes)


def validate_schema(
    columns: set[str],
    features: Sequence[FeatureDefinition],
    *,
    timestamp_column: str = DEFAULT_TIMESTAMP_COLUMN,
    forbidden_columns: frozenset[str] = DEFAULT_FORBIDDEN_COLUMNS,
    forbidden_prefixes: Sequence[str] = DEFAULT_FORBIDDEN_PREFIXES,
) -> None:
    """Structural checks that don't need the data: the schema itself must be sound."""
    if timestamp_column not in columns:
        raise LeakageError(f"timestamp column not found: {timestamp_column}")
    if not features:
        raise LeakageError("at least one feature definition is required")

    seen: set[str] = set()
    for feature in features:
        if not feature.name:
            raise LeakageError("feature name cannot be empty")
        if feature.name in seen:
            raise LeakageError(f"duplicate feature definition: {feature.name}")
        seen.add(feature.name)
        if is_forbidden_feature_name(
            feature.name, forbidden_columns=forbidden_columns, forbidden_prefixes=forbidden_prefixes
        ):
            raise LeakageError(f"forbidden forward-looking feature column: {feature.name}")
        if feature.name not in columns:
            raise LeakageError(f"feature column not found: {feature.name}")
        for _kind, ts_column in feature.timestamp_columns(default=timestamp_column):
            if ts_column not in columns:
                raise LeakageError(f"timestamp column not found for feature {feature.name}: {ts_column}")


def validate_rows(
    rows: Iterable[Mapping[str, Any]],
    features: Sequence[FeatureDefinition],
    *,
    timestamp_column: str = DEFAULT_TIMESTAMP_COLUMN,
    forbidden_columns: frozenset[str] = DEFAULT_FORBIDDEN_COLUMNS,
    forbidden_prefixes: Sequence[str] = DEFAULT_FORBIDDEN_PREFIXES,
    limit_errors: int = 100,
) -> tuple[LeakageIssue, ...]:
    """Row-level causality check: no feature timestamp may be after its row's timestamp."""
    materialized = tuple(rows)
    columns: set[str] = set()
    for row in materialized:
        columns.update(str(k) for k in row.keys())
    validate_schema(
        columns, features, timestamp_column=timestamp_column,
        forbidden_columns=forbidden_columns, forbidden_prefixes=forbidden_prefixes,
    )

    issues: list[LeakageIssue] = []

    def _add(issue: LeakageIssue) -> bool:
        issues.append(issue)
        return len(issues) >= limit_errors

    for row_index, row in enumerate(materialized):
        row_ts = row.get(timestamp_column)
        if row_ts is None:
            if _add(LeakageIssue("", row_index, None, None, timestamp_column, None, "missing row timestamp")):
                return tuple(issues)
            continue
        row_ts_int = int(row_ts)
        for feature in features:
            value = row.get(feature.name)
            if feature.ignore_null_values and value is None:
                continue
            for kind, ts_column in feature.timestamp_columns(default=timestamp_column):
                feature_ts = row.get(ts_column)
                if feature_ts is None:
                    if _add(LeakageIssue(feature.name, row_index, row_ts_int, None, timestamp_column,
                                         ts_column, f"missing {kind} column value")):
                        return tuple(issues)
                elif int(feature_ts) > row_ts_int:
                    if _add(LeakageIssue(feature.name, row_index, row_ts_int, int(feature_ts),
                                         timestamp_column, ts_column, f"{kind} is after row timestamp")):
                        return tuple(issues)
    return tuple(issues)


def _pearson(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    n = len(xs)
    if n < 2:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if sxx == 0 or syy == 0:  # a constant column has no signal — not leakage
        return None
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    return sxy / (sxx ** 0.5 * syy ** 0.5)


def detect_label_correlation_leakage(
    rows: Sequence[Mapping[str, Any]],
    features: Sequence[FeatureDefinition],
    *,
    label_column: str,
    threshold: float = 0.999,
    min_samples: int = 3,
) -> tuple[LeakageIssue, ...]:
    """Flag a feature whose |corr| with the label is >= threshold — the signature of a
    label accidentally passed through as a feature. Skips features with fewer than
    ``min_samples`` paired points, where correlation is degenerate (any two points
    correlate perfectly) — set it higher for real datasets."""
    issues: list[LeakageIssue] = []
    labels = [r.get(label_column) for r in rows]
    for feature in features:
        if feature.name == label_column:
            continue
        pairs = [
            (float(r[feature.name]), float(lbl))
            for r, lbl in zip(rows, labels)
            if r.get(feature.name) is not None and lbl is not None
        ]
        if len(pairs) < max(2, min_samples):
            continue
        corr = _pearson([p[0] for p in pairs], [p[1] for p in pairs])
        if corr is None or abs(corr) < threshold:
            continue
        issues.append(LeakageIssue(
            feature.name, -1, None, None, label_column, None,
            f"abs correlation with {label_column} is {abs(corr):.6f} >= {threshold} (possible value-level leakage)",
        ))
    return tuple(issues)


def assert_no_leakage(
    rows: Sequence[Mapping[str, Any]],
    features: Sequence[FeatureDefinition],
    *,
    timestamp_column: str = DEFAULT_TIMESTAMP_COLUMN,
    label_column: str | None = None,
    correlation_threshold: float = 0.999,
    correlation_min_samples: int = 3,
) -> None:
    """The gate. Raises LeakageError if the dataset leaks — so a build path that calls this
    *cannot hand back a leaky frame*. Runs schema + causality, and value-level correlation
    when a label column is given."""
    issues = list(validate_rows(rows, features, timestamp_column=timestamp_column))
    if label_column is not None:
        issues.extend(detect_label_correlation_leakage(
            rows, features, label_column=label_column, threshold=correlation_threshold,
            min_samples=correlation_min_samples))
    if issues:
        head = "; ".join(i.reason for i in issues[:5])
        raise LeakageError(f"{len(issues)} leakage issue(s): {head}" + (" ..." if len(issues) > 5 else ""))
