"""Phase 18d: the clock and normal helpers of the win-probability model (no DB)."""
import unittest

from fdb.recap_wp import normal_cdf, remaining_frac


class Clock(unittest.TestCase):
    clock = ([100.0, 200.0, 300.0], [3600.0, 1800.0, 0.0])

    def test_before_kickoff_is_one_and_after_final_is_zero(self):
        self.assertEqual(remaining_frac(self.clock, 50.0), 1.0)
        self.assertEqual(remaining_frac(self.clock, 301.0), 0.0)

    def test_mid_game_uses_the_last_snap(self):
        self.assertEqual(remaining_frac(self.clock, 250.0), 0.5)

    def test_overtime_clock_stays_inside_zero_to_one(self):
        self.assertEqual(remaining_frac(([0.0, 10.0], [600.0, 300.0]), 5.0), 600.0 / 3600.0)

    def test_normal_cdf(self):
        self.assertAlmostEqual(normal_cdf(0.0), 0.5)
        self.assertAlmostEqual(normal_cdf(1.96), 0.975, places=3)


if __name__ == "__main__":
    unittest.main()
