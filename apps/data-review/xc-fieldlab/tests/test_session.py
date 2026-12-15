"""Unit tests for xclab.session and the synthetic solved session.

Run: python3 -m unittest discover -s tests -v

Two things are under test here:
  1. project-tree discovery + length-unit evidence resolution (the real-client
     trap where <mesh>.xcg declares nothing while <System>.xcs says millimetres);
  2. the synthetic session's analytic ground truth, so post-processing results
     can be checked against closed-form answers rather than against other code.
"""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "bindings", "python"))

import numpy as np  # noqa: E402

from xclab.session import (discover, find_owning_system, length_unit_evidence,  # noqa: E402
                           resolve_length_units, SessionError)
from xclab import (load_topology, load_field, nodal_gradient, divergence,
                   face_flux, geometry_scale_audit)
import make_synthetic_session  # noqa: E402

SESSION = None
MANIFEST = None
LEGACY_MESH = None          # geometry frame written in local units under an SI label
CLEAN_MESH = None           # geometry frame written consistently in SI


def setUpModule():
    global SESSION, MANIFEST, LEGACY_MESH, CLEAN_MESH
    SESSION = tempfile.mkdtemp(prefix="xclab_session_")
    MANIFEST = make_synthetic_session.make_session(os.path.join(SESSION, "SynthTest"), 6)
    # the legacy variant reproduces the observed client pattern: millimetre-scale
    # magnitudes carrying an "m^2" unit string
    make_synthetic_session.make_session(os.path.join(SESSION, "SynthLegacy"), 1,
                                        legacy_geometry_units=True)
    CLEAN_MESH = os.path.join(SESSION, "SynthTest", "Block")
    LEGACY_MESH = os.path.join(SESSION, "SynthLegacy", "Block")


class TestDiscovery(unittest.TestCase):
    def test_finds_every_system(self):
        s = discover(MANIFEST["path"] if "path" in MANIFEST else os.path.join(SESSION, "SynthTest"))
        names = {n.name for n in s.walk()}
        self.assertEqual(names, {"SynthTest", "Block", "Plug"})

    def test_frames_are_ordered_and_complete(self):
        s = discover(os.path.join(SESSION, "SynthTest"))
        block = s.get("Block")
        self.assertEqual(block.frames(), list(range(6)))
        self.assertEqual(block.frame_fields(3), ["Temperature|Value", "Velocity|Value"])

    def test_property_keys_keep_their_pipe(self):
        # '|' separates property from modifier in xcompute keys; it is never a path separator
        s = discover(os.path.join(SESSION, "SynthTest"))
        p = s.get("Block").field_path("Area|Normal", 0, "_geometry_data")
        self.assertTrue(os.path.isfile(p), p)

    def test_per_frame_header_is_self_describing(self):
        # the convention: each _system_data/<n>/ carries its system's .xcs at iteration n
        s = discover(os.path.join(SESSION, "SynthTest"))
        node = s.get("Plug")
        for n in (0, 3, 5):
            hdr = load_frame_header(node, n)
            self.assertEqual(hdr.meta.iteration, n)
            self.assertEqual(hdr.meta.name, "Plug")

    def test_missing_directory_raises(self):
        with self.assertRaises(SessionError):
            discover(os.path.join(SESSION, "does_not_exist"))


def load_frame_header(node, iteration):
    import concept_pb2
    path = os.path.join(node.path, "_system_data", str(iteration), f"{node.name}.xcs")
    msg = concept_pb2.System()
    with open(path, "rb") as fin:
        msg.ParseFromString(fin.read())
    return msg


