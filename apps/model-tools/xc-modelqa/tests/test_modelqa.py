#!/usr/bin/env python3
"""
test_modelqa.py -- xc-modelqa unit tests (python unittest, no external deps).

Run directly:  python3 tests/test_modelqa.py -v
"""
import math
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(APP, "bindings", "python"))
sys.path.insert(0, APP)

import concept_pb2  # noqa: E402
import spatial_pb2  # noqa: E402

from xcmq import (  # noqa: E402
    Unit,
    UnitsError,
    build_view,
    length_unit_name,
    load_system,
    make_report,
    meters_per_length_unit,
    parse_units,
    run_audit,
)
from xcmq.audit import SEV_ERROR, SEV_INFO, SEV_WARNING  # noqa: E402
from xcmq.demo import EXPECTED_BROKEN, make_broken_system, make_clean_system  # noqa: E402


# --------------------------------------------------------------------------- #
#  units                                                                       #
# --------------------------------------------------------------------------- #

class TestUnits(unittest.TestCase):
    def test_base_parsing(self):
        self.assertEqual(parse_units("K").dims, {"K": 1.0})
        self.assertEqual(parse_units("kg m / s^2").dims, {"kg": 1.0, "m": 1.0, "s": -2.0})

    def test_equivalent_spellings(self):
        self.assertTrue(parse_units("N/m^2").is_consistent(parse_units("Pa")))
        self.assertFalse(parse_units("K").is_consistent(parse_units("N")))

    def test_conversion_factors(self):
        self.assertAlmostEqual(parse_units("atm").conversion_to(parse_units("Pa")), 101325.0)
        self.assertAlmostEqual(parse_units("mm").conversion_to(parse_units("m")), 1e-3)
        self.assertAlmostEqual(parse_units("ft").conversion_to(parse_units("m")), 0.3048)

    def test_si_prefix_conventions(self):
        # "ms" is millisecond; meter-second requires a space
        self.assertEqual(parse_units("ms").dims, {"s": 1.0})
        self.assertAlmostEqual(parse_units("ms").factor, 1e-3)
        u = parse_units("m s")
        self.assertEqual(u.dims, {"m": 1.0, "s": 1.0})
        # "kg" is the kilogram, not kilo-gram-of-nothing
        self.assertEqual(parse_units("kg").dims, {"kg": 1.0})

    def test_compound_and_fractional(self):
        u = parse_units("(m/s)^2")
        self.assertEqual(u.dims, {"m": 2.0, "s": -2.0})
        self.assertEqual(parse_units("m^0.5").dims, {"m": 0.5})

    def test_dimensionless(self):
        # note: the grammar rejects a bare '-' (fieldlab-compatible); the empty
        # string is the canonical 'no units' annotation in XC-Messages.
        for s in ("", None, "1", "rad"):
            self.assertTrue(parse_units(s).is_dimensionless, s)
        with self.assertRaises(UnitsError):
            parse_units("-")

    def test_errors(self):
        for s in ("xyz", "N + 1", "m s^", "(m/s", "k"):
            with self.assertRaises(UnitsError, msg=s):
                parse_units(s)

    def test_length_unit_enum(self):
        self.assertEqual(length_unit_name(0), "mm")
        self.assertEqual(length_unit_name(4), "in")
        self.assertAlmostEqual(meters_per_length_unit(2), 1.0)
        self.assertAlmostEqual(meters_per_length_unit(7), 1609.344)
        with self.assertRaises(UnitsError):
            meters_per_length_unit(8)


# --------------------------------------------------------------------------- #
#  audit: clean system                                                         #
# --------------------------------------------------------------------------- #

