#!/usr/bin/env python3
"""Build the xc-crosstalk demo project tree under data/demo_project/.

    FSI_Demo/                       parent system (declares all couplings)
      Fluid/Fluid.xcs (+ .json)     faces: zone 1 interface, zone 2 wall patch @ z=+0.05
      Structure/...                 faces: zone 1 identical twin, zone 2 wall patch @ z=0

Couplings:
  fluid-structure-interface  mode 1:1, dofs Pressure+Displacement -- perfect twin (score 100)
  wall-heat                  mode nearest, dof Temperature        -- gapped by design
  ghost-link                 mode 8 (contact), dangling zone id 99 -- broken on purpose
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "bindings" / "python"))

from google.protobuf import json_format

import concept_pb2
import spatial_pb2
import vector_pb2

ROOT = Path(__file__).resolve().parent / "data" / "FSI_Demo"


def quad_patch(zone_id: int, origin: tuple[float, float, float], size: float,
               nx: int, ny: int) -> spatial_pb2.Elements:
    """A regular quad patch in the plane z = origin[2]; centers + areas populated."""
    faces = vector_pb2.Elements()
    for j in range(ny):
        for i in range(nx):
            k = j * nx + i
            faces.element_indices.append(k)
            faces.element_types.append(4)                    # quad4 convention
            faces.element_ids.append(zone_id)
            cx = origin[0] + (i + 0.5) * size
            cy = origin[1] + (j + 0.5) * size
            faces.element_centers.extend([cx, cy, origin[2]])
            faces.element_measures.append(size * size)
    return faces


def make_topology(name: str, patches: list[tuple[int, tuple, float, int, int]]) -> spatial_pb2.Topology:
    topo = spatial_pb2.Topology(name=name, ndim=3)
    for zone_id, origin, size, nx, ny in patches:
        patch = quad_patch(zone_id, origin, size, nx, ny)
        # Merge into faces (one Elements message per collection).
        if not topo.faces.element_indices:
            topo.faces.CopyFrom(patch)
        else:
            base = len(topo.faces.element_indices)
            for field in ("element_indices", "element_types", "element_ids"):
                getattr(topo.faces, field).extend(getattr(patch, field))
            topo.faces.element_centers.extend(patch.element_centers)
            topo.faces.element_measures.extend(patch.element_measures)
    return topo


def make_system(name: str, properties: list[str], children: list[str] | None = None,
                surfaces: list[int] | None = None) -> concept_pb2.System:
    system = concept_pb2.System()
    system.meta.name = name
    system.meta.properties.extend(properties)
    if surfaces:
        system.meta.surfaces.extend(surfaces)
    if children:
        system.children.extend(children)
    model = system.models.add(name=f"{name}-physics")
    model.available_outputs.extend(properties)
    return system


def write_system(directory: Path, system: concept_pb2.System) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{system.meta.name}.xcs").write_bytes(system.SerializeToString())
    (directory / f"{system.meta.name}.json").write_text(
        json_format.MessageToJson(system, preserving_proto_field_name=True, indent=2) + "\n")


def zone(name: str, zone_id: int, dim: int = 2) -> spatial_pb2.Zone:
    return spatial_pb2.Zone(name=name, id=zone_id, dimensionality=dim)


def main() -> int:
    import shutil
    if ROOT.exists():
        shutil.rmtree(ROOT)
    fluid_dir, struct_dir = ROOT / "Fluid", ROOT / "Structure"

    # Fluid: interface zone 1 (2x2 quads of size 1) + wall patch zone 2 lifted 0.05 m.
    write_system(fluid_dir, make_system("Fluid", ["Pressure", "Displacement", "Temperature"],
                                        surfaces=[1, 2]))
    topo = make_topology("Fluid", [(1, (0.0, 0.0, 0.0), 1.0, 2, 2),
                                   (2, (0.0, 0.0, 0.05), 1.0, 2, 2)])
    (fluid_dir / "Fluid.xcg").write_bytes(topo.SerializeToString())

    # Structure: identical twin interface zone 1 + wall patch zone 2 at z=0.
    write_system(struct_dir, make_system("Structure", ["Pressure", "Displacement", "Temperature"],
                                         surfaces=[1, 2]))
    topo = make_topology("Structure", [(1, (0.0, 0.0, 0.0), 1.0, 2, 2),
                                       (2, (0.0, 0.0, 0.0), 1.0, 2, 2)])
    (struct_dir / "Structure.xcg").write_bytes(topo.SerializeToString())

    parent = make_system("FSI_Demo", [], children=["Fluid", "Structure"])
    c = parent.couplings.add(name="fluid-structure-interface")
    c.source_system, c.target_system = "Fluid", "Structure"
    c.source_region.CopyFrom(zone("interface", 1))
    c.target_region.CopyFrom(zone("interface", 1))
    c.sampling_mode, c.dofs[:] = 1, ["Pressure", "Displacement"]
    c.enabled = c.forward = True

    c = parent.couplings.add(name="wall-heat")
    c.source_system, c.target_system = "Fluid", "Structure"
    c.source_region.CopyFrom(zone("wall", 2))
    c.target_region.CopyFrom(zone("wall", 2))
    c.sampling_mode, c.dofs[:] = 2, ["Temperature"]
    c.enabled = c.forward = True

    c = parent.couplings.add(name="ghost-link")          # broken on purpose
    c.source_system, c.target_system = "Fluid", "Structure"
    c.source_region.CopyFrom(zone("nonexistent", 99))
    c.target_region.CopyFrom(zone("interface", 1))
    c.sampling_mode, c.dofs[:] = 8, ["Pressure"]
    c.enabled = c.forward = True

    write_system(ROOT, parent)
    print(f"demo project written to {ROOT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
