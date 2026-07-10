"""The GC pause tracker records a real stop-the-world pause; the snapshot has the expected shape."""
from __future__ import annotations

import gc
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python"))

import process_metrics as P  # noqa: E402


class ProcessMetricsTest(unittest.TestCase):
    def test_install_idempotent(self):
        P.install_gc_pause_tracker()
        self.assertFalse(P.install_gc_pause_tracker())

    def test_snapshot_shape(self):
        m = P.process_metrics()
        for k in ("gc_collections", "gc_pause_count", "gc_pause_total_ms", "gc_pause_max_ms"):
            self.assertEqual(len(m[k]), 3)
        self.assertIsInstance(m["allocated_blocks"], int)

    def test_tracker_records_a_pause(self):
        P.install_gc_pause_tracker()
        before = sum(P.process_metrics()["gc_pause_count"])
        for _ in range(50):          # cyclic garbage -> a real gen-N collection
            a = {}; b = {}; a["b"] = b; b["a"] = a; del a, b
        gc.collect()
        after = sum(P.process_metrics()["gc_pause_count"])
        self.assertGreaterEqual(after, before + 1, "the gc.callbacks timer must record a pause")


if __name__ == "__main__":
    unittest.main()
