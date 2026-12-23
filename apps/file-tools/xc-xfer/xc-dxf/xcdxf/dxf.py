"""
xcdxf.dxf -- DXF interchange over the open XC-Messages schema.

DXF is where civil and mechanical geometry actually lives, and it is *analytic*: a
circle in DXF is a centre and a radius, not 64 line segments. XC-Messages has element
types for exactly that (element_types.h: LINE2=2, CIRCLE2=10, CENTERPOINT_ARC3=11,
TANGENT_ARC2=12, THREE_POINT_ARC3=13), but the schema's encoding of an analytic
primitive -- where its parameters live relative to node_indices and element_centers --
is not documented anywhere I can verify. Inventing one would produce files that parse
and mean something nobody agrees on.

So this app takes the honest route and says plainly what it does:

    DXF entities  --discretise-->  LINE2 chains in Topology.edges

Every arc and circle becomes a polyline whose segment count is chosen from a **chord
tolerance**, not an arbitrary division count. That is a dimensional argument, not a
preference: for radius r [L] and allowed sagitta s [L], the half-angle subtended by one
segment satisfies s = r(1 - cos a), so a = acos(1 - s/r) and an arc spanning dtheta needs

    n = ceil(|dtheta| / (2a))          segments, dimensionless

as r grows at fixed tolerance the segment count rises -- which is exactly what an
engineer means by "accurate to within s millimetres". The discretisation is recorded in
the fidelity ledger as an inference, with the tolerance and resulting counts stated.

What is read (ENTITIES section):

    LINE         10/20 -> 11/21            one segment
    LWPOLYLINE   repeated 10/20 pairs      n segments; flag bit 1 = closed
    CIRCLE       10/20 centre, 40 radius   closed chain
    ARC          10/20, 40, 50 start, 51 end (degrees CCW from +X)

What is deliberately not read: INSERT blocks, dimensions, hatches, TEXT/MTEXT, and the
whole HEADER beyond $INSUNITS. A DXF file is a document, not a mesh; treating it as one
would mean guessing at layers, transforms and units all at once.

$INSUNITS is reported but **not applied**: coordinates stay in the file's own length
units, because converting would be an assumption about intent that belongs to whoever
opens the file. Use --scale-to-metres when you want SI and are sure of the source.
"""

from __future__ import annotations

import math
import os

import numpy as np

import spatial_pb2

from xctxfer.core import XferError, topo_elements
from xctxfer import surface as S
from xctxfer.ledger import Ledger

LINE2 = S.LINE2          # element_types.h: linear 2-node line -- the one verified type


# --------------------------------------------------------------------------- #
#  DXF group-code parsing                                                     #
# --------------------------------------------------------------------------- #

#: DXF stores every value as a (code, value) pair on consecutive lines. The codes that
#: matter here are grouped by meaning so the entity handlers stay readable.
_START_XY = {10: "x", 20: "y"}
_END_XY = {11: "x", 21: "y"}


def read_pairs(path: str) -> list[tuple[int, str]]:
    """Read a DXF file into (group_code, value) pairs.

    Odd-line/even-line structure is the whole format; anything that does not pair up is
    truncated rather than guessed at, since a dangling code means the file ended mid-
    entity and continuing would invent geometry.
    """
    if not os.path.isfile(path):
        raise XferError(f"no such file: {path}")
    with open(path, "r", errors="replace") as fin:
        raw = [ln.rstrip("\r\n") for ln in fin]
    pairs: list[tuple[int, str]] = []
    i = 0
    while i + 1 < len(raw):
        try:
            code = int(raw[i].strip())
        except ValueError:
            i += 1                     # tolerate stray blank/whitespace lines
            continue
        pairs.append((code, raw[i + 1].strip()))
        i += 2
    return pairs


def _entities(pairs: list[tuple[int, str]]) -> list[dict]:
    """Split the pair stream at each code-0 marker into entity dictionaries."""
    out: list[dict] = []
    current: dict | None = None
    for code, value in pairs:
        if code == 0:
            if current is not None:
                out.append(current)
            current = {"type": value.upper(), "codes": {}}
            continue
        if current is not None:
            # every code accumulates as a list: LWPOLYLINE repeats 10/20 per vertex,
            # while single-valued codes simply end up with one element
            current["codes"].setdefault(code, []).append(value)
    if current is not None:
        out.append(current)
    return out


