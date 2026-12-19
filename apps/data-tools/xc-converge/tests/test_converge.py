#!/usr/bin/env python3
"""Hermetic tests for xc-converge: no server, no network, no external data.

Analytic fixtures carry the burden of proof -- a regular tetrahedron has an exact surface
area and characteristic length, manufactured solutions have exactly known orders, and the
three-level family integrates to 4/3 by hand.
"""
from __future__ import annotations

import math
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "bindings" / "python"))

import numpy as np                                                   # noqa: E402

from converge import config as cfg                                   # noqa: E402
from converge import propertykey as pk                               # noqa: E402
from converge import standards as std                                # noqa: E402
from converge import topology as topo                                # noqa: E402
from converge import units as U                                      # noqa: E402
from converge import validation as val                              # noqa: E402
from converge import vectorio                                        # noqa: E402
from converge.codes import Severity, exit_code                       # noqa: E402


class TestStandards(unittest.TestCase):
    def test_uniform_order_is_exact(self):
        h, r = 0.5, 2.0                                   # phi = 1 + h^2 => p = 2 exactly
        fc, fm, ff = 1 + h**2, 1 + (h/r)**2, 1 + (h/r**2)**2
        self.assertAlmostEqual(std.observed_order(ff, fm, fc, r), 2.0, places=12)

    def test_general_order_agrees_when_uniform(self):
        h, r = 0.5, 2.0
        fc, fm, ff = 1 + h**2, 1 + (h/r)**2, 1 + (h/r**2)**2
        self.assertAlmostEqual(std.observed_order_general(ff, fm, fc, r, r), 2.0, places=9)

    def test_general_order_handles_non_uniform(self):
        hc, hm, hf = 1.0, 0.5, 0.125                     # phi = h^3 => p = 3, ratios 2 and 4
        p = std.observed_order_general(hf**3, hm**3, hc**3, hc/hm, hm/hf)
        self.assertAlmostEqual(p, 3.0, places=6)

    def test_richardson_recovers_the_limit(self):
        h, r = 0.5, 2.0
        fc, fm, ff = 1 + h**2, 1 + (h/r)**2, 1 + (h/r**2)**2
        p = std.observed_order(ff, fm, fc, r)
        self.assertAlmostEqual(std.richardson_general(ff, fm, p, r), 1.0, places=12)

    def test_gci_bounds_the_true_error(self):
        h, r = 0.5, 2.0
        fc, fm, ff = 1 + h**2, 1 + (h/r)**2, 1 + (h/r**2)**2
        p = std.observed_order(ff, fm, fc, r)
        gci = std.gci(ff, fm, p, r, 1.25)                          # [%]
        self.assertGreaterEqual(gci, abs((ff - 1.0) / 1.0) * 100.0)

    def test_factor_of_safety_selection(self):
        s = std.STANDARDS["asme-vv20"]
        self.assertEqual((std.factor_of_safety(s, 2), std.factor_of_safety(s, 3)), (3.0, 1.25))

    def test_degenerate_sequences_report_nan(self):
        self.assertTrue(math.isnan(std.observed_order(1.0, 1.0, 1.0, 2.0)))
        self.assertTrue(math.isnan(std.observed_order_general(1.02, 1.0, 1.05, 2.0, 4.0)))

    def test_validation_band_combines_in_quadrature(self):
        self.assertAlmostEqual(std.validation_band(0.3, 0.4, 1.645), 1.645 * 0.5, places=12)


class TestUnits(unittest.TestCase):
    def test_si_first_enum_is_authoritative(self):
        self.assertEqual(U.LENGTH_UNITS[0], "m")            # zero is a real declaration
        self.assertEqual(U.LENGTH_UNITS[2], "mm")
        self.assertEqual(U.LENGTH_UNITS[8], "mi")           # schema now carries nine entries

    def test_override_wins(self):
        r = U.resolve(meta_length_units=0, override_symbol="ft")
        self.assertTrue(r.verified)
        self.assertAlmostEqual(r.to_metres, 3.048e-1)

    def test_scale_verification_detects_mixup(self):
        ratio = U.verify_scale(1.0, 19.0, 0.019)            # declared m, measured mm-scale
        self.assertAlmostEqual(ratio, 1e-3, places=9)