class TestCleanSystem(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.view = build_view(make_clean_system())
        cls.res = run_audit(cls.view)

    def test_zero_findings(self):
        self.assertEqual(self.res.findings, [])

    def test_status_complete(self):
        self.assertEqual(self.res.status_code, 21)

    def test_census(self):
        v = self.view
        self.assertEqual(len(v.scripts), 2)
        self.assertEqual(len(v.models), 1)
        self.assertEqual(v.n_commands, 3)
        self.assertEqual(v.n_couplings, 1)
        self.assertEqual(len(v.vectors), 4)          # T, T_adv, alpha, rho
        self.assertEqual(sum(1 for x in v.vectors if x.units.strip()), 4)
        self.assertEqual(v.length_units_enum, 2)
        self.assertEqual(v.length_units_source, "meta.length_units")

    def test_function_registry(self):
        self.assertEqual(set(self.view.function_names), {"advect", "diffuse", "fix_T"})


# --------------------------------------------------------------------------- #
#  audit: broken system                                                        #
# --------------------------------------------------------------------------- #

class TestBrokenSystem(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.res = run_audit(build_view(make_broken_system()))

    def test_exact_finding_counts(self):
        self.assertEqual(self.res.by_code(), EXPECTED_BROKEN)

    def test_status_error(self):
        self.assertEqual(self.res.status_code, 1)

    def test_severities(self):
        n_err = sum(1 for f in self.res.findings if f.severity == SEV_ERROR)
        n_warn = sum(1 for f in self.res.findings if f.severity == SEV_WARNING)
        n_info = sum(1 for f in self.res.findings if f.severity == SEV_INFO)
        self.assertEqual((n_err, n_warn, n_info), (11, 7, 2))

    def test_wire_roundtrip(self):
        blob = make_broken_system().SerializeToString()
        again = concept_pb2.System()
        again.ParseFromString(blob)
        self.assertEqual(run_audit(build_view(again)).by_code(), self.res.by_code())


# --------------------------------------------------------------------------- #
#  audit: individual defects                                                   #
# --------------------------------------------------------------------------- #

def _minimal_system() -> concept_pb2.System:
    s = concept_pb2.System()
    s.meta.name = "min"
    sc = s.script.add()
    sc.name = "s"
    return s


class TestIndividualDefects(unittest.TestCase):
    def codes(self, sys) -> dict:
        return run_audit(build_view(sys)).by_code()

    def test_m101_parallel_arrays(self):
        s = _minimal_system()
        s.script[0].variables.double_names.append("a")
        # no value for 'a'
        self.assertEqual(self.codes(s).get("M101"), 1)

    def test_m205_coupling_unknown_system(self):
        s = _minimal_system()
        cp = s.couplings.add()
        cp.source_system = "min"
        cp.target_system = "nowhere"
        cp.enabled = True
        self.assertEqual(self.codes(s).get("M205"), 1)

    def test_m302_dimension_collision(self):
        s = _minimal_system()
        a = s.physical_constants.data.add()
        a.name, a.units = "T", "K"
        a.values.append(1.0)
        b = s.physical_constants.data.add()
        b.name, b.units = "T", "N"
        b.values.append(1.0)
        self.assertEqual(self.codes(s).get("M302"), 1)

    def test_m304_length_mismatch(self):
        s = _minimal_system()
        s.meta.length_units = 2  # m
        geo = spatial_pb2.Topology()
        geo.grid_control.length_units = 4  # in
        res = run_audit(build_view(s), geometry=geo)
        self.assertEqual(res.by_code().get("M304"), 1)

    def test_m304_assumed_si_path(self):
        s = _minimal_system()
        # meta.length_units left at 0 -> SI assumed
        geo = spatial_pb2.Topology()
        geo.grid_control.length_units = 4  # in
        res = run_audit(build_view(s), geometry=geo)
        self.assertEqual(res.by_code().get("M304"), 1)
        self.assertEqual(res.by_code().get("M305"), 1)

    def test_m304_consistent_geometry(self):
        s = _minimal_system()
        s.meta.length_units = 2
        geo = spatial_pb2.Topology()
        geo.grid_control.length_units = 2
        res = run_audit(build_view(s), geometry=geo)
        self.assertNotIn("M304", res.by_code())

    def test_m401_inf(self):
        s = _minimal_system()
        v = s.physical_constants.data.add()
        v.name, v.units = "x", "m"
        v.values.extend([1.0, float("inf")])
        self.assertEqual(self.codes(s).get("M401"), 1)

    def test_anonymous_vectors_do_not_collide(self):
        s = _minimal_system()
        a = s.physical_constants.data.add()
        a.name = ""; a.units = "K"; a.values.append(300.0)
        b = s.physical_constants.data.add()
        b.name = ""; b.units = "N"; b.values.append(10.0)
        res = run_audit(build_view(s))
        self.assertEqual(res.by_code().get("M302", 0), 0)

    def test_m501_negative_rho(self):
        s = _minimal_system()
        v = s.physical_constants.data.add()
        v.name, v.units = "rho", "kg/m^3"
        v.values.append(-2.0)
        self.assertEqual(self.codes(s).get("M501"), 1)

    def test_m501_positive_rho_clean(self):
        s = _minimal_system()
        v = s.physical_constants.data.add()
        v.name, v.units = "rho", "kg/m^3"
        v.values.append(2.0)
        self.assertNotIn("M501", self.codes(s))

    def test_m303_alias_info(self):
        s = _minimal_system()
        a = s.physical_constants.data.add()
        a.name, a.units = "p", "Pa"
        a.values.append(1.0)
        b = s.physical_constants.data.add()
        b.name, b.units = "p", "N/m^2"
        b.values.append(1.0)
        res = run_audit(build_view(s))
        self.assertEqual(res.by_code().get("M303"), 1)
        self.assertNotIn("M302", res.by_code())

    def test_length_unit_resolution_order(self):
        s = _minimal_system()
        v = build_view(s)
        self.assertIsNone(v.length_units_enum)
        self.assertEqual(v.length_units_source, "assumed-SI")
        s.meta.geometric_length_units = 4
        v = build_view(s)
        self.assertEqual(v.length_units_enum, 4)
        self.assertEqual(v.length_units_source, "meta.geometric_length_units")
        s.meta.length_units = 2
        v = build_view(s)
        self.assertEqual(v.length_units_enum, 2)  # meta wins over geometric
        self.assertEqual(v.length_units_source, "meta.length_units")


# --------------------------------------------------------------------------- #
#  file I/O + report                                                           #
# --------------------------------------------------------------------------- #

class TestFileIO(unittest.TestCase):
    def test_load_clean_from_file(self):
        path = os.path.join(APP, "data", "clean_system.xcs")
        if not os.path.isfile(path):
            self.skipTest("sample data not generated (run make_sample_data.py)")
        view = load_system(path)
        res = run_audit(view)
        self.assertEqual(res.findings, [])

    def test_report_structure(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "x.xcs")
            with open(p, "wb") as fout:
                fout.write(make_clean_system().SerializeToString())
            rep = make_report(21, [p], {"findings": []})
            self.assertEqual(rep["status"], {"code": 21, "name": "Complete"})
            self.assertEqual(len(rep["inputs"]), 1)
            self.assertEqual(len(rep["inputs"][0]["sha1"]), 40)

    def test_cli_exit_codes(self):
        data = os.path.join(APP, "data")
        if not os.path.isdir(data) or not os.listdir(data):
            self.skipTest("sample data not generated (run make_sample_data.py)")
        env = dict(os.environ)
        r = subprocess.run([sys.executable, os.path.join(APP, "xc-modelqa.py"),
                            "check", os.path.join(data, "clean_system.xcs")],
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = subprocess.run([sys.executable, os.path.join(APP, "xc-modelqa.py"),
                            "check", os.path.join(data, "broken_system.xcs")],
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)