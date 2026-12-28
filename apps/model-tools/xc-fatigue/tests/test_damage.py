"""Mean-stress correction, S-N lookup and Miner accumulation tests."""
import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from xcfatigue.damage import assess_history, correct_amplitude, miner_damage  # noqa: E402
from xcfatigue.rainflow import Cycle  # noqa: E402
from xcfatigue.sn import SNTable, basquin_life  # noqa: E402

# Stresses below are in arbitrary consistent units (Pa in production).
TABLE = [(1e3, 400.0), (1e6, 100.0)]


class TestCorrections(unittest.TestCase):
    def test_goodman(self):
        self.assertAlmostEqual(correct_amplitude(100, 50, "goodman", su=200), 100 / 0.75)

    def test_gerber(self):
        self.assertAlmostEqual(correct_amplitude(100, 50, "gerber", su=200), 100 / (1 - 0.25**2))

    def test_walker_gamma_half_is_geometric_mean(self):
        self.assertAlmostEqual(correct_amplitude(100, 50, "walker"), math.sqrt(150 * 100))

    def test_none_passthrough_and_invalid_mean(self):
        self.assertEqual(correct_amplitude(100, 999, "none"), 100)
        self.assertIsNone(correct_amplitude(100, 200, "goodman", su=200))
        self.assertIsNone(correct_amplitude(100, -150, "walker"))  # Smax <= 0

    def test_goodman_requires_su(self):
        with self.assertRaises(ValueError):
            correct_amplitude(100, 50, "goodman")


class TestSNTable(unittest.TestCase):
    def test_loglog_midpoint_is_geometric_mean(self):
        table = SNTable(TABLE)
        self.assertAlmostEqual(table.life(math.sqrt(400 * 100)), math.sqrt(1e3 * 1e6), places=4)

    def test_endpoints_exact(self):
        table = SNTable(TABLE)
        self.assertAlmostEqual(table.life(400.0), 1e3)
        self.assertAlmostEqual(table.life(100.0), 1e6)

    def test_no_extrapolation_by_default(self):
        table = SNTable(TABLE)
        self.assertIsNone(table.life(500.0))
        self.assertIsNone(table.life(50.0))
        self.assertIsNotNone(SNTable(TABLE, extrapolate=True).life(500.0))

    def test_endurance_limit_is_infinite_life(self):
        table = SNTable(TABLE, endurance_limit=80.0)
        self.assertTrue(math.isinf(table.life(80.0)))

    def test_bad_table_rejected(self):
        with self.assertRaises(ValueError):
            SNTable([(1e3, 100.0), (1e6, 400.0)])  # S must decrease with N

    def test_basquin(self):
        # S = A * N^-m  =>  at S=A, N=1; doubling stress divides life by 2^(1/m)
        self.assertAlmostEqual(basquin_life(100.0, 100.0, 3.0), 1.0)
        self.assertAlmostEqual(basquin_life(200.0, 100.0, 3.0), 2 ** (-1 / 3))


class TestMiner(unittest.TestCase):
    def test_constant_amplitude(self):
        # Two full-cycle equivalents of range 200 (Sa=100) at N=1e6.
        result = assess_history([-100, 100, -100, 100, -100], SNTable(TABLE), method="none")
        self.assertAlmostEqual(result.damage_per_block, 2 / 1e6)
        self.assertAlmostEqual(result.life_blocks, 5e5)

    def test_repeats_and_scatter_scale_damage(self):
        base = assess_history([-100, 100, -100], SNTable(TABLE), method="none")
        scaled = assess_history(
            [-100, 100, -100], SNTable(TABLE), method="none", repeats=10, scatter=2
        )
        self.assertAlmostEqual(scaled.damage_per_block, base.damage_per_block * 20)

    def test_unassessable_cycles_flagged_not_dropped(self):
        result = miner_damage(
            [Cycle(range=900.0, mean=0.0, count=1.0)], SNTable(TABLE), method="none"
        )
        self.assertEqual(result.unassessable, 1)
        self.assertIsNone(result.life_blocks)

    def test_infinite_life_contributes_zero(self):
        result = miner_damage(
            [Cycle(range=100.0, mean=0.0, count=1.0)],
            SNTable(TABLE, endurance_limit=80.0),
            method="none",
        )
        self.assertEqual(result.damage_per_block, 0.0)
        self.assertTrue(math.isinf(result.life_blocks))


if __name__ == "__main__":
    unittest.main()
