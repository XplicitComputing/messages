"""
xctab.tabular -- tabular field data over the open XC-Messages schema.

Every other sibling app moves *geometry*. This one moves *results*: the numbers a
solver produces and an engineer actually reads. xcompute-client exports CSV; pandas,
Excel, MATLAB and every in-house script consume CSV. The bridge between those worlds
is Messages::Vector64, and it is narrower than it looks -- three conventions have to
be right or the data arrives plausible and wrong.

**1. Interleaving.** Vector64 stores components per node: [c0_n0, c1_n0, ..., c0_n1].
A CSV table stores one row per node with a column per component. Writing must
de-interleave and reading must re-interleave; getting either backwards transposes the
components of every vector field in the file while leaving scalar fields untouched --
so a 3-component velocity would come back as three separate scalars, or worse, look
fine until someone reads v_y expecting y-velocity.

**2. size_hint.** The schema carries `size_hint = [n, components]`, and per the field
conventions handoff it is the *only* reliable discriminator between an FP32 stream
reinterpreted as FP64 and a genuine one -- server output frequently leaves it empty.
This app always writes it, so downstream consumers stop having to guess dtype.

**3. Association.** Nothing in a Vector64 says whether its values are indexed by node,
by element, or are a summary statistic; directory placement does not imply it either,
and a name beginning "Element|" can still be node-indexed. Length is the only evidence
available, so this app *classifies* against n_nodes and n_cells and reports ambiguity
rather than resolving it by guesswork:

    len(values) == n_nodes  * components   -> node-indexed
    len(values) == n_cells  * components   -> element-indexed
    otherwise                              -> summary or ambiguous (reported, not guessed)

Units are accepted in both notations the deck uses -- bracketed `[m]`, `[kg/mol]` and
dimensionless `[ ]` from xcompute-server, bare `K` and `m s^-1` from examples -- since
brackets are a dimension wrapper, `[expr]` means `expr`. The original string is kept
verbatim so nothing is silently rewritten.

Grouping columns into multi-component fields is **never inferred**. A prefix pattern
like `v_x, v_y, v_z` looks like one vector and may not be; declaring it explicitly via
a `# field` directive is required, and the absence of a declaration is reported.
"""

from __future__ import annotations

import os
import re

import numpy as np

import vector_pb2

from xctxfer.core import XferError, field_values
from xctxfer.ledger import Ledger


# --------------------------------------------------------------------------- #
#  units                                                                      #
# --------------------------------------------------------------------------- #

_BRACKETED = re.compile(r"^\s*\[(?P<body>[^\]]*)\]\s*$")


def normalize_units(text: str) -> str | None:
    """Validate a unit string in either notation; return its bare dimension form.

    xcompute-server writes bracket notation (`[m]`, `[kg/mol]`, `[ ]`); the repo's own
    examples write bare notation (`K`, `m s^-1`). Brackets are a *wrapper* around a
    dimension expression, so unwrapping is lossless and comparing across the two
    notations becomes possible. An empty body means dimensionless.

    Returns None for an unset/empty string rather than raising: "no units declared"
    is a fact about the file, not an error in it.
    """
    if text is None:
        return None
    raw = text.strip()
    if not raw:
        return None
    m = _BRACKETED.match(raw)
    body = (m.group("body") if m else raw).strip()
    # a dimension expression we cannot parse is still worth carrying verbatim; the
    # point here is to accept both spellings, not to police SI algebra
    return body


def units_agree(a: str | None, b: str | None) -> bool:
    """True when two unit strings denote the same dimension in either notation."""
    na, nb = normalize_units(a), normalize_units(b)
    if na is None and nb is None:
        return True
    if na is None or nb is None:
        return False
    return na.replace(" ", "") == nb.replace(" ", "")


# --------------------------------------------------------------------------- #
#  header parsing                                                             #
# --------------------------------------------------------------------------- #

_FIELD_DIRECTIVE = re.compile(
    r"^#\s*field\s+(?P<name>\S+)\s+columns=(?P<cols>[^\s]+)"
    r"(?:\s+units=(?P<units>\S*))?(?:\s+components=(?P<ncomp>\d+))?", re.IGNORECASE)

_ID_COLUMNS = {"node", "nodeid", "node_id", "point", "pointid", "point_id",
               "id", "index", "idx", "n"}


def _split_header(line: str) -> list[str]:
    """Split a CSV header on commas, tolerating quoted names."""
    out, cur, in_quote = [], "", False
    for ch in line:
        if ch == '"':
            in_quote = not in_quote
        elif ch == "," and not in_quote:
            out.append(cur.strip()); cur = ""
        else:
            cur += ch
    out.append(cur.strip())
    return out


