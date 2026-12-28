"""Unit tests for the Krakatau Bracket Desk strategy core."""

import math
import unittest

from strategy import (VARIANTS, bracket_exit, momentum_score,
                      order_chunks, target_fractions)


def series(drift: float, n: int = 400) -> list[float]:
    return [100.0 * (1.0 + drift) ** i for i in range(n)]


class MomentumTest(unittest.TestCase):
    def test_short_series_is_flat(self):
        self.assertEqual(momentum_score([100.0] * 100), 0.0)

    def test_uptrend_scores_positive_downtrend_negative(self):
        self.assertGreater(momentum_score(series(0.001)), 0.3)
        self.assertLess(momentum_score(series(-0.001)), -0.3)


class TargetsTest(unittest.TestCase):
    def setUp(self):
        self.closes = {"BTC": series(0.001), "ETH": series(0.0005),
                       "SOL": series(-0.0008), "ZEC": series(0.002),
                       "HYPE": series(-0.0002)}

    def test_diversified_gross_matches_variant(self):
        targets = target_fractions(VARIANTS["main"], self.closes)
        gross = sum(abs(v) for v in targets.values())
        self.assertAlmostEqual(gross, VARIANTS["main"].gross, places=9)
        self.assertGreater(targets["BTC-PERP.HYPERLIQUID"], 0)
        self.assertLess(targets["SOL-PERP.HYPERLIQUID"], 0)

    def test_single_picks_strongest_at_full_gross(self):
        targets = target_fractions(VARIANTS["conviction"], self.closes)
        self.assertEqual(len(targets), 1)
        self.assertAlmostEqual(abs(next(iter(targets.values()))), 3.6)

    def test_weakest_short_is_always_short(self):
        targets = target_fractions(VARIANTS["weakest"], self.closes)
        self.assertLess(next(iter(targets.values())), 0)

    def test_long_only_never_shorts(self):
        targets = target_fractions(VARIANTS["long-only"], self.closes)
        self.assertTrue(all(v > 0 for v in targets.values()))

    def test_contrarian_flips_signs(self):
        main = target_fractions(VARIANTS["main"], self.closes)
        contra = target_fractions(VARIANTS["contrarian"], self.closes)
        for symbol in main:
            self.assertAlmostEqual(main[symbol], -contra[symbol])


class BracketTest(unittest.TestCase):
    def setUp(self):
        self.v = VARIANTS["main"]

    def test_take_profit_and_stop_loss(self):
        self.assertIn("take-profit", bracket_exit(self.v, 0.05, 0.05))
        self.assertIn("stop-loss", bracket_exit(self.v, -0.015, 0.0))

    def test_trailing_lock_needs_arm_then_giveback(self):
        self.assertIsNone(bracket_exit(self.v, 0.02, 0.029))
        self.assertIn("trailing", bracket_exit(self.v, 0.02, 0.036))

    def test_hold_inside_bracket(self):
        self.assertIsNone(bracket_exit(self.v, 0.01, 0.012))


class ChunksTest(unittest.TestCase):
    def test_chunks_sum_and_cap(self):
        for delta in (2.2, -3.6, 0.05, -0.12):
            chunks = order_chunks(delta)
            self.assertAlmostEqual(sum(chunks), delta, places=9)
            self.assertTrue(all(abs(c) <= 0.12 + 1e-9 for c in chunks))
            self.assertTrue(all(math.copysign(1, c) == math.copysign(1, delta)
                                for c in chunks))


if __name__ == "__main__":
    unittest.main()