class TestPropertyKey(unittest.TestCase):
    def test_serialized_names_differ_from_cpp_symbols(self):
        self.assertIn("VonMisesStress", pk.REGISTRY)         # C++ symbol: MisesStress
        self.assertNotIn("MisesStress", pk.REGISTRY)
        self.assertIn("Distance", pk.REGISTRY)               # C++ symbol: SignedDistance

    def test_component_rule_follows_dim_exponent(self):
        self.assertEqual(pk.parse("Area|Normal").expected_components(3), 3)
        self.assertEqual(pk.parse("CauchyStress").expected_components(3), 9)
        self.assertEqual(pk.parse("Temperature").expected_components(3), 1)

    def test_area_normal_matches_production_file(self):
        k = pk.parse("Area|Normal")
        self.assertTrue(k.known)
        self.assertEqual(k.units_string(), "m^2")            # exactly what Data::write stored

    def test_modifier_composes_dimensions(self):
        self.assertEqual(pk.parse("Mass|Density").units_string(), "kg/m^3")

    def test_formatting_has_no_trailing_separator(self):
        self.assertEqual(pk.format_dimensions((0, 2, 0, 0, 0, 0, 0)), "m^2")
        self.assertEqual(pk.parse("Pressure").units_string(bracketed=True), "[kg/(m s^2)]")

    def test_units_strings_parse(self):
        for text, exps in (("m^2", (0, 2, 0, 0, 0, 0, 0)), ("[m^2]", (0, 2, 0, 0, 0, 0, 0)),
                           ("[(kg m)/(s^2 I)]", (1, 1, -2, -1, 0, 0, 0)),
                           ("[1/m^2]", (0, -2, 0, 0, 0, 0, 0))):
            self.assertEqual(pk.parse_units_string(text), exps, msg=text)

    def test_quirks_are_classified_not_fixed(self):
        self.assertIn("Curvature", pk.INTENTIONAL)           # nondimensionalized by design
        self.assertIn("Distribution", pk.NOTED)              # settled, no functional change
        for name in ("TurbulentFrequency", "TurbulentKineticEnergy",
                     "TurbulentKineticEnergyDissipation", "Topology"):
            self.assertIn(name, pk.CORRECTIONS)

    def test_unpatched_build_is_detected(self):
        from converge.cli import registry_findings

        class V:
            name, values, components, units, interleaved = "TurbulentKineticEnergy", [1.0], 1, \
                "kg^2/(m s^2)", False

        found = registry_findings(vectorio.decode(V())[0])
        self.assertEqual([f.code for f in found], ["U108"])
        self.assertIn("expected m^2/s^2", found[0].message)

        class Patched(V):
            units = "m^2/s^2"

        self.assertEqual(registry_findings(vectorio.decode(Patched())[0]), [])


class _Vec:
    def __init__(self, name, values, components, units="m^2", interleaved=False):
        self.name, self.values, self.components = name, values, components
        self.units, self.interleaved = units, interleaved


class TestVectorIO(unittest.TestCase):
    def test_writer_layout_is_interleaved_and_flag_reported(self):
        f, findings = vectorio.decode(_Vec("Area|Normal", [1., 2., 3., 4., 5., 6.], 3))
        self.assertEqual(f.layout, "interleaved")
        self.assertIn("Q304", {x.code for x in findings})

    def test_area_normal_direction_matches_topology(self):
        pts = np.array([[0., 0., 0.], [1., 0., 0.], [0., 1., 0.]])          # one triangle [mm]
        mesh = topo.Mesh(3, pts, np.array([[0, 1, 2]]), np.empty((0, 0), np.int64), 3)
        ref = topo.nodal_area_normals(mesh)                                  # [mm^2] vectors
        f, _ = vectorio.decode(_Vec("Area|Normal", ref.ravel().tolist(), 3))
        cos = float((f.values * ref).sum(1)[0] / (np.linalg.norm(f.values[0]) * np.linalg.norm(ref[0])))
        self.assertAlmostEqual(cos, 1.0, places=9)

    def test_reduction_tracks_dimensions(self):
        f, _ = vectorio.decode(_Vec("Temperature", [300., 400.], 1, units="K"))
        r = vectorio.reduce(f, np.array([1.0, 3.0]), domain="surface")
        self.assertAlmostEqual(r["sum"], 1500.0)


