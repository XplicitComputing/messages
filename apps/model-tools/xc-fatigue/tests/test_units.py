"""Unit parsing tests -- dimensional slips must be rejected, not guessed."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from xcfatigue.units import UnitsError, parse_units, to_si  # noqa: E402


class TestUnits(unittest.TestCase):
    def test_stress_conversions(self):
        self.assertEqual(to_si(1.0, "MPa", "stress"), 1e6)
        self.assertAlmostEqual(to_si(1.0, "ksi", "stress"), 6894757.293168)

    def test_ms_is_time_not_metre_seconds(self):
        dim, factor = parse_units("ms")
        self.assertEqual(dim, "time")
        self.assertAlmostEqual(factor, 1e-3)
        with self.assertRaises(UnitsError):
            to_si(5.0, "ms", "stress")

    def test_dimension_mismatch_rejected(self):
        with self.assertRaises(UnitsError):
            to_si(60.0, "min", "stress")

    def test_unknown_unit_rejected(self):
        with self.assertRaises(UnitsError):
            parse_units("furlongs")
        with self.assertRaises(UnitsError):
            parse_units("pa")  # case-sensitive on purpose

    def test_strain_dimensionless(self):
        self.assertEqual(to_si(2000.0, "microstrain", "strain"), 2e-3)


if __name__ == "__main__":
    unittest.main()
