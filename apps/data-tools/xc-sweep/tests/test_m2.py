#!/usr/bin/env python3
"""M2 hermetic suite — schema provenance, pb2 cross-validation, Script.variables override path.

The cross-validation gate is the keystone: official concept_pb2 must agree SEMANTICALLY with the
surgical TLV decoder on every production file AND reproduce them BYTE-EXACT through deterministic
serialization (established: 47/47 at M2).  Only then does the pb2-based override path inherit the
byte-preservation guarantee the constants path already had.
"""
from __future__ import annotations

import hashlib
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "bindings" / "python"))

try:
    import concept_pb2                      # noqa: F401
    HAVE_PB2 = True
except ImportError:
    HAVE_PB2 = False

from sweep import config as cfgmod          # noqa: E402
from sweep import materialize, xcsedit as X  # noqa: E402
from sweep.cli import main as cli_main      # noqa: E402

DEMO4A = Path(os.environ.get("XC_SWEEP_DEMO4A", ROOT.parent / "Demo4a" / "Demo4a"))

# Provenance record — git-blob identities of the vendored schema (GitHub contents API, this session).
SCHEMA_SHA = {
    "vector.proto":  ("30f51d794b36c8a8ab86d7f792bb17618f1a3738", 5803),
    "spatial.proto": ("418dd78001c6b7ad8f16bfac7de86d9b602dec4c", 4112),
    "meta.proto":    ("e9b898897be97b5a55a5af262c14f5f80901ee1a", 6632),
    "concept.proto": ("d7675720e4719c1750ce6058222b08e89db5f772", 9925),
    "LICENSE":       ("74abcecc32b6d30bc42314953a5e9201d8623010", 1619),
    "README.md":     ("031d77999fa17419afbf6b75d283518543dee129", 11252),
}


def git_blob_sha(content: bytes) -> str:
    h = hashlib.sha1()
    h.update(b"blob " + str(len(content)).encode() + b"\0")
    h.update(content)
    return h.hexdigest()


def make_scripted_system(name="scripted_baseline"):
    """Synthetic System carrying Script.variables in all four type buckets (pb2-built fixture)."""
    import concept_pb2 as C
    s = C.System()
    s.meta.name = name
    s.meta.series = "_system_data"
    sc = s.script.add()
    sc.name = "demo_solver"
    v = sc.variables
    v.double_names.append("inlet_velocity"); v.double_values.append(1.0)     # m/s
    v.int_names.append("iterations");        v.int_values.append(100)
    v.bool_names.append("adaptive");         v.bool_values.append(True)
    v.string_names.append("solver_name");    v.string_values.append("simplefoam")
    return s.SerializeToString(deterministic=True)


SCRIPTED_STUDY_CFG = """\
study.name=t2
study.base=../../baseline.xcs
qoi.keys=TQoI
override.target=script.variables
param.inlet_velocity.min=0.5      # m/s
param.inlet_velocity.max=2.0
sampling.trajectories=3
"""


@unittest.skipUnless(HAVE_PB2, "protobuf bindings not built — run bindings/build.py")
class TestSchemaVendoring(unittest.TestCase):
    def test_all_six_files_present_and_sha_verified(self):
        schema = ROOT / "schema"
        for name, (sha, size) in SCHEMA_SHA.items():
            p = schema / name
            self.assertTrue(p.exists(), f"missing {name}")
            content = p.read_bytes()
            self.assertEqual(git_blob_sha(content), sha, f"{name}: git-blob identity drifted")
            self.assertEqual(len(content), size)

    def test_license_markers_intact(self):
        schema = ROOT / "schema"
        lic = (schema / "LICENSE").read_text()
        self.assertIn("SPDX-License-Identifier: BSD-3-Clause", lic)
        self.assertIn("Xplicit Computing", lic)
        for proto in ("vector.proto", "spatial.proto", "meta.proto", "concept.proto"):
            head = (schema / proto).read_bytes()[:500].decode()
            self.assertIn("Do Not Remove this Comment", head, f"{proto} header damaged")
        rdm = (schema / "README.md").read_text(encoding="utf-8")
        self.assertIn("must remain alongside any provided *.proto definitions", rdm)


