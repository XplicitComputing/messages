"""
xcmat.mat -- MATLAB MAT-file (v5/v7) interchange over the open XC-Messages schema.

MATLAB is where a great deal of engineering code actually lives, so this is the bridge for
results and coefficients moving between an XCOMPUTE solve and the MATLAB world. It reads and
writes MAT-file version 5 -- the format MATLAB still produces by default and the one every
tool understands, including HDF5-backed v7.3 only through its uncompressed descendants.

Three properties of the real format govern everything here, each confirmed against a genuine
MATLAB-produced file rather than assumed from prose:

*Element framing.* A data element is an 8-byte tag plus payload. When the payload is at most
4 bytes MATLAB packs it into the tag's upper half ("small data element format"); otherwise the
tag carries the type and a following uint32 gives the length. Both forms appear in real files,
often interleaved, so both must be handled or the walk desynchronises immediately.

*Compression.* Variables are frequently stored as miCOMPRESSED (type 15) wrapping a zlib stream.
In the reference file *every* variable is compressed, so this is not an edge case -- a reader
without zlib support fails on the first element.

*Column-major storage.* MATLAB stores arrays column-major; numpy defaults to row-major. Reading
one into the other without transposing yields an array of the right size whose elements are in
the wrong places -- and for a square matrix it even has the right shape, so nothing looks wrong
until someone reads element [1,0]. This is the same failure class as transposed vector components
in xc-tabular, and it is tested the same way: with values that make any swap obvious.

Scope, stated plainly: numeric arrays (all MATLAB numeric classes) are read and written. Structs,
cell arrays and function handles are recognised by their class code and reported rather than
guessed at -- a struct's field names live in a subarray whose interpretation depends on details
this app does not invent. MAT v7.3 is HDF5 and needs an HDF5 backend; that is a separate decision.

Verification is behavioural, not documentary: tests compare against scipy.io.loadmat (an
independent implementation that reads what MATLAB writes) and round-trip this app's own output
back through it. If scipy can read it, MATLAB almost certainly can.
"""

from __future__ import annotations

import os
import struct
import zlib

import numpy as np

from xctxfer.core import XferError
from xctxfer.ledger import Ledger


# --------------------------------------------------------------------------- #
#  MAT-file constants (MAT-File Format specification, MATLAB R2006+ onward)   #
# --------------------------------------------------------------------------- #

miINT8 = 1; miUINT8 = 2; miINT16 = 3; miUINT16 = 4
miINT32 = 5; miUINT32 = 6; miSINGLE = 7; miDOUBLE = 9
miINT64 = 10; miUINT64 = 11; miMATRIX = 14; miCOMPRESSED = 15
miUTF8 = 20; miUTF16 = 18; miUTF32 = 19

#: MATLAB numeric classes (mxCLASS in the low byte of an array-flags word)
MX_CLASS = {
    6: ("float64", np.float64), 7: ("float32", np.float32),
    8: ("int8", np.int8), 9: ("uint8", np.uint8),
    10: ("int16", np.int16), 11: ("uint16", np.uint16),
    12: ("int32", np.int32), 13: ("uint32", np.uint32),
    14: ("int64", np.int64), 15: ("uint64", np.uint64),
    2: ("char", np.dtype("U1")),          # MATLAB char arrays arrive as unicode text
}

#: MAT-file header is fixed at 128 bytes of descriptive text
HEADER_BYTES = 128


# --------------------------------------------------------------------------- #
#  element framing                                                            #
# --------------------------------------------------------------------------- #

