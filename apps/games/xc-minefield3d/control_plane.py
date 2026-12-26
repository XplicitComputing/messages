"""control_plane.py - M4 staging: the client control plane as XC-Messages (round-trip tested).

Per meta.proto / concept.proto conventions:
  * Meta is the skeletal MTU broadcast to clients; visuals are requested on demand via `properties`.
  * GraphicsControl.mode = 3 ("implicit ray") selects the ray-marcher for this board.
  * Slice parameters ride in Variables because SliceControl is deprecated ("will utilize Variables
    moving forward"): slice.enabled / slice.axis / slice.offset [m] / slice.side.
  * CameraControl carries orbit/follow + subject (tracked point, e.g. hovered cell center [m]) and
    aov/znear/zfar scaled to the board's SI extent.

Emits session.json (MessageToDict) so the wiring is human-inspectable before xcompute activation.
"""
import json
import math
import struct
import sys

sys.path.insert(0, "proto")
from google.protobuf import json_format
import meta_pb2 as meta
import concept_pb2 as con

def build_meta(game):
    """Skeletal Meta broadcast: appearance mode 3 (implicit ray), one requested property."""
    m = meta.Meta()
    m.name = "minesweeper_board"
    m.appearance.mode = 3                             # GraphicsControl: implicit ray (ray-marcher)
    m.appearance.color[:] = [0.62, 0.66, 0.72]        # shell base color [-] (shader parity)
    m.appearance.alpha = 1.0                          # opaque default; clear regions derive from ids
    m.appearance.visible = True
    m.properties.append("cell.id")                    # the one field clients request: state-as-id
    L = game.n * game.h                               # board edge [m]
    m.bounds.dims = 3; m.bounds.is_set = True
    m.bounds.min[:] = [0.0, 0.0, 0.0]; m.bounds.max[:] = [L, L, L]      # [m] SI domain
    m.length_units = 1                                # cm at runtime (GridControl parity)
    m.geometric_length_units = 1                      # geometry files share the runtime unit convention
    return m

def build_camera(game):
    """CameraControl defaults: orbit rig around board center; follow engages on hover server-side."""
    c = meta.CameraControl()
    L = game.n * game.h                               # [m]
    c.subject[:] = [L / 2, L / 2, L / 2]              # tracked point = board center [m]
    c.offset[:] = [0.0, 0.4 * L, 1.8 * L]             # default eye offset from subject [m]
    c.angle[:] = [0.0, 0.0, 0.0]                      # initial orientation [-] (rig drives yaw/pitch)
    c.aov = math.radians(40.0)                        # angle of view [rad] - matches web client tanHalf
    c.znear = 0.05 * L; c.zfar = 20.0 * L             # clip range scaled to board extent [m]
    c.magnification = 1.0; c.time_constant = 0.1      # [-], [s] smoothing
    c.perspective = True; c.smooth = True; c.orbit = True; c.follow = False
    return c

def build_slice_variables(enabled=False, axis=2, offset_m=0.0, side=+1):
    """Slice state in Variables (SliceControl deprecated per meta.proto comments)."""
    v = con.Variables()
    # bool slot: slice.enabled
    v.bool_names.append("slice.enabled"); v.bool_values.append(bool(enabled))
    v.bool_descriptions.append("section clip active [-]")
    # int slot: axis (0=x,1=y,2=z) and side (+/-1 half-space sign)
    v.int_names.extend(["slice.axis", "slice.side"])
    v.int_values.extend([int(axis), int(side)])
    v.int_descriptions.extend(["clip axis 0/1/2 [-]", "keep sign of {n.p >= f0} [-]"])
    # double slot: plane offset along the axis, SI meters
    v.double_names.append("slice.offset")
    v.double_values.append(float(offset_m))           # [m] global SI; display units via length_units
    v.double_descriptions.append("clip plane position [m]")
    return v

# ------------------------------- validation suite --------------------------------
def test():
    from game3d import Game3D
    g = Game3D(6, 8, 7)

    # round-trips: every staged message survives serialization with fields intact
    m2 = meta.Meta(); m2.ParseFromString(build_meta(g).SerializeToString())
    assert m2.appearance.mode == 3 and list(m2.properties) == ["cell.id"]
    L = g.n * g.h                                     # [m]
    assert abs(m2.bounds.max[0] - L) < 1e-15, "bounds in SI meters"

    c2 = meta.CameraControl(); c2.ParseFromString(build_camera(g).SerializeToString())
    assert c2.orbit and not c2.follow and c2.perspective
    # CameraControl fields are proto `float` (FP32 client convention) — compare at FP32 precision:
    f32 = lambda x: struct.unpack("<f", struct.pack("<f", x))[0]
    assert c2.aov == f32(math.radians(40.0)), "aov survives wire as FP32"
    assert c2.zfar == f32(20.0 * L) and c2.znear == f32(0.05 * L), "clip range scales with board [m]"

    v2 = con.Variables(); v2.ParseFromString(build_slice_variables(True, axis=2, offset_m=0.03).SerializeToString())
    assert dict(zip(v2.bool_names, v2.bool_values))["slice.enabled"] is True
    assert dict(zip(v2.int_names, v2.int_values)) == {"slice.axis": 2, "slice.side": 1}
    assert abs(dict(zip(v2.double_names, v2.double_values))["slice.offset"] - 0.03) < 1e-15   # [m]

    # human-inspectable dump for pre-activation review
    session = {
        "meta": json_format.MessageToDict(build_meta(g)),
        "camera": json_format.MessageToDict(build_camera(g)),
        "slice_variables": json_format.MessageToDict(build_slice_variables(False, 2, L / 2, +1)),
    }
    with open("session.json", "w") as f: json.dump(session, f, indent=2)

    print("control_plane OK: Meta(mode=3 implicit ray) + CameraControl(orbit/aov/znear-zfar [m]) +")
    print("                  slice Variables round-trip; session.json dumped for review")

if __name__ == "__main__":
    test()