@unittest.skipUnless(HAVE_PB2 and DEMO4A.exists(), "bindings + Demo4a fixture required")
class TestCrossValidationGate(unittest.TestCase):
    """Official pb2 vs surgical TLV decoder — semantic agreement AND byte-exact round-trip."""

    def test_every_production_xcs(self):
        import concept_pb2
        files = sorted(DEMO4A.glob("**/*.xcs"))          # Path.glob includes hidden snapshots + _studies variants
        self.assertGreaterEqual(len(files), 40, "expected the full Demo4a fixture set")
        n_exact = 0
        for p in files:
            buf = p.read_bytes()
            pb = concept_pb2.System()
            pb.ParseFromString(buf)                       # must not raise on any production file

            mine = X.summarize(buf)
            self.assertEqual(mine.get("meta", {}).get("name", ""), pb.meta.name, msg=str(p))
            self.assertEqual(mine.get("meta", {}).get("series", ""), pb.meta.series, msg=str(p))
            self.assertEqual(mine.get("referencedFiles", []), list(pb.referenced_files), msg=str(p))

            consts_mine = mine.get("physicalConstants", {}).get("data", [])
            consts_pb = [{"name": d.name, "units": d.units, "values": list(d.values)} for d in pb.physical_constants.data]
            self.assertEqual(
                [(c.get("name"), c.get("units"), list(c.get("values", []))) for c in consts_mine],
                [(c["name"], c["units"], c["values"]) for c in consts_pb], msg=str(p))

            lu = mine.get("meta", {}).get("lengthUnits")
            if lu is not None:
                self.assertEqual(lu, pb.meta.length_units, msg=str(p))

            # byte-exact deterministic round-trip — the guarantee the script-override path inherits
            if pb.SerializeToString(deterministic=True) == buf:
                n_exact += 1
        self.assertEqual(n_exact, len(files), f"byte drift on {len(files) - n_exact} file(s)")


@unittest.skipUnless(HAVE_PB2, "protobuf bindings not built")
class TestScriptOverrides(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name) / "baseline.xcs"
        self.base.write_bytes(make_scripted_system())

    def tearDown(self):
        self.tmp.cleanup()

    def test_patch_is_exact_and_others_untouched(self):
        edited, mirror, findings = materialize.build_variant_script(
            self.base, "s00002_r00001", "_studies/x/runs/s00002_r00001",
            overrides={"inlet_velocity": 1.75})           # m/s
        self.assertEqual(findings, [])

        import concept_pb2
        pb = concept_pb2.System(); pb.ParseFromString(edited)
        v = pb.script[0].variables
        i = list(v.double_names).index("inlet_velocity")     # upb RepeatedScalarContainer has no .index()
        self.assertEqual(v.double_values[i], 1.75)                      # exact IEEE-754 round-trip
        self.assertEqual(list(v.int_names), ["iterations"])             # other buckets untouched...
        self.assertEqual(list(v.int_values), [100])
        self.assertEqual(list(v.bool_values), [True])
        self.assertEqual(list(v.string_values), ["simplefoam"])
        self.assertEqual(pb.meta.name, "s00002_r00001")                 # §4.5 step 2
        self.assertEqual(pb.meta.uid, 0)                                 # session fields zeroed →
        self.assertEqual(pb.meta.parent, 0)                              # dropped on serialize (proto3 defaults)

        import json as _json
        m = _json.loads(mirror)
        self.assertEqual(m["meta"]["name"], "s00002_r00001")            # TLV mirror agrees with pb2 view

    def test_unknown_parameter_refused(self):
        f = materialize.validate_script_overrides(self.base, {"thrust_level": 3.0})
        self.assertEqual([x.code for x in f], ["S105"])                 # refuse to invent semantics

    def test_type_mismatch_refused(self):
        f = materialize.validate_script_overrides(self.base, {"iterations": 2.5})   # double into int bucket
        self.assertEqual([x.code for x in f], ["S301"])

    def test_variables_bridge_round_trip_with_official_bindings(self):
        d = {"i": 42, "b": True, "d": 3.14, "s": "hello"}
        v = cfgmod.to_variables(d)
        back = cfgmod.from_variables(v)
        self.assertEqual(back, d)
        self.assertIsInstance(back["b"], bool)                           # buckets preserve types
        self.assertIsInstance(back["i"], int)

    def test_system_variables_merge_matches_converge_semantics(self):
        import concept_pb2
        pb = concept_pb2.System(); pb.ParseFromString(make_scripted_system())
        merged = cfgmod.system_variables(pb)
        self.assertEqual(merged, {"inlet_velocity": 1.0, "iterations": 100, "adaptive": True, "solver_name": "simplefoam"})


