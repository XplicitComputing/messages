"""Surgical protobuf wire-format editor for XC *.xcs System files.

Establish the known before resolving the unknown: this module's no-op round-trip is
asserted byte-exact against every production Demo4a *.xcs in the test suite.  Edits replace
or remove individual TLV records; every other byte is preserved as an original span, so a
variant differs from its baseline exactly where spec §4.5 says it should — nothing more.

Offset model: Nodes carry ABSOLUTE offsets into the source buffer (key_start..val_end),
so raw preservation is a plain slice and nested messages need no parent-relative math.

proto3 wire ref: record = key varint (field<<3 | wire_type), then value by type:
    wt0 varint | wt1 fixed64 (8 B) | wt2 length-delimited (len varint + payload) | wt5 fixed32 (4 B)

Schema field numbers (concept.proto / meta.proto, verified against production files):
    System:   meta=1  referenced_files=7  physical_constants=12 (Record64)
    Meta:     name=1  uid=2  directory=3  series=7  parent=10  length_units=40  geometric_length_units=41
    Record64: name=1  length_units=8  data=10 (repeated Vector64)
    Vector64: name=1  components=2  units=5  values=10 (packed double, IEEE-754 binary64 LE)
"""
from __future__ import annotations

import struct

WT_VARINT, WT_FIXED64, WT_LEN, WT_FIXED32 = 0, 1, 2, 5

SYSTEM_META, SYSTEM_REF_FILES, SYSTEM_PHYS_CONSTANTS = 1, 7, 12
META_NAME, META_UID, META_DIRECTORY, META_SERIES, META_PARENT = 1, 2, 3, 7, 10
META_LENGTH_UNITS, META_GEOM_LENGTH_UNITS = 40, 41
REC64_NAME, REC64_DATA = 1, 10
VEC_NAME, VEC_COMPONENTS, VEC_UNITS, VEC_VALUES = 1, 2, 5, 10

LENGTH_UNIT_NAMES = {0: "m", 1: "cm", 2: "mm", 3: "um", 4: "km", 5: "in", 6: "ft", 7: "yd", 8: "mi"}


class WireError(Exception):
    pass


def _read_varint(buf: bytes, i: int) -> tuple[int, int]:
    value = shift = 0
    while True:
        if i >= len(buf):
            raise WireError("truncated varint")
        b = buf[i]; i += 1
        value |= (b & 0x7F) << shift
        if not (b & 0x80):
            return value, i
        shift += 7
        if shift > 63:
            raise WireError("varint overflow")


def _write_varint(value: int) -> bytes:
    out = bytearray()
    while True:
        b = value & 0x7F
        value >>= 7
        if value:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


class Node:
    """One TLV record with absolute offsets; raw span == buf[key_start:val_end]."""

    __slots__ = ("field", "wt", "key_start", "val_start", "val_end")

    def __init__(self, field: int, wt: int, key_start: int, val_start: int, val_end: int):
        self.field = field
        self.wt = wt
        self.key_start = key_start
        self.val_start = val_start
        self.val_end = val_end

    def raw(self, buf: bytes) -> bytes:
        return buf[self.key_start:self.val_end]


def parse(buf: bytes, start: int = 0, end: int | None = None) -> list[Node]:
    """Walk TLVs in [start, end).  Payloads are NOT interpreted — callers decide by schema path."""
    if end is None:
        end = len(buf)
    nodes, i = [], start
    while i < end:
        key_start = i
        key, i = _read_varint(buf, i)
        field, wt = key >> 3, key & 7
        if field == 0:
            raise WireError(f"field 0 at offset {key_start}")
        # val_start = payload position AFTER the wire-type's framing bytes
        # (for wt2 that is past the length varint — an off-by-here desyncs every nested parse)
        if wt == WT_VARINT:
            vstart = i
            _, i = _read_varint(buf, i)
        elif wt == WT_FIXED64:
            vstart = i
            i += 8
        elif wt == WT_LEN:
            n, i = _read_varint(buf, i)
            vstart = i
            i += n
        elif wt == WT_FIXED32:
            vstart = i
            i += 4
        else:
            raise WireError(f"wire type {wt} (groups/invalid) at offset {key_start}")
        if i > end:
            raise WireError("record overruns span")
        nodes.append(Node(field, wt, key_start, vstart, i))
    return nodes


# ---- value accessors ---------------------------------------------------------------

def payload(buf: bytes, node: Node) -> bytes:
    return buf[node.val_start:node.val_end]


def as_string(buf: bytes, node: Node) -> str:
    if node.wt != WT_LEN:
        raise WireError(f"field {node.field}: expected length-delimited")
    return payload(buf, node).decode("utf-8")