class TestTopology(unittest.TestCase):
    EDGE = 2.0                                       # [mm]

    def _mesh(self):
        s = self.EDGE / (2.0 * math.sqrt(2.0))
        pts = np.array([[1, 1, 1], [1, -1, -1], [-1, 1, -1], [-1, -1, 1]], float) * s
        tris = np.array([[0, 1, 2], [0, 3, 1], [0, 2, 3], [1, 3, 2]])
        return topo.Mesh(3, pts, tris, np.empty((0, 0), np.int64), len(pts))

    def test_surface_area_is_exact(self):
        expected = 4.0 * (math.sqrt(3.0) / 4.0) * self.EDGE ** 2      # [mm^2]
        self.assertAlmostEqual(topo.surface_area(self._mesh()), expected, places=9)

    def test_characteristic_length_is_exact_for_equilateral_faces(self):
        h, source = topo.characteristic_length(self._mesh())
        self.assertAlmostEqual(h, self.EDGE, places=9)
        self.assertIn("equilateral", source)

    def test_open_surface_does_not_trigger_euler(self):
        """A flat square is not a closed manifold; chi != 2 is legitimate there."""
        pts = np.array([[0., 0., 0.], [1., 0., 0.], [1., 1., 0.], [0., 1., 0.]])
        tris = np.array([[0, 1, 2], [0, 2, 3]])
        mesh = topo.Mesh(3, pts, tris, np.empty((0, 0), np.int64), 4)
        self.assertFalse(topo.is_closed(mesh))
        codes = {f.code for f in topo.audit_topology(None, mesh, "plate")}
        self.assertNotIn("T203", codes)


class TestConfig(unittest.TestCase):
    def test_cfg_round_trip_preserves_types(self):
        params = {"iterations": 100, "tolerance": 1e-6, "adaptive": True, "qoi": "Temperature"}
        self.assertEqual(cfg.parse_cfg(cfg.format_cfg(params)), params)

    def test_variables_round_trip_keeps_type_arrays_apart(self):
        params = {"n": 3, "x": 0.5, "flag": False, "name": "runA"}
        v = cfg.to_variables(params)
        self.assertEqual(list(v.int_names), ["n"])
        self.assertEqual(list(v.double_names), ["x"])
        self.assertEqual(list(v.bool_names), ["flag"])
        self.assertEqual(list(v.string_names), ["name"])
        self.assertEqual(cfg.from_variables(v), params)

    def test_comments_and_blanks_are_ignored(self):
        self.assertEqual(cfg.parse_cfg("# header\n\nqoi = Temperature ; trailing\n"),
                         {"qoi": "Temperature"})


class TestValidation(unittest.TestCase):
    def setUp(self):
        import vector_pb2
        self.tmp = tempfile.TemporaryDirectory()
        self.ref = Path(self.tmp.name) / "Temperature.xco"
        v = vector_pb2.Vector64()
        v.name, v.components, v.units = "Temperature", 1, "K"
        v.values.extend([300.0])
        self.ref.write_bytes(v.SerializeToString())

    def tearDown(self):
        self.tmp.cleanup()

    def test_without_uncertainty_is_indicative(self):
        r = val.validate("Temperature", 300.4, self.ref)
        self.assertIn("V502", {f.code for f in r.findings})
        self.assertAlmostEqual(r.error, 0.4)
        self.assertEqual(r.exit_code, 3)

    def test_pass_within_band(self):
        params = {"Temperature.uncertainty": 1.0}
        r = val.validate("Temperature", 300.4, self.ref, params=params, u_num_percent=0.02)
        self.assertIn("V504", {f.code for f in r.findings})
        self.assertEqual(r.exit_code, 0)

    def test_fail_outside_band(self):
        params = {"Temperature.uncertainty": 0.01}
        r = val.validate("Temperature", 300.4, self.ref, params=params, u_num_percent=0.02)
        self.assertIn("V503", {f.code for f in r.findings})

    def test_dimension_mismatch_is_reported(self):
        import vector_pb2
        bad = Path(self.tmp.name) / "Pressure.xco"
        v = vector_pb2.Vector64(); v.name, v.components, v.units = "Pressure", 1, "kg/(m s^2)"
        v.values.extend([101325.0]); bad.write_bytes(v.SerializeToString())
        r = val.validate("Temperature", 300.0, bad)
        self.assertIn("U104", {f.code for f in r.findings})


