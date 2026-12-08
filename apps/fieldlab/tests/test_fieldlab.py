"""Unit tests for xclab -- run: python3 -m unittest discover -s tests -v"""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "bindings", "python"))

import numpy as np  # noqa: E402

from xclab import (Unit, parse_units, UnitsInconsistencyError, load_topology,  # noqa: E402
                   load_field, field_stats, nodal_gradient, divergence, curl,
                   face_flux, slice_field, Field, FieldError,
                   LENGTH_UNIT_NAMES, LENGTH_UNIT_METERS)
import make_sample_data  # noqa: E402

DATA = None


def setUpModule():
    global DATA
    DATA = tempfile.mkdtemp(prefix="xclab_test_")
    make_sample_data.make_all(DATA)


def p(name):
    return os.path.join(DATA, name)


class TestUnits(unittest.TestCase):
    def test_base_dimensions(self):
        u = parse_units("kg m s^-2")
        self.assertEqual(u.dims, {"kg": 1.0, "m": 1.0, "s": -2.0})

    def test_derived_equivalence(self):
        self.assertTrue(parse_units("N").is_consistent(parse_units("kg m / s^2")))
        self.assertTrue(parse_units("Pa").is_consistent(parse_units("N/m^2")))
        self.assertTrue(parse_units("(m/s)^-1").is_consistent(parse_units("s/m")))
        self.assertTrue(parse_units("J/m^3").is_consistent(parse_units("Pa")))

    def test_prefixes_and_conversions(self):
        self.assertAlmostEqual(parse_units("in").conversion_to(parse_units("m")), 0.0254)
        self.assertAlmostEqual(parse_units("atm").conversion_to(parse_units("Pa")), 101325.0)
        # "ms" is a millisecond, not meter-second (SI: space separates products)
        self.assertTrue(parse_units("ms").is_consistent(parse_units("s")))
        self.assertFalse(parse_units("ms").is_consistent(parse_units("m s")))
        self.assertAlmostEqual(parse_units("kPa").conversion_to(parse_units("Pa")), 1000.0)

    def test_coefficient_and_dimensionless(self):
        self.assertAlmostEqual(parse_units("2 N").factor, 2.0)
        self.assertTrue(parse_units("").is_dimensionless)

    def test_inconsistency_raises(self):
        with self.assertRaises(UnitsInconsistencyError):
            parse_units("N").conversion_to(parse_units("m"))

    def test_length_unit_enum(self):
        self.assertEqual(len(LENGTH_UNIT_NAMES), 8)
        for i, name in enumerate(LENGTH_UNIT_NAMES):
            self.assertAlmostEqual(
                parse_units(name).conversion_to(parse_units("m")), LENGTH_UNIT_METERS[i])


class TestMesh(unittest.TestCase):
    def setUp(self):
        self.tet = load_topology(p("cube_tet.xcg"), length_units=0)  # mm
        self.hex = load_topology(p("cube_hex.xcg"))                  # SI default

    def test_tet_geometry(self):
        m = self.tet
        self.assertEqual(m.n_nodes, 8)
        self.assertEqual(m.n_cells, 6)
        self.assertAlmostEqual(m.volume_si(), 1.0)  # [m^3]
        lo, hi = m.bounds_si
        np.testing.assert_allclose(lo, [0, 0, 0], atol=1e-12)
        np.testing.assert_allclose(hi, [1, 1, 1], atol=1e-12)

    def test_hex_boundary(self):
        m = self.hex
        faces, areas = m.boundary_faces()
        self.assertEqual(len(faces), 6)
        self.assertAlmostEqual(sum(np.linalg.norm(a) for a in areas), 6.0)  # [m^2]
        self.assertAlmostEqual(m.volume_si(), 1.0)

    def test_edges(self):
        self.assertEqual(len(self.tet.edges()), 19)   # Euler: V-E+F-C=1 for 6 tets
        self.assertEqual(len(self.hex.edges()), 12)   # cube edges only


