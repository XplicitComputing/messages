"""
xclab.fields -- load XC-Messages Vector64 (*.xco) into an analysis-ready Field.

Layout convention
-----------------
The de-facto convention demonstrated by the messages repository's own
examples (examples/hello_vector) is per-node channel interleaving:
    [c0_n0, c1_n0, ..., c0_n1, c1_n1, ...]   i.e. shape (N, C)
This module stores all fields in that layout internally. Resolution order:
  1. explicit layout argument ("interleaved" | "planar");
  2. the message's 'interleaved' flag when set true;
  3. the size_hint pair [a, b] when it disambiguates against a known node
     count (a == N_nodes -> interleaved, b == N_nodes -> planar);
  4. per-node interleaving (the examples convention).
"""

from __future__ import annotations

import os

import numpy as np

import vector_pb2  # generated XC-Messages binding (see bindings/python)

from .units import Unit, parse_units


class FieldError(ValueError):
    """A Vector64 file could not be interpreted as a field."""


class Field:
    """Nodal field data: values[n, c] is component c at node n.

    units      : parsed unit of the stored values (dimensionless if unset)
    components : C
    values     : (N, C) float64 array, per-node interleaved
    layout     : layout as found in the file ("interleaved" | "planar")
    """

    def __init__(self):
        self.name: str = ""
        self.units: Unit = Unit()
        self.components: int = 1
        self.values: np.ndarray = np.zeros((0, 1))
        self.layout: str = "interleaved"
        self.comment: str = ""
        self.revision_major: int = 0
        self.revision_minor: int = 0

    @property
    def n_nodes(self) -> int:
        return int(self.values.shape[0])

    def channel(self, i: int) -> np.ndarray:
        """Component i as a 1-D array over nodes."""
        if not (0 <= i < self.components):
            raise FieldError(f"component {i} out of range [0, {self.components})")
        return self.values[:, i]

    def to_message(self) -> "vector_pb2.Vector64":
        """Serialize back into a Messages::Vector64 (per-node interleaved)."""
        msg = vector_pb2.Vector64()
        msg.name = self.name
        msg.components = self.components
        msg.units = self.units.to_string()
        msg.comment = self.comment
        msg.interleaved = True  # be explicit about the layout we write
        msg.revision.major_rev = self.revision_major
        msg.revision.minor_rev = self.revision_minor
        n, c = self.values.shape
        msg.size_hint.extend([n, c])
        msg.values.extend(self.values.reshape(-1).tolist())
        return msg

    def summary(self) -> dict:
        v = self.values
        return {
            "name": self.name,
            "units": self.units.to_string(),
            "dimension": self.units.dimension_string(),
            "components": self.components,
            "nodes": self.n_nodes,
            "layout": self.layout,
            "min": float(v.min()),
            "max": float(v.max()),
        }


def load_field(path: str, mesh=None, layout: str = "auto") -> Field:
    """Load a Messages::Vector64 from an *.xco file into a Field.

    mesh   : optional Mesh used to validate the node count and disambiguate
             the layout via size_hint.
    layout : "auto" | "interleaved" | "planar".
    """
    if not os.path.isfile(path):
        raise FieldError(f"no such file: {path}")
    with open(path, "rb") as fin:
        msg = vector_pb2.Vector64()
        msg.ParseFromString(fin.read())

    f = Field()
    f.name = msg.name or os.path.basename(path)
    f.components = int(msg.components) if msg.components else 1
    f.comment = msg.comment
    f.revision_major = int(msg.revision.major_rev)
    f.revision_minor = int(msg.revision.minor_rev)
    f.units = parse_units(msg.units)

    L = len(msg.values)
    if L == 0 or L % f.components != 0:
        raise FieldError(
            f"{path}: value count {L} is not a multiple of components={f.components}"
        )
    n = L // f.components
    flat = np.asarray(msg.values, dtype=np.float64)

    # resolve layout (see module docstring)
    if layout in ("interleaved", "planar"):
        f.layout = layout
    elif msg.interleaved:
        f.layout = "interleaved"
    else:
        hint = list(msg.size_hint)
        resolved = None
        if mesh is not None and len(hint) == 2 and hint[0] * hint[1] == L:
            if hint[0] == mesh.n_nodes and hint[1] == f.components:
                resolved = "interleaved"
            elif hint[1] == mesh.n_nodes and hint[0] == f.components:
                resolved = "planar"
        f.layout = resolved or "interleaved"  # examples convention

    if f.layout == "interleaved":
        f.values = flat.reshape(n, f.components)
    else:
        f.values = flat.reshape(f.components, n).T

    if mesh is not None and f.n_nodes != mesh.n_nodes:
        raise FieldError(
            f"{path}: field has {f.n_nodes} nodes but the mesh has {mesh.n_nodes}"
        )
    return f