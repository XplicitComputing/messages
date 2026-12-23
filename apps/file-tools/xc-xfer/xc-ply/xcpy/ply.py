"""
xcpy.ply -- Stanford PLY interchange over the open XC-Messages schema.

PLY is what point clouds and scanned geometry arrive in, and unlike STL it declares its
own structure: a header names every element, every property and its type. So less of the
conversion here is assumption than in any other format in this family, and what remains can
be stated precisely instead of hedged.

Three encodings are handled -- ascii, binary_little_endian, binary_big_endian. The header is
text in all three; only the payload differs. That means one parser serves every encoding and
the format cannot be misdetected the way STL's can, where a binary file's 80-byte header is
free text that often begins with "solid".

What maps where:

    vertex x y z          -> Topology.nodes
    face (list of idx)    -> TRI3 / QUAD4 cells; an n-gon fans, and says so
    vertex nx ny nz       -> Vector64 'Normal', 3 components, dimensionless
    vertex red green blue -> Vector64 'Color', 3 components

Normals and colours are *vertex* properties in PLY, hence nodal by the file's own declaration.
That is why they can become fields here when xc-stl had to drop facet normals: STL stores them
per corner, and a schema whose fields are indexed by node has no honest place for those. Colour
carries no physical dimension -- it is stored because dropping it would break the round trip,
and labelled as appearance data rather than physics.

Any other scalar vertex property (confidence, intensity, a named field) is read faithfully but
not mapped: XC-Messages fields are keyed by name and meaning, so inventing an interpretation
for 'intensity' would be a guess. Those columns are reported in the ledger instead of being
silently discarded or silently invented.

Two ordering rules govern binary mode, and breaking either misaligns every value after it:
elements are stored back to back in declaration order, and within an element properties follow
that same declared order. The writer therefore assembles one array whose columns match the
header exactly, rather than emitting bytes per field independently.
"""

from __future__ import annotations

import os
import struct

import numpy as np

import spatial_pb2
import vector_pb2

from xctxfer.core import XferError, topo_elements, topo_nodes
from xctxfer import surface as S
from xctxfer.ledger import Ledger

TRI3 = S.TRI3
QUAD4 = S.QUAD4

#: PLY scalar type -> (struct format char, byte width). Widths drive binary payload size.
PLY_TYPES = {
    "char": ("b", 1), "int8": ("b", 1),
    "uchar": ("B", 1), "uint8": ("B", 1),
    "short": ("h", 2), "int16": ("h", 2),
    "ushort": ("H", 2), "uint16": ("H", 2),
    "int": ("i", 4), "int32": ("i", 4),
    "uint": ("I", 4), "uint32": ("I", 4),
    "float": ("f", 4), "float32": ("f", 4),
    "double": ("d", 8), "float64": ("d", 8),
}

#: vertex property triples that carry a meaning XC-Messages can express
KNOWN_TRIPLES = {"nx": "Normal", "ny": "Normal", "nz": "Normal",
                 "red": "Color", "green": "Color", "blue": "Color"}


# --------------------------------------------------------------------------- #
#  header                                                                     #
# --------------------------------------------------------------------------- #

class Property:
    """One declared property of an element: a scalar, or a list of scalars."""

    __slots__ = ("name", "count_type", "value_type")

    def __init__(self, name: str, value_type: str, count_type: str | None = None):
        if value_type not in PLY_TYPES:
            raise XferError(f"property '{name}': unknown type {value_type!r}")
        if count_type is not None and count_type not in PLY_TYPES:
            raise XferError(f"property '{name}': unknown list-count type {count_type!r}")
        self.name = name
        self.value_type = value_type
        self.count_type = count_type          # None => scalar property

    @property
    def is_list(self) -> bool:
        return self.count_type is not None

    @property
    def width(self) -> int:
        return PLY_TYPES[self.value_type][1]


class ElementDef:
    """A declared element kind and its ordered properties."""

    __slots__ = ("name", "count", "properties")

    def __init__(self, name: str, count: int):
        self.name, self.count, self.properties = name, count, []

    @property
    def record_size(self) -> int:
        """Bytes per instance when every property is scalar (the common case)."""
        return sum(p.width for p in self.properties if not p.is_list)


def parse_header(text: str) -> tuple[list[ElementDef], str]:
    """Parse PLY header text into element definitions and the declared encoding.

    The magic must be exactly 'ply' on line one; anything else is not a PLY file, and
    guessing would yield garbage that merely looks like geometry. Unknown elements are kept
    so a writer can round-trip structures it does not itself interpret.
    """
    lines = text.splitlines()
    if not lines or lines[0].strip() != "ply":
        raise XferError("not a PLY file: first line is not 'ply'")

    encoding = "ascii"
    elements: list[ElementDef] = []
    current: ElementDef | None = None
    for raw in lines[1:]:
        w = raw.split()
        if not w:
            continue
        key = w[0]
        if key == "format":
            if len(w) < 2:
                raise XferError("ply 'format' line names no encoding")
            encoding = w[1]
            if encoding not in ("ascii", "binary_little_endian", "binary_big_endian"):
                raise XferError(f"unsupported PLY encoding {encoding!r}")
        elif key in ("comment", "obj_info"):
            continue                          # documentation; carries no geometry
        elif key == "element":
            if len(w) < 3:
                raise XferError("ply 'element' line needs a name and a count")
            try:
                current = ElementDef(w[1], int(w[2]))
            except ValueError:
                raise XferError(f"ply 'element' count {w[2]!r} is not an integer") from None
            elements.append(current)
        elif key == "property":
            if current is None:
                raise XferError("ply 'property' appears before any 'element'")
            if len(w) < 3:
                raise XferError(f"ply 'property' line is incomplete: {raw!r}")
            if w[1] == "list":
                if len(w) < 5:
                    raise XferError(f"ply list property needs count, type and name: {raw!r}")
                current.properties.append(Property(w[4], w[3], w[2]))
            else:
                current.properties.append(Property(w[2], w[1]))
        elif key == "end_header":
            return elements, encoding
    raise XferError("PLY header was never terminated by 'end_header'")


def _payload_start(blob: bytes) -> int:
    """Byte index where the payload begins: just past the 'end_header' line."""
    marker = blob.find(b"end_header")
    if marker < 0:
        raise XferError("no 'end_header' marker found; not a PLY file")
    i = marker + len(b"end_header")
    while i < len(blob) and blob[i] in (13, 10):     # tolerate CRLF and stray blanks
        i += 1
    return i


# --------------------------------------------------------------------------- #
#  reader                                                                     #
# --------------------------------------------------------------------------- #

def read_ply(path: str) -> tuple[spatial_pb2.Topology, list[vector_pb2.Vector64], Ledger]:
    """Read a PLY file into (Topology, [Vector64 fields], Ledger)."""
    if not os.path.isfile(path):
        raise XferError(f"no such file: {path}")
    with open(path, "rb") as fin:
        blob = fin.read()

    marker = blob.find(b"end_header")
    if marker < 0:
        raise XferError(f"{path}: no 'end_header' marker found")
    head_text = blob[:marker + len(b"end_header")].decode("ascii", "replace")
    elements, encoding = parse_header(head_text)

    led = Ledger("xc-ply", _version())
    led.inputs["file"] = os.path.basename(path)
    led.inputs["encoding"] = encoding

    vertex_def = next(e for e in elements if e.name == "vertex")
    face_def = next((e for e in elements if e.name == "face"), None)
    endian = "<" if encoding == "binary_little_endian" else ">"

    # -- vertices: one (N, P) matrix whose columns follow the declared order ----
    names = [p.name for p in vertex_def.properties]
    if any(p.is_list for p in vertex_def.properties):
        raise XferError("PLY 'vertex' element declares a list property; only scalar "
                       "vertex properties are supported")
    table, consumed = _read_records(blob, encoding, vertex_def, endian)
    if len(table) != vertex_def.count:
        raise XferError(f"PLY declared {vertex_def.count} vertices but {len(table)} were readable")

    for required in ("x", "y", "z"):
        if required not in names:
            raise XferError(f"PLY 'vertex' element has no '{required}' property")
    xi, yi, zi = (names.index(n) for n in ("x", "y", "z"))
    coords = table[:, [xi, yi, zi]]                   # [N,3] in the file's length units

    topo = spatial_pb2.Topology()
    topo.name = os.path.splitext(os.path.basename(path))[0]
    topo.ndim = 3
    topo.nodes.element_centers.extend(coords.reshape(-1).tolist())
    topo.nodes.element_indices.extend(range(len(coords)))
    led.preserved("nodes", f"{len(coords)} vertex positions read as 'vertex' elements")

    # -- nodal fields the file itself declares ---------------------------------
    fields = _collect_fields(table, names, len(coords), led)

    # -- faces ----------------------------------------------------------------
    n_nodes = len(coords)
    if face_def is not None:
        faces = _read_faces(blob, encoding, face_def, endian, consumed, vertex_def, n_nodes, led)
        for idxs in faces:
            code = {3: TRI3, 4: QUAD4}.get(len(idxs))
            if code is None:
                for tri in S.fan(tuple(idxs)):
                    _add_cell(topo, TRI3, tri)
                led.inferred("polygon split",
                             f"a {len(idxs)}-vertex face was fan-split (XC has no general polygon)")
            else:
                _add_cell(topo, code, idxs)
        kinds: dict[int, int] = {}
        for t in topo.cells.element_types:
            kinds[int(t)] = kinds.get(int(t), 0) + 1
        led.preserved("faces", ", ".join(f"{v} {S.name(k)}" for k, v in sorted(kinds.items())))
    else:
        led.absent("faces", "file declares no 'face' element; a point cloud was read as nodes only")

    return topo, fields, led


