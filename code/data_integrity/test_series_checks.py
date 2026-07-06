"""Tests for the time-series integrity checks. Run: python -m unittest test_series_checks.py"""
from __future__ import annotations

import unittest

from series_checks import (
    SeriesIntegrityError,
    assert_series_integrity,
    check_monotonic_timestamps,
    check_time_gaps,
    check_value_sanity,
    validate_series,
)


def _clean():
    # 100-spaced timestamps, positive finite prices, no big jumps.
    return [{"ts": t, "price": p} for t, p in zip((100, 200, 300, 400), (10.0, 10.2, 10.1, 10.3))]


class SeriesChecksTest(unittest.TestCase):
    def test_clean_series_passes(self) -> None:
        self.assertEqual((), validate_series(_clean(), ts_column="ts", value_columns=("price",),
                                              expected_interval=100, max_relative_jump=0.2))
        assert_series_integrity(_clean(), ts_column="ts", value_columns=("price",),
                                expected_interval=100, max_relative_jump=0.2)

    def test_non_monotonic_timestamp_flagged(self) -> None:
        rows = _clean()
        rows[2]["ts"] = 150  # goes backwards vs 200
        issues = check_monotonic_timestamps(rows, ts_column="ts")
        self.assertEqual(1, len(issues))
        self.assertEqual("non_monotonic", issues[0].kind)

    def test_time_gap_flagged(self) -> None:
        rows = [{"ts": 100, "price": 10.0}, {"ts": 400, "price": 10.1}]  # 300 gap, expected 100
        issues = check_time_gaps(rows, ts_column="ts", expected_interval=100)
        self.assertEqual(1, len(issues))
        self.assertEqual("gap", issues[0].kind)
        self.assertIn("missing", issues[0].detail)

    def test_bad_ticks_flagged(self) -> None:
        rows = [
            {"ts": 100, "price": 10.0},
            {"ts": 200, "price": -1.0},                 # non_positive
            {"ts": 300, "price": float("nan")},         # non_finite
            {"ts": 400, "price": 100.0},                # +890% jump vs last good (10.0)
        ]
        issues = check_value_sanity(rows, columns=("price",), max_relative_jump=0.5)
        kinds = sorted(i.kind for i in issues)
        self.assertIn("non_positive", kinds)
        self.assertIn("non_finite", kinds)
        self.assertIn("jump", kinds)

    def test_gate_raises_on_corrupt_series(self) -> None:
        rows = _clean()
        rows[1]["price"] = 0.0  # non-positive
        with self.assertRaises(SeriesIntegrityError):
            assert_series_integrity(rows, ts_column="ts", value_columns=("price",))


if __name__ == "__main__":
    unittest.main()
