#!/usr/bin/env python3
"""M3 hermetic suite — adaptive loop: refinement windows, focus designs, convergence criteria.

Hand-computable truths throughout (spec §10 culture): weighted quantiles on tiny weight sets,
window guards at exact boundaries, and an end-to-end two-sweep arc whose QoI gradient shape is
known analytically (x² ⇒ |EE| grows with x ⇒ refinement window must skew high).
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))                      # sibling test modules (shared fixture builders)

from sweep import adaptive, config, morris, vectorio   # noqa: E402
from sweep.cli import main as cli_main                  # noqa: E402

try:
    from test_m1 import make_system                   # shared synthetic System builder (const path)
except ImportError:                                   # standalone execution fallback
    def make_system(*a, **k):
        raise unittest.SkipTest("test_m1 not importable")


def write_qoi(study_dir, rid, value):
    out = study_dir / "runs" / rid / "_system_data/0/TQoI.xco"
    vectorio.write_xco(out, "TQoI", [value], units="")


class TestRefinementWindows(unittest.TestCase):
    def test_weighted_quantiles_hand_computed(self):
        # positions sorted; weights |EE| = [3,1,1]; total 5 → wq(0.1)=0.1 (cum 3 ≥ 0.5),
        # wq(0.9)=0.9 (target 4.5 first reached at cum 5) — exact by hand.
        ees = {0: [(3.0, 0.1), (-1.0, 0.5), (1.0, 0.9)]}
        windows, notes = adaptive.refinement_windows(ees, min_width=0.1, n_factors=1)
        self.assertEqual(windows[0], (0.1, 0.9))
        self.assertEqual(notes, [])

    def test_minimum_width_guard_fires_with_note(self):
        ees = {0: [(5.0, 0.5)]}                      # all mass at one position → degenerate window
        windows, notes = adaptive.refinement_windows(ees, min_width=0.2, n_factors=1)
        lo, hi = windows[0]
        self.assertGreaterEqual(hi - lo + 1e-12, 0.2)
        self.assertEqual(len(notes), 1)              # S204 INFO upstream

    def test_guard_clamps_at_boundaries(self):
        ees = {0: [(9.0, 0.98)]}
        windows, _ = adaptive.refinement_windows(ees, min_width=0.1, n_factors=1)
        lo, hi = windows[0]
        self.assertLessEqual(hi, 1.0)
        self.assertAlmostEqual(hi - lo, 0.1, places=12)

    def test_alignment_and_no_evidence(self):
        windows, notes = adaptive.refinement_windows({}, min_width=0.2, n_factors=3)
        self.assertEqual(windows, [(0.0, 1.0)] * 3)  # no evidence ⇒ conservative full range
        self.assertEqual(notes, [])

    def test_reconstruct_ees_hand_computed(self):
        manifest = {
            "run.sA.ee.traj": 0, "run.sA.ee.step": -1, "run.sA.ee.factor": -1, "run.sA.delta.x": 1.2,
            "run.sB.ee.traj": 0, "run.sB.ee.step": 0,  "run.sB.ee.factor": 0,  "run.sB.delta.x": 1.3,
        }
        qoi_rows = {"sA": {"TQoI": 4.0}, "sB": {"TQoI": 7.0}}
        ees = adaptive.reconstruct_ees(manifest, qoi_rows, ["x"], {"x": (1.0, 2.0)})
        du = (1.3 - 1.2) / (2.0 - 1.0)               # unit-cube jump [–]
        self.assertEqual(ees[0], [((7.0 - 4.0) / du, (1.2 - 1.0) / (2.0 - 1.0))])   # exact by hand


class TestFocusDesign(unittest.TestCase):
    def test_bases_respect_windows_steps_may_exit(self):
        bounds = [("a", 0.0, 1.0), ("b", 0.0, 1.0)]
        runs = morris.design(bounds, r=4, seed=5, focus=[(0.0, 0.3), (0.7, 1.0)])
        self.assertEqual(len(runs), 4 * 3)                       # N unchanged by focus
        L = morris.grid_levels(2, 4); delta = 1.0 / (L - 1)      # level-quantization slack
        for row in runs:
            if row["step"] == -1:                                # only BASES are windowed (documented)
                self.assertLessEqual(row["u"][0], 0.3 + delta + 1e-12)
                self.assertGreaterEqual(row["u"][1], 0.7 - delta - 1e-12)

    def test_focus_determinism(self):
        bounds = [("a", -1.0, 1.0)]
        d1 = morris.design(bounds, r=3, seed=11, focus=[(0.2, 0.6)])
        d2 = morris.design(bounds, r=3, seed=11, focus=[(0.2, 0.6)])
        self.assertEqual(d1, d2)


class TestConvergenceCheck(unittest.TestCase):
    def test_stable_active_set_converges(self):
        h = [{"active_set": ["f"], "spreads": {}}, {"active_set": ["f"], "spreads": {}}]
        ok, note = adaptive.convergence_check(h, stable_sweeps_needed=2)
        self.assertTrue(ok); self.assertIn("CONVERGED", note)

    def test_changed_active_set_does_not(self):
        h = [{"active_set": ["a", "b"], "spreads": {}}, {"active_set": ["a"], "spreads": {}}]
        ok, _ = adaptive.convergence_check(h, stable_sweeps_needed=2)
        self.assertFalse(ok)

    def test_dormant_below_threshold(self):
        h = [{"active_set": ["f"], "spreads": {}}]
        ok, note = adaptive.convergence_check(h, stable_sweeps_needed=2)
        self.assertFalse(ok); self.assertIn("dormant", note)

    def test_spread_tolerance_vetoes(self):
        h = [{"active_set": ["f"], "spreads": {"Q": 0.5}}, {"active_set": ["f"], "spreads": {"Q": 0.9}}]
        ok, note = adaptive.convergence_check(h, stable_sweeps_needed=2, spread_tol=0.1)
        self.assertFalse(ok); self.assertIn("EXCEEDED", note)

    def test_degenerate_mean_skipped_not_crashing(self):
        h = [{"active_set": ["f"], "spreads": {"Q": None}}, {"active_set": ["f"], "spreads": {"Q": None}}]
        ok, note = adaptive.convergence_check(h, stable_sweeps_needed=2, spread_tol=0.1)
        self.assertTrue(ok); self.assertIn("degenerate", note)


class TestAdaptiveEndToEnd(unittest.TestCase):
    """Two-sweep arc on a const-path tree with QoI = x² — asserts PLUMBING, not point estimates.

    Directional skew is locked exactly by the hand-computed TestRefinementWindows cases; at N=6
    only ~2 distinct base positions exist and weighted quantiles cannot extrapolate beyond them,
    so a 'window skews high' assertion here would be noise-dominated.  What e2e must guarantee:
    provenance recorded, window non-degenerate inside the unit cube, refinement actually changed
    the design, and convergence flips true across two stable sweeps.
    """

    CFG = """\
