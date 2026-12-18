"""Gate ingestion, dossier rows, and PDF determinism."""
import sys, unittest
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
REPO = APP.parents[2]/"fixtures"                    # bundle: fixtures mirror repo paths
sys.path.insert(0, str(APP))
from xcl import dossier, gates, pdf as pdfmod


def _record(**over):
    payload = {
        "tool": "xc-ledger", "version": "0.1.0",
        "status": {"code": 21, "name": "Complete"},
        "timestamp": "2026-12-17T13:55:59",
        "inputs": [{"path": "/x/data/cube_hex.xcg", "kind": "Topology", "size_bytes": 248,
                    "sha256": "a" * 64, "semantic_sha256": "b" * 64}],
        "systems": [{"qualified_name": "data/aero_bench", "name": "aero_bench",
                     "uid_session_handle": "-", "series": "demo", "comments": "",
                     "revision": {"major_rev": "2", "minor_rev": "1"}}],
        "qois": [{"pk": "rho", "op": 4, "value": 1.3, "origin": "physical_constants.requirements"}],
        "findings": [],
    }
    payload.update(over)
    return payload


class TestGateIngestion(unittest.TestCase):
    def test_real_meshqa_report_is_read_verbatim(self):
        candidates = [APP/"test_runs"/"mesh_gate_demo.json"]   # bundled gate report
        g = gates.load(candidates[0])
        self.assertEqual(g.tool, "xc-meshqa")
        self.assertIn(g.status_code, (1, 3, 21))          # a platform Status, carried through
        self.assertTrue(g.metrics)                        # highlights were extracted

    def test_unreadable_report_is_an_empty_node_not_a_crash(self):
        g = gates.load(APP/"tests"/"does_not_exist.json")
        self.assertEqual(g.status_code, 0)
        self.assertFalse(g.passed)

    def test_correlation_matches_on_name_and_size(self):
        gate = gates.GateEvidence(path="/elsewhere/r.json", tool="xc-meshqa")
        gate.inputs.append({"path": "/other/host/cube_hex.xcg", "size_bytes": 248})
        gates.correlate([gate], _record()["inputs"])
        self.assertEqual(gate.matched, ["/x/data/cube_hex.xcg"])

    def test_unmatched_gate_stays_visible(self):
        gate = gates.GateEvidence(path="/r.json", tool="xc-meshqa")
        gate.inputs.append({"path": "/host/other_mesh.xcg", "size_bytes": 99})
        gates.correlate([gate], _record()["inputs"])
        self.assertEqual(gates.unmatched([gate]), [gate])


class TestDossierRows(unittest.TestCase):
    def test_gaps_are_reported_not_hidden(self):
        rows = {r.name: r for r in dossier.build_rows(_record(), [])}
        self.assertEqual(rows["Model formulation verification"].status, dossier.GAP)
        self.assertEqual(rows["Solution verification"].status, dossier.GAP)   # no residual data exists
        self.assertEqual(rows["Provenance and traceability"].status, dossier.EVIDENCED)

    def test_a_passing_mesh_gate_evidences_discretisation(self):
        gate = gates.GateEvidence(path="/r.json", tool="xc-meshqa", status_code=21,
                                  status_name="Complete")
        gate.metrics = {"nodes": 8, "criteria_violations": 0, "defects": 0}
        rows = {r.name: r for r in dossier.build_rows(_record(), [gate])}
        self.assertEqual(rows["Discretisation verification"].status, dossier.EVIDENCED)

    def test_a_warning_gate_only_partially_evidences(self):
        gate = gates.GateEvidence(path="/r.json", tool="xc-meshqa", status_code=3,
                                  status_name="Warning")
        rows = {r.name: r for r in dossier.build_rows(_record(), [gate])}
        self.assertEqual(rows["Discretisation verification"].status, dossier.PARTIAL)

    def test_revision_renders_as_a_number(self):
        self.assertEqual(dossier.revision_text(_record()["systems"][0]), "2.1")


class TestPdfDeterminism(unittest.TestCase):
    """Same record in, same bytes out -- otherwise the file cannot be signed."""

    def test_two_renders_are_byte_identical(self):
        payload = _record()
        a = APP/"_t1.pdf"; b = APP/"_t2.pdf"
        try:
            dossier.to_pdf(payload, [], a)
            dossier.to_pdf(payload, [], b)
            self.assertEqual(a.read_bytes(), b.read_bytes())
            data = a.read_bytes()
            self.assertTrue(data.startswith(b"%PDF-1.4"))
            self.assertTrue(data.rstrip().endswith(b"%%EOF"))
        finally:
            for p in (a, b):
                p.unlink(missing_ok=True)

    def test_markdown_carries_every_activity(self):
        md = dossier.to_markdown(_record(), [])
        for name, _basis, _purpose in dossier.ACTIVITIES:
            self.assertIn(name, md)


if __name__ == "__main__":
    unittest.main(verbosity=2)