def _read_records(blob: bytes, encoding: str, elem: ElementDef, endian: str):
    """Decode one all-scalar element into an (count, n_properties) float64 matrix.

    Returns the matrix and the byte offset just past it. ASCII mode consumes whole lines;
    binary mode walks fixed-size records built from the declared property widths, which is
    why declaration order matters and is honoured here rather than per-field elsewhere.
    """
    if encoding == "ascii":
        start = _payload_start(blob)
        text = blob[start:].decode("ascii", "replace").splitlines()
        rows: list[list[float]] = []
        i = 0
        while len(rows) < elem.count and i < len(text):
            w = text[i].split(); i += 1
            if not w:
                continue
            if len(w) < len(elem.properties):
                raise XferError(f"ASCII PLY row has {len(w)} values; header declares "
                                f"{len(elem.properties)}")
            try:
                rows.append([float(t) for t in w[:len(elem.properties)]])
            except ValueError:
                raise XferError("ASCII PLY contains a non-numeric value") from None
        return (np.asarray(rows, dtype=np.float64) if rows else np.zeros((0, len(elem.properties)))), start

    fmt = endian + "".join(PLY_TYPES[p.value_type][0] for p in elem.properties)
    size = struct.calcsize(fmt)
    pos = _payload_start(blob)
    out = np.empty((elem.count, len(elem.properties)), dtype=np.float64)
    for k in range(elem.count):
        if pos + size > len(blob):
            raise XferError(f"binary PLY payload ended after {k} of {elem.count} "
                            f"'{elem.name}' records")
        out[k] = struct.unpack_from(fmt, blob, pos)
        pos += size
    return out, pos


def _collect_fields(table: np.ndarray, names: list[str], n_nodes: int, led: Ledger):
    """Build Vector64 messages for the vertex-property triples XC can express.

    Only nx/ny/nz and red/green/blue are mapped, because those are the triples with an
    established meaning here. Anything else is read but reported: a field in XC-Messages is
    keyed by name *and* carries units, so labelling 'intensity' as physics would be invention.
    """
    fields = []
    groups: dict[str, list[int]] = {}
    for i, n in enumerate(names):
        meaning = KNOWN_TRIPLES.get(n)
        if meaning:
            groups.setdefault(meaning, []).append(i)

    for name, idxs in sorted(groups.items()):
        expected = ["nx", "ny", "nz"] if name == "Normal" else ["red", "green", "blue"]
        present = [names[i] for i in idxs]
        if present != expected:                       # partial triple: not a vector
            led.absent("partial vertex property",
                       f"'{name}' needs all of {expected}; found {present}")
            continue
        msg = vector_pb2.Vector64()
        msg.name = name
        msg.components = 3
        msg.interleaved = True                        # schema convention: per-node components
        msg.size_hint.extend([int(n_nodes), 3])
        if name == "Color":
            msg.units = ""                            # appearance data, not a physical quantity
        msg.values.extend(table[:, idxs].reshape(-1).tolist())
        fields.append(msg)

    unmapped = [n for n in names
                if n not in ("x", "y", "z") and n not in KNOWN_TRIPLES]
    if unmapped:
        led.absent("unmapped vertex properties",
                   f"{', '.join(unmapped)} read but not mapped: XC fields are keyed by name "
                   f"and units, so their meaning is not inferred")
    return fields


