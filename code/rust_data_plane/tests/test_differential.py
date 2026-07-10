"""The byte-identity gate: the Rust parser + round_decimal must equal the Python reference bit-for-bit."""
from __future__ import annotations

import json
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "python"))

from canonical import (  # noqa: E402
    CanonicalTick, assert_tick_invariants, parse_ticks_python, parse_ticks_rust, rust_available,
)
from differential import assert_parsers_match, fuzz_parsers  # noqa: E402

WANT = frozenset({"BTCUSDT", "ETHUSDT"})
GOLDEN = json.dumps([
    {"symbol": "BTCUSDT", "price": "61234.50"},
    {"symbol": "XRPUSDT", "price": "0.5"},      # not wanted -> dropped
    {"symbol": "ethusdt", "price": "3400.25"},  # lowercase -> upper
    {"symbol": "BTCUSDT", "price": "0"},        # <=0 -> dropped
    {"symbol": "ETHUSDT", "price": 62000.0},    # numeric price
])
EXPECTED = (
    CanonicalTick.of("BTCUSDT", 61234.50, 5),
    CanonicalTick.of("ETHUSDT", 3400.25, 5),
    CanonicalTick.of("ETHUSDT", 62000.0, 5),
)


class ParseContractTest(unittest.TestCase):
    """Stdlib-only: pins the parse rules + the invariants (the permanent spec oracle)."""

    def test_python_golden(self):
        self.assertEqual(parse_ticks_python(GOLDEN, WANT, 5), EXPECTED)

    def test_invariants(self):
        assert_tick_invariants(parse_ticks_python(GOLDEN, WANT, 5), WANT)
        with self.assertRaises(AssertionError):
            assert_tick_invariants((CanonicalTick.of("BTCUSDT", 0.0, 1),), WANT)   # price<=0

    def test_harness_has_teeth(self):
        def dropping(raw, want, ts):
            return parse_ticks_python(raw, want, ts)[:-1]
        with self.assertRaises(AssertionError):
            assert_parsers_match(GOLDEN, WANT, 5, parse_ticks_python, dropping)


@unittest.skipUnless(rust_available(), "rdp_core not installed (maturin build + pip install)")
class RustDifferentialTest(unittest.TestCase):
    """The gate: Rust == Python on golden + a 2000-case fuzz spanning the value space (incl. the 1-ULP band)."""

    def test_rust_golden(self):
        self.assertEqual(assert_parsers_match(GOLDEN, WANT, 5, parse_ticks_python, parse_ticks_rust), EXPECTED)

    def test_rust_fuzz(self):
        compared = fuzz_parsers(parse_ticks_python, parse_ticks_rust, WANT, iterations=2000, seed=7)
        self.assertGreater(compared, 0, "fuzz must compare a non-zero number of ticks")

    def test_round_decimal_matches_python_bitexact(self):
        import random
        import rdp_core
        rng = random.Random(11)
        for _ in range(20000):
            mag = rng.choice([1e-6, 1e-2, 1.0, 1e3, 4e6, 1e8])   # incl. the >4e6 band where to_f64() erred
            x = rng.uniform(-mag, mag)
            dp = rng.randint(0, 8)
            py = _py_round_half_up(x, dp)
            rs = rdp_core.round_decimal(x, dp)
            self.assertEqual(struct.pack("<d", rs), struct.pack("<d", py),
                             f"round_decimal({x!r},{dp}) rust={rs!r} python={py!r}")


def _py_round_half_up(x: float, dp: int) -> float:
    from decimal import Decimal, ROUND_HALF_UP
    q = Decimal(1).scaleb(-dp)
    return float(Decimal(str(x)).quantize(q, rounding=ROUND_HALF_UP))


if __name__ == "__main__":
    unittest.main()