class TestLengthUnitEvidence(unittest.TestCase):
    """The Demo4a trap: topology control block silent, system header says mm."""

    def setUp(self):
        self.tree = os.path.join(SESSION, "SynthTest")
        self.mesh = os.path.join(self.tree, "Block", "block_mesh.xcg")

    def test_owning_system_is_found_from_a_deep_field_path(self):
        deep = os.path.join(self.tree, "Block", "_system_data", "4", "Temperature|Value.xco")
        node = find_owning_system(deep)
        self.assertIsNotNone(node)
        self.assertEqual(node.name, "Block")

    def test_control_block_alone_is_not_trusted(self):
        # generator writes no mesh_control.length_units, mirroring real client output
        evidence = length_unit_evidence(self.mesh)
        sources = [e.source for e in evidence]
        self.assertIn("system:Block", sources)
        self.assertNotIn("mesh_control", sources)

    def test_resolution_prefers_the_corroborated_declaration(self):
        ev = resolve_length_units(self.mesh)
        self.assertEqual(ev.source, "system:Block")
        self.assertEqual(ev.enum, make_synthetic_session.LENGTH_UNITS_MM)   # mm
        self.assertAlmostEqual(ev.m_per_unit, 1e-3)                          # [m/unit]
        self.assertTrue(ev.corroborated)

    def test_explicit_override_wins_and_is_flagged(self):
        ev = resolve_length_units(self.mesh, override=0)
        self.assertEqual(ev.source, "argument")
        self.assertAlmostEqual(ev.m_per_unit, 1.0)

    def test_unset_control_block_is_not_mistaken_for_a_conflict(self):
        # proto3 cannot distinguish "mesh_control.length_units = 0" from unset, and
        # 0 means meters -- so an empty control block is silence, not a competing claim.
        import spatial_pb2
        quiet = os.path.join(SESSION, "quiet.xcg")
        with open(quiet, "wb") as fout:
            fout.write(spatial_pb2.Topology().SerializeToString())
        evidence = length_unit_evidence(quiet)
        self.assertEqual([e.source for e in evidence], [])      # nothing declared anywhere

    def test_conflicting_declarations_are_reported_not_hidden(self):
        # a topology declaring inches beside a millimetre system header: the winner is
        # still chosen by corroboration, but the disagreement must be visible.
        import spatial_pb2
        topo = spatial_pb2.Topology()
        topo.mesh_control.length_units = 5                      # enum 5 == "in"
        conflicting = os.path.join(self.tree, "Block", "conflict_mesh.xcg")
        with open(conflicting, "wb") as fout:
            fout.write(topo.SerializeToString())
        try:
            evidence = length_unit_evidence(conflicting)
            self.assertEqual({e.source for e in evidence}, {"system:Block", "mesh_control"})
            ev = resolve_length_units(conflicting)
            self.assertEqual(ev.enum, make_synthetic_session.LENGTH_UNITS_MM)  # corroborated wins
            self.assertIn("conflicts with mesh_control", ev.note)
        finally:
            os.remove(conflicting)

    def test_no_declaration_falls_back_to_si_with_a_note(self):
        import spatial_pb2
        lone = os.path.join(SESSION, "orphan.xcg")
        with open(lone, "wb") as fout:
            fout.write(spatial_pb2.Topology().SerializeToString())
        ev = resolve_length_units(lone)
        self.assertEqual(ev.source, "default_SI")
        self.assertIn("assuming", ev.note)