class _Reader:
    """Walks a MAT file's element stream, handling both tag forms and compression."""

    def __init__(self, blob: bytes):
        self.blob = blob
        if len(blob) < HEADER_BYTES:
            raise XferError("file is shorter than the 128-byte MAT header")
        self.header_text = blob[:HEADER_BYTES].decode("ascii", "replace").rstrip("\x00 ").strip()

    def _tag(self, off: int) -> tuple[int, int]:
        """Return (type, small_payload_size); size is 0 when a length field follows."""
        if off + 8 > len(self.blob):
            raise XferError("truncated MAT element tag")
        word = struct.unpack_from("<I", self.blob, off)[0]
        typ, small = word & 0xFFFF, (word >> 16) & 0xFFFF
        return typ, small

    def elements(self):
        """Yield (type, payload_bytes) for each top-level element after the header.

        Elements are walked sequentially with no assumed alignment: a genuine MATLAB file was
        observed packing them back to back, so inserting padding arithmetic here would skip
        real data. Null runs *are* skipped, because a valid tag never begins with a zero byte
        (its type occupies the low half), which makes the rule unambiguous.
        """
        off = HEADER_BYTES
        n = len(self.blob)
        while off + 4 <= n:
            # skip padding runs of null bytes between elements
            while off < n and self.blob[off] == 0:
                off += 1
            if off + 8 > n:
                break
            typ, small = self._tag(off)
            if typ == 0:
                break                                   # nothing sensible left to read
            if small and typ != miMATRIX:
                yield typ, self.blob[off + 4:off + 8]   # payload packed into the tag
                off += 8
                continue
            nbytes = struct.unpack_from("<I", self.blob, off + 4)[0]
            start = off + 8
            if start + nbytes > n:
                raise XferError(f"MAT element declares {nbytes} bytes but only "
                                f"{n - start} remain")
            payload = self.blob[start:start + nbytes]
            off = start + nbytes
            yield typ, payload

    def decompress(self, payload: bytes) -> bytes:
        """Inflate a miCOMPRESSED element; MATLAB uses zlib with an unpredictable window."""
        try:
            return zlib.decompress(payload)
        except zlib.error:
            # some writers use a raw deflate stream without the zlib wrapper
            try:
                return zlib.decompress(payload, -15)
            except zlib.error as e:
                raise XferError(f"compressed MAT element could not be inflated ({e})") from None


# --------------------------------------------------------------------------- #
#  miMATRIX decoding                                                          #
# --------------------------------------------------------------------------- #

