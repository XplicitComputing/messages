"""Rainflow core tests -- analytic fixtures, no I/O."""
import math
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from xcfatigue.rainflow import aggregate, extract_cycles, rainflow_count, reversals  # noqa: E402


class TestReversals(unittest.TestCase):
    def test_drops_duplicates_and_monotonic_interior(self):
        self.assertEqual(reversals([0, 1, 2, 3, 2, 1, 0]), [0, 3, 0])
        self.assertEqual(reversals([5, 5, 5, 9, 9, 1]), [5, 9, 1])

    def test_sampled_sine_keeps_only_peaks_and_valleys(self):
        hist = [math.sin(2 * math.pi * i / 20) for i in range(41)]
        rev = reversals(hist)
        self.assertEqual(len(rev), 6)  # start, peak, valley, peak, valley, end
        self.assertAlmostEqual(max(rev), 1.0)
        self.assertAlmostEqual(min(rev), -1.0)

    def test_tolerance_filters_small_excursion(self):
        self.assertEqual(reversals([0, 10, 9.9, 10.1, 0], tolerance=0.2), [0, 10.1, 0])
        self.assertEqual(len(reversals([0, 10, 9.9, 10.1, 0], tolerance=0.05)), 5)

    def test_negative_tolerance_rejected(self):
        with self.assertRaises(ValueError):
            reversals([0, 1, 0], tolerance=-1.0)


class TestExtractCycles(unittest.TestCase):
    def test_square_wave_counts_as_half_cycles(self):
        cycles = rainflow_count([0, 10, 0, 10, 0])
        self.assertEqual(len(cycles), 4)
        self.assertTrue(all(c.range == 10 and c.count == 0.5 for c in cycles))

    def test_nested_loop_closes_inner_cycles(self):
        # Inner loop 4->7->4 (range 3) and 10->4->10 (range 6) close fully;
        # the outer 0<->10 range remains as two half cycles.
        cycles = rainflow_count([0, 10, 4, 7, 4, 10, 0])
        full = sorted(c.range for c in cycles if c.count == 1.0)
        halves = sorted(c.range for c in cycles if c.count == 0.5)
        self.assertEqual(full, [3.0, 6.0])
        self.assertEqual(halves, [10.0, 10.0])

    def test_residual_policies(self):
        self.assertEqual(extract_cycles([0, 10], residual="discard"), [])
        half = extract_cycles([0, 10], residual="half")
        full = extract_cycles([0, 10], residual="full")
        self.assertEqual([(c.range, c.count) for c in half], [(10.0, 0.5)])
        self.assertEqual([(c.range, c.count) for c in full], [(10.0, 1.0)])

    def test_variation_invariant_on_random_history(self):
        rng = random.Random(42)
        hist = [rng.uniform(-100, 100) for _ in range(500)]
        rev = reversals(hist)
        cycles = extract_cycles(rev)
        variation = sum(abs(b - a) for a, b in zip(rev, rev[1:]))
        counted = 2.0 * sum(c.count * c.range for c in cycles)
        self.assertAlmostEqual(variation, counted, places=6)

    def test_aggregate_bins_by_range_and_mean(self):
        agg = aggregate(rainflow_count([0, 10, 0, 10, 0]))
        self.assertEqual(len(agg), 1)  # all range 10, mean 5
        self.assertEqual(agg[0].count, 2.0)

    def test_unknown_residual_rejected(self):
        with self.assertRaises(ValueError):
            extract_cycles([0, 1], residual="bogus")


if __name__ == "__main__":
    unittest.main()
