"""The O(chunk) streaming merge must be byte-identical to materialize-then-sort, at every chunk size and
under cross-key batch-size imbalance."""
from __future__ import annotations

import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python"))

from streaming_merge import stream_merge_chunks, whole_batch_merge  # noqa: E402


def _batched(items, batch_size):
    return [items[i:i + batch_size] for i in range(0, len(items), batch_size)]


class StreamingMergeTest(unittest.TestCase):
    def _sources(self, rng, batch_sizes):
        # per-key ts-ascending (ts, value) streams, batched with per-key sizes (imbalance).
        sources = {}
        for key, bs in batch_sizes.items():
            n = rng.randint(0, 40)
            ts = sorted(rng.randint(0, 50) for _ in range(n))   # ties within + across keys on purpose
            items = [(t, f"{key}:{i}") for i, t in enumerate(ts)]
            sources[key] = _batched(items, bs)
        return sources

    def test_chunked_equals_whole_batch(self):
        rng = random.Random(2026)
        for _ in range(300):
            sizes = {k: rng.randint(1, 7) for k in ("A", "B", "C")}
            sources = self._sources(rng, sizes)
            oracle = whole_batch_merge(sources)
            for chunk in (1, 2, 3, 7, 100):
                merged = [row for ch in stream_merge_chunks(dict(sources), chunk) for row in ch]
                self.assertEqual(merged, oracle, f"chunk={chunk} sizes={sizes} diverged")

    def test_is_ts_ordered_and_stable_by_key(self):
        sources = {"A": [[(1, "a1"), (3, "a2")]], "B": [[(1, "b1"), (2, "b2")]]}
        merged = [row for ch in stream_merge_chunks(sources, 1) for row in ch]
        # ts-ordered; a tie at ts=1 breaks by key declaration order (A before B).
        self.assertEqual(merged, [(1, "A", "a1"), (1, "B", "b1"), (2, "B", "b2"), (3, "A", "a2")])

    def test_buffer_backstop_trips(self):
        # One giant batch (no ts advance across keys) + a tiny cap -> the buffer backstop raises.
        sources = {"A": [[(i, i) for i in range(1000)]]}
        with self.assertRaises(BufferError):
            list(stream_merge_chunks(sources, chunk_size=2, max_buffer=10))


if __name__ == "__main__":
    unittest.main()
