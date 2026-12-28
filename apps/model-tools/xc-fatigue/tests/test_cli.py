"""CLI tests -- exit codes 0/3/1 and report envelope, via subprocess."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
CLI = HERE / "xc-fatigue.py"


def run(*argv):
    return subprocess.run([sys.executable, str(CLI), *map(str, argv)],
                          capture_output=True, text=True)


class TestCLI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        subprocess.run([sys.executable, str(HERE / "make_sample_data.py"), cls.tmp.name],
                       check=True, capture_output=True)
        cls.hist = Path(cls.tmp.name) / "history.xco"
        cls.curve = Path(cls.tmp.name) / "sn_curve.xco"

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_bare_invocation_self_check(self):
        proc = run()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("self-check OK", proc.stdout)

    def test_info(self):
        proc = run("info", self.hist)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("components: 1", proc.stdout)

    def test_rainflow_spectrum(self):
        proc = run("rainflow", self.hist)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("distinct cycle(s)", proc.stdout)

    def test_assess_writes_json_report_and_passes(self):
        report = Path(self.tmp.name) / "report.json"
        proc = run("assess", self.hist, "--curve", self.curve, "--su", "900MPa",
                   "--json", report)
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        payload = json.loads(report.read_text())
        self.assertEqual(payload["tool"], "xc-fatigue")
        self.assertEqual(payload["status"]["code"], 21)  # platform Complete
        self.assertLess(payload["results"]["damage_per_block"], 0.7)
        self.assertEqual(len(payload["inputs"]), 2)
        self.assertTrue(all("size_bytes" in i and "sha1" in i for i in payload["inputs"]))

    def test_missing_curve_is_error(self):
        proc = run("damage", self.hist, "--curve", "nope.xco")
        self.assertEqual(proc.returncode, 1)

    def test_high_damage_warns_then_errors_by_threshold(self):
        # Same block assessed against a very low limit must trip exit 3/1.
        proc = run("damage", self.hist, "--curve", self.curve, "--su", "900MPa",
                   "--warn-damage", "0.000001", "--limit", "0.5")
        self.assertEqual(proc.returncode, 3, proc.stderr + proc.stdout)

    def test_goodman_without_su_is_error(self):
        proc = run("damage", self.hist, "--curve", self.curve)
        self.assertEqual(proc.returncode, 1)


if __name__ == "__main__":
    unittest.main()
