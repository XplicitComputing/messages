"""XC-Messages I/O for xc-fatigue: Vector64 histories and S-N curves.

Histories are scalar (components=1) stress series in the file's own units,
converted to Pa on load. S-N curves are components=2 interleaved [N, S]
pairs; planar layout is rejected rather than guessed, matching the
layout-resolution discipline of xc-fieldlab. Inputs are never rewritten.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

import vector_pb2  # generated XC-Messages binding (see bindings/python)

from .sn import SNTable
from .units import UnitsError, require_dimension, to_si


class IOError_(OSError):
    """Input file missing, unreadable, or not a valid Vector64."""


def load_vector64(path: str) -> vector_pb2.Vector64:
    if not os.path.isfile(path):
        raise IOError_(f"no such file: {path}")
    msg = vector_pb2.Vector64()
    try:
        with open(path, "rb") as fin:
            msg.ParseFromString(fin.read())
    except Exception as exc:  # decode errors, truncated files, ...
        raise IOError_(f"cannot parse Vector64 from {path}: {exc}") from exc
    return msg


def save_vector64(msg: vector_pb2.Vector64, path: str) -> None:
    with open(path, "wb") as fout:
        fout.write(msg.SerializeToString())


@dataclass
class History:
    values_pa: list[float]  # stress history in Pa (SI)
    units_raw: str
    name: str
    comment: str

    @property
    def n_samples(self) -> int:
        return len(self.values_pa)


def read_history(path: str) -> History:
    """Load a scalar stress history, converting its units to Pa."""
    msg = load_vector64(path)
    if msg.components != 1:
        raise IOError_(
            f"{path}: expected components=1 stress history, got {msg.components}"
        )
    if len(msg.values) % max(msg.components, 1):
        raise IOError_(f"{path}: values length not divisible by components")
    factor = require_dimension(msg.units, "stress")
    return History(
        values_pa=[v * factor for v in msg.values],
        units_raw=msg.units,
        name=msg.name,
        comment=msg.comment,
    )


def read_sn_curve(path: str) -> SNTable:
    """Load an interleaved [N, S] S-N curve; S converted to Pa."""
    msg = load_vector64(path)
    if msg.components != 2:
        raise IOError_(
            f"{path}: expected components=2 [N, S] curve, got {msg.components}"
        )
    if not msg.interleaved:
        raise IOError_(
            f"{path}: S-N curve must be interleaved [N, S] pairs; "
            "planar layout is ambiguous and rejected"
        )
    if len(msg.values) % 2:
        raise IOError_(f"{path}: odd number of values for [N, S] pairs")
    factor = require_dimension(msg.units, "stress")
    points = [
        (msg.values[i], msg.values[i + 1] * factor)
        for i in range(0, len(msg.values), 2)
    ]
    try:
        return SNTable(points)
    except ValueError as exc:
        raise IOError_(f"{path}: invalid S-N curve: {exc}") from exc


def write_damage_vector(path: str, damage_per_block: float, name: str = "") -> None:
    """Write a scalar Vector64 carrying one block's Miner damage."""
    msg = vector_pb2.Vector64()
    msg.name = name or os.path.basename(path)
    msg.components = 1
    msg.interleaved = True
    msg.units = "damage/block"
    msg.values.append(float(damage_per_block))
    save_vector64(msg, path)
