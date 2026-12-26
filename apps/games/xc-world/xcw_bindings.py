"""Single source for locating XC-Messages python bindings (house pattern: xctb_bindings).

Prefers app-local generated bindings; falls back to a sibling xc-messages checkout's
canonical bindings/python so the app runs from a bare tree without protoc.
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
CANDIDATES = (
    os.path.join(_HERE, "bindings", "python"),                                   # app-local (protoc 3.20.3)
    os.path.normpath(os.path.join(_HERE, "..", "xc-messages", "bindings", "python")),  # sibling checkout
    os.path.normpath(os.path.join(_HERE, "..", "..", "xc-messages", "bindings", "python")),
)


def ensure_on_path() -> str:
    for cand in CANDIDATES:
        if os.path.isdir(cand):
            if cand not in sys.path:
                sys.path.insert(0, cand)
            return cand
    raise ImportError("no XC-Messages python bindings found; looked in: " + ", ".join(CANDIDATES))


BINDINGS_DIR = ensure_on_path()

import spatial_pb2   # noqa: E402
import vector_pb2    # noqa: E402
import concept_pb2   # noqa: E402
import meta_pb2      # noqa: E402

Shape = spatial_pb2.Shape
Topology = spatial_pb2.Topology
Elements = vector_pb2.Elements
Vector64 = vector_pb2.Vector64
Record64 = vector_pb2.Record64
Extrema = vector_pb2.Extrema
System = concept_pb2.System
GraphicsControl = meta_pb2.GraphicsControl

__all__ = ["ensure_on_path", "BINDINGS_DIR", "spatial_pb2", "vector_pb2", "concept_pb2", "meta_pb2",
           "Shape", "Topology", "Elements", "Vector64", "Record64", "Extrema", "System", "GraphicsControl"]
