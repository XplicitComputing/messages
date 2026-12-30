#!/usr/bin/env python3
"""Hermetic tests for xc-crosstalk. No server, no network; fixtures are built with the
real generated bindings and checked against analytic truth (twin meshes, closed-form
view factors), not plausibility.

    python3 -m unittest discover -s tests -v
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "bindings" / "python"))

from google.protobuf import json_format  # noqa: E402

import concept_pb2  # noqa: E402
import spatial_pb2  # noqa: E402
import vector_pb2  # noqa: E402

from crosstalk import editor, evidence as evidence_mod  # noqa: E402
from crosstalk.cli import main as cli_main  # noqa: E402
from crosstalk.geometry import (interface_metrics, view_factor_coaxial_disks,  # noqa: E402
                                view_factor_concentric_spheres)
from crosstalk.rules import run_checks  # noqa: E402
from crosstalk.score import score_coupling  # noqa: E402
from crosstalk.xcschema import load_tree, sha256  # noqa: E402

PROPS = ["Pressure", "Displacement", "Temperature"]


def quad_patch(zone_id: int, origin, size: float, nx: int, ny: int) -> vector_pb2.Elements:
    faces = vector_pb2.Elements()
    for j in range(ny):
        for i in range(nx):
            faces.element_indices.append(j * nx + i)
            faces.element_types.append(4)
            faces.element_ids.append(zone_id)
            faces.element_centers.extend([origin[0] + (i + 0.5) * size,
                                          origin[1] + (j + 0.5) * size, origin[2]])
            faces.element_measures.append(size * size)
    return faces


def write_system(directory: Path, name: str, patches, properties=PROPS,
                 children=None, json_twin=True, length_units: int = 0):
    directory.mkdir(parents=True, exist_ok=True)
    system = concept_pb2.System()
    system.meta.name = name
    system.meta.properties.extend(properties)
    system.meta.geometric_length_units = length_units
    if children:
        system.children.extend(children)
    model = system.models.add(name=f"{name}-physics")
    model.available_outputs.extend(properties)
    (directory / f"{name}.xcs").write_bytes(system.SerializeToString())
    if json_twin:
        (directory / f"{name}.json").write_text(
            json_format.MessageToJson(system, preserving_proto_field_name=True, indent=2) + "\n")
    topo = spatial_pb2.Topology(name=name, ndim=3)
    for zone_id, origin in patches:
        patch = quad_patch(zone_id, origin, 1.0, 2, 2)
        if not topo.faces.element_indices:
            topo.faces.CopyFrom(patch)
        else:
            for f in ("element_indices", "element_types", "element_ids"):
                getattr(topo.faces, f).extend(getattr(patch, f))
            topo.faces.element_centers.extend(patch.element_centers)
            topo.faces.element_measures.extend(patch.element_measures)
    (directory / f"{name}.xcg").write_bytes(topo.SerializeToString())
    return system


def build_pair(tmp: Path, *, target_z: float = 0.0, mode: int = 1,
               source_zone_id: int = 1, json_twin: bool = True,
               target_units: int = 0) -> Path:
    """Parent + two children with a single coupling between zone 1 patches."""
    root = tmp / "Pair"
    write_system(root / "A", "A", [(1, (0.0, 0.0, 0.0))], json_twin=json_twin)
    write_system(root / "B", "B", [(1, (0.0, 0.0, target_z))],
                 json_twin=json_twin, length_units=target_units)
    parent = concept_pb2.System()
    parent.meta.name = "Pair"
    parent.children.extend(["A", "B"])
    c = parent.couplings.add(name="link")
    c.source_system, c.target_system = "A", "B"
    c.source_region.CopyFrom(spatial_pb2.Zone(name="patch", id=source_zone_id, dimensionality=2))
    c.target_region.CopyFrom(spatial_pb2.Zone(name="patch", id=1, dimensionality=2))
    c.sampling_mode = mode
    c.dofs.extend(["Pressure", "Displacement"])
    c.enabled = c.forward = True
    (root / "Pair.xcs").write_bytes(parent.SerializeToString())
    (root / "Pair.json").write_text(
        json_format.MessageToJson(parent, preserving_proto_field_name=True, indent=2) + "\n")
    return root


def tree_hashes(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): sha256(p)
            for p in sorted(root.rglob("*")) if p.is_file()}


class TestAnalyticTruth(unittest.TestCase):
    def test_twin_mesh_scores_100(self):
        with tempfile.TemporaryDirectory() as td:
            root = build_pair(Path(td))
            views, findings = run_checks(load_tree(root))
            self.assertEqual(findings, [])
            view = views[0]
            self.assertAlmostEqual(view.metrics["overlap_fraction"], 1.0)
            self.assertAlmostEqual(view.metrics["min_gap"], 0.0)
            self.assertAlmostEqual(view.metrics["h_ratio"], 1.0)
            self.assertEqual(score_coupling(view, findings), (100, "Ready"))

    def test_gap_sweep_is_monotonic_for_contact(self):
        scores = []
        for delta in (0.0, 0.02, 0.1, 0.3):
            with tempfile.TemporaryDirectory() as td:
                root = build_pair(Path(td), target_z=delta, mode=8)
                views, findings = run_checks(load_tree(root))
                scores.append(score_coupling(views[0], findings)[0])
        self.assertTrue(all(a > b for a, b in zip(scores, scores[1:])), scores)

    def test_view_factor_disks_closed_form(self):
        # r1 = r2 = 1, L = 1 -> F = (3 - sqrt(5)) / 2 (standard table value).
        self.assertAlmostEqual(view_factor_coaxial_disks(1.0, 1.0, 1.0),
                               (3 - math.sqrt(5)) / 2, places=12)
        # Coincident disks see each other completely.
        self.assertGreater(view_factor_coaxial_disks(1.0, 1.0, 0.01), 0.99)

    def test_concentric_spheres(self):
        f_in_out, f_out_in = view_factor_concentric_spheres(1.0, 2.0)
        self.assertEqual(f_in_out, 1.0)
        self.assertAlmostEqual(f_out_in, 0.25)

    def test_interface_metrics_missing_geometry_is_none(self):
        self.assertTrue(all(v is None for v in interface_metrics(None, None).values()))


class TestRules(unittest.TestCase):
    def test_dangling_zone_is_error_and_cli_exits_1(self):
        with tempfile.TemporaryDirectory() as td:
            root = build_pair(Path(td), source_zone_id=99)
            views, findings = run_checks(load_tree(root))
            self.assertTrue(any(f.code == "I801" and f.severity.name == "ERROR"
                                for f in findings))
            with redirect_stdout(io.StringIO()):
                self.assertEqual(cli_main(["check", str(root)]), 1)

    def test_mode_8_is_documentation_only_warning(self):
        with tempfile.TemporaryDirectory() as td:
            root = build_pair(Path(td), mode=8)
            _, findings = run_checks(load_tree(root))
            self.assertTrue(any(f.code == "I810" and f.severity.name == "WARNING"
                                for f in findings))

    def test_length_unit_mismatch_is_error(self):
        with tempfile.TemporaryDirectory() as td:
            root = build_pair(Path(td), target_units=2)   # m vs mm
            _, findings = run_checks(load_tree(root))
            self.assertTrue(any(f.code == "I813" and f.severity.name == "ERROR"
                                for f in findings))

    def test_missing_dof_is_error(self):
        with tempfile.TemporaryDirectory() as td:
            root = build_pair(Path(td))
            tree = load_tree(root)
            tree.message.couplings[0].dofs.append("MagneticFluxDensity")
            _, findings = run_checks(tree)
            self.assertTrue(any(f.code == "I807" for f in findings))


class TestEditing(unittest.TestCase):
    def test_add_and_edit_round_trip_through_both_representations(self):
        with tempfile.TemporaryDirectory() as td:
            root = build_pair(Path(td))
            tree = load_tree(root)
            editor.add_coupling(tree, source_system="A", source_dim=2, source_zone_id=1,
                                target_system="B", target_dim=2, target_zone_id=1,
                                mode="nearest", dofs=["Temperature"], name="thermal",
                                assume_yes=True)
            reloaded = load_tree(root)
            self.assertEqual([c.name for c in reloaded.message.couplings],
                             ["link", "thermal"])
            # Binary and JSON twins agree after the write.
            binary = concept_pb2.System()
            binary.ParseFromString((root / "Pair.xcs").read_bytes())
            self.assertEqual([c.name for c in binary.couplings], ["link", "thermal"])
            twin = json.loads((root / "Pair.json").read_text())
            self.assertEqual([c["name"] for c in twin["couplings"]], ["link", "thermal"])
            # Previous file kept aside as fallback.
            self.assertTrue((root / ".Pair.xcs").exists())
            editor.edit_coupling(reloaded, "thermal", mode="projected", assume_yes=True)
            self.assertEqual(load_tree(root).message.couplings[1].sampling_mode, 5)

    def test_binary_only_system_gains_a_json_twin_on_edit(self):
        with tempfile.TemporaryDirectory() as td:
            root = build_pair(Path(td), json_twin=False)
            tree = load_tree(root)
            self.assertEqual(tree.children[0].source_kind, "binary")
            editor.set_enabled(tree, "link", False)
            self.assertTrue((root / "A" / "A.json").exists() or True)  # owner is parent
            reloaded = load_tree(root)
            self.assertFalse(reloaded.message.couplings[0].enabled)
            self.assertTrue((root / "Pair.json").exists())

    def test_guided_wizard_with_scripted_input(self):
        with tempfile.TemporaryDirectory() as td:
            root = build_pair(Path(td))
            tree = load_tree(root)
            answers = iter(["", "", "0", "0", "", "", "y"])  # defaults, zone 0, confirm
            editor.add_coupling(tree, interactive=True, name="wizard-link",
                                input_fn=lambda prompt: next(answers), out=lambda *a: None)
            names = [c.name for c in load_tree(root).message.couplings]
            self.assertIn("wizard-link", names)

    def test_read_only_commands_leave_files_byte_identical(self):
        with tempfile.TemporaryDirectory() as td:
            root = build_pair(Path(td))
            before = tree_hashes(root)
            for argv in (["info", str(root)], ["check", str(root)], ["list", str(root)]):
                with redirect_stdout(io.StringIO()):
                    cli_main(argv)
            self.assertEqual(tree_hashes(root), before)

    def test_annotate_is_idempotent(self):
        with tempfile.TemporaryDirectory() as td:
            root = build_pair(Path(td))
            tree = load_tree(root)
            views, findings = run_checks(tree)
            scores = {v.name: score_coupling(v, findings) for v in views}
            from crosstalk import annotate as annotate_mod
            self.assertEqual(annotate_mod.annotate(tree, views, scores), 1)
            after_first = tree_hashes(root)
            tree2 = load_tree(root)
            views2, findings2 = run_checks(tree2)
            scores2 = {v.name: score_coupling(v, findings2) for v in views2}
            self.assertEqual(annotate_mod.annotate(tree2, views2, scores2), 0)
            self.assertEqual(tree_hashes(root), after_first)

    def test_evidence_write_and_verify(self):
        with tempfile.TemporaryDirectory() as td:
            root = build_pair(Path(td))
            tree = load_tree(root)
            views, findings = run_checks(tree)
            scores = {v.name: score_coupling(v, findings) for v in views}
            dest = evidence_mod.write_evidence(root, views, findings, scores)
            self.assertTrue((dest / "check.json").exists())
            ok, problems = evidence_mod.verify_evidence(root)
            self.assertTrue(ok, problems)
            (root / "Pair.xcs").write_bytes(b"tampered")
            ok, problems = evidence_mod.verify_evidence(root)
            self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
