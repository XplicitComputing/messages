"""xc-testbed event layer: pseudo-physics events become XC boundary conditions.

This is the keystone of the design. Because concept.proto already models what a game
needs -- System.conditions is `repeated Command`, and Command carries region_type/region_id
-- an in-game event does not require a new mechanism. It appends a Command bound to a Zone,
with its magnitude carried as SI data inside a Record64.

Consequence: the played session and the study definition are the same artifact. Flip the
promotion flag and these identical bytes drive a real numerical run on xcompute-server.

Units: every value written here is SI (m, m/s, kg, s, N, Pa) and says so in Vector64.units,
because vector.proto stores units as string literals rather than an enum.
"""
from __future__ import annotations
import os
from dataclasses import dataclass
from enum import Enum

_HERE = os.path.dirname(os.path.abspath(__file__))
import xctb_bindings              # noqa: E402  puts canonical bindings on sys.path
xctb_bindings.runtime_version()   # fail with install guidance, not a traceback from generated code

import concept_pb2 as xc            # noqa: E402  Messages.concept
import vector_pb2 as xcv            # noqa: E402  Record64/Vector64 live in vector.proto
from xctb_physics import World      # noqa: E402

# Region typing. NOTE: these local codes are an assumption pending confirmation against
# xcompute-server's canonical region_type values; Zone.dimensionality in spatial.proto is
# the closest schema anchor, and Meta.surfaces/volumes carry zone ids as int32.
REGION_NODE   = 0
REGION_EDGE   = 1
REGION_FACE   = 2
REGION_VOLUME = 3


class EventKind(Enum):
    """Game events that can drive a boundary condition."""
    IMPACT       = "impact"        # body strikes ground/structure -> transient load
    GUST         = "gust"          # wind field change             -> inlet velocity
    THROTTLE     = "throttle"      # power step                    -> source term
    DEPLOYMENT   = "deployment"    # geometry change mid-session   -> region redefinition


@dataclass(frozen=True)
class Event:
    kind: EventKind
    zone_id: int                 # Zone.id from the topology (spatial.proto)
    magnitude: float             # SI, units given by `units` below
    units: str                   # e.g. "m/s", "Pa", "N"
    region_type: int = REGION_FACE
    name: str = ""               # optional human label for the Command


def event_to_command(ev: Event) -> xc.Command:
    """Render one event as a concept.proto Command carrying SI data.

    Field order is fixed so that identical events serialise to identical bytes -- required
    for provenance hashing of a session snapshot.
    """
    cmd = xc.Command()
    fn = cmd.function                       # Function bound by the command
    fn.name = ev.kind.value                 # algorithm/condition name, e.g. "impact"
    if ev.name:
        fn.argument_descriptions.append(ev.name)
    cmd.region_type  = int(ev.region_type)  # which kind of region this targets
    cmd.region_id    = int(ev.zone_id)      # Zone.id within the topology
    cmd.args_are_set = True                 # magnitude is supplied below

    rec = cmd.data                         # Record64 payload
    rec.name = f"{ev.kind.value}.bc"
    rec.length_units = 0                   # enum 0 == meters (SI), per common/space.hpp

    chan = rec.data.add()                  # Vector64 channel holding the magnitude
    chan.name     = ev.kind.value
    chan.units    = ev.units               # SI string literal, e.g. "m/s"
    chan.components = 1                    # scalar quantity
    chan.values.extend([float(ev.magnitude)])
    return cmd


def physical_constants(g: float = 9.80665, rho: float = 1.225) -> xc.Record64:
    """World constants ride inside the asset (System.physical_constants is a Record64)."""
    rec = xcv.Record64()                   # Record64 is defined in vector.proto
    rec.length_units = 0                   # enum 0 == meters
    for name, value, units in (("gravity.acceleration", g,   "m/s^2"),     # [m/s^2]
                               ("fluid.density",         rho, "kg/m^3")):   # [kg/m^3]
        ch = rec.data.add()
        ch.name, ch.units, ch.components = name, units, 1
        ch.values.extend([float(value)])
    return rec


def build_system(name: str, events, *, g: float = 9.80665, rho: float = 1.225,
                 referenced_files=()) -> xc.System:
    """Assemble a System from event history; this is the promotable artifact."""
    sysmsg = xc.System()
    sysmsg.meta.name = name                # identity lives in Meta, not on System
    sysmsg.physical_constants.CopyFrom(physical_constants(g, rho))
    for ev in events:
        sysmsg.conditions.add().CopyFrom(event_to_command(ev))
    for f in referenced_files:
        sysmsg.referenced_files.append(f)  # external *.xcg geometry references
    return sysmsg


