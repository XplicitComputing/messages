"""Ledger ingest: an xc-fatigue report must read as gate evidence.

Loads the sibling xc-ledger's xcl.gates directly (no import of its package)
and exercises `xc-ledger.py record --gate` end to end. Skipped only if the
sibling app is absent from this checkout.
"""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
LEDGER = HERE.parent / "xc-ledger"


def _load_gates():
    spec = importlib.util.spec_from_file_location("xcl_gates", LEDGER / "xcl" / "gates.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod  # dataclasses resolves the module by name
    spec.loader.exec_module(mod)
    return mod


@unittest.skipUnless(LEDGER.is_dir(), "xc-ledger sibling not present")
class TestLedgerIngest(unittest.TestCase):
    def test_report_reads_as_passing_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable, str(HERE / "make_sample_data.py"), tmp],
                           check=True, capture_output=True)
            report = Path(tmp) / "report.json"
            proc = subprocess.run(
                [sys.executable, str(HERE / "xc-fatigue.py"), "assess",
                 str(Path(tmp) / "history.xco"), "--curve", str(Path(tmp) / "sn_curve.xco"),
                 "--su", "900MPa", "--json", str(report)],
                capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)

            gate = _load_gates().load(str(report))
            self.assertEqual(gate.tool, "xc-fatigue")
            self.assertEqual(gate.status_code, 21)  # platform Complete
            self.assertTrue(gate.passed)
            self.assertAlmostEqual(gate.metrics["damage_per_block"],
                                   2.621752971744555e-06, places=15)
            self.assertEqual(gate.metrics["method"], "goodman")
            self.assertTrue(all("size_bytes" in i for i in gate.inputs))

    def test_record_embeds_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([sys.executable, str(HERE / "make_sample_data.py"), tmp],
                           check=True, capture_output=True)
            report = Path(tmp) / "report.json"
            subprocess.run(
                [sys.executable, str(HERE / "xc-fatigue.py"), "assess",
                 str(Path(tmp) / "history.xco"), "--curve", str(Path(tmp) / "sn_curve.xco"),
                 "--su", "900MPa", "--json", str(report)],
                check=True, capture_output=True)
            ledger = Path(tmp) / "ledger.json"
            proc = subprocess.run(
                [sys.executable, str(LEDGER / "xc-ledger.py"), "record",
                 str(Path(tmp) / "history.xco"), str(Path(tmp) / "sn_curve.xco"),
                 "--gate", str(report), "--out", str(ledger)],
                capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            payload = json.loads(ledger.read_text())
            self.assertIn("xc-fatigue", ledger.read_text())


if __name__ == "__main__":
    unittest.main()