def _read_faces(blob, encoding, face_def, endian, after_vertices, vertex_def, n_nodes, led):
    """Decode the face element's index list, one record per face."""
    lists = [p for p in face_def.properties if p.is_list]
    scalars = [p for p in face_def.properties if not p.is_list]
    if not lists:
        raise XferError("PLY 'face' element declares no list property; connectivity is unreadable")
    lp = lists[0]

    out: list[list[int]] = []
    if encoding == "ascii":
        start = _payload_start(blob)
        text = blob[start:].decode("ascii", "replace").splitlines()
        # vertices occupy the first `count` non-blank lines, faces follow
        i = 0
        seen = 0
        while seen < vertex_def.count and i < len(text):
            if text[i].strip():
                seen += 1
            i += 1
        while len(out) < face_def.count and i < len(text):
            w = text[i].split(); i += 1
            if not w:
                continue
            try:
                n = int(w[0]); idxs = [int(t) for t in w[1:1 + n]]
            except ValueError:
                raise XferError("ASCII PLY face line is malformed") from None
            out.append(_validate_face(idxs, n_nodes))
        return out

    # binary: skip the vertex payload, then walk count-prefixed index lists
    pos = _payload_start(blob) + vertex_def.record_size * vertex_def.count
    cfmt = endian + PLY_TYPES[lp.count_type][0]
    value_code = PLY_TYPES[lp.value_type][0]
    csize, vsize = PLY_TYPES[lp.count_type][1], PLY_TYPES[lp.value_type][1]
    for _ in range(face_def.count):
        if pos + csize > len(blob):
            raise XferError("binary PLY face payload ended early")
        (n,) = struct.unpack_from(cfmt, blob, pos); pos += csize
        # The endian/alignment character must lead exactly once: '<' + 'i'*n. Repeating it
        # per value gives an invalid format ('<i<i<i'), and omitting it entirely selects
        # native alignment -- which silently reads from a padded offset on unaligned data.
        raw = struct.unpack_from(endian + value_code * n, blob, pos) if n else ()
        pos += vsize * n
        out.append(_validate_face([int(v) for v in raw], n_nodes))
    return out


def _validate_face(idxs, n_vertices):
    if len(idxs) < 3:
        raise XferError(f"PLY face has {len(idxs)} vertices; a face needs at least 3")
    for k in idxs:
        if not (0 <= k < n_vertices):
            raise XferError(f"PLY face references vertex {k}, but only {n_vertices} exist")
    return idxs


def _add_cell(topo: spatial_pb2.Topology, code: int, nodes) -> None:
    c = topo.cells
    c.element_indices.append(len(c.element_indices))
    c.element_types.append(code)
    c.element_ids.append(0)                  # PLY carries no region identity
    c.node_indices.extend(int(n) for n in nodes)


# --------------------------------------------------------------------------- #
#  writer                                                                     #
# --------------------------------------------------------------------------- #

