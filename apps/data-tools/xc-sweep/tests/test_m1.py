#!/usr/bin/env python3
"""M1 hermetic suite — plan/harvest/analyze against analytic truth (spec §10 culture).

Every estimator assertion has a hand-computable or literature-known counterpart:
  * linear function → EEs recover coefficients EXACTLY (independent of grid jump)
  * Ishigami family → x2 dominance is the known structure; σ(x1) carries the interaction flag
  * end-to-end tree → TQoI = 3·TestConst makes the whole plan→harvest→analyze chain exact

Demo4a-dependent tests skip cleanly when the fixture tree is absent.
"""
from __future__ import annotations

import json
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from sweep import cdfstats, config, harvest, identity, morris, vectorio   # noqa: E402
from sweep import xcsedit as X                                    # noqa: E402
from sweep.cli import main as cli_main                            # noqa: E402

DEMO4A = Path(os.environ.get("XC_SWEEP_DEMO4A", ROOT.parent / "Demo4a" / "Demo4a"))


# ---- synthetic System builder (M2 fixture culture starts here) -----------------------

def make_system(name="synth_baseline", const_name="TestConst", const_value=1.0):
    """Minimal valid System protobuf: meta.name + physical_constants{data:[Vector64]}.

    Built from the same wire primitives xcsedit uses — if this doesn't round-trip through
    summarize/edit_system, the fixture is wrong, not the code under test.
    """
    meta = X._len_tlv(1, X._len_tlv(1, name.encode()))                    # System.meta{ Meta.name }
    vec = (X._len_tlv(1, const_name.encode())                             # Vector64.name
           + X._write_varint((2 << 3) | X.WT_VARINT) + X._write_varint(1) # components = 1
           + X._len_tlv(10, struct.pack("<d", float(const_value))))       # values: packed binary64 LE
    rec64 = X._len_tlv(1, b"SyntheticAir") + X._len_tlv(10, vec)          # Record64{ name, data }
    return meta + X._len_tlv(12, rec64)                                   # System.physical_constants


STUDY_CFG = """\
study.name=t
study.base=../../baseline.xcs
qoi.keys=TQoI
override.target=physical_constants
param.TestConst.min=1.0
param.TestConst.max=2.0
sampling.trajectories=3
"""


