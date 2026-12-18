"""Ledger-level tests: QoI extraction, provenance gaps, and drift classification."""
import sys, unittest
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
REPO = APP.parents[2]
sys.path.insert(0, str(APP))
from xcl import identity, ledger, schema


def _demo_system():
    """A system carrying Rule messages -- the repo fixtures have none."""
    concept, vector = schema.module("concept"), schema.module("vector")
    s = concept.System()
    s.meta.name = "qoi_probe"

    req = vector.Rule(pk="rho", op=4, value=1.30)        # comparator (op <= 8)
    s.physical_constants.requirements.append(req)        # attach it where qois() looks

    prio = vector.Rule(pk="Cp|Value", op=12, value=0.0)  # above 8 -> queue priority
    s.models.add().rules.append(prio)
    return s


class TestQoiExtraction(unittest.TestCase):
    def test_comparator_rules_become_quantities_of_interest(self):
        found, findings = ledger.qois(_demo_system())
        self.assertEqual([q["pk"] for q in found], ["rho"])   # only the comparator qualifies
        self.assertEqual(found[0]["op"], 4)
        self.assertEqual([f.code for f in findings], ["L301"])  # and nothing else is flagged

    def test_priority_rules_are_reported_not_misread(self):
        _, findings = ledger.qois(_demo_system())
        codes = [f.code for f in findings]
        self.assertIn("L301", codes)                     # op=12 is a priority, not '<'


class TestProvenanceGaps(unittest.TestCase):
    def test_dangling_reference_is_flagged(self, tmp=None):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            concept = schema.module("concept")
            s = concept.System(); s.meta.name = "orphan"
            s.referenced_files.append("missing_geometry.xcg")
            p = Path(d)/"orphan.xcs"; p.write_bytes(s.SerializeToString())

            rec = ledger.build([p])
            self.assertIn("L202", [f.code for f in rec.findings])
            self.assertEqual(rec.worst, 3)               # Warning gates CI


class TestDriftClassification(unittest.TestCase):
    """The whole point of two digests: tell a re-save from a redesign."""

    def setUp(self):
        import tempfile
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        sys.path.insert(0, str(APP))
        import importlib.util
        spec = importlib.util.spec_from_file_location("msd", APP/"make_sample_data.py")
        msd = importlib.util.module_from_spec(spec); spec.loader.exec_module(msd)
        self.target = msd.build(outdir=self.dir)["system"]
        self.pristine = self.target.read_bytes()

    def tearDown(self):
        self._tmp.cleanup()

    def _record(self):
        return ledger.payload(ledger.build([self.target]))

    def test_model_change_is_detected_as_such(self):
        payload = self._record()
        m = schema.load(self.target).msg
        m.physical_constants.data[0].values[0] = 1.300            # [kg/m^-3]
        self.target.write_bytes(m.SerializeToString())

        drifts, missing = ledger.detect_drift(payload, [self.target])
        self.assertEqual(len(drifts), 1)
        self.assertTrue(drifts[0].model_changed)
        self.assertEqual(missing, [])

    def test_session_state_change_leaves_model_identity_alone(self):
        payload = self._record()
        m = schema.load(self.target).msg
        m.meta.uid = 0x5EED0001; m.meta.iteration = 7; m.meta.created = 1765996800
        self.target.write_bytes(m.SerializeToString())

        drifts, _ = ledger.detect_drift(payload, [self.target])
        self.assertEqual(len(drifts), 1)                          # bytes did change...
        self.assertFalse(drifts[0].model_changed)                 # ...but the model did not

    def test_missing_artifact_is_an_error(self):
        payload = self._record()
        self.target.unlink()
        _, missing = ledger.detect_drift(payload, [self.target])
        self.assertEqual(len(missing), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