def write_ply(path: str, topo: spatial_pb2.Topology,
              fields: list[vector_pb2.Vector64] | None = None,
              encoding: str = "ascii") -> Ledger:
    """Write a Topology (and optional nodal fields) as a PLY file.

    The header declares exactly what is written, so the file describes itself and no reader
    has to guess which vertex properties mean what. That self-description is why PLY round
    trips more cleanly than STL: nothing about the layout is implicit.
    """
    if encoding not in ("ascii", "binary_little_endian", "binary_big_endian"):
        raise XferError(f"unknown PLY encoding {encoding!r}")

    nodes = topo_nodes(topo)
    # PLY describes surfaces and points, never volumes: a solid must be written as the skin
    # that bounds it. Emitting cell connectivity directly would turn each hexahedron into an
    # 8-gon and silently change the geometry, so boundary extraction is not optional here.
    # A topology with neither cells nor faces is a point cloud, which PLY expresses perfectly
    # well as vertices alone -- that is content, not an error, so it takes its own path.
    has_cells = len(topo.cells.element_indices) > 0
    has_faces = len(topo.faces.element_indices) > 0
    if has_cells or has_faces:
        conn, census = S.boundary_polygons(topo)
    else:
        conn, census = [], {"polygons": 0}
    led = Ledger("xc-ply", _version())
    led.inputs["file"] = os.path.basename(path)
    led.inputs["encoding"] = encoding

    # Which nodal fields can ride along as vertex properties? Only the recognised triples.
    carry: list[tuple[str, np.ndarray]] = []       # (property base name, [N,3] values)
    for f in (fields or []):
        c = int(f.components) if f.components else 1
        vals = np.asarray(f.values, dtype=np.float64)
        if vals.size == 0:
            continue
        block = vals.reshape(-1, c)
        if block.shape[0] != len(nodes):
            led.dropped("nodal field", f"'{f.name}' has {block.shape[0]} rows; topology has "
                                       f"{len(nodes)} nodes")
            continue
        base = {"Normal": ("nx", "ny", "nz"), "Color": ("red", "green", "blue")}.get(f.name)
        if base is None or c != 3:
            led.absent("nodal field", f"'{f.name}' ({c} component(s)) has no PLY vertex-property "
                                      f"triple; not written")
            continue
        carry.append((base, block))

    # one column list drives both the header and every record, so they cannot disagree
    prop_names = ["x", "y", "z"] + [n for base, _ in carry for n in base]
    columns = [nodes] + [block for _, block in carry]

    header = ["ply", f"format {encoding} 1.0",
              "comment written by xc-ply (Xplicit Computing) -- XC-Messages interchange",
              f"element vertex {len(nodes)}"]
    header += ["property double " + n for n in prop_names]
    # an element with no properties is meaningless, so the face element is omitted entirely
    # for a point cloud rather than declared empty
    if conn:
        header.append(f"element face {len(conn)}")
        header.append("property list uchar int vertex_indices")
    header.append("end_header")

    table = np.hstack(columns) if columns else np.zeros((len(nodes), 3))

    if encoding == "ascii":
        lines = list(header)
        for row in table:
            lines.append(" ".join(_g(v) for v in row))
        for c_ in conn:
            lines.append(str(len(c_)) + " " + " ".join(str(int(k)) for k in c_))
        with open(path, "w") as fout:
            fout.write("\n".join(lines) + "\n")
    else:
        endian = "<" if encoding == "binary_little_endian" else ">"
        out = bytearray(("\n".join(header) + "\n").encode("ascii"))
        vfmt = endian + "d" * table.shape[1]
        for row in table:
            out += struct.pack(vfmt, *[float(v) for v in row])
        for c_ in conn:
            # one count byte then exactly len(c_) indices; a fixed format here would either
            # truncate multi-vertex faces or overrun the buffer
            ffmt = endian + "B" + str(len(c_)) + "i"
            out += struct.pack(ffmt, len(c_), *[int(k) for k in c_])
        with open(path, "wb") as fout:
            fout.write(bytes(out))

    led.preserved("nodes", f"{len(nodes)} vertices written")
    if carry:
        led.preserved("vertex properties",
                      ", ".join(n for base, _ in carry for n in base) + " (from nodal fields)")
    if conn:
        n_poly = census.get("polygons", 0)
        detail = f"{len(conn)} face(s) from boundary extraction"
        if n_poly:
            detail += f" ({n_poly} polygonal face(s) fan-split, since PLY stores index lists)"
        led.preserved("faces", detail)
    else:
        led.absent("faces", "topology has no cells or faces; a point cloud was written")
    return led


def _g(x: float) -> str:
    """Full-precision round-trip formatting (17 significant digits)."""
    return f"{x:.17g}"


def _version() -> str:
    from xctxfer import __version__
    return __version__
