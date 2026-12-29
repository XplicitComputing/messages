"""Deterministic synthetic fixtures, built only from protobuf messages.

No demo mesh is fabricated from thin air in the sense of pretending to be a
server export — these are hand-authored minimal topologies (one TET4) whose
counts are known exactly, so classification tests have ground truth. Fields
are synthesized; geometry counts are asserted by construction.
"""
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent.parent
if str(_HERE / "bindings" / "python") not in sys.path:
    sys.path.insert(0, str(_HERE / "bindings" / "python"))

import concept_pb2  # noqa: E402
import spatial_pb2  # noqa: E402
import vector_pb2   # noqa: E402


def _write(path: Path, msg) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(msg.SerializeToString())


def _channel(name: str, units: str, values: list[float]) -> vector_pb2.Vector64:
    ch = vector_pb2.Vector64(name=name, components=1, units=units)
    ch.values.extend(values)
    return ch


def _air(temperature: float) -> vector_pb2.Record64:
    pc = vector_pb2.Record64(name="Air", length_units=2)  # mm
    pc.data.extend([_channel("MolarMass", "kg/mol", [0.02897]),
                    _channel("Temperature|Reference", "K", [temperature])])
    return pc


def _script(name: str, algorithms: list[str]) -> concept_pb2.Script:
    script = concept_pb2.Script(name=name)
    for algo in algorithms:
        cmd = script.sequence.add()
        cmd.function.name = algo
    return script


def _tetra_topology() -> spatial_pb2.Topology:
    topo = spatial_pb2.Topology(name="SubA", ndim=3)
    nodes = topo.nodes
    nodes.element_indices.extend([0, 1, 2, 3])
    nodes.node_indices.extend([0, 1, 2, 3])
    nodes.element_centers.extend([0.0, 0.0, 0.0, 1.0, 0.0, 0.0,
                                  0.0, 1.0, 0.0, 0.0, 0.0, 1.0])
    faces = topo.faces
    faces.element_indices.extend([0, 1, 2, 3])
    faces.element_types.extend([1, 1, 1, 1])          # TRI3 placeholder enum value
    faces.node_indices.extend([0, 2, 1, 0, 1, 3, 1, 2, 3, 2, 0, 3])
    cells = topo.cells
    cells.element_indices.extend([0])
    cells.element_types.extend([2])                   # TET4 placeholder enum value
    cells.node_indices.extend([0, 1, 2, 3])
    return topo


def _field(name: str, units: str, values: list[float]) -> vector_pb2.Vector64:
    f = vector_pb2.Vector64(name=name, components=1, units=units)
    f.values.extend(values)
    f.size_hint.extend([len(values), 1])
    return f


def build_sample_tree(root_dir: Path) -> Path:
    """Root Demo with children SubA (geometry + fields) and SubB (script only)."""
    root_dir = Path(root_dir)
    demo = concept_pb2.System()
    demo.meta.name = "Demo"
    demo.meta.series = "_system_data"
    demo.children.extend(["SubA", "SubB"])
    demo.script.append(_script("main", ["create_mesh", "solve_flow"]))
    demo.physical_constants.CopyFrom(_air(273.15))
    _write(root_dir / "Demo.xcs", demo)

    sub_a = concept_pb2.System()
    sub_a.meta.name = "SubA"
    sub_a.meta.series = "_system_data"
    sub_a.script.append(_script("main", ["compute_distance"]))
    sub_a.physical_constants.CopyFrom(_air(280.0))  # differs from root: rollup/diff bait
    sub_a.referenced_files.append("SubA.xcg")
    _write(root_dir / "SubA" / "SubA.xcs", sub_a)
    _write(root_dir / "SubA" / "SubA.xcg", _tetra_topology())
    _write(root_dir / "SubA" / "_geometry_data" / "0" / "Distance.xco",
           _field("Distance", "[m]", [0.0, 1.0, 1.0, 1.4142135623730951]))
    _write(root_dir / "SubA" / "_system_data" / "0" / "Temperature.xco",
           _field("Temperature", "K", [273.15, 274.0, 275.5, 276.0]))

    sub_b = concept_pb2.System()
    sub_b.meta.name = "SubB"
    sub_b.script.append(_script("main", ["idle"]))
    _write(root_dir / "SubB" / "SubB.xcs", sub_b)
    return root_dir


def _prism_topology() -> spatial_pb2.Topology:
    """6 nodes / 5 faces / 1 cell — counts distinct, so a 6-record field is
    unambiguously node-indexed (unlike the tetra's 4 == 4)."""
    topo = spatial_pb2.Topology(name="Clean", ndim=3)
    topo.nodes.element_indices.extend(range(6))
    topo.nodes.node_indices.extend(range(6))
    topo.nodes.element_centers.extend([0.0, 0.0, 0.0, 1.0, 0.0, 0.0,
                                       0.0, 1.0, 0.0, 0.0, 0.0, 1.0,
                                       1.0, 1.0, 1.0, 2.0, 0.0, 0.0])
    topo.faces.element_indices.extend(range(5))
    topo.faces.element_types.extend([1, 1, 3, 3, 3])
    topo.faces.node_indices.extend([0, 1, 2, 3, 4, 5, 0, 1, 3, 4, 1, 2, 4, 5, 2, 5, 0, 3])
    topo.cells.element_indices.extend([0])
    topo.cells.element_types.extend([6])
    topo.cells.node_indices.extend([0, 1, 2, 3, 4, 5])
    return topo


def build_clean_tree(root_dir: Path) -> Path:
    """Single system with geometry + one node-indexed field; expected exit 0."""
    root_dir = Path(root_dir)
    sys_msg = concept_pb2.System()
    sys_msg.meta.name = root_dir.name
    sys_msg.script.append(_script("main", ["compute_distance"]))
    sys_msg.physical_constants.CopyFrom(_air(273.15))
    sys_msg.referenced_files.append(f"{root_dir.name}.xcg")
    _write(root_dir / f"{root_dir.name}.xcs", sys_msg)
    _write(root_dir / f"{root_dir.name}.xcg", _prism_topology())
    _write(root_dir / "_geometry_data" / "0" / "Distance.xco",
           _field("Distance", "[m]", [0.0, 1.0, 2.0, 3.0, 4.0, 5.0]))
    return root_dir