def promote(sysmsg: xc.System, path: str) -> str:
    """Write the session definition as an .xcs file (bytes are the contract)."""
    with open(path, "wb") as fh:
        fh.write(sysmsg.SerializeToString())
    return path


def load(path: str) -> xc.System:
    msg = xc.System()
    with open(path, "rb") as fh:
        msg.ParseFromString(fh.read())
    return msg


# --------------------------------------------------------------------------- #
#  self-checks                                                                #
# --------------------------------------------------------------------------- #
def _check_roundtrip() -> bool:
    events = [Event(EventKind.IMPACT, zone_id=7, magnitude=-12.4, units="m/s"),
              Event(EventKind.GUST,   zone_id=3, magnitude=850.0, units="Pa")]
    s = build_system("xc-testbed-session", events, referenced_files=("geometry.xcg",))
    blob = s.SerializeToString()
    back = xc.System(); back.ParseFromString(blob)

    if back.meta.name != "xc-testbed-session":
        return False
    if len(back.conditions) != 2:            # python runtime exposes len(), not *_size
        return False
    c0, c1 = back.conditions[0], back.conditions[1]
    if (c0.region_id, c0.region_type) != (7, REGION_FACE):
        return False
    if abs(c0.data.data[0].values[0] - (-12.4)) > 1e-12:      # [m/s]
        return False
    if c1.data.data[0].units != "Pa":
        return False
    g = back.physical_constants.data[0]
    if g.units != "m/s^2" or abs(g.values[0] - 9.80665) > 1e-12:   # [m/s^2]
        return False
    return list(back.referenced_files) == ["geometry.xcg"]


def _check_serialisation_is_deterministic() -> bool:
    """Same events must yield byte-identical output, or provenance hashing is meaningless."""
    evs = [Event(EventKind.THROTTLE, zone_id=1, magnitude=250.0, units="N"),
           Event(EventKind.DEPLOYMENT, zone_id=2, magnitude=1.0, units="m")]
    a = build_system("det", evs).SerializeToString()
    b = build_system("det", list(reversed(evs))).SerializeToString()  # order matters
    c = build_system("det", evs).SerializeToString()
    return a == c and a != b                       # stable, but order-sensitive by design


def _check_physics_drives_events() -> bool:
    """An impact event's magnitude must come from the kernel, not be hand-typed."""
    w = World(1, restitution=0.35)
    w.set_state(0, pos=(0.0, 5.0, 0.0), vel=(0.0, -20.0, 0.0),   # [m], [m/s] falling
                mass=10.0, area=0.0, rad=0.1)
    impact_speed = None                                          # [m/s]
    for _ in range(600):
        before_vy = w.vel[0, 1]                                  # [m/s]
        w.step()
        if before_vy < 0.0 <= w.vel[0, 1]:                       # normal velocity reversed
            impact_speed = abs(before_vy)                        # [m/s]
            break
    if impact_speed is None:
        return False
    ev = Event(EventKind.IMPACT, zone_id=7, magnitude=-impact_speed, units="m/s")
    cmd = event_to_command(ev)
    written = cmd.data.data[0].values[0]                         # [m/s]
    return abs(written - (-impact_speed)) < 1e-12 and cmd.region_id == 7


if __name__ == "__main__":
    checks = (("event -> Command round-trip through serialisation", _check_roundtrip),
              ("serialisation deterministic for provenance hashing", _check_serialisation_is_deterministic),
              ("impact magnitude derived from physics kernel",       _check_physics_drives_events))
    failed = 0
    for name, fn in checks:
        ok = fn()
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
        failed += not ok

    # demonstrate the promotable artifact end to end
    demo = build_system("xc-testbed-demo",
                        [Event(EventKind.IMPACT, zone_id=7, magnitude=-12.4, units="m/s"),
                         Event(EventKind.GUST,   zone_id=3, magnitude=850.0, units="Pa")],
                        referenced_files=("geometry.xcg",))
    out = promote(demo, os.path.join(_HERE, "demo_session.xcs"))
    print(f"  wrote {os.path.basename(out)} ({os.path.getsize(out)} bytes), "
          f"conditions={len(load(out).conditions)}")
    print("xc-testbed events: " + ("ALL CHECKS PASSED" if not failed else f"{failed} FAILED"))
    raise SystemExit(1 if failed else 0)