def as_int(buf: bytes, node: Node) -> int:
    if node.wt != WT_VARINT:
        raise WireError(f"field {node.field}: expected varint")
    v, _ = _read_varint(buf, node.val_start)
    return v


def as_doubles(buf: bytes, node: Node) -> list[float]:
    """Packed IEEE-754 binary64 LE payload (Vector64.values)."""
    if node.wt != WT_LEN or len(payload(buf, node)) % 8:
        raise WireError(f"field {node.field}: not a packed-double payload")
    p = payload(buf, node)
    return list(struct.unpack(f"<{len(p)//8}d", p))


def children(buf: bytes, node: Node) -> list[Node]:
    """Interpret a wt2 payload as an embedded message (schema-driven; caller knows the path)."""
    if node.wt != WT_LEN:
        raise WireError(f"field {node.field}: not length-delimited")
    return parse(buf, node.val_start, node.val_end)


def _len_tlv(field: int, data: bytes) -> bytes:
    return _write_varint((field << 3) | WT_LEN) + _write_varint(len(data)) + data


# ---- edit primitives ----------------------------------------------------------------

def _replace_string(node: Node, new_text: str) -> bytes:
    return _len_tlv(node.field, new_text.encode("utf-8"))


def _patch_packed_doubles(buf: bytes, node: Node, values) -> bytes:
    """Overwrite a packed-double payload; byte length MUST be preserved (minimal-diff rule)."""
    old = payload(buf, node)
    n = len(values)
    if len(old) != 8 * n:
        raise WireError(f"field {node.field}: payload is {len(old)} B, expected {8*n} B "
                        f"(component-count mismatch — refusing to resize)")
    return _len_tlv(node.field, b"".join(struct.pack("<d", float(v)) for v in values))


def edit_system(buf: bytes, *, name: str | None = None, directory: str | None = None,
                drop_session: bool = False, ref_rewrites: dict[str, str] | None = None,
                const_overrides: dict[str, list[float]] | None = None) -> bytes:
    """Apply spec §4.5 edits to a serialized System; untouched spans are preserved verbatim.

    Least surprise: with no options given this is a pure span-copy (byte-identical).

    name/directory   replace Meta.name(1)/Meta.directory(3) string payloads
    drop_session     remove Meta.uid(2)/Meta.parent(10) varints — session-scoped, server reassigns
    ref_rewrites     map old referenced_files value -> new relative path; unmatched entries kept verbatim
    const_overrides  property-key name -> replacement doubles for its Vector64.values payload
    """
    need_const = bool(const_overrides)
    out = bytearray()
    for node in parse(buf):
        f = node.field
        if f == SYSTEM_META:
            meta_out = bytearray()
            for mnode in children(buf, node):
                mf = mnode.field
                if drop_session and mf in (META_UID, META_PARENT):
                    continue                                    # removed entirely (§4.5 step 2)
                if mf == META_NAME and name is not None:
                    meta_out += _replace_string(mnode, name)
                elif mf == META_DIRECTORY and directory is not None:
                    meta_out += _replace_string(mnode, directory)
                else:
                    meta_out += mnode.raw(buf)                  # verbatim span
            out += _len_tlv(f, bytes(meta_out))
        elif f == SYSTEM_REF_FILES and ref_rewrites:
            text = as_string(buf, node)
            if text in ref_rewrites:                            # geometry linked, never copied (D5)
                out += _replace_string(node, ref_rewrites[text])
            else:
                out += node.raw(buf)                            # preserved verbatim (+ S302 INFO upstream)
        elif f == SYSTEM_PHYS_CONSTANTS and need_const:
            # wrap the rebuilt payload in its field-12 TLV header — same as the meta branch
            out += _len_tlv(f, _edit_record64(buf, node, const_overrides))
        else:
            out += node.raw(buf)
    return bytes(out)


def _edit_record64(buf: bytes, node: Node, overrides: dict[str, list[float]]) -> bytes:
    """Rebuild Record64 with patched Vector64.values payloads (same byte length enforced).

    Structure note: each field-10 child of Record64 IS one Vector64 entry — descend once,
    not twice (the double-descent bug this function's tests now guard against).
    """
    out = bytearray()
    for rnode in children(buf, node):                           # Record64's own fields
        if rnode.field != REC64_DATA:
            out += rnode.raw(buf)
            continue
        vnodes = children(buf, rnode)                           # this Vector64 entry's fields
        vec_name = next((as_string(buf, e) for e in vnodes
                         if e.field == VEC_NAME and e.wt == WT_LEN), None)
        if vec_name not in overrides:
            out += rnode.raw(buf)
            continue
        entry_out = bytearray()
        patched = False
        for vnode in vnodes:
            if vnode.field == VEC_VALUES and not patched:
                entry_out += _patch_packed_doubles(buf, vnode, overrides[vec_name])
                patched = True
            else:
                entry_out += vnode.raw(buf)
        out += _len_tlv(rnode.field, bytes(entry_out))
    return bytes(out)