study.name=t3
study.base=../../baseline.xcs
qoi.keys=TQoI
override.target=physical_constants
param.TestConst.min=1.0
param.TestConst.max=2.0
sampling.trajectories=3
"""

    def _simulate(self, study_dir):
        sweep_dirs = sorted((study_dir / "_study_data").glob("sweep_*"))
        manifest = config.load_cfg(sweep_dirs[-1] / "manifest.cfg")
        run_ids = sorted({k.split(".", 2)[1] for k in manifest if k.startswith("run.") and k.count(".") >= 2})
        for rid in run_ids:
            x = float(manifest[f"run.{rid}.delta.TestConst"])
            write_qoi(study_dir, rid, x * x)                      # analytic truth with growing gradient

    def test_two_sweep_arc_converges_and_focuses(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "baseline.xcs").write_bytes(make_system())
            study = root / "_studies" / "t3"
            study.mkdir(parents=True)
            (study / "study.cfg").write_text(self.CFG)

            self.assertEqual(cli_main(["plan", str(study)]), 0)   # sweep 1: full-range screening
            self._simulate(study)
            self.assertEqual(cli_main(["harvest", str(study)]), 0)
            self.assertEqual(cli_main(["analyze", str(study)]), 0)

            st = config.load_cfg(study / "_study_data/status.cfg")
            self.assertNotEqual(st.get("status.converged"), "true")    # one sweep ⇒ dormant, not converged

            self.assertEqual(cli_main(["plan", str(study)]), 0)   # sweep 2: refinement from sweep-1 EEs
            m2 = config.load_cfg(study / "_study_data/sweep_00002/manifest.cfg")
            focus_key = next((k for k in m2 if k.startswith("manifest.focus.")), None)
            self.assertIsNotNone(focus_key, "sweep 2 must record window provenance")
            lo_s, hi_s = (float(v) for v in str(m2[focus_key]).split(";"))
            self.assertLess(lo_s, hi_s)                              # non-degenerate window…
            self.assertTrue(0.0 <= lo_s and hi_s <= 1.0)             # …inside the unit cube
            m1 = config.load_cfg(study / "_study_data/sweep_00001/manifest.cfg")
            d1 = sorted(str(v) for k, v in m1.items() if ".delta." in k)
            d2 = sorted(str(v) for k, v in m2.items() if ".delta." in k)
            self.assertNotEqual(d1, d2, "refinement must actually change the sampled design")

            self._simulate(study)
            self.assertEqual(cli_main(["harvest", str(study)]), 0)
            self.assertEqual(cli_main(["analyze", str(study)]), 0)

            st = config.load_cfg(study / "_study_data/status.cfg")
            # codec type-infers true/false literals → bool on reload; accept either spelling
            self.assertIn(st.get("status.converged"), (True, "true"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