class TestAnalysis(unittest.TestCase):
    def setUp(self):
        self.tet = load_topology(p("cube_tet.xcg"), length_units=0)
        self.hex = load_topology(p("cube_hex.xcg"))
        self.T = load_field(p("linear_T.xco"), mesh=self.hex)
        self.rot = load_field(p("rotation_v.xco"), mesh=self.hex)

    def test_stats(self):
        s = field_stats(self.T)
        self.assertAlmostEqual(s["min"], 300.0)
        self.assertAlmostEqual(s["max"], 360.0)
        self.assertAlmostEqual(s["mean"], 330.0)

    def test_gradient_exact_linear(self):
        # WLS gradient is exact for fields linear in space, on both meshes
        for m in (self.tet, self.hex):
            G, under = nodal_gradient(m, self.T)
            self.assertEqual(under, 0)
            np.testing.assert_allclose(G[:, :3], [[10.0, 20.0, 30.0]] * 8, atol=1e-9)

    def test_divcurl_rotation(self):
        d = divergence(self.hex, self.rot)
        c = curl(self.hex, self.rot)
        np.testing.assert_allclose(d, 0.0, atol=1e-9)      # div (w x r) = 0
        np.testing.assert_allclose(c, [[0.0, 0.0, 10.0]] * 8, atol=1e-9)

    def test_flux_uniform_hex(self):
        v = load_field(p("uniform_v.xco"), mesh=self.hex)
        r = face_flux(self.hex, v)
        self.assertTrue(r.closed_surface)
        np.testing.assert_allclose(sorted(r.flux), [-3, -2, -1, 1, 2, 3], atol=1e-12)
        self.assertAlmostEqual(r.net_flux, 0.0, delta=1e-12)

    def test_gauss_linear_v(self):
        # v = (x,0,0): div v = 1, so net flux must equal the volume [m^3]
        v = load_field(p("linear_v.xco"), mesh=self.hex)
        r = face_flux(self.hex, v)
        self.assertAlmostEqual(r.net_flux, 1.0, delta=1e-12)

    def test_flux_tet_closure(self):
        # constant field through a closed tet boundary: net flux zero
        v = load_field(p("uniform_v.xco"), mesh=self.tet)
        r = face_flux(self.tet, v)
        self.assertTrue(r.closed_surface)
        self.assertAlmostEqual(r.net_flux, 0.0, delta=1e-9)

    def test_slice(self):
        s = slice_field(self.hex, self.T, [0.5, 0.5, 0.5], [1.0, 0.0, 0.0])
        self.assertEqual(s.values.shape[0], 4)  # the four x-parallel edges
        for pt, val in zip(s.points_si, s.values):
            self.assertAlmostEqual(val[0], 305.0 + 20 * pt[1] + 30 * pt[2], delta=1e-9)

    def test_roundtrip(self):
        G, _ = nodal_gradient(self.hex, self.T)
        f = Field()
        f.name = "Test|Grad"
        f.components = 3
        f.units = parse_units("K/m")
        f.values = G.reshape(8, 3)
        path = p("grad.xco")
        with open(path, "wb") as fh:
            fh.write(f.to_message().SerializeToString())
        g = load_field(path, mesh=self.hex)
        self.assertEqual(g.layout, "interleaved")
        np.testing.assert_allclose(g.values, f.values, atol=1e-15)

    def test_node_count_mismatch(self):
        import vector_pb2
        msg = vector_pb2.Vector64()
        msg.components = 1
        msg.values.extend([0.0] * 4)  # 4 nodes != mesh's 8
        path = p("short.xco")
        with open(path, "wb") as fh:
            fh.write(msg.SerializeToString())
        with self.assertRaises(FieldError):
            load_field(path, mesh=self.hex)


if __name__ == "__main__":
    unittest.main()
