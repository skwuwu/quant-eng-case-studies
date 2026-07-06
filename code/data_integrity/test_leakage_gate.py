"""Tests for the leakage gate. Run: python -m pytest  (or: python -m unittest)."""
from __future__ import annotations

import unittest

from leakage_gate import (
    FeatureDefinition,
    LeakageError,
    assert_no_leakage,
    detect_label_correlation_leakage,
    is_forbidden_feature_name,
    validate_rows,
)


def _clean_rows():
    # feature_ts <= row_ts on every row → causal.
    return [
        {"row_ts": 100, "momentum": 1.0, "feat_ts": 90, "label": 0.2},
        {"row_ts": 200, "momentum": 1.5, "feat_ts": 200, "label": -0.1},
        {"row_ts": 300, "momentum": 0.7, "feat_ts": 250, "label": 0.05},
    ]


FEATURES = (FeatureDefinition("momentum", source_ts_column="feat_ts"),)


class LeakageGateTest(unittest.TestCase):
    def test_clean_dataset_passes(self) -> None:
        self.assertEqual((), validate_rows(_clean_rows(), FEATURES))
        # assert_no_leakage does not raise on a clean frame.
        assert_no_leakage(_clean_rows(), FEATURES, label_column="label")

    def test_future_feature_timestamp_is_flagged(self) -> None:
        rows = _clean_rows()
        rows[1]["feat_ts"] = 250  # 250 > row_ts 200 → look-ahead
        issues = validate_rows(rows, FEATURES)
        self.assertEqual(1, len(issues))
        self.assertIn("after row timestamp", issues[0].reason)
        with self.assertRaises(LeakageError):
            assert_no_leakage(rows, FEATURES)

    def test_forbidden_feature_name_rejected_by_schema(self) -> None:
        self.assertTrue(is_forbidden_feature_name("future_return"))
        self.assertTrue(is_forbidden_feature_name("label"))
        self.assertFalse(is_forbidden_feature_name("momentum"))
        with self.assertRaises(LeakageError):
            validate_rows(_clean_rows(), (FeatureDefinition("future_return", source_ts_column="feat_ts"),))

    def test_value_level_correlation_leak_flagged(self) -> None:
        # A feature that IS the label (shifted/scaled) → |corr| ~ 1.
        rows = [{"row_ts": t, "leaked": lbl * 2.0, "feat_ts": t, "label": lbl}
                for t, lbl in zip((100, 200, 300, 400), (0.2, -0.1, 0.4, -0.3))]
        feats = (FeatureDefinition("leaked", source_ts_column="feat_ts"),)
        issues = detect_label_correlation_leakage(rows, feats, label_column="label")
        self.assertEqual(1, len(issues))
        self.assertIn("value-level leakage", issues[0].reason)

    def test_missing_row_timestamp_flagged(self) -> None:
        rows = _clean_rows()
        del rows[0]["row_ts"]
        issues = validate_rows(rows, FEATURES)
        self.assertTrue(any("missing row timestamp" in i.reason for i in issues))


if __name__ == "__main__":
    unittest.main()
