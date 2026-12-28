"""Vector64 I/O tests -- round-trips and layout/unit rejection."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import vector_pb2  # noqa: E402
from xcfatigue.io import (IOError_, load_vector64, read_history, read_sn_curve,  # noqa: E402
                          save_vector64)
from xcfatigue.units import UnitsError  # noqa: E402


def _write(tmp, name, msg):
    path = Path(tmp) / name
    save_vector64(msg, str(path))
    return str(path)


class TestIO(unittest.TestCase):
    def test_history_roundtrip_converts_to_pa(self):
        with tempfile.TemporaryDirectory() as tmp:
            msg = vector_pb2.Vector64()
            msg.components, msg.interleaved, msg.units = 1, True, "MPa"
            msg.values.extend([0.0, 100.0, -50.0])
            hist = read_history(_write(tmp, "h.xco", msg))
            self.assertEqual(hist.values_pa, [0.0, 1e8, -5e7])
            self.assertEqual(hist.units_raw, "MPa")

    def test_history_rejects_non_stress_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            msg = vector_pb2.Vector64()
            msg.components, msg.interleaved, msg.units = 1, True, "s"
            msg.values.extend([0.0, 1.0])
            with self.assertRaises(UnitsError):
                read_history(_write(tmp, "t.xco", msg))

    def test_sn_curve_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            msg = vector_pb2.Vector64()
            msg.components, msg.interleaved, msg.units = 2, True, "MPa"
            msg.values.extend([1e3, 400.0, 1e6, 100.0])
            table = read_sn_curve(_write(tmp, "sn.xco", msg))
            self.assertAlmostEqual(table.life(200e6), (1e3 * 1e6) ** 0.5, places=4)

    def test_sn_curve_rejects_planar_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            msg = vector_pb2.Vector64()
            msg.components, msg.interleaved, msg.units = 2, False, "Pa"
            msg.values.extend([1e3, 1e6, 400.0, 100.0])
            with self.assertRaises(IOError_):
                read_sn_curve(_write(tmp, "sn.xco", msg))

    def test_missing_file_is_io_error(self):
        with self.assertRaises(IOError_):
            load_vector64("definitely/not/here.xco")


if __name__ == "__main__":
    unittest.main()