# ---- read-side summary (feeds the deterministic variant.json mirror, Q8) ------------

def summarize(buf: bytes) -> dict:
    """Decode the subset of System fields xc-sweep owns; camelCase per platform mirror shape.

    M0 scope: meta scalars + referencedFiles + physicalConstants.  uid/parent/timestamps are
    rendered as strings exactly like Demo4a's production mirrors.  M1 formalizes the full
    mirror once protobuf bindings are vendored (bindings/build.py).
    """
    meta: dict = {}
    refs: list[str] = []
    consts: dict | None = None
    for node in parse(buf):
        f = node.field
        if f == SYSTEM_META:
            # varint fields we render as strings/ints per platform mirror shape; wt2 = text
            _VARINT_OK = {META_UID, META_PARENT, 11, 12, 13, META_LENGTH_UNITS, META_GEOM_LENGTH_UNITS}
            for mnode in children(buf, node):
                mf, mw = mnode.field, mnode.wt
                if mw != WT_LEN and mf not in _VARINT_OK:
                    continue
                try:
                    if mf == META_NAME:            meta["name"] = as_string(buf, mnode)
                    elif mf == META_UID:           meta["uid"] = str(as_int(buf, mnode))
                    elif mf == META_DIRECTORY:     meta["directory"] = as_string(buf, mnode)
                    elif mf == 5:                  meta["owner"] = as_string(buf, mnode)
                    elif mf == META_SERIES:        meta["series"] = as_string(buf, mnode)
                    elif mf == 8:                  meta["sysInfo"] = as_string(buf, mnode)
                    elif mf == 9:                  meta["geomInfo"] = as_string(buf, mnode)
                    elif mf == META_PARENT:        meta["parent"] = str(as_int(buf, mnode))
                    elif mf in (11, 12, 13):       meta[{11: "created", 12: "saved", 13: "modified"}[mf]] = str(as_int(buf, mnode))
                    elif mf == META_LENGTH_UNITS:      meta["lengthUnits"] = as_int(buf, mnode)
                    elif mf == META_GEOM_LENGTH_UNITS: meta["geometricLengthUnits"] = as_int(buf, mnode)
                except WireError:
                    pass                                      # unknown shape — skip, never guess
        elif f == SYSTEM_REF_FILES and node.wt == WT_LEN:
            refs.append(as_string(buf, node))
        elif f == SYSTEM_PHYS_CONSTANTS:
            consts = _summarize_record64(buf, node)
    out: dict = {}
    if meta:   out["meta"] = meta
    if refs:   out["referencedFiles"] = refs
    if consts: out["physicalConstants"] = consts
    return out


def _summarize_record64(buf: bytes, node: Node) -> dict:
    """Record64 -> {name, lengthUnits, data:[{name, components, units, values}]}.

    Each field-10 child IS one Vector64 entry (descend once).  WireError on a single
    entry skips that entry — never the whole record.
    """
    rec: dict = {}
    data: list[dict] = []
    for rnode in children(buf, node):
        try:
            if rnode.field == REC64_NAME and rnode.wt == WT_LEN:
                rec["name"] = as_string(buf, rnode)
            elif rnode.field == 8 and rnode.wt == WT_VARINT:
                rec["lengthUnits"] = as_int(buf, rnode)
            elif rnode.field == REC64_DATA:
                entry: dict = {}
                for e in children(buf, rnode):                   # Vector64's fields
                    if e.field == VEC_NAME and e.wt == WT_LEN:      entry["name"] = as_string(buf, e)
                    elif e.field == VEC_COMPONENTS:                 entry["components"] = as_int(buf, e)
                    elif e.field == VEC_UNITS and e.wt == WT_LEN:   entry["units"] = as_string(buf, e)
                    elif e.field == VEC_VALUES:                     entry["values"] = as_doubles(buf, e)
                if "name" in entry:
                    data.append(entry)
        except WireError:
            continue
    if data:
        rec["data"] = data
    return rec


def mirror_json(summary: dict) -> bytes:
    """Deterministic mirror bytes (Q8): sorted keys, compact separators, repr-exact floats."""
    import json
    return json.dumps(summary, sort_keys=True, separators=(",", ":")).encode("utf-8")