class TestVectorio(unittest.TestCase):
    def test_synthetic_round_trip_exact(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "q.xco"
            vals = [1.5, -2.25e-05, 3.0]                    # includes an exact-repr double
            vectorio.write_xco(p, "TQoI", vals, units="m^2")
            v = vectorio.read_xco(p)
            self.assertEqual(v.name, "TQoI")
            self.assertEqual(v.units, "m^2")
            self.assertEqual(v.values, vals)                # IEEE-754 bit-exact through pack/unpack

    @unittest.skipUnless((DEMO4A / "demo4/Actuator/nano_valve_plunger_1_stl/_geometry_data/0/Area|Normal.xco").exists(),
                         "Demo4a fixture tree not present")
    def test_production_xco_matches_established_arithmetic(self):
        p = DEMO4A / "demo4/Actuator/nano_valve_plunger_1_stl/_geometry_data/0/Area|Normal.xco"
        v = vectorio.read_xco(p)
        self.assertEqual(v.name, "Area|Normal")
        self.assertEqual(v.units, "m^2")                    # nodal area vectors [m²] — SI-first declaration
        self.assertEqual(v.components, 3)
        self.assertEqual(len(v.values), 179964 * 3)         # M0-probed arithmetic: 8 B × 3 comp × nodes exactly


class TestMorrisExactness(unittest.TestCase):
    def test_linear_recovers_coefficients_exactly(self):
        runs = morris.design([("a", 0.0, 1.0), ("b", 0.0, 1.0)], r=2, seed=7)
        ees = morris.elementary_effects(runs, morris.linear(2))       # f = x1 + 2·x2 on unit cube
        summ = morris.summarize_effects(ees)
        self.assertAlmostEqual(summ[0][0], 1.0, places=12)            # μ* = |coefficient| — hand-computable truth
        self.assertAlmostEqual(summ[1][0], 2.0, places=12)

    def test_design_structure(self):
        bounds = [("x1", 0.0, 1.0), ("x2", 0.0, 1.0), ("x3", 0.0, 1.0)]
        runs = morris.design(bounds, r=8, seed=42)
        self.assertEqual(len(runs), 8 * 4)                            # N = r·(k+1) — the Morris minimum
        by_traj = {}
        for row in runs:
            by_traj.setdefault(row["traj"], []).append(row)
        for rows in by_traj.values():
            self.assertEqual(sorted(r["step"] for r in rows), [-1, 0, 1, 2])       # base + k consecutive steps
            self.assertEqual(sorted(r["factor"] for r in rows if r["step"] >= 0), [0, 1, 2])  # each factor once per path
        for row in runs:
            self.assertTrue(all(0.0 <= u <= 1.0 for u in row["u"]))   # reflection keeps values on-grid
            self.assertEqual(len(row["x"]), 3)

    def test_determinism_from_seed(self):
        bounds = [("a", -1.0, 1.0), ("b", 0.0, 10.0)]
        d1 = morris.design(bounds, r=5, seed=99)
        d2 = morris.design(bounds, r=5, seed=99)
        self.assertEqual(d1, d2)                                      # identical inputs ⇒ identical designs (§3)


class TestIshigamiRanking(unittest.TestCase):
    """Known structure: a=7 makes x2 dominate variance; the b·x3⁴·sin(x1) term makes x1/x3
    ordering seed-sensitive (state-dependent interaction) — documented, not asserted."""

    BOUNDS = [("x1", 0.0, 1.0), ("x2", 0.0, 1.0), ("x3", 0.0, 1.0)]   # ishigami() maps internally to [-π, π]³

    def _summaries(self):
        out = {}
        for seed in (42, 12345):
            runs = morris.design(self.BOUNDS, r=8, seed=seed)
            out[seed] = morris.summarize_effects(morris.elementary_effects(runs, morris.ishigami))
        return out

    def test_x2_dominates_with_margin(self):
        for seed, summ in self._summaries().items():
            mu = {i: v[0] for i, v in summ.items()}
            self.assertGreater(mu[1], 1.5 * max(mu[0], mu[2]), msg=f"seed={seed}: x2 must dominate — known Ishigami structure")

    def test_interaction_signature_in_sigma(self):
        for seed, summ in self._summaries().items():
            mu1, sig1 = summ[0]                                       # x1 interacts with x3 through the product term
            self.assertGreater(sig1, 0.5 * mu1, msg=f"seed={seed}: σ(x1) should flag the interaction")

    def test_calibration_table_for_humans(self):
        for seed, summ in sorted(self._summaries().items()):
            table = "  ".join(f"x{i+1}: μ*={v[0]:.3f} σ={v[1]:.3f}" for i, v in sorted(summ.items()))
            print(f"\n  Ishigami seed={seed} r=8 | {table}")


class TestCdfStats(unittest.TestCase):
    def test_quantiles_hand_computed(self):
        vals = list(range(1, 11))                                     # linear-interpolation convention (documented)
        self.assertEqual(cdfstats.quantile(vals, 0.5), 5.5)
        self.assertEqual(cdfstats.quantile(vals, 0.25), 3.25)         # pos = 0.25·9 = 2.25 → 3 + 0.25·(4−3)
        self.assertEqual(cdfstats.quantile([7.0], 0.95), 7.0)

    def test_summarize_moments(self):
        s = cdfstats.summarize([1.0, 2.0, 3.0])
        self.assertEqual(s["n"], 3)
        self.assertEqual(s["mean"], 2.0)
        self.assertAlmostEqual(s["rms"], (14.0 / 3.0) ** 0.5, places=12)


class TestPlanHarvestAnalyzeEndToEnd(unittest.TestCase):
    """The full chain on a synthetic tree with exact analytic truth: TQoI = 3·TestConst."""

    def _make_project(self, root: Path):
        (root / "baseline.xcs").write_bytes(make_system())
        study = root / "_studies" / "t"
        study.mkdir(parents=True)
        (study / "study.cfg").write_text(STUDY_CFG)
        return study

    def test_plan_materializes_exact_variants_and_is_deterministic(self):
        with tempfile.TemporaryDirectory() as td1, tempfile.TemporaryDirectory() as td2:
            s1 = self._make_project(Path(td1))
            s2 = self._make_project(Path(td2))
            self.assertEqual(cli_main(["plan", str(s1)]), 0)
            self.assertEqual(cli_main(["plan", str(s2)]), 0)

            runs1 = sorted((s1 / "runs").iterdir())
            self.assertEqual(len(runs1), 6)                           # r=3, k=1 ⇒ N = 3·2 = 6
            for rd in runs1:                                          # every variant parses; constant patched exactly
                v = X.summarize((rd / "variant.xcs").read_bytes())
                const = next(e for e in v["physicalConstants"]["data"] if e["name"] == "TestConst")
                self.assertEqual(const["components"], 1)
                self.assertTrue(1.0 <= const["values"][0] <= 2.0)     # inside declared bounds [min, max]
                self.assertEqual(v["meta"]["name"], rd.name)          # §4.5 step 2

            # cross-project determinism: identical inputs ⇒ byte-identical variants and manifests (§3)
            for rd1 in runs1:
                rd2 = s2 / "runs" / rd1.name
                self.assertEqual((rd1 / "variant.xcs").read_bytes(), (rd2 / "variant.xcs").read_bytes())
                self.assertEqual((rd1 / "variant.json").read_bytes(), (rd2 / "variant.json").read_bytes())
            m1 = config.load_cfg(s1 / "_study_data/sweep_00001/manifest.cfg")
            m2 = config.load_cfg(s2 / "_study_data/sweep_00001/manifest.cfg")
            self.assertEqual(m1, m2)

            # resume-aware re-plan: nothing re-materialized, manifest bytes unchanged
            before = (s1 / "_study_data/sweep_00001/manifest.cfg").read_bytes()
            self.assertEqual(cli_main(["plan", str(s1)]), 0)
            self.assertEqual(before, (s1 / "_study_data/sweep_00001/manifest.cfg").read_bytes())

    def test_harvest_analyze_chain_is_exact(self):
        with tempfile.TemporaryDirectory() as td:
            study = self._make_project(Path(td))
            self.assertEqual(cli_main(["plan", str(study)]), 0)

            manifest_path = study / "_study_data/sweep_00001/manifest.cfg"
            manifest = config.load_cfg(manifest_path)
            run_ids = sorted({k.split(".", 2)[1] for k in manifest if k.startswith("run.") and k.count(".") >= 2})

            # synthetic server: TQoI = 3·TestConst, single value per run (mean is then bit-exact)
            for rid in run_ids:
                x = float(manifest[f"run.{rid}.delta.TestConst"])     # dimensionless analog of the ν sweep
                out = study / "runs" / rid / "_system_data/0/TQoI.xco"
                vectorio.write_xco(out, "TQoI", [3.0 * x], units="")

            self.assertEqual(cli_main(["harvest", str(study)]), 0)
            qoi = {}
            for line in (study / "_study_data/sweep_00001/qoi.jsonl").read_text().splitlines():
                row = json.loads(line)
                qoi[row["run"]] = row["qoi"]["TQoI"]
            for rid in run_ids:                                       # harvested mean == closed form, exactly
                self.assertEqual(qoi[rid], 3.0 * float(manifest[f"run.{rid}.delta.TestConst"]))

            st = config.load_cfg(study / "_study_data/status.cfg")    # all-terminal rule ⇒ sweeps incremented
            self.assertEqual((st["status.runs.complete"], st["status.sweeps"]), (6, 1))

            self.assertEqual(cli_main(["analyze", str(study)]), 0)
            results = json.loads((study / "_study_data/sweep_00001/results.json").read_text())
            f0 = results["morris"]["f0"]
            self.assertEqual(f0["name"], "TestConst")
            self.assertAlmostEqual(f0["mu_star"], 3.0, places=9)      # d(3x)/du = 3·(hi−lo) = 3 exactly (linear truth)
            self.assertLess(f0["sigma"], 1e-9)                        # constant gradient ⇒ no interaction scatter
            self.assertEqual(results["active_set"], ["TestConst"])    # k=1 ⇒ m = ceil(k/2) = 1
            cdf = results["cdf"]["TQoI"]
            self.assertEqual(cdf["n"], 6)                             # ordering + mean checked without circularity
            self.assertLessEqual(cdf["q05"], cdf["q25"])
            self.assertLessEqual(cdf["q25"], cdf["q50"])
            self.assertAlmostEqual(cdf["mean"], sum(qoi.values()) / 6.0, places=12)

    def test_harvest_finding_paths(self):
        """S401 (no results), S403 (key absent), S404 (unknown units → raw kept)."""
        with tempfile.TemporaryDirectory() as td:
            study = self._make_project(Path(td))
            self.assertEqual(cli_main(["plan", str(study)]), 0)
            manifest_path = study / "_study_data/sweep_00001/manifest.cfg"
            manifest = config.load_cfg(manifest_path)
            run_ids = sorted({k.split(".", 2)[1] for k in manifest if k.startswith("run.") and k.count(".") >= 2})

            # run A: results under a DIFFERENT key (S403); run B: unknown units (S404); rest: no data (S401)
            rid_a, rid_b = run_ids[0], run_ids[1]
            xa = float(manifest[f"run.{rid_a}.delta.TestConst"])
            vectorio.write_xco(study / "runs" / rid_a / "_system_data/0/OtherKey.xco", "OtherKey", [xa])
            xb = float(manifest[f"run.{rid_b}.delta.TestConst"])
            vectorio.write_xco(study / "runs" / rid_b / "_system_data/0/TQoI.xco", "TQoI", [xb], units="furlongs/zz")

            findings, rc = harvest.harvest_study(study)
            codes = {f.code for f in findings}
            self.assertIn("S401", codes)                              # four runs never got results
            self.assertIn("S403", codes)                              # run A lacks the declared QoI key
            self.assertIn("S404", codes)                              # run B's unit string is unknown → raw kept

            qoi_path = study / "_study_data/sweep_00001/qoi.jsonl"
            rows = {json.loads(l)["run"]: json.loads(l) for l in qoi_path.read_text().splitlines() if l.strip()}
            self.assertEqual(rows[rid_b]["qoi"]["TQoI"], xb)          # raw value preserved, not guessed (S404 rule)
            manifest2 = config.load_cfg(manifest_path)
            self.assertEqual(manifest2[f"run.{rid_b}.status"], "complete")   # harvested despite INFO finding
            self.assertNotEqual(manifest2.get(f"run.{rid_a}.status"), "complete")  # S403 run stays pending


if __name__ == "__main__":
    unittest.main(verbosity=2)