class TestStudyEndToEnd(unittest.TestCase):
    """Three synthetic levels whose integral is exactly 4/3."""

    @classmethod
    def setUpClass(cls):
        from tests.make_family import build_family, exact_integral
        cls.tmp = tempfile.TemporaryDirectory()
        cls.paths = build_family(Path(cls.tmp.name))
        cls.exact = exact_integral()
        from converge import convergence as conv
        cls.levels = [conv.load_level(p, "Temperature", "surface") for p in cls.paths]
        cls.study = conv.analyse(cls.levels, ("asme-vv20",), qoi_key="Temperature", domain="surface")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_observed_order_is_second(self):
        self.assertAlmostEqual(self.study.order, 2.0, delta=0.05)

    def test_ratios_are_uniform_and_two(self):
        self.assertTrue(self.study.uniform)
        self.assertAlmostEqual(self.study.ratios[0], 2.0, places=6)

    def test_extrapolation_beats_every_level(self):
        errors = [abs(lv.qoi - self.exact) for lv in self.levels]
        self.assertLess(abs(self.study.extrapolated - self.exact), min(errors))

    def test_gci_is_finite_and_conservative(self):
        gci = self.study.gci["asme-vv20"]
        fine_err_pct = abs(self.levels[-1].qoi - self.exact) / self.exact * 100.0
        self.assertTrue(math.isfinite(gci))
        self.assertGreaterEqual(gci, fine_err_pct)

    def test_asymptotic_range_confirmed_and_clean_exit(self):
        self.assertAlmostEqual(self.study.asymptotic, 1.0, delta=0.05)
        codes = {f.code for f in self.study.findings}
        self.assertFalse(codes & {"C402", "C403", "C404"})

    def test_too_few_levels_is_reported_not_guessed(self):
        from converge import convergence as conv
        study = conv.analyse(self.levels[:2], ("asme-vv20",), qoi_key="Temperature")
        self.assertIn("C401", {f.code for f in study.findings})
        self.assertEqual(study.exit_code, 3)

    def test_missing_quantity_is_an_error(self):
        from converge import convergence as conv
        levels = [conv.load_level(p, "NoSuchProperty", "surface") for p in self.paths]
        study = conv.analyse(levels, ("asme-vv20",), qoi_key="NoSuchProperty")
        self.assertIn("C406", {f.code for lv in levels for f in lv.findings})
        self.assertEqual(study.exit_code, 1)


class TestEvidence(unittest.TestCase):
    """Records live inside the XC tree, are content-addressed, and prove tampering."""

    @classmethod
    def setUpClass(cls):
        from tests.make_family import build_family
        from converge import convergence as conv, evidence as ev
        cls.tmp = tempfile.TemporaryDirectory()
        cls.paths = build_family(Path(cls.tmp.name))
        cls.levels = [conv.load_level(p, "Temperature", "surface") for p in cls.paths]
        cls.study = conv.analyse(cls.levels, ("asme-vv20",), qoi_key="Temperature",
                                 domain="surface")
        cls.payload = [{"label": lv.label, "path": str(lv.path), "h": lv.h,
                        "h_source": lv.h_source, "length_unit": lv.length_unit,
                        "qoi": lv.qoi, "units": lv.qoi_units} for lv in cls.levels]
        cls.ev = ev
        cls.record = ev.write_study(cls.study, cls.payload, "Temperature", "surface")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_shared_record_sits_at_the_common_parent(self):
        self.assertEqual(self.record.root, Path(self.tmp.name))
        for kind in ("json", "csv", "markdown"):
            self.assertTrue(self.record.paths[kind].is_file(), kind)
        self.assertIn("_converge_data", str(self.record.paths["json"]))

    def test_each_level_carries_its_own_small_record(self):
        for path in self.paths:
            qoi_json = path / "_converge_data" / self.record.study_id / "qoi.json"
            self.assertTrue(qoi_json.is_file(), str(qoi_json))

    def test_clean_tree_verifies(self):
        findings = self.ev.verify(self.record.paths["json"])
        self.assertEqual([f.code for f in findings], ["E606"])
        self.assertEqual(exit_code(findings), 0)

    def test_tampering_with_an_input_is_an_error(self):
        target = next(p for p in self.paths[0].glob("*.xcg"))
        original = target.read_bytes()
        try:
            corrupted = bytearray(original); corrupted[-1] ^= 0x01
            target.write_bytes(bytes(corrupted))
            findings = self.ev.verify(self.record.paths["json"])
            self.assertIn("E605", {f.code for f in findings})
            self.assertEqual(exit_code(findings), 1)
        finally:
            target.write_bytes(original)

    def test_writing_evidence_never_touches_xc_inputs(self):
        inputs = [p for p in sorted(Path(self.tmp.name).rglob("*"))
                  if p.suffix in (".xcs", ".xcg", ".xco")]
        before = {p: self.ev.sha256(p) for p in inputs}
        again = self.ev.write_study(self.study, self.payload, "Temperature", "surface")
        after = {p: self.ev.sha256(p) for p in inputs}
        self.assertEqual(before, after)
        self.assertEqual(again.study_id, self.record.study_id)   # content-addressed

    def test_identity_follows_the_question(self):
        other = self.ev.study_id(self.payload, "Pressure", "surface")
        self.assertNotEqual(other, self.record.study_id)


