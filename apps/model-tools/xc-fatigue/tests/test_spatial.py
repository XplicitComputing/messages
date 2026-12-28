"""Spatial hot-spot tests -- per-node damage, zones, ranking."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import meta_pb2  # noqa: E402
import spatial_pb2  # noqa: E402
import vector_pb2  # noqa: E402
from xcfatigue.io import IOError_, load_vector64, save_vector64  # noqa: E402
from xcfatigue.sn import SNTable  # noqa: E402
from xcfatigue.spatial import (assess_nodes, derive_zones, load_meta_zones, node_ids,  # noqa: E402
                               rank_hotspots, read_history_bundle, resolve_zones,
                               zone_summary)
from xcfatigue.spatial import load_topology  # noqa: E402

TABLE = SNTable([(1e3, 400.0), (1e6, 100.0)])
# Node -> amplitude; node 2 is the hot spot by construction.
AMPLITUDES = {0: 150.0, 1: 200.0, 2: 250.0, 3: 120.0}


def _history_msg(amplitude):
    msg = vector_pb2.Vector64()
    msg.components, msg.interleaved, msg.units = 1, True, "Pa"
    msg.values.extend([-amplitude, amplitude, -amplitude, amplitude, -amplitude])
    return msg


def _build_fixture(tmp):
    topo = spatial_pb2.Topology()
    topo.name = "fixture-4node"
    topo.ndim = 3
    topo.nodes.element_indices.extend([0, 1, 2, 3])
    topo.nodes.element_ids.extend([0, 0, 1, 1])  # region 1 = the hot pair
    mesh = Path(tmp) / "mesh.xcg"
    with open(mesh, "wb") as fout:
        fout.write(topo.SerializeToString())
    bundle = Path(tmp) / "histories"
    bundle.mkdir()
    for node_id, amp in AMPLITUDES.items():
        save_vector64(_history_msg(amp), str(bundle / f"{node_id}.xco"))
    curve = vector_pb2.Vector64()
    curve.components, curve.interleaved, curve.units = 2, True, "Pa"
    curve.values.extend([1e3, 400.0, 1e6, 100.0])
    save_vector64(curve, str(Path(tmp) / "sn.xco"))
    meta = meta_pb2.Meta()
    meta.name = "fixture-meta"
    visual = meta.media.add()
    visual.region.name = "hot_spot"
    visual.region.id = 1
    visual.region.dimensionality = 0
    visual.region.elements.extend([2, 3])
    meta_path = Path(tmp) / "meta.xcm"
    with open(meta_path, "wb") as fout:
        fout.write(meta.SerializeToString())
    return mesh, bundle, Path(tmp) / "sn.xco", meta_path


class TestSpatial(unittest.TestCase):
    def test_node_census_and_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            mesh, bundle, _, _ = _build_fixture(tmp)
            self.assertEqual(node_ids(load_topology(str(mesh))), [0, 1, 2, 3])
            histories = read_history_bundle(str(bundle), [0, 1, 2, 3])
            self.assertEqual(sorted(histories), [0, 1, 2, 3])

    def test_missing_history_is_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, bundle, _, _ = _build_fixture(tmp)
            (bundle / "2.xco").unlink()
            with self.assertRaises(IOError_):
                read_history_bundle(str(bundle), [0, 1, 2, 3])

    def test_hotspot_ranking_and_zone_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            mesh, bundle, _, _ = _build_fixture(tmp)
            results = assess_nodes(read_history_bundle(str(bundle), [0, 1, 2, 3]),
                                   TABLE, method="none")
            self.assertEqual(rank_hotspots(results)[0].node_id, 2)
            # Damage strictly decreases with amplitude here.
            damages = {r.node_id: r.damage_per_block for r in results}
            self.assertGreater(damages[2], damages[1])
            self.assertGreater(damages[1], damages[0])
            self.assertGreater(damages[0], damages[3])
            zones = derive_zones(load_topology(str(mesh)))
            summary = {z["name"]: z for z in zone_summary(zones, results)}
            self.assertEqual(summary["nodes/region 1"]["worst_node"], 2)
            self.assertAlmostEqual(summary["nodes/region 1"]["max_damage"], damages[2])
            self.assertAlmostEqual(
                summary["nodes/region 1"]["mean_damage"], (damages[2] + damages[3]) / 2)

    def test_derive_zones_groups_by_element_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            mesh, _, _, _ = _build_fixture(tmp)
            zones = derive_zones(load_topology(str(mesh)))
            self.assertEqual([(z.name, z.elements) for z in zones],
                             [("nodes/region 0", [0, 1]), ("nodes/region 1", [2, 3])])

    def test_derive_zones_absent_ids_is_single_region(self):
        topo = spatial_pb2.Topology()
        topo.nodes.element_indices.extend([5, 6])
        zones = derive_zones(topo)
        self.assertEqual([(z.name, z.elements) for z in zones],
                         [("nodes/region 0", [5, 6])])

    def test_derive_zones_mismatched_ids_is_error(self):
        topo = spatial_pb2.Topology()
        topo.nodes.element_indices.extend([0, 1, 2])
        topo.nodes.element_ids.extend([0, 1])
        with self.assertRaises(IOError_):
            derive_zones(topo)

    def test_meta_zones_override_implicit(self):
        with tempfile.TemporaryDirectory() as tmp:
            mesh, _, _, meta_path = _build_fixture(tmp)
            zones, source = resolve_zones(load_topology(str(mesh)), str(meta_path))
            self.assertEqual(source, "explicit:Meta")
            self.assertEqual([(z.name, z.elements) for z in zones],
                             [("hot_spot", [2, 3])])

    def test_meta_zone_rejects_unknown_node(self):
        with tempfile.TemporaryDirectory() as tmp:
            meta = meta_pb2.Meta()
            meta.media.add().region.elements.extend([99])
            path = Path(tmp) / "bad.xcm"
            path.write_bytes(meta.SerializeToString())
            with self.assertRaises(IOError_):
                load_meta_zones(str(path), {0, 1, 2, 3})

    def test_cli_hotspots_writes_damage_vector(self):
        with tempfile.TemporaryDirectory() as tmp:
            mesh, bundle, curve, meta_path = _build_fixture(tmp)
            out = Path(tmp) / "damage.xco"
            proc = subprocess.run(
                [sys.executable, str(HERE / "xc-fatigue.py"), "hotspots", str(mesh),
                 "--histories", str(bundle), "--curve", str(curve),
                 "--method", "none", "--meta", str(meta_path), "--out", str(out)],
                capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            msg = load_vector64(str(out))
            self.assertEqual(msg.components, 1)
            self.assertEqual(len(msg.values), 4)  # one per node, mesh order
            self.assertEqual(max(range(4), key=lambda i: msg.values[i]), 2)


if __name__ == "__main__":
    unittest.main()