def insunits(pairs: list[tuple[int, str]]) -> int | None:
    """Find $INSUNITS by following its variable name to the code-70 value.

    Header variables are introduced by a code-9 record holding their name ($INSUNITS),
    and the value follows at code 70. Grabbing "the first 70 in the file" instead would
    collide with unrelated flags -- and reporting a wrong unit is worse than reporting
    none, because it sounds authoritative.
    """
    seen_name = False
    for code, value in pairs:
        if code == 2 and value.upper() == "ENTITIES":
            break                       # header over; anything later is not a variable
        if code == 9 and value.strip().upper() == "$INSUNITS":
            seen_name = True
            continue
        if seen_name and code == 70:
            try:
                return int(value)
            except ValueError:
                return None
    return None


#: DXF $INSUNITS codes (Autonomous System Builder reference) -> name. Only those that
#: map onto the schema's length_units enum are listed; others are reported as-is.
INSUNITS = {0: "unitless", 1: "inches", 2: "feet", 4: "millimetres", 5: "centimetres",
            6: "metres", 8: "micro-inches", 9: "decimetres", 10: "decametres",
            11: "hectometres", 12: "kilometres", 13: "microns", 14: "yards", 15: "miles"}


# --------------------------------------------------------------------------- #
#  discretisation                                                             #
# --------------------------------------------------------------------------- #

def arc_segments(radius: float, dtheta: float, sagitta: float) -> int:
    """Segments needed so no chord strays more than ``sagitta`` [L] from the true arc.

    Derived rather than tuned: a chord of half-angle a sits s = r(1 - cos a) inside its
    arc, so inverting gives a = acos(1 - s/r). A tolerance at or beyond the radius has no
    meaningful bound and falls back to a sane minimum; a non-positive radius is a point.
    """
    if radius <= 0.0:
        return 1                                   # degenerate: nothing to subdivide
    ratio = sagitta / radius                       # dimensionless
    if ratio >= 2.0:
        return 4                                   # tolerance swamps the shape
    half_angle = math.acos(max(-1.0, min(1.0, 1.0 - ratio)))     # [rad]
    span = abs(dtheta)
    if span <= 0.0:
        return 1
    n = int(math.ceil(span / (2.0 * half_angle)))
    return max(1, min(n, 4096))                    # bounded so a bad tolerance cannot hang


def discretise_arc(cx: float, cy: float, r: float, start_deg: float, end_deg: float,
                   sagitta: float) -> list[tuple[float, float]]:
    """Points along an arc from ``start_deg`` to ``end_deg``, counter-clockwise [deg].

    DXF measures angles in degrees CCW from +X and sweeps CCW even when the end angle is
    numerically smaller than the start (an arc from 350 deg to 10 deg spans 20 deg, not
    -340). Getting that backwards would draw the complement of every arc in the file.
    """
    span = (end_deg - start_deg) % 360.0           # CCW sweep in [0, 360)
    if span == 0.0:
        span = 360.0                               # a zero-span arc is a full circle here
    n = arc_segments(r, math.radians(span), sagitta)
    out: list[tuple[float, float]] = []
    for k in range(n + 1):
        theta = math.radians(start_deg + span * k / n)
        out.append((cx + r * math.cos(theta), cy + r * math.sin(theta)))
    return out


# --------------------------------------------------------------------------- #
#  reader                                                                     #
# --------------------------------------------------------------------------- #

