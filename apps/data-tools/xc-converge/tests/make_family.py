#!/usr/bin/env python3
"""Synthetic refinement family with an analytically known answer.

Domain: the flat unit square triangulated at n x n cells (two triangles per cell, shared
vertices, so welded and geometrically exact).  Field: phi(x) = 1 + x^2, whose surface
integral over [0,L]x[0,W] is W*(L + L^3/3) = 4/3 for the unit square.

Vertex-lumped quadrature is exact for linear fields and O(h^2) here, so a correct pipeline
must report p ~ 2 and extrapolate nearer the truth than any single level.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "bindings" / "python"))

import concept_pb2                                        # noqa: E402
import spatial_pb2                                       # noqa: E402
import vector_pb2                                        # noqa: E402

QOI = "Temperature"
UNITS = "K"
TRIANGLE_TYPE, POINT_TYPE = 20, 1


def exact_integral(length: float = 1.0, width: float = 1.0) -> float:
    return width * (length + length ** 3 / 3.0)


def _square_mesh(n: int, length: float = 1.0):
    coords, index = [], {}
    for j in range(n + 1):
        for i in range(n + 1):
            index[(i, j)] = len(coords)
            coords.append((length * i / n, j / n, 0.0))
    tris = []
    for j in range(n):
        for i in range(n):
            a, b = index[(i, j)], index[(i + 1, j)]
            c, d = index[(i + 1, j + 1)], index[(i, j + 1)]
            tris += [(a, b, c), (a, c, d)]
    return coords, tris


def write_level(directory: Path, name: str, n: int, length: float = 1.0) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    coords, tris = _square_mesh(n, length)

    system = concept_pb2.System()
    system.meta.name = name
    system.meta.length_units = 0                     # metres: the SI-first default
    (directory / f"{name}.xcs").write_bytes(system.SerializeToString())

    t = spatial_pb2.Topology()
    t.name, t.ndim, t.type = f"{name}.xcg", 3, 13
    t.nodes.element_types.extend([POINT_TYPE] * len(coords))
    t.nodes.node_indices.extend(range(len(coords)))
    t.nodes.element_centers.extend(c for xyz in coords for c in xyz)
    t.faces.element_types.extend([TRIANGLE_TYPE] * len(tris))
    t.faces.node_indices.extend(k for tri in tris for k in tri)
    (directory / f"{name}.xcg").write_bytes(t.SerializeToString())

    field_dir = directory / "_geometry_data" / "0"
    field_dir.mkdir(parents=True, exist_ok=True)
    vec = vector_pb2.Vector64()
    vec.name, vec.components, vec.units = QOI, 1, UNITS
    vec.interleaved = True                           # decision C: say what the payload is
    vec.values.extend(1.0 + xyz[0] ** 2 for xyz in coords)
    (field_dir / f"{QOI}.xco").write_bytes(vec.SerializeToString())
    return directory


def build_family(root: Path, levels=(8, 16, 32)) -> list[Path]:
    return [write_level(Path(root) / f"level_{n}", f"level_{n}", n) for n in sorted(levels)]


if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("family")
    paths = build_family(out)
    print(f"wrote {len(paths)} levels under {out}; exact integral = {exact_integral():.12f}")
