#!/usr/bin/env python3
"""Build deterministic demo inputs for xc-fatigue.

A one-block stress history (MPa, 100 Hz) built by linear interpolation
between reversal waypoints, plus an interleaved [N, S] S-N curve in Pa.
Deterministic: identical bytes every run.

    python3 make_sample_data.py [output-dir]        default: data/
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import xcfatigue  # noqa: E402,F401  (package init puts bindings/python on sys.path)
import vector_pb2  # noqa: E402
from xcfatigue.io import save_vector64  # noqa: E402

# Reversal waypoints (MPa) for one service block.
WAYPOINTS_MPA = [0.0, 300.0, -120.0, 260.0, 40.0, 290.0, -160.0, 210.0, -60.0, 180.0, 0.0]
SEGMENT_SAMPLES = 50  # samples per segment -> dt = 0.01 s at 100 Hz

# (N, S in Pa) -- a plausible structural-steel-like curve, for demo only.
# Extended to 95 MPa so Goodman-corrected amplitudes from the demo block
# stay inside the table (no extrapolation by design).
SN_POINTS = [
    (1e3, 600e6), (1e4, 450e6), (1e5, 320e6), (1e6, 220e6),
    (1e7, 160e6), (1e8, 120e6), (1e9, 95e6),
]


def build_history() -> vector_pb2.Vector64:
    msg = vector_pb2.Vector64()
    msg.name = "history.xco"
    msg.components = 1
    msg.interleaved = True
    msg.units = "MPa"
    msg.comment = f"demo block: {len(WAYPOINTS_MPA)} waypoints, dt=0.01 s"
    for a, b in zip(WAYPOINTS_MPA, WAYPOINTS_MPA[1:]):
        for i in range(SEGMENT_SAMPLES):
            msg.values.append(a + (b - a) * i / SEGMENT_SAMPLES)
    msg.values.append(WAYPOINTS_MPA[-1])
    return msg


def build_sn_curve() -> vector_pb2.Vector64:
    msg = vector_pb2.Vector64()
    msg.name = "sn_curve.xco"
    msg.components = 2
    msg.interleaved = True
    msg.units = "Pa"
    msg.comment = "demo S-N curve (illustrative only, not a material allowable)"
    for n, s in SN_POINTS:
        msg.values.extend([n, s])
    return msg


def main(argv: list[str]) -> int:
    out = Path(argv[1]) if len(argv) > 1 else HERE / "data"
    out.mkdir(parents=True, exist_ok=True)
    save_vector64(build_history(), str(out / "history.xco"))
    save_vector64(build_sn_curve(), str(out / "sn_curve.xco"))
    print(f"wrote {out / 'history.xco'} and {out / 'sn_curve.xco'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