def read_dxf(path: str, sagitta: float = 1e-3) -> tuple[spatial_pb2.Topology, Ledger]:
    """Read DXF entities into a Topology of LINE2 edges plus its fidelity ledger.

    Edges rather than cells: a wireframe bounds no volume, and putting it in the cells
    slot would tell every downstream app it received a solid. Coordinates are returned
    in the file's own length units -- see the module docstring for why they are not
    converted here.
    """
    if sagitta <= 0.0:
        raise XferError(f"chord tolerance (sagitta) must be positive, got {sagitta!r}")

    pairs = read_pairs(path)
    entities = _entities(pairs)

    led = Ledger("xc-dxf", _version())
    led.inputs["file"] = os.path.basename(path)
    led.inputs["chord_tolerance"] = sagitta

    units_code = insunits(pairs)
    unit_name = INSUNITS.get(units_code, f"code {units_code}") if units_code is not None else None
    if unit_name:
        led.absent("length units",
                   f"$INSUNITS reports {unit_name}; coordinates kept in file units "
                   f"(converting would assume intent)")

    topo = spatial_pb2.Topology()
    topo.name = os.path.splitext(os.path.basename(path))[0]
    topo.ndim = 3                                  # DXF is 2D in a 3D container; z stays 0

    positions: list[tuple[float, float]] = []     # (x, y) with z appended on emission
    index_of: dict[tuple[float, float], int] = {}
    segments: list[list[int]] = []                # node-index pairs
    counts: dict[str, int] = {}

    def add_point(x: float, y: float) -> int:
        """Intern a vertex; DXF frequently repeats endpoints between entities."""
        key = (round(x, 12), round(y, 12))
        if key not in index_of:
            index_of[key] = len(positions)
            positions.append((x, y))
        return index_of[key]

    def add_chain(points: list[tuple[float, float]], closed: bool) -> None:
        idx = [add_point(x, y) for x, y in points]
        for a, b in zip(idx[:-1], idx[1:]):
            if a != b:                            # a repeated vertex adds no segment
                segments.append([a, b])
        if closed and len(idx) > 2 and idx[0] != idx[-1]:
            segments.append([idx[-1], idx[0]])

    for ent in entities:
        kind = ent["type"]
        codes = ent["codes"]
        counts[kind] = counts.get(kind, 0) + 1

        def first(code: int, default: float | None = None):
            vals = codes.get(code)
            if not vals:
                if default is None:
                    raise XferError(f"{path}: {kind} entity missing code {code}")
                return default
            try:
                return float(vals[0])
            except ValueError:
                raise XferError(f"{path}: {kind} has non-numeric value for code {code}") from None

        if kind == "LINE":
            add_chain([(first(10), first(20)), (first(11), first(21))], closed=False)

        elif kind == "LWPOLYLINE":
            xs, ys = codes.get(10, []), codes.get(20, [])
            if len(xs) != len(ys):
                raise XferError(f"{path}: LWPOLYLINE has {len(xs)} x but {len(ys)} y values")
            pts = [(float(x), float(y)) for x, y in zip(xs, ys)]
            flags = codes.get(70, ["0"])[0]
            try:
                closed = bool(int(flags) & 1)     # bit 0 of the flag word = closed
            except ValueError:
                closed = False
            add_chain(pts, closed=closed)

        elif kind in ("CIRCLE", "ARC"):
            cx, cy, r = first(10), first(20), first(40)
            if kind == "CIRCLE":
                pts = discretise_arc(cx, cy, r, 0.0, 360.0, sagitta)
            else:
                pts = discretise_arc(cx, cy, r, first(50), first(51), sagitta)
            add_chain(pts, closed=(kind == "CIRCLE"))

        # every other entity type is a document feature, not geometry; ignored and counted

    if not positions:
        raise XferError(f"{path}: no LINE/LWPOLYLINE/CIRCLE/ARC entities found")

    topo.nodes.element_centers.extend(
        [v for (x, y) in positions for v in (x, y, 0.0)])     # z = 0: DXF planar geometry
    topo.nodes.element_indices.extend(range(len(positions)))

    for si, seg in enumerate(segments):
        e = topo.edges
        e.element_indices.append(si)
        e.element_types.append(LINE2)
        e.element_ids.append(0)                   # DXF layers are not region ids here
        e.node_indices.extend(seg)

    led.preserved("nodes", f"{len(positions)} vertices interned from DXF entities")
    led.preserved("edges", f"{len(segments)} LINE2 segment(s)")
    seen = ", ".join(f"{v} {k}" for k, v in sorted(counts.items()))
    led.inferred("discretisation",
                 f"arcs/circles approximated by chords within {sagitta:g} local length "
                 f"units of sagitta; entities read: {seen}")
    ignored = {k: v for k, v in counts.items()
               if k not in ("LINE", "LWPOLYLINE", "CIRCLE", "ARC")}
    if ignored:
        led.absent("non-geometry entities",
                   f"{sum(ignored.values())} entity type(s) carry no geometry XC can hold "
                   f"({', '.join(f'{v} {k}' for k, v in sorted(ignored.items()))})")
    return topo, led


# --------------------------------------------------------------------------- #
#  writer                                                                     #
# --------------------------------------------------------------------------- #