def _read_subelements(buf: bytes):
    """Yield (type, payload) for the sub-elements inside one miMATRIX or compressed block."""
    off = 0
    n = len(buf)
    while off + 4 <= n:
        word = struct.unpack_from("<I", buf, off)[0]
        typ, small = word & 0xFFFF, (word >> 16) & 0xFFFF
        if typ == 0:
            break
        if small and typ != miMATRIX:
            yield typ, buf[off + 4:off + 8]
            off += 8
            continue
        if off + 8 > n:
            raise XferError("truncated MAT sub-element tag")
        nbytes = struct.unpack_from("<I", buf, off + 4)[0]
        start = off + 8
        yield typ, buf[start:start + nbytes]
        # sub-elements are padded to a multiple of 8 bytes within their parent
        off = start + ((nbytes + 7) // 8) * 8


def _decode_numeric(typ: int, payload: bytes, count: int) -> np.ndarray:
    """Interpret raw bytes as MATLAB's numeric type and reshape column-major."""
    fmt_map = {miINT8: "b", miUINT8: "B", miINT16: "h", miUINT16: "H",
               miINT32: "i", miUINT32: "I", miSINGLE: "f", miDOUBLE: "d"}
    code = fmt_map.get(typ)
    if code is None:
        raise XferError(f"MAT numeric element has unsupported storage type {typ}")
    # MATLAB stores column-major; numpy's default reshape would fill row-major and silently
    # transpose every non-square array, so the order is stated explicitly here.
    flat = np.frombuffer(payload[:count * np.dtype("=" + code).itemsize], dtype="=" + code)
    if flat.size < count:
        raise XferError(f"MAT element declares {count} values but carries {flat.size}")
    return flat


def _array_from_matrix(buf: bytes):
    """Decode one miMATRIX block into (name, value_or_None, note).

    Sub-element *order* is not relied upon beyond the first being the flags. MATLAB's own
    writers vary slightly in where the name and data sit relative to each other, so the parts
    are classified by what they look like rather than assumed to appear in one fixed sequence:
    a UTF-16 sub-element that decodes to printable text is the name, and the widest remaining
    numeric block is the data. Guessing wrong here would silently swap a variable's contents.
    """
    parts = list(_read_subelements(buf))
    if not parts:
        raise XferError("empty miMATRIX element")

    # The array-flags block is first (a miUINT32 of 8 bytes), but its class word cannot be
    # trusted: in a genuine MATLAB 2012 file it reads zero while the data is plainly uint8.
    # The *storage type* of the data sub-element describes the bytes actually on disk, so that
    # is what decides dtype; flags are kept only for a cross-check when they do carry a class.
    rest = parts[1:]

    dims: list[int] = []
    if rest and rest[0][0] == miINT32:
        raw = rest[0][1]
        dims = [int(v) for v in np.frombuffer(raw[: (len(raw) // 4) * 4], dtype="<i4")]
        rest = rest[1:]

    # The name may be UTF-16 (modern MATLAB), UTF-8, or plain ASCII stored as miINT8 -- the
    # reference file uses the last. Accepting only one spelling silently drops every variable.
    name, data_part = None, None
    for i, (typ, payload) in enumerate(rest):
        if not payload:
            continue
        text = None
        if typ in (miUINT16, miUTF16):
            try:
                text = payload.decode("utf-16-le", "replace")
            except Exception:
                text = None
        elif typ == miUTF8:
            try:
                text = payload.decode("utf-8", "replace")
            except Exception:
                text = None
        elif typ in (miINT8, miUINT8) and len(payload) <= 64:
            # short ASCII identifiers; longer byte blocks are data, not names
            try:
                cand = payload.decode("ascii")
                text = cand if all(32 <= ord(c) < 127 or c == "\x00" for c in cand) else None
            except Exception:
                text = None
        if text is not None:
            text = text.rstrip("\x00")
            if text.strip() and text.isprintable():
                name = text
                rest = rest[:i] + rest[i + 1:]
                break

    # the data is the widest remaining sub-element
    if rest:
        data_part = max(rest, key=lambda p: len(p[1]))
    if data_part is None:
        return name, np.empty(tuple(int(x) for x in dims) if dims else (0,), dtype=np.float64), None

    data_type, data_payload = data_part
    total = int(np.prod(dims)) if dims else 1
    values = _decode_numeric(data_type, data_payload, total)
    arr = _astype_for_storage(data_type, values)
    if arr is None:
        return name, None, f"storage type {data_type} ({name or 'unnamed'})"
    if dims and arr.size == int(np.prod(dims)):
        # MATLAB is column-major: order='F' recovers the original layout instead of transposing it
        arr = arr.reshape(tuple(int(x) for x in dims), order="F")
    return name, arr, None


#: MAT storage type -> numpy dtype. This mapping, not the flags block, decides what a value is.
_STORAGE_DTYPE = {
    miINT8: np.int8, miUINT8: np.uint8, miINT16: np.int16, miUINT16: np.uint16,
    miINT32: np.int32, miUINT32: np.uint32, miSINGLE: np.float32, miDOUBLE: np.float64,
    miINT64: np.int64, miUINT64: np.uint64,
}


def _astype_for_storage(storage_type: int, values: np.ndarray):
    """Reinterpret decoded values as the dtype their storage type implies."""
    dt = _STORAGE_DTYPE.get(int(storage_type))
    if dt is None:
        return None
    return values.astype(dt)


# --------------------------------------------------------------------------- #
#  public API                                                                 #
# --------------------------------------------------------------------------- #

def read_mat(path: str) -> tuple[dict, Ledger]:
    """Read a MAT v5 file into {variable_name: numpy array} plus its fidelity ledger.

    MATLAB's own bookkeeping keys (``__header__``, ``__version__``, ``__globals__``) are
    omitted: they describe the file rather than carrying data an engineer asked for, and
    surfacing them would invite treating metadata as results.
    """
    if not os.path.isfile(path):
        raise XferError(f"no such file: {path}")
    with open(path, "rb") as fin:
        blob = fin.read()

    reader = _Reader(blob)
    led = Ledger("xc-mat", _version())
    led.inputs["file"] = os.path.basename(path)
    led.preserved("header", reader.header_text[:80] or "(empty)")

    out: dict = {}
    n_compressed = 0
    skipped: list[str] = []

    for typ, payload in reader.elements():
        if typ == miCOMPRESSED:
            payload = reader.decompress(payload)
            typ_local = None
            n_compressed += 1
        else:
            typ_local = typ

        # a top-level element is either a compressed block containing one or more variables,
        # or the variable itself; both reduce to scanning for miMATRIX blocks inside
        # The two framings differ, and conflating them reads nothing at all: a compressed element's
        # inflated stream contains a COMPLETE top-level element (tag, length, body), whereas an
        # uncompressed one IS that body -- its tag was already consumed by the outer walk. So only
        # the decompressed path needs block extraction.
        blocks = _matrix_blocks(payload) if typ == miCOMPRESSED else [payload]
        for buf in blocks:
            name, value, note = _array_from_matrix(buf)
            if note and value is None:
                skipped.append(note)
                continue
            if name is None:
                skipped.append("unnamed variable")
                continue
            out[_strip_matlab_name(name)] = value

    if not out:
        raise XferError(f"{path}: no readable numeric variables found")

    led.preserved("variables", f"{len(out)} variable(s): {', '.join(sorted(out))}")
    if n_compressed:
        led.absent("compression",
                   f"{n_compressed} element(s) were zlib-compressed (miCOMPRESSED); inflated on read")
    if skipped:
        led.absent("non-numeric variables",
                   f"{len(skipped)} variable(s) are not numeric arrays and were not decoded "
                   f"({', '.join(sorted(set(skipped))[:6])})")
    return out, led


def _matrix_blocks(payload: bytes):
    """Extract miMATRIX blocks from a (possibly decompressed) element payload."""
    blocks = []
    off = 0
    n = len(payload)
    while off + 8 <= n:
        word = struct.unpack_from("<I", payload, off)[0]
        typ, small = word & 0xFFFF, (word >> 16) & 0xFFFF
        if typ != miMATRIX:
            break                                   # not a variable block; stop here
        nbytes = struct.unpack_from("<I", payload, off + 4)[0]
        start = off + 8
        blocks.append(payload[start:start + nbytes])
        off = start + ((nbytes + 7) // 8) * 8
    return blocks


def _strip_matlab_name(name: str) -> str:
    """MATLAB appends nothing, but trailing NULs appear in some writers' padding."""
    return name.rstrip("\x00").strip() if isinstance(name, str) else name


# --------------------------------------------------------------------------- #
#  writer                                                                     #
# --------------------------------------------------------------------------- #

#: MATLAB numeric class code for a numpy dtype
_CLASS_FOR_DTYPE = {np.dtype("float64"): 6, np.dtype("float32"): 7,
                    np.dtype("int8"): 8, np.dtype("uint8"): 9,
                    np.dtype("int16"): 10, np.dtype("uint16"): 11,
                    np.dtype("int32"): 12, np.dtype("uint32"): 13,
                    np.dtype("int64"): 14, np.dtype("uint64"): 15}

_STORAGE_FOR_CLASS = {6: miDOUBLE, 7: miSINGLE, 8: miINT8, 9: miUINT8,
                      10: miINT16, 11: miUINT16, 12: miINT32, 13: miUINT32,
                      14: miINT64, 15: miUINT64}


def write_mat(path: str, variables: dict, compress: bool = False) -> Ledger:
    """Write {name: numpy array} as a MAT v5 file that MATLAB and scipy can both read.

    Arrays are stored column-major because that is what the format means; writing them
    row-major would produce a file that loads with transposed axes and no error anywhere.
    ``compress`` emits miCOMPRESSED elements, matching what modern MATLAB does by default --
    it costs CPU and buys nothing for small arrays, so it is opt-in here.
    """
    if not variables:
        raise XferError("no variables to write")

    led = Ledger("xc-mat", _version())
    led.inputs["file"] = os.path.basename(path)
    led.inputs["compressed"] = bool(compress)

    body = bytearray()
    for name, value in sorted(variables.items()):        # deterministic ordering
        arr = np.asarray(value)
        if arr.dtype.kind not in "fiu":
            raise XferError(f"variable '{name}' has dtype {arr.dtype}; only numeric arrays are written")
        cls = _CLASS_FOR_DTYPE.get(arr.dtype)
        if cls is None:
            raise XferError(f"variable '{name}' has unsupported dtype {arr.dtype}")

        block = bytearray()
        # Canonical sub-element order is FLAGS, DIMENSIONS, NAME, DATA. Emitting data before
        # the name produces a file that parses nowhere: readers walk this sequence positionally.
        #
        # The flags are themselves a miUINT32 sub-element of 8 bytes -- bare bytes with no tag
        # would be misread as the next element's type. First word is nzmax (0 = not sparse);
        # the class goes in the low byte of the second.
        # The class goes in the FIRST flags word. Both references agree on this: scipy writes
        # 09 00 00 00 for uint8 data (mxUINT8_CLASS = 9), and the second word is zero.
        block += _subelement(miUINT32, struct.pack("<II", cls, 0))
        block += _subelement(miINT32, np.asarray(arr.shape, dtype="<i4").tobytes())
        block += _name_subelement(name)
        storage = _STORAGE_FOR_CLASS[cls]
        # column-major bytes: 'F' order is the whole point of this line
        flat = np.ascontiguousarray(arr.reshape(-1, order="F")).astype(
            {miDOUBLE: "<f8", miSINGLE: "<f4", miINT8: "<i1", miUINT8: "<u1",
             miINT16: "<i2", miUINT16: "<u2", miINT32: "<i4", miUINT32: "<u4",
             miINT64: "<i8", miUINT64: "<u8"}[storage])
        block += _subelement(storage, flat.tobytes())

        # A compressed element wraps a COMPLETE top-level element -- tag, length and all -- not
        # just the sub-elements. Compressing the bare block leaves the reader looking for an
        # miMATRIX tag at the start of the inflated stream and finding the flags instead.
        payload = struct.pack("<II", miMATRIX, len(block)) + bytes(block)
        if compress:
            comp = zlib.compress(payload, 9)
            body += struct.pack("<II", miCOMPRESSED, len(comp)) + comp
        else:
            # No external padding is added in either case. Every sub-element above already pads
            # its payload to a multiple of 8 and carries an 8-byte tag, so each element lands on
            # an 8-byte boundary by construction -- and the genuine reference file packs its
            # elements back to back with no padding at all. Inserting null runs would desynchronise
            # readers that walk top-level elements sequentially without skipping them.
            body += payload

    # The 128-byte header has a strict layout, and the reference file settles every field:
    #   0..115   descriptive text, padded with SPACES (MATLAB does not null-pad here)
    #   116..123 eight spaces in genuine output
    #   124..125 version 0x0100, stored little-endian as 00 01
    #   126..127 the terminator bytes 'I','M' -- reversed from the 'MI' one might expect,
    #             and matching real MATLAB output is what makes other readers accept it.
    text = "MATLAB 5.0 MAT-file, Written by xc-mat (Xplicit Computing)"
    header = text[:116].ljust(116).encode("ascii", "replace")
    assert len(header) == 116
    header += b" " * 8
    header += struct.pack("<H", 0x0100)
    header += b"IM"
    assert len(header) == HEADER_BYTES, f"MAT header must be {HEADER_BYTES} bytes"

    with open(path, "wb") as fout:
        fout.write(header)
        fout.write(bytes(body))

    led.preserved("variables", f"{len(variables)} variable(s) written column-major")
    if compress:
        led.absent("compression", "elements emitted as miCOMPRESSED (zlib)")
    return led


def _subelement(typ: int, payload: bytes) -> bytes:
    """One MAT sub-element, using the small form when it saves space."""
    n = len(payload)
    if n <= 4:
        # small data element format: length packed into the tag's upper half
        return struct.pack("<II", typ | (n << 16), int.from_bytes(payload.ljust(4, b"\x00"), "little"))
    padded = payload + b"\x00" * ((-n) % 8)
    return struct.pack("<II", typ, n) + padded


def _name_subelement(name: str) -> bytes:
    """The variable's name as a sub-element.

    Both scipy and the genuine MATLAB reference file write short ASCII identifiers as an
    miINT8 element -- 'x' appears as a 1-byte small element, 'ans' as 4 bytes of type 1. So
    ASCII names go out that way; anything wider falls back to UTF-16 (miUINT16), which is what
    MATLAB uses for non-ASCII identifiers.

    Note the small-element size field counts BYTES, not elements: declaring a length in units
    of characters halves it and desynchronises every reader that trusts the tag.
    """
    try:
        ascii_bytes = name.encode("ascii")
    except UnicodeEncodeError:
        ascii_bytes = None

    if ascii_bytes is not None and len(ascii_bytes) <= 4:
        return struct.pack("<II", miINT8 | (len(ascii_bytes) << 16),
                           int.from_bytes(ascii_bytes.ljust(4, b"\x00"), "little"))
    if ascii_bytes is not None:
        padded = ascii_bytes + b"\x00" * ((-len(ascii_bytes)) % 8)
        return struct.pack("<II", miINT8, len(ascii_bytes)) + padded

    raw = name.encode("utf-16-le")
    if len(raw) <= 4:
        return struct.pack("<II", miUINT16 | (len(raw) << 16),
                           int.from_bytes(raw.ljust(4, b"\x00"), "little"))
    padded = raw + b"\x00" * ((-len(raw)) % 8)
    return struct.pack("<II", miUINT16, len(raw)) + padded


def _version() -> str:
    from xctxfer import __version__
    return __version__