def _strip_units(column: str) -> tuple[str, str | None]:
    """Separate a column label from an inline unit annotation: 'T[K]' -> ('T','[K]')."""
    m = re.match(r"^(?P<name>[^\[\]]+?)\s*(?P<units>\[[^\]]*\])?\s*$", column)
    if not m:
        return column, None
    name = m.group("name").strip()
    units = m.group("units")
    return (name or column), units


class TableSpec:
    """What a CSV file declares about itself, before any numbers are read."""

    def __init__(self):
        self.header_lineno: int | None = None   # 1-based line of the header row
        self.columns: list[str] = []            # labels as written
        self.names: list[str] = []              # labels, unit-stripped and lowercased
        self.display: list[str] = []            # labels, unit-stripped, original case
        self.units: dict[str, str | None] = {}  # column label -> unit string
        self.id_column: int | None = None       # index of a node-id column, if present
        self.fields: list[dict] = []            # declared multi-component fields
        self.declared_grouping = False

    def add_directive(self, name: str, cols: str, units: str | None) -> None:
        members = [c.strip() for c in cols.split(",") if c.strip()]
        n = len(members)
        self.fields.append({"name": name, "columns": members,
                            "units": units, "components": n})
        self.declared_grouping = True


def parse_header(lines: list[str]) -> TableSpec:
    """Read directives and the header row from a CSV's leading comment block."""
    spec = TableSpec()
    header_line = None
    for lineno, line in enumerate(lines, start=1):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            m = _FIELD_DIRECTIVE.match(stripped)
            if m:
                spec.add_directive(m.group("name"), m.group("cols"), m.group("units"))
            continue
        header_line = line
        spec.header_lineno = lineno             # remember it so data parsing skips it
        break                                   # first non-comment line is the header
    if header_line is None:
        raise XferError("CSV has no header row (only comments or blank lines)")

    spec.columns = _split_header(header_line)
    for i, col in enumerate(spec.columns):
        name, units = _strip_units(col)
        # property keys are case-sensitive (T and t are different quantities), so the
        # original spelling is kept for output while a lowercased copy drives matching
        spec.display.append(name)
        spec.names.append(name.lower())
        if units:
            spec.units[col] = units
        lower = name.strip().lower()
        if lower in _ID_COLUMNS and spec.id_column is None:
            spec.id_column = i

    # A declared field must reference columns that exist; silently ignoring a typo
    # would drop data, so it fails loudly instead. Both spellings are accepted -- the
    # bare name and the label with its inline unit -- because write_csv emits directives
    # naming bare columns while the header carries units, and rejecting our own output
    # would be absurd.
    known = set()
    for col in spec.columns:
        known.add(col.lower())
        stripped, _ = _strip_units(col)
        known.add(stripped.lower())
    for f in spec.fields:
        missing = [c for c in f["columns"] if c.lower() not in known]
        if missing:
            raise XferError(f"declared field '{f['name']}' references unknown column(s): {missing}")
    return spec


# --------------------------------------------------------------------------- #
#  reader                                                                     #
# --------------------------------------------------------------------------- #