def write_dxf(path: str, topo: spatial_pb2.Topology, sagitta_note: str | None = None) -> Ledger:
    """Write a Topology's LINE2 edges back out as DXF ENTITIES.

    Each connected chain of segments becomes one LWPOLYLINE (closed when its ends meet),
    which is fewer entities than emitting a LINE per segment and matches how CAD tools
    expect wireframes to arrive. Isolated segments fall back to LINE.

    An arc that was discretised on the way in cannot be recovered as an arc: the schema
    holds chords, not centres and radii. That loss is stated rather than papered over --
    re-fitting circles to polylines would invent geometry the source never claimed.
    """
    from xctxfer.core import topo_nodes
    nodes = topo_nodes(topo)
    types, ids, conn = topo_elements(topo, "edges")
    if not len(conn):
        raise XferError("topology carries no edges; nothing to write as DXF")

    led = Ledger("xc-dxf", _version())
    led.inputs["file"] = os.path.basename(path)

    # chain the segments into polylines: adjacency by shared endpoint, deterministic order
    adjacency: dict[int, list[int]] = {}
    for a, b in conn:
        u, v = int(a), int(b)
        adjacency.setdefault(u, []).append(v)
        adjacency.setdefault(v, []).append(u)

    # Walk the *edges*, not the nodes: starting only from degree-2 vertices would drop
    # every open chain, whose ends have degree 1. Each undirected edge is consumed once,
    # so a closed loop and an open path are both recovered exactly once.
    directed = [(int(a), int(b)) for a, b in conn]
    edges = {(min(a, b), max(a, b)) for a, b in directed}
    merged = len(directed) - len(edges)
    if merged:
        # Coincident segments are geometrically one edge, so chaining collapses them --
        # but that is a choice, and an undisclosed one would quietly delete geometry.
        led.inferred("coincident edges",
                     f"{merged} duplicate segment(s) shared an endpoint pair with another "
                     f"and were merged into a single edge")
    remaining = set(edges)
    chains: list[list[int]] = []
    while remaining:
        a, b = min(remaining)                     # deterministic start
        chain = [a, b]
        remaining.discard((a, b))
        for anchor, insert_at in ((b, "append"), (a, "insert")):
            while True:
                cands = [n for n in adjacency[anchor]
                         if (min(anchor, n), max(anchor, n)) in remaining]
                if len(cands) != 1:               # a branch or a dead end stops the walk
                    break
                c = cands[0]
                remaining.discard((min(anchor, c), max(anchor, c)))
                if insert_at == "append":
                    chain.append(c)
                else:
                    chain.insert(0, c)
                anchor = c
        chains.append(chain)

    lines = ["0", "SECTION", "2", "ENTITIES"]
    n_poly = n_line = 0
    for chain in chains:
        pts = [(float(nodes[i][0]), float(nodes[i][1])) for i in chain]
        # closure is a topological fact about the edge set, not a float comparison
        closed = len(chain) > 2 and \
            (min(chain[0], chain[-1]), max(chain[0], chain[-1])) in edges
        if len(pts) >= 2:
            lines += ["0", "LWPOLYLINE", "8", "0",
                      "90", str(len(pts)), "70", "1" if closed else "0"]
            for x, y in pts:
                lines += ["10", _g(x), "20", _g(y)]
            n_poly += 1
        else:
            i = chain[0]
            j = adjacency[i][0] if adjacency[i] else i
            a, b = nodes[i], nodes[j]
            lines += ["0", "LINE", "8", "0",
                      "10", _g(float(a[0])), "20", _g(float(a[1])), "29", "0",
                      "11", _g(float(b[0])), "21", _g(float(b[1])), "31", "0"]
            n_line += 1
    lines += ["0", "ENDSEC", "0", "EOF"]

    with open(path, "w") as fout:
        fout.write("\n".join(lines) + "\n")

    led.preserved("edges", f"{len(conn)} LINE2 segment(s) written as {n_poly} LWPOLYLINE "
                           f"and {n_line} LINE entit(y/ies)")
    if sagitta_note:
        led.absent("analytic primitives", sagitta_note)
    return led


def _g(x: float) -> str:
    """DXF carries full precision; 17 significant digits round-trips a double."""
    return f"{x:.17g}"


def _version() -> str:
    from xctxfer import __version__
    return __version__