class TestSyntheticAnalyticTruth(unittest.TestCase):
    """Every operator must reproduce its closed-form answer on the synthetic tree."""

    def setUp(self):
        self.tree = os.path.join(SESSION, "SynthTest")
        self.volume_m3 = MANIFEST["volume_m3"]                  # [m^3]

    def _mesh_and_field(self, system, iteration, prop):
        node = discover(self.tree).get(system)
        mesh_path = os.path.join(node.path, MANIFEST["systems"][system]["mesh"])
        ev = resolve_length_units(mesh_path)
        mesh = load_topology(mesh_path, length_units=ev.enum)
        field = load_field(os.path.join(node.path, "_system_data", str(iteration), f"{prop}.xco"),
                           mesh=mesh)
        return mesh, field

    def test_gradient_matches_analytic(self):
        for system in ("Block", "Plug"):
            r = MANIFEST["systems"][system]["ratio_per_iteration"]
            for n in (0, 5):
                mesh, T = self._mesh_and_field(system, n, "Temperature|Value")
                G, _ = nodal_gradient(mesh, T)                   # [K/m]
                want = np.array([10.0, 20.0, 30.0]) * (r ** n)   # [K/m]
                self.assertLess(float(np.abs(G[:, :3] - want).max()), 1e-8, f"{system} n={n}")

    def test_divergence_matches_analytic(self):
        for system in ("Block", "Plug"):
            r = MANIFEST["systems"][system]["ratio_per_iteration"]
            mesh, v = self._mesh_and_field(system, 5, "Velocity|Value")
            div = divergence(mesh, v)                             # [1/s]
            self.assertLess(float(np.abs(div - r ** 5).max()), 1e-9, system)

    def test_net_flux_matches_gauss_exactly(self):
        for system in ("Block", "Plug"):
            r = MANIFEST["systems"][system]["ratio_per_iteration"]
            mesh, v = self._mesh_and_field(system, 5, "Velocity|Value")
            res = face_flux(mesh, v)                              # [m^3/s]
            self.assertTrue(res.closed_surface, system)
            self.assertAlmostEqual(res.net_flux, self.volume_m3 * r ** 5, delta=1e-12, msg=system)

    def test_geometry_area_vectors_close(self):
        # nodal-accumulated boundary areas must sum to zero on a closed surface
        node = discover(self.tree).get("Block")
        mesh_path = os.path.join(node.path, "block_mesh.xcg")
        mesh = load_topology(mesh_path, length_units=resolve_length_units(mesh_path).enum)
        A = load_field(os.path.join(node.path, "_geometry_data", "0", "Area|Normal.xco"), mesh=mesh)
        self.assertEqual(A.components, 3)
        self.assertLess(float(np.abs(A.values.sum(axis=0)).max()), 1e-9)

    def test_manifest_is_consistent_with_files_on_disk(self):
        with open(os.path.join(self.tree, "synthetic_manifest.json"), encoding="utf-8") as fin:
            man = json.load(fin)
        self.assertEqual(man["nodes"], MANIFEST["nodes"])
        for system in ("Block", "Plug"):
            node_dir = os.path.join(self.tree, system)
            self.assertTrue(os.path.isfile(os.path.join(node_dir, f"{system}.xcs")))
            self.assertEqual(len(os.listdir(os.path.join(node_dir, "_system_data"))), man["iterations"])


class TestGeometryScaleAudit(unittest.TestCase):
    """A unit string is a claim; the mesh is evidence -- test the claim."""

    def _audit(self, system_dir):
        mesh_path = os.path.join(system_dir, "block_mesh.xcg")
        mesh = load_topology(mesh_path,
                             length_units=make_synthetic_session.LENGTH_UNITS_MM)
        field = load_field(os.path.join(system_dir, "_geometry_data", "0",
                                        "Area|Normal.xco"), mesh=mesh)
        return geometry_scale_audit(mesh, field)

    def test_si_consistent_geometry_is_cleared(self):
        result = self._audit(CLEAN_MESH)
        self.assertIsNotNone(result)
        self.assertEqual(result["verdict"], "declared_si")
        self.assertLessEqual(result["residual_declared_si"], 1e-6)

    def test_local_units_under_an_si_label_is_flagged(self):
        result = self._audit(LEGACY_MESH)
        self.assertIsNotNone(result)
        self.assertEqual(result["verdict"], "local_units")
        # the tell-tale factor: (mm -> m)^2 == 1e-6, so stored values are ~1e6x SI
        self.assertAlmostEqual(result["implied_scale_vs_si"], 1e6, delta=1.0)
        self.assertLessEqual(result["residual_local_units"], 1e-6)
        self.assertIn("local units squared", result["note"])

    def test_audit_is_reporting_only(self):
        # the audit must never mutate what it measures
        before = self._audit(CLEAN_MESH)
        after = self._audit(CLEAN_MESH)
        self.assertEqual(before["verdict"], after["verdict"])
        self.assertAlmostEqual(before["implied_scale_vs_si"], after["implied_scale_vs_si"])

    def test_non_area_fields_are_not_guessed_at(self):
        mesh = load_topology(os.path.join(CLEAN_MESH, "block_mesh.xcg"), length_units=2)
        scalar = load_field(os.path.join(CLEAN_MESH, "_system_data", "0",
                                         "Temperature|Value.xco"), mesh=mesh)
        self.assertIsNone(geometry_scale_audit(mesh, scalar))       # wrong dimension
        vector = load_field(os.path.join(CLEAN_MESH, "_system_data", "0",
                                         "Velocity|Value.xco"), mesh=mesh)
        self.assertIsNone(geometry_scale_audit(mesh, vector))       # m/s, not m^2


if __name__ == "__main__":
    unittest.main(verbosity=2)