def read_csv(path: str) -> tuple[list[vector_pb2.Vector64], np.ndarray | None, Ledger]:
    """Read a CSV table into one Vector64 per declared field (or per column).

    Returns (fields, coordinates_or_None, ledger). Coordinates are returned when the
    table carries x/y/z columns, so a standalone results file can still seed a
    Topology; they are *not* written into a mesh here, because associating them with
    cells would be a guess this app does not make.

    Values are re-interleaved into Vector64's per-node layout on the way out -- that
    step is the whole reason this function exists rather than `np.loadtxt`.
    """
    if not os.path.isfile(path):
        raise XferError(f"no such file: {path}")
    with open(path, "r", errors="replace") as fin:
        lines = fin.readlines()

    spec = parse_header(lines)
    rows: list[list[float]] = []
    id_values: list[int] | None = [] if spec.id_column is not None else None
    for lineno, line in enumerate(lines, start=1):
        s = line.strip()
        if not s or s.startswith("#") or lineno == spec.header_lineno:
            continue
        parts = [p.strip() for p in s.split(",")]
        if len(parts) != len(spec.columns):
            raise XferError(f"{path}:{lineno}: {len(parts)} values but header declares "
                            f"{len(spec.columns)} columns")
        try:
            vals = [float(p) for p in parts]
        except ValueError as e:
            raise XferError(f"{path}:{lineno}: non-numeric value ({e})") from None
        if id_values is not None:
            raw = parts[spec.id_column]
            try:
                id_values.append(int(float(raw)))
            except ValueError:
                raise XferError(f"{path}:{lineno}: node-id column holds {raw!r}") from None
            vals[spec.id_column] = float("nan")   # excluded from the data columns below
        rows.append(vals)

    if not rows:
        raise XferError(f"{path}: header found but no data rows")

    table = np.asarray(rows, dtype=np.float64)              # [rows, cols] in file units
    n_rows = table.shape[0]

    led = Ledger("xc-tabular", _version())
    led.inputs["file"] = os.path.basename(path)
    led.preserved("rows", f"{n_rows} data row(s), {len(spec.columns)} column(s)")

    # coordinates, when the table happens to carry them
    coords = None
    xyz = [i for i, n in enumerate(spec.names) if n in ("x", "y", "z")]
    if len(xyz) == 3:
        order = sorted(((spec.names.index(a), a) for a in ("x", "y", "z")))
        coords = table[:, [i for i, _ in order]]            # [n_rows, 3] [L]
        led.preserved("coordinates", f"x/y/z columns found; {n_rows} positions available")

    fields: list[vector_pb2.Vector64] = []
    consumed: set[int] = set()

    def column_index(label: str) -> int:
        """Locate a declared column by label, falling back to its unit-stripped name."""
        if label in spec.columns:
            return spec.columns.index(label)
        for i, n in enumerate(spec.names):
            if n == label.lower():
                return i
        raise XferError(f"declared column '{label}' is not in the header")

    for f in spec.fields:                                   # declared groupings first
        idxs = [column_index(c) for c in f["columns"]]
        consumed.update(idxs)
        msg = vector_pb2.Vector64()
        msg.name = f["name"]
        msg.components = len(idxs)
        msg.interleaved = True                              # schema convention: per-node
        if f.get("units"):
            msg.units = f["units"]
        elif any(spec.columns[i] in spec.units for i in idxs):
            first = next((spec.columns[i] for i in idxs if spec.columns[i] in spec.units), None)
            msg.units = spec.units[first]
        # de-interleave is a no-op here: we are gathering columns, not unrolling them
        block = table[:, idxs].reshape(-1)                  # [n*components], node-major
        msg.values.extend(block.tolist())
        _stamp_size_hint(msg, n_rows, len(idxs))
        fields.append(msg)

    for i, col in enumerate(spec.columns):                  # then anything undeclared
        if i == spec.id_column or i in consumed:
            continue
        if coords is not None and i in xyz:
            continue                                        # coordinates are reported once
        msg = vector_pb2.Vector64()
        msg.name = spec.display[i] or f"column_{i}"
        msg.components = 1
        msg.interleaved = True
        if col in spec.units:
            msg.units = spec.units[col]
        msg.values.extend(table[:, i].tolist())
        _stamp_size_hint(msg, n_rows, 1)
        fields.append(msg)

    if not spec.declared_grouping and len(fields) > 1:
        led.inferred("grouping",
                     f"no '# field' directives present; {len(fields)} column(s) read as "
                     f"independent scalar fields (a prefix pattern was NOT assumed to be a vector)")
    if id_values is not None:
        led.absent("node ids",
                   f"id column detected but XC-Messages addresses nodes by position; "
                   f"ids are reported, not stored ({min(id_values)}..{max(id_values)})")
    return fields, coords, led


def _stamp_size_hint(msg: vector_pb2.Vector64, n: int, components: int) -> None:
    """Record [n, components] so consumers can tell FP32 from FP64 without guessing."""
    del msg.size_hint[:]
    msg.size_hint.extend([int(n), int(components)])


# --------------------------------------------------------------------------- #
#  writer                                                                     #
# --------------------------------------------------------------------------- #