if __name__ == "__main__":
    unittest.main(verbosity=2)


class TestAnnotation(unittest.TestCase):
    """Findings travel back into XC files; the hash chain must stay attributable."""

    @classmethod
    def setUpClass(cls):
        from tests.make_family import build_family
        cls.tmp = tempfile.TemporaryDirectory()
        cls.paths = build_family(Path(cls.tmp.name))
        cls.field = cls.paths[-1] / "_geometry_data" / "0" / "Temperature.xco"
        cls.system = cls.paths[-1] / f"{cls.paths[-1].name}.xcs"

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_round_trip_is_byte_exact_before_annotation(self):
        """Serialization must not churn hashes; only our content may change them."""
        import concept_pb2, vector_pb2
        for path, msg_type in ((self.system, concept_pb2.System), (self.field, vector_pb2.Vector64)):
            raw = path.read_bytes()
            m = msg_type(); m.ParseFromString(raw)
            self.assertEqual(m.SerializeToString(), raw, str(path))

    def test_annotation_is_idempotent(self):
        from converge import annotate as ann
        first = ann.annotate_vector(self.field, ["value = 1.0"])
        before = first.after
        second = ann.annotate_vector(self.field, ["value = 1.0"])
        self.assertEqual(second.before, before)
        self.assertFalse(second.changed, "re-annotating identical findings must not move the hash")

    def test_other_applications_text_survives(self):
        from converge import annotate as ann
        import vector_pb2
        v = vector_pb2.Vector64(); v.ParseFromString(self.field.read_bytes())
        v.comment = "[other-app] keep me"
        self.field.write_bytes(v.SerializeToString())

        ann.annotate_vector(self.field, ["value = 2.0"])
        after = vector_pb2.Vector64()
        after.ParseFromString(self.field.read_bytes())
        self.assertIn("[other-app] keep me", after.comment)
        self.assertIn("[xc-converge]", after.comment)

    def test_our_note_is_last_because_that_is_what_xcompute_reads(self):
        from converge import annotate as ann
        import concept_pb2
        system = concept_pb2.System(); system.ParseFromString(self.system.read_bytes())
        del system.notes[:]
        system.notes.extend(["[other-app] first", "[xc-converge] stale note"])
        self.system.write_bytes(system.SerializeToString())

        ann.annotate_system(self.system, ["verdict: p = 2"])
        result = concept_pb2.System(); result.ParseFromString(self.system.read_bytes())
        self.assertEqual(result.notes[-1].splitlines()[0], "[xc-converge] verdict: p = 2")
        self.assertIn("[other-app] first", result.notes)          # preserved, still first
        self.assertNotIn("stale note", "\n".join(result.notes))   # ours replaced, not stacked

    def test_findings_render_one_line_each(self):
        from converge import annotate as ann
        from converge.codes import Finding, Severity
        lines = ann.finding_lines([Finding("C403", Severity.WARNING, "not asymptotic")])
        self.assertEqual(lines, ["C403 warning: not asymptotic"])
