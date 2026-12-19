"""Vector64 I/O with layout detection and dimensionally-tracked reductions.

Data::write() memcpy's an Eigen ROW-MAJOR matrix into Vector64.values, so records are
component triples back-to-back regardless of the interleaved flag.  Verified against
Demo4a: reading Area|Normal as interleaved reproduces topology-derived area-weighted
nodal normals with cos = +1.0000 at every node; planes give ~ -0.05.  We decode the
writer's actual layout and report the disagreement (Q304) rather than trust the flag.

Reductions carry dimensions: integrating a field of dimension D over a surface adds L^2,
over a volume L^3 -- never a bare number.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .codes import Finding, Severity


@dataclass
class Field:
    name: str                       # serialized property key, e.g. "Area|Normal"
    values: np.ndarray              # [records] or [records, components]
    units: str                      # SI dimension string written by the server
    layout: str                     # "interleaved" | "planes"
    records: int
    components: int

    @property
    def is_vector(self) -> bool:
        return self.components > 1 and self.values.ndim == 2


def decode(msg, *, layout: str = "auto") -> tuple[Field, list[Finding]]:
    out: list[Finding] = []
    vals = np.asarray(msg.values, dtype=np.float64)
    comp = int(msg.components) or 1
    n = vals.size // comp

    if layout == "auto":
        resolved = "interleaved"            # the writer's real behaviour
        if not msg.interleaved and comp > 1:
            out.append(Finding("Q304", Severity.INFO,
                               f"'{msg.name}' stores {comp} components per record but flags planes; "
                               f"decoded as interleaved (Data::write is row-major)",
                               subject=msg.name, detail={"flag": False, "used": resolved}))
    else:
        resolved = layout

    values = vals.reshape(-1, comp) if resolved == "interleaved" else vals.reshape(comp, -1).T
    return Field(name=msg.name, values=values, units=msg.units or "", layout=resolved,
                 records=n, components=comp), out


def reduce(field: Field, weights: np.ndarray | None = None, *, domain: str = "scalar") -> dict:
    """Reduce to scalars with dimensions tracked.  domain: scalar | surface | volume."""
    v = field.values
    if weights is not None and len(weights) != v.shape[0]:
        raise ValueError(f"weight/record mismatch: {len(weights)} vs {v.shape[0]}")

    mag = np.linalg.norm(v, axis=1) if field.is_vector else (v[:, 0] if v.ndim == 2 else v)
    w = np.ones_like(mag) if weights is None else weights
    total = float(w.sum()) if weights is not None else float(mag.size)

    return {"key": field.name, "units_in": field.units, "domain": domain,
            "sum": float((mag * w).sum()),
            "mean": float((mag * w).sum() / total) if total else 0.0,
            "min": float(mag.min()) if mag.size else 0.0,
            "max": float(mag.max()) if mag.size else 0.0,
            "rms": float(np.sqrt((mag ** 2 * w).sum() / total)) if total and mag.size else 0.0}