def write_csv(path: str, fields: list[vector_pb2.Vector64],
              coords: np.ndarray | None = None) -> Ledger:
    """Write Vector64 field(s) as a CSV table, de-interleaving each into columns.

    A 3-component field becomes three columns named `<name>_0..2` (or `_x/_y/_z` when
    the component count is exactly three and the name suggests a vector -- no: naming
    stays mechanical so nothing is invented). Component order matches the schema's
    per-node interleaving, which is what makes the round trip exact.

    `# field` directives are emitted for every multi-component field so the file reads
    back into the same grouping without anyone re-deriving it from column names.
    """
    if not fields:
        raise XferError("no fields to write")

    led = Ledger("xc-tabular", _version())
    led.inputs["file"] = os.path.basename(path)

    n_rows = None
    columns: list[str] = []          # header labels
    blocks: list[np.ndarray] = []    # one [n, k] array per field
    directives: list[dict] = []

    for f in fields:
        vals = field_values(f)                       # (N, C) already de-interleaved
        c = int(f.components) if f.components else 1
        if n_rows is None:
            n_rows = vals.shape[0]
        elif vals.shape[0] != n_rows:
            raise XferError(
                f"field '{f.name}' has {vals.shape[0]} rows; earlier fields have {n_rows}")
        name = f.name or "field"
        if c == 1:
            columns.append(_label(name, f.units))
            blocks.append(vals.reshape(-1, 1))
        else:
            for k in range(c):
                columns.append(_label(f"{name}_{k}", f.units))
            blocks.append(vals)
            directives.append({"name": name, "columns": [f"{name}_{k}" for k in range(c)],
                               "units": f.units or None, "components": c})

    assert n_rows is not None
    if coords is not None:
        # coordinates lead the table so a standalone results file stays self-describing;
        # they are added before the header is built, or the two would disagree
        columns = ["x", "y", "z"] + columns
        blocks.insert(0, np.asarray(coords, dtype=np.float64))
    header = ",".join(columns)

    lines = [f"# written by xc-tabular (Xplicit Computing) -- XC-Messages interchange",
             f"# rows={n_rows}  fields={len(fields)}  interleaving=per-node (schema convention)"]
    for d in directives:
        units = f" units={d['units']}" if d.get("units") else ""
        lines.append(f"# field {d['name']} columns={','.join(d['columns'])}{units} "
                     f"components={d['components']}")
    lines.append(header)

    table = np.hstack(blocks)                        # [n_rows, n_columns]
    for row in table:
        lines.append(",".join(_fmt(v) for v in row))

    with open(path, "w") as fout:
        fout.write("\n".join(lines) + "\n")

    led.preserved("rows", f"{n_rows} row(s), {len(columns)} column(s)")
    multi = [f.name or "?" for f in fields if (f.components or 1) > 1]
    if multi:
        led.preserved("grouping",
                      f"multi-component field(s) {', '.join(multi)} written with '# field' "
                      f"directives so the grouping survives re-read")
    else:
        led.absent("grouping", "all fields are scalar; no directive needed")
    for f in fields:
        if not (f.size_hint):
            led.inferred("size_hint", f"field '{f.name}' arrived without size_hint")
    return led


def _label(name: str, units: str | None) -> str:
    """Column label carrying the unit inline when one is known."""
    if not units:
        return name
    body = normalize_units(units)
    return f"{name}[{body}]" if body else name


def _fmt(x: float) -> str:
    """Full-precision round-trip formatting (17 significant digits)."""
    return f"{x:.17g}"


# --------------------------------------------------------------------------- #
#  association classification (the undocumented convention, made explicit)     #
# --------------------------------------------------------------------------- #

NODE_INDEXED = "node-indexed"
ELEMENT_INDEXED = "element-indexed"
SUMMARY = "summary"
AMBIGUOUS = "ambiguous"


def classify(fields: list[vector_pb2.Vector64], n_nodes: int | None = None,
             n_cells: int | None = None) -> list[dict]:
    """Decide what each field is indexed by, using length as the only evidence.

    Directory placement does not imply association and a name beginning "Element|" can
    still be node-indexed, so this reports what the numbers support and says so when
    they support nothing. A field matching neither count is *ambiguous*, never silently
    labelled a summary: guessing here is how a per-node gradient ends up plotted as a
    histogram.
    """
    out = []
    for f in fields:
        c = int(f.components) if f.components else 1
        n = len(f.values)

        # Collect every association the length is *consistent with*, then let the count
        # decide. Testing membership instead of counting candidates would call a field
        # ambiguous merely because both products were computed -- which is always.
        matches: list[tuple[str, str]] = []
        if n_nodes and n == n_nodes * c:
            matches.append((NODE_INDEXED,
                            f"len {n} == n_nodes({n_nodes}) x components({c})"))
        if n_cells and n == n_cells * c:
            matches.append((ELEMENT_INDEXED,
                            f"len {n} == n_cells({n_cells}) x components({c})"))

        distinct = sorted({m[0] for m in matches})
        if len(distinct) == 1:
            verdict, evidence = distinct[0], [m[1] for m in matches]
        elif len(distinct) > 1:
            # n_nodes == n_cells: the length genuinely cannot discriminate
            verdict = AMBIGUOUS
            evidence = [m[1] for m in matches]
            evidence.append("length fits both associations because n_nodes == n_cells")
        else:
            verdict = AMBIGUOUS
            evidence = [f"len {n} matches neither n_nodes({n_nodes}) nor "
                        f"n_cells({n_cells}) at components={c}"]
        out.append({"name": f.name or "?", "components": c, "values": n,
                    "association": verdict, "evidence": evidence,
                    "units": f.units or None,
                    "size_hint": list(f.size_hint) if len(f.size_hint) else None})
    return out


def _version() -> str:
    from xctxfer import __version__
    return __version__
