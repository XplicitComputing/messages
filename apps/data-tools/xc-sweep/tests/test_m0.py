#!/usr/bin/env python3
"""M0 hermetic suite — spec §10: analytic truth and byte-exactness, not plausibility.

Demo4a-dependent tests skip cleanly when the tree is absent (hermetic core always runs).
Run:  bash tests/run_tests.sh   (or)   python3 tests/test_m0.py -v
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from sweep import config, identity, xcsedit as X          # noqa: E402
from sweep.codes import aggregate_exit, finding, INFO, WARN, ERROR   # noqa: E402

DEMO4A = Path(os.environ.get("XC_SWEEP_DEMO4A", ROOT.parent / "Demo4a" / "Demo4a"))


class TestCodecConformance(unittest.TestCase):
    """§5 rules verified against xc-converge/converge/config.py semantics."""

    def test_type_inference_table(self):
        self.assertEqual(config.infer("true"), ("bool", True))
        self.assertEqual(config.infer("FALSE"), ("bool", False))
        self.assertEqual(config.infer("42"), ("int", 42))
        self.assertEqual(config.infer("-7"), ("int", -7))
        self.assertEqual(config.infer("3.14"), ("double", 3.14))
        self.assertEqual(config.infer("1e-3"), ("double", 0.001))
        self.assertEqual(config.infer("hello world"), ("string", "hello world"))

    def test_keys_allow_dots_dashes_slashes(self):
        p = config.parse_cfg("param.KinematicViscosity.min=1e-5\na-b/c=true\n")
        self.assertEqual(p["param.KinematicViscosity.min"], 1e-05)     # double, exact literal
        self.assertIs(p["a-b/c"], True)

    def test_section_headers_are_skipped(self):
        p = config.parse_cfg("[study]\nname=demo\n")
        self.assertEqual(p, {"name": "demo"})                          # no sections — dotted keys are the mechanism

    def test_comments_and_quoting(self):
        p = config.parse_cfg(
            "# whole line\n; also whole\n"
            "k1 = 5   # inline stripped\n"
            'k2 = "keeps # and ; inside"\n'
            "path.value = C:/data/a#b;c.xcg\n"                        # no whitespace before '#' -> NOT a comment
            "k3 = value   ; stripped when whitespace-preceded\n"
        )
        self.assertEqual(p["k1"], 5)
        self.assertEqual(p["k2"], "keeps # and ; inside")             # quoted: preserved whole
        self.assertEqual(p["path.value"], "C:/data/a#b;c.xcg")        # paths may contain # and ; (§5 rule)
        self.assertEqual(p["k3"], "value")

    def test_double_round_trip_is_exact(self):
        x = 0.1 + 0.2                                                  # 0.30000000000000004 — the classic
        text = config.format_cfg({"x": x})
        self.assertEqual(config.parse_cfg(text)["x"], x)               # repr() fidelity — why JSONL storage died (D3)

    def test_parse_format_idempotent(self):
        p = {"a": 1, "b": True, "c": 2.5, "d": "s"}
        self.assertEqual(config.parse_cfg(config.format_cfg(p)), p)


class TestCodes(unittest.TestCase):
    def test_exit_aggregation(self):
        self.assertEqual(aggregate_exit([]), 0)
        self.assertEqual(aggregate_exit([finding("S302")]), 0)          # INFO demotion keeps exit 0 (§6, Demo4a rule)
        self.assertEqual(aggregate_exit([finding("S101")]), 3)
        self.assertEqual(aggregate_exit([finding("S101"), finding("S102")]), 1)

    def test_every_code_has_severity_and_meaning(self):
        for code, (sev, meaning) in __import__("sweep.codes", fromlist=["CODES"]).CODES.items():
            self.assertIn(sev, (INFO, WARN, ERROR))
            self.assertTrue(meaning)


class TestIdentity(unittest.TestCase):
    def test_study_id_deterministic_and_order_free(self):
        a = identity.study_id(b"cfg", b"base", ["d2", "d1", "d3"])
        b = identity.study_id(b"cfg", b"base", ["d1", "d3", "d2"])      # geometry order must not matter
        self.assertEqual(a, b)
        self.assertNotEqual(a, identity.study_id(b"cfg!", b"base", ["d1"]))

    def test_verify_catches_single_flipped_byte(self):
        with tempfile.TemporaryDirectory() as td:
            study = Path(td) / "s"
            (study / "_study_data").mkdir(parents=True)
            base_dir = Path(td) / "proj"; base_dir.mkdir()
            baseline = base_dir / "b.xcs"; baseline.write_bytes(b"\x0a\x04test")
            geom = base_dir / "g.xcg"; geom.write_bytes(b"geometry-bytes")
            (study / "study.cfg").write_text(f"study.base={os.path.relpath(baseline, study)}\n")
            ident = {"digest.baseline": identity.sha256_file(baseline),
                     "digest.geometry.0": identity.sha256_file(geom)}
            config.save_cfg(study / "_study_data" / "identity.cfg", ident)

            self.assertEqual(identity.verify(study, ident), [])          # clean tree verifies
            data = bytearray(geom.read_bytes()); data[3] ^= 0xFF         # one flipped byte — E605 philosophy
            geom.write_bytes(bytes(data))
            found = identity.verify(study, ident)
            self.assertEqual([f.code for f in found], ["S601"])


@unittest.skipUnless(DEMO4A.exists(), "Demo4a fixture tree not present")
class TestWireLayer(unittest.TestCase):
    """Establish the known: byte-exactness against 21 production files before any edit."""

    @classmethod
    def setUpClass(cls):
        cls.files = sorted(DEMO4A.glob("**/*.xcs"))
        assert len(cls.files) >= 20, f"expected the full Demo4a fixture set, found {len(cls.files)}"

    def test_noop_round_trip_byte_exact(self):
        for p in self.files:                                             # §0 gate: no edits => identical bytes
            buf = p.read_bytes()
            self.assertEqual(X.edit_system(buf), buf, msg=str(p))

    def test_leaf_invariants(self):
        leaf = DEMO4A / "demo4/Actuator/nano_valve_plunger_1_stl/nano_valve_plunger_1_stl.xcs"
        s = X.summarize(leaf.read_bytes())
        self.assertEqual(s["meta"]["name"], "nano_valve_plunger_1_stl")
        self.assertEqual(s["meta"]["series"], "_system_data")            # series = data-directory name, not ensemble (spec §0)
        self.assertEqual(s["meta"]["lengthUnits"], 2)                    # mm declared...
        self.assertNotIn("geometricLengthUnits", s["meta"])              # ...while geometric defaults to m — the legacy mismatch (§6)
        self.assertIn("nano_valve_plunger_1.xcg", s["referencedFiles"])

    def test_full_edit_probe(self):
        leaf = DEMO4A / "demo4/Actuator/nano_valve_plunger_1_stl/nano_valve_plunger_1_stl.xcs"
        buf = leaf.read_bytes()
        before = X.summarize(buf)
        nu_new = 1.6e-05                                                 # m²/s — kinematic viscosity, SI
        edited = X.edit_system(
            buf, name="s00001_r00003", directory="_studies/t/runs/s00001_r00003/", drop_session=True,
            ref_rewrites={"nano_valve_plunger_1.xcg": "../../../../demo4/Actuator/nano_valve_plunger_1_stl/nano_valve_plunger_1.xcg"},
            const_overrides={"KinematicViscosity": [nu_new]},
        )
        after = X.summarize(edited)                                      # must re-parse cleanly
        self.assertEqual(after["meta"]["name"], "s00001_r00003")
        self.assertNotIn("uid", after["meta"])                           # session fields removed (§4.5 step 2)
        self.assertNotIn("parent", after["meta"])
        visc = next(e for e in after["physicalConstants"]["data"] if e["name"] == "KinematicViscosity")
        self.assertEqual(visc["values"][0], nu_new)                      # exact IEEE-754 round-trip
        self.assertEqual(visc["units"], "m^2/s")                         # units string untouched — recorded, not rewritten
        others_b = {e["name"]: e for e in before["physicalConstants"]["data"]}
        others_a = {e["name"]: e for e in after["physicalConstants"]["data"]}
        self.assertTrue(all(others_b[k]["values"] == others_a[k]["values"] for k in others_b if k != "KinematicViscosity"))

    def test_component_count_guard(self):
        leaf = DEMO4A / "demo4/Actuator/nano_valve_plunger_1_stl/nano_valve_plunger_1_stl.xcs"
        with self.assertRaises(X.WireError):                             # refusing to resize a packed payload is the rule
            X.edit_system(leaf.read_bytes(), const_overrides={"KinematicViscosity": [1e-5, 2e-5]})

    def test_mirror_deterministic_and_float_exact(self):
        leaf = DEMO4A / "demo4/Actuator/nano_valve_plunger_1_stl/nano_valve_plunger_1_stl.xcs"
        s = X.summarize(leaf.read_bytes())
        m1, m2 = X.mirror_json(s), X.mirror_json(X.summarize(leaf.read_bytes()))
        self.assertEqual(m1, m2)                                         # Q8: deterministic mirror bytes
        vals = {e["name"]: e["values"] for e in json.loads(m1)["physicalConstants"]["data"]}
        self.assertEqual(vals["MolarMass"][0], 0.02897)                  # mol/kg — exact through JSON repr


class TestCliSmoke(unittest.TestCase):
    def test_new_writes_valid_cfg_and_rejects_missing_base(self):
        from sweep.cli import main
        with tempfile.TemporaryDirectory() as td:
            study = Path(td) / "demo-study"
            rc = main(["new", str(study), "--base", "nope.xcs"])
            self.assertEqual(rc, 1)                                      # S102 -> Error exit
            base = Path(td) / "b.xcs"; base.write_bytes(b"\x0a\x02hi")
            rc = main(["new", str(study), "--base", str(base)])
            self.assertEqual(rc, 0)
            p = config.load_cfg(study / "study.cfg")
            self.assertEqual(p["study.name"], "demo-study")
            self.assertEqual(p["sampling.method"], "morris")


if __name__ == "__main__":
    unittest.main(verbosity=2)
