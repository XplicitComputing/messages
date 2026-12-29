"""Vector64 (*.xco) reader — same surgical wire lane as xcsedit, no bindings required.

Schema (vector.proto): Vector64 { name=1 str · components=2 varint · interleaved=3 bool ·
revision=4 msg · units=5 str · comment=6 str · offset=9 varint · values=10 packed double · size_hint=11 }

Production-verified (M0/M1 probes): Area|Normal.xco payload = 8 B × 3 comp × 179,964 nodes
exactly; rows are major-order triples regardless of the interleaved flag — converge documented
that Data::write() historically left the flag false while storing triples, so we decode by
component count and never trust the flag alone.

Units ride along as strings ("m^2", "kg/(m s)", ...); harvest normalizes to SI via a small
explicit registry and records raw values when a unit string is unknown (S404 INFO — never guess).
"""
from __future__ import annotations

from pathlib import Path

from . import xcsedit as X


class Vector64:
    __slots__ = ("name", "units", "components", "values", "comment")

    def __init__(self, name="", units="", components=1, values=None, comment=""):
        self.name = name
        self.units = units
        self.components = max(1, int(components or 1))   # proto3 absent/0 ⇒ treat as scalar (documented)
        self.values = list(values or [])                 # IEEE-754 binary64 payload, flat
        self.comment = comment

    @property
    def rows(self):
        """Row-major view when components > 1; else the flat values."""
        if self.components == 1:
            return self.values
        c = self.components
        return [self.values[i:i + c] for i in range(0, len(self.values), c)]

    def __repr__(self):
        n = len(self.values)
        return f"<Vector64 {self.name!r} units={self.units!r} comp={self.components} n={n}>"


def read_xco(path) -> Vector64:
    buf = Path(path).read_bytes()
    v = Vector64()
    for node in X.parse(buf):
        f = node.field
        try:
            if f == 1 and node.wt == X.WT_LEN:      v.name = X.as_string(buf, node)
            elif f == 2:                            v.components = X.as_int(buf, node)
            elif f == 5 and node.wt == X.WT_LEN:   v.units = X.as_string(buf, node)
            elif f == 6 and node.wt == X.WT_LEN:   v.comment = X.as_string(buf, node)
            elif f == 10:                           v.values = X.as_doubles(buf, node)
        except X.WireError:
            continue                                # unknown/odd field — skip, never guess
    if len(v.values) % v.components:
        raise ValueError(f"{path}: payload {len(v.values)} not divisible by components={v.components}")
    return v


def write_xco(path, name: str, values, units: str = "", components: int = 1) -> Path:
    """Serialize a Vector64 (used by tests and the demo's synthetic server)."""
    import struct
    payload = b"".join(struct.pack("<d", float(v)) for v in values)   # binary64 LE, packed
    out = bytearray()
    out += X._len_tlv(1, name.encode("utf-8"))
    if components != 1:
        out += X._write_varint((2 << 3) | X.WT_VARINT) + X._write_varint(components)
    if units:
        out += X._len_tlv(5, units.encode("utf-8"))
    out += X._len_tlv(10, payload)
    Path(path).write_bytes(bytes(out))
    return Path(path)


# ---- SI normalization registry (explicit; unknown strings are recorded raw + S404) ----

SI_FACTORS = {                       # unit string -> factor to SI base (dimensionless where absent)
    "": 1.0, "unitless": 1.0, "dimensionless": 1.0,
    "m": 1.0, "mm": 1e-3, "cm": 1e-2, "um": 1e-6, "km": 1e3,          # length [m]
    "s": 1.0, "K": 1.0, "kg": 1.0, "mol": 1.0, "A": 1.0,              # base units
    "m^2": 1.0, "m^3": 1.0,                                            # area/volume (SI-derived)
    "m^2/s": 1.0,                                                      # kinematic viscosity ν [m²/s]
    "kg/(m s)": 1.0,                                                   # dynamic viscosity μ [kg/(m·s)]
    "kg/mol": 1.0,                                                     # molar mass [kg/mol]
}


def to_si(value: float, units: str):
    """(si_value or None, factor).  None ⇒ unknown unit string — caller records raw + S404."""
    f = SI_FACTORS.get((units or "").strip())
    return (value * f if f is not None else None), f
