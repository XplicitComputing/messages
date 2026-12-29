#!/usr/bin/env python3
"""M4 hermetic suite — the xc-ledger gate report: envelope shape, verbatim findings, determinism.

Ledger contract (its README): `record --gate <json>` ingests the platform envelope and carries
verdicts VERBATIM; correlation is by basename+size; a clean run records Complete (21).  These
tests pin exactly that surface — plus the §3 rule that only `timestamp` may drift between builds.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

from sweep import config, dossier, identity, vectorio      # noqa: E402
from sweep.cli import main as cli_main                     # noqa: E402

try:
    from test_m1 import make_system                        # shared synthetic System builder
except ImportError:
    def make_system(*a, **k):
        raise unittest.SkipTest("test_m1 not importable")


def build_minimal_study(root: Path) -> Path:
    (root / "baseline.xcs").write_bytes(make_system())
    study = root / "_studies" / "t4"
    study.mkdir(parents=True)
    (study / "study.cfg").write_text(
        "study.name=t4\nstudy.base=../../baseline.xcs\nqoi.keys=TQoI\n"
        "override.target=physical_constants\nparam.TestConst.min=1.0\nparam.TestConst.max=2.0\n"
        "sampling.trajectories=3\n")
    return study


class TestGateReport(unittest.TestCase):
    def test_envelope_shape_and_correlation_keys(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            study = build_minimal_study(root)
            self.assertEqual(cli_main(["plan", str(study)]), 0)

            rc = cli_main(["evidence", str(study)])
            self.assertEqual(rc, 0)                                   # clean study ⇒ Complete
            report = json.loads((study / "_study_data/gate_report.json").read_text())

            for key in ("tool", "version", "status", "timestamp", "inputs", "findings", "study_summary"):
                self.assertIn(key, report)                            # platform envelope present
            self.assertEqual(report["tool"], "xc-sweep")
            self.assertEqual(report["status"], {"code": 21, "name": "Complete"})   # ledger-verified enum

            base_entry = next(e for e in report["inputs"] if e["name"].endswith(".xcs"))
            baseline = (root / "baseline.xcs").resolve()
            self.assertEqual(base_entry["size"], baseline.stat().st_size)          # correlation keys…
            ident = config.load_cfg(study / "_study_data/identity.cfg")
            self.assertEqual(base_entry["sha256"], ident["digest.baseline"])       # …cross-checked vs identity

    def test_deterministic_except_timestamp(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            study = build_minimal_study(root)
            cli_main(["plan", str(study)])
            cli_main(["evidence", str(study)])
            r1 = json.loads((study / "_study_data/gate_report.json").read_text())
            cli_main(["evidence", str(study)])                        # rebuild — same inputs
            r2 = json.loads((study / "_study_data/gate_report.json").read_text())
            r1.pop("timestamp"); r2.pop("timestamp")
            self.assertEqual(r1, r2)                                  # §3: only the event mark may drift

    def test_stale_study_emits_verbatim_error(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            study = build_minimal_study(root)
            cli_main(["plan", str(study)])

            geom_free_baseline = (root / "baseline.xcs")              # tamper the hashed input itself
            data = bytearray(geom_free_baseline.read_bytes()); data[5] ^= 0xFF
            geom_free_baseline.write_bytes(bytes(data))

            rc = cli_main(["evidence", str(study)])
            self.assertEqual(rc, 1)                                   # S601 ⇒ Error exit
            report = json.loads((study / "_study_data/gate_report.json").read_text())
            self.assertEqual(report["status"], {"code": 1, "name": "Error"})
            codes = [f["code"] for f in report["findings"]]
            self.assertIn("S601", codes)                              # carried verbatim — no softening
            self.assertTrue(all(f["level"] == "error" for f in report["findings"] if f["code"] == "S601"))

    def test_evidence_without_plan_refuses(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            study = build_minimal_study(root)
            rc = cli_main(["evidence", str(study)])                   # no identity yet
            self.assertEqual(rc, 1)
            self.assertFalse((study / "_study_data/gate_report.json").exists())

    def test_status_map_covers_exit_semantics(self):
        self.assertEqual(dossier._STATUS_MAP[0], {"code": 21, "name": "Complete"})
        self.assertEqual(dossier._STATUS_MAP[3]["name"], "Warning")
        self.assertEqual(dossier._LEVEL_MAP["INFO"], "note")          # ledger vocabulary alignment


if __name__ == "__main__":
    unittest.main(verbosity=2)