@unittest.skipUnless(HAVE_PB2, "protobuf bindings not built")
class TestScriptPathEndToEnd(unittest.TestCase):
    """plan → simulate (TQoI = 3v+1) → harvest → analyze: μ* must equal 3·(hi−lo) = 4.5 exactly."""

    def test_full_chain_and_determinism(self):
        with tempfile.TemporaryDirectory() as td1, tempfile.TemporaryDirectory() as td2:
            studies = []
            for td in (td1, td2):
                root = Path(td)
                (root / "baseline.xcs").write_bytes(make_scripted_system())
                study = root / "_studies" / "t2"
                study.mkdir(parents=True)
                (study / "study.cfg").write_text(SCRIPTED_STUDY_CFG)
                studies.append(study)

            self.assertEqual(cli_main(["plan", str(studies[0])]), 0)
            self.assertEqual(cli_main(["plan", str(studies[1])]), 0)

            study = studies[0]
            runs = sorted((study / "runs").iterdir())
            self.assertEqual(len(runs), 6)                           # r=3, k=1 ⇒ N=6

            import concept_pb2
            manifest_path = study / "_study_data/sweep_00001/manifest.cfg"
            manifest = cfgmod.load_cfg(manifest_path)
            run_ids = sorted({k.split(".", 2)[1] for k in manifest if k.startswith("run.") and k.count(".") >= 2})

            # variants carry the swept value exactly; siblings untouched (official-parse verification)
            for rid in run_ids:
                pb = concept_pb2.System()
                pb.ParseFromString((study / "runs" / rid / "variant.xcs").read_bytes())
                v = pb.script[0].variables
                i = list(v.double_names).index("inlet_velocity")     # upb RepeatedScalarContainer has no .index()
                self.assertEqual(v.double_values[i], float(manifest[f"run.{rid}.delta.inlet_velocity"]))
                self.assertEqual(list(v.int_values), [100])

            # cross-project determinism through the pb2 lane (§3)
            for rid in run_ids:
                b1 = (studies[0] / "runs" / rid / "variant.xcs").read_bytes()
                b2 = (studies[1] / "runs" / rid / "variant.xcs").read_bytes()
                self.assertEqual(b1, b2)

            # synthetic server: TQoI = 3·v + 1 (linear ⇒ analyze must return μ* = 3·(hi−lo) exactly)
            for rid in run_ids:
                vel = float(manifest[f"run.{rid}.delta.inlet_velocity"])          # m/s
                out = study / "runs" / rid / "_system_data/0/TQoI.xco"
                from sweep import vectorio
                vectorio.write_xco(out, "TQoI", [3.0 * vel + 1.0], units="")

            self.assertEqual(cli_main(["harvest", str(study)]), 0)
            qoi = {}
            for line in (study / "_study_data/sweep_00001/qoi.jsonl").read_text().splitlines():
                row = __import__("json").loads(line)
                qoi[row["run"]] = row["qoi"]["TQoI"]
            for rid in run_ids:
                self.assertEqual(qoi[rid], 3.0 * float(manifest[f"run.{rid}.delta.inlet_velocity"]) + 1.0)

            self.assertEqual(cli_main(["analyze", str(study)]), 0)
            import json as _json
            results = _json.loads((study / "_study_data/sweep_00001/results.json").read_text())
            f0 = results["morris"]["f0"]
            self.assertEqual(f0["name"], "inlet_velocity")
            self.assertAlmostEqual(f0["mu_star"], 3.0 * (2.0 - 0.5), places=9)    # d(3v+1)/du = 3·range = 4.5
            self.assertLess(f0["sigma"], 1e-9)

    def test_missing_parameter_aborts_before_materialization(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "baseline.xcs").write_bytes(make_scripted_system())
            study = root / "_studies" / "t2"
            study.mkdir(parents=True)
            cfg = SCRIPTED_STUDY_CFG.replace("inlet_velocity", "thrust_level")     # absent from baseline
            (study / "study.cfg").write_text(cfg)
            rc = cli_main(["plan", str(study)])
            self.assertEqual(rc, 1)                                                 # S105 → Error exit
            self.assertFalse((study / "runs").exists() and any((study / "runs").iterdir()),
                             "no partial sweeps — fail-fast discipline")


if __name__ == "__main__":
    unittest.main(verbosity=2)
