"""XC world asset I/O: .xcg (Topology), .xco (Vector64 fields), .xcs (System JSON).

Package layout follows the xcompute-server convention observed in xc-fieldlab:

    <Name>.xcs                      concept.proto System, JSON only (house rule)
    _geometry_data/0/<Name>.xcg     spatial.proto Topology with implicit_shape tree
    _geometry_data/0/SurfaceRadius.xco   vector.proto Vector64 radial heightfield proxy
    _geometry_data/0/Biome.xco           vector.proto Vector64 (water, vegetation, ice) weights

House rules honored here:
  * JSON is for System (.xcs) only -- .xcg/.xco are always protobuf binary.
  * size_hint = [n, components] is populated on every Vector64 we write (the FP32/FP64
    discriminator that server output omits; see HANDOFF Issue B). No silent dtype fallback:
    readers raise loudly on shape/units problems instead of guessing.
  * Unit notation: brackets are a dimension wrapper, so "[m]" == "m" and "[ ]"/"" is
    dimensionless (HANDOFF Issue A decision). parse_units accepts both notations; our
    writers emit bare SI ("m", "m s^-2") or "" for dimensionless.
  * Determinism: no wall-clock values are written into any artifact.
"""

import json
import math
import os
import re

from google.protobuf import json_format

from xcw_bindings import (Topology, Vector64, Record64, Extrema, System,
                          GraphicsControl, spatial_pb2)
import xcw_sdf as S


# ---------------------------------------------------------------------------
# units -- one parser for the whole app; accepts bracket and bare notation
# ---------------------------------------------------------------------------
_UNIT_TOKEN = re.compile(r"[A-Za-z0-9\.\^\-\*/ ]+")


def parse_units(s):
    """Normalize a unit string. Returns None for dimensionless, else the bare expression.

    "[m]" -> "m";  "[ ]" -> None;  "" -> None;  "m s^-2" -> "m s^-2".
    Raises ValueError on tokens that are not plausible unit expressions (loud, per Issue B).
    """
    if s is None:
        return None
    t = s.strip()
    if t.startswith("[") and t.endswith("]"):
        t = t[1:-1].strip()
    if t == "" or t == "[ ]":
        return None
    if not _UNIT_TOKEN.fullmatch(t):
        raise ValueError(f"unparseable unit string: {s!r}")
    # collapse internal whitespace runs; keep symbol order (order carries meaning: m s^-2)
    return re.sub(r"\s+", " ", t).strip()


# ---------------------------------------------------------------------------
# writers
# ---------------------------------------------------------------------------
def write_xcg(path, topology):
    with open(path, "wb") as f:
        f.write(topology.SerializeToString(deterministic=True))


def read_xcg(path):
    topo = Topology()
    with open(path, "rb") as f:
        topo.ParseFromString(f.read())
    return topo


def write_xco(path, vec):
    """Write a Vector64. Refuses to emit without size_hint (house rule from Issue B)."""
    if not vec.size_hint:
        raise ValueError(f"Vector64 {vec.name!r}: refusing to write without size_hint=[n,components]")
    with open(path, "wb") as f:
        f.write(vec.SerializeToString(deterministic=True))


def read_xco(path):
    """Read a Vector64 and validate shape discipline. Raises loudly on any mismatch."""
    vec = Vector64()
    with open(path, "rb") as f:
        vec.ParseFromString(f.read())
    comp = vec.components if vec.components else 1
    n_vals = len(vec.values)
    if n_vals % comp != 0:
        raise ValueError(f"{os.basename(path)}: {n_vals} values not divisible by components={comp}")
    rows = n_vals // comp
    if vec.size_hint:
        if list(vec.size_hint) != [rows, comp]:
            raise ValueError(f"{os.path.basename(path)}: size_hint {list(vec.size_hint)} "
                             f"!= actual [{rows}, {comp}]")
    parse_units(vec.units)  # raises on garbage; None means dimensionless
    return vec


def fibonacci_dirs(n):
    """Low-discrepancy unit directions for field sampling (same formula as generator/JS)."""
    golden = math.pi * (3.0 - math.sqrt(5.0))
    out = []
    for i in range(n):
        y = 1.0 - 2.0 * ((i + 0.5) / n)
        r = math.sqrt(max(0.0, 1.0 - y * y))
        theta = golden * i
        out.append([math.cos(theta) * r, y, math.sin(theta) * r])
    return out


def _smoothstep(e0, e1, x):
    t = min(1.0, max(0.0, (x - e0) / (e1 - e0))) if e1 != e0 else (1.0 if x >= e1 else 0.0)
    return t * t * (3.0 - 2.0 * t)


def sample_fields(topology, meta, n_dirs=20480):
    """Sample SurfaceRadius + Biome Vector64 fields from the world's SDF tree.

    SurfaceRadius: radial bisection of the star-shaped surface along fibonacci directions
    (valid because xc-world planets are unions/subtractions anchored near a base sphere).
    Games that need exact geometry march the .xcg tree; this is the cheap proxy layer.

    Biome: components=3 weights [water, vegetation, ice] from elevation and latitude via
    smoothsteps -- deterministic closed-form, no noise fields (documented in README).
    """
    import numpy as np  # local import keeps module light for browser-adjacent tooling

    ctx = S.leaf_centers_and_params(topology)
    prog = S.flatten_shape(topology.implicit_shape, ctx)
    R = float(meta["radius_m"])
    relief = float(meta.get("relief_m", 0.04 * R)) or 0.04 * R

    dirs_arr = np.asarray(fibonacci_dirs(n_dirs), dtype=np.float64)
    radii = S.surface_radius(prog, dirs_arr, R * 0.90, R * 1.35, iterations=72)
    elev = radii - R                       # metres above sea level (negative = carved below)

    vec_r = Vector64(name="SurfaceRadius", components=1, units="m", interleaved=False)
    vec_r.values.extend([float(x) for x in radii])
    vec_r.size_hint.extend([n_dirs, 1])
    vec_r.comment = ("radial surface distance from planet centre along fibonacci directions; "
                     "sea level = base sphere radius; star-shaped bisection proxy for the .xcg SDF")

    # biome weights: water below sea level; vegetation on low-mid land near equator-ish;
    # ice at high elevation or high latitude. Weights are normalized per direction.
    lat_abs = np.abs(dirs_arr[:, 1])      # |sin(latitude)| in [0,1]
    w_water = np.where(elev <= 0, 1.0, 0.0)
    veg = _smoothstep_arr(elev, -1000.0, 3000.0) * (1.0 - _smoothstep_arr(lat_abs, 0.55, 0.85)) \
          * (1.0 - _smoothstep_arr(elev, 0.6 * relief, 1.2 * relief))
    ice = np.maximum(_smoothstep_arr(lat_abs, 0.70, 0.95),
                     _smoothstep_arr(elev, 0.8 * relief, 1.4 * relief)) \
          * (elev > -500.0) + np.where(elev <= 0, _smoothstep_arr(lat_abs, 0.85, 1.0), 0.0)
    w_veg = np.maximum(veg, 0.0) * (elev > 0)
    tot = w_water + w_veg + ice
    tot = np.where(tot > 0, tot, 1.0)

    vec_b = Vector64(name="Biome", components=3, units="", interleaved=False)
    flat = []
    for i in range(n_dirs):
        flat.extend([float(w_water[i] / tot[i]), float(w_veg[i] / tot[i]), float(ice[i] / tot[i])])
    vec_b.values.extend(flat)
    vec_b.size_hint.extend([n_dirs, 3])
    vec_b.comment = ("per-direction biome weights [water, vegetation, ice], sum=1; "
                     "derived from SurfaceRadius elevation and latitude via smoothsteps")
    return vec_r, vec_b


def _smoothstep_arr(x, e0, e1):
    import numpy as np
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0) if e1 != e0 else np.where(x >= e1, 1.0, 0.0)
    return t * t * (3.0 - 2.0 * t)


# ---------------------------------------------------------------------------
# System (.xcs) -- JSON only, per house rule
# ---------------------------------------------------------------------------
def build_system(meta, topology, geom_filename):
    """Assemble the concept.proto System for a generated world package."""
    R = float(meta["radius_m"])
    sysmsg = System()
    sysmsg.meta.name = f"world_{meta['seed']}"
    sysmsg.meta.sys_info = (f"xc-world planet; seed={meta['seed']}; "
                            f"generator {meta.get('generator', '?')}; relief={meta.get('relief_m', 0):.1f} m")
    sysmsg.meta.revision.major_rev = 1
    sysmsg.meta.revision.minor_rev = 0
    sysmsg.meta.length_units = 0                 # enum 0 = metres
    sysmsg.meta.geometric_length_units = 0
    lim = R * 1.6
    ext = Extrema(dims=3, is_set=True, coordinate_space=0)
    ext.min.extend([-lim, -lim, -lim])
    ext.max.extend([lim, lim, lim])
    sysmsg.meta.bounds.CopyFrom(ext)

    # appearance: implicit ray marching (GraphicsControl.mode enum 3 per meta.proto)
    gc = GraphicsControl(mode=3, visible=True, alpha=1.0)
    gc.color.extend([0.35, 0.55, 0.95])          # presentation tint; renderers may ignore
    sysmsg.meta.appearance.CopyFrom(gc)

    sysmsg.referenced_files.append(geom_filename)

    phys = Record64(name="world_physics", length_units=0)
    g = Vector64(name="Gravity", components=1, units="m s^-2")
    g.values.extend([9.80665])                   # SI standard gravity (house rule: SI globals)
    g.size_hint.extend([1, 1])
    phys.data.append(g)
    sea = Vector64(name="SeaLevelRadius", components=1, units="m")
    sea.values.extend([R])
    sea.size_hint.extend([1, 1])
    sea.comment = "base sphere radius; water renders at this radius"
    phys.data.append(sea)
    sysmsg.physical_constants.CopyFrom(phys)

    sysmsg.notes.append(f"seed={meta['seed']}")
    # full generator params so tools (e.g. render-preview camera aiming) can re-run the
    # deterministic generator and recover provenance like continent directions exactly
    import json as _json
    sysmsg.notes.append("params=" + _json.dumps(meta.get("params", {}), sort_keys=True))
    sysmsg.notes.append(f"params_sha256={meta.get('params_sha256', '')}")
    sysmsg.notes.append("generated by xc-world; deterministic -- regenerate with same seed for byte-identical assets")
    return sysmsg


def write_xcs(path, sysmsg):
    doc = json_format.MessageToDict(sysmsg, preserving_proto_field_name=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=2, sort_keys=False)
        f.write("\n")


def read_xcs(path):
    with open(path, "r", encoding="utf-8") as f:
        doc = json.load(f)
    sysmsg = System()
    json_format.Parse(json.dumps(doc), sysmsg)   # strict parse; raises on schema drift
    return sysmsg


# ---------------------------------------------------------------------------
# package assembly + validation gate (xc-modelqa style: report, don't guess)
# ---------------------------------------------------------------------------
GEOM_DIR = os.path.join("_geometry_data", "0")


def write_package(out_dir, name, topology, meta, n_dirs=20480):
    """Write the full world package. Returns dict of written relative paths."""
    gdir = os.path.join(out_dir, GEOM_DIR)
    os.makedirs(gdir, exist_ok=True)
    xcg_name = f"{name}.xcg"
    write_xcg(os.path.join(gdir, xcg_name), topology)
    vec_r, vec_b = sample_fields(topology, meta, n_dirs=n_dirs)
    write_xco(os.path.join(gdir, "SurfaceRadius.xco"), vec_r)
    write_xco(os.path.join(gdir, "Biome.xco"), vec_b)
    sysmsg = build_system(meta, topology, os.path.join(GEOM_DIR, xcg_name))
    xcs_path = os.path.join(out_dir, f"{name}.xcs")
    write_xcs(xcs_path, sysmsg)
    return {
        "xcs": f"{name}.xcs",
        "xcg": os.path.join(GEOM_DIR, xcg_name),
        "surface_radius": os.path.join(GEOM_DIR, "SurfaceRadius.xco"),
        "biome": os.path.join(GEOM_DIR, "Biome.xco"),
    }


def validate_package(pkg_dir):
    """Validate a world package. Returns (errors, warnings) list of strings."""
    errors, warnings = [], []

    xcs_files = [f for f in sorted(os.listdir(pkg_dir)) if f.endswith(".xcs")]
    if not xcs_files:
        errors.append("no .xcs System file found")
        return errors, warnings
    sysmsg = None
    try:
        sysmsg = read_xcs(os.path.join(pkg_dir, xcs_files[0]))
    except Exception as e:
        errors.append(f"{xcs_files[0]}: {e}")

    gdir = os.path.join(pkg_dir, GEOM_DIR)
    if not os.path.isdir(gdir):
        errors.append(f"missing geometry directory {GEOM_DIR}/")
        return errors, warnings

    # --- .xcg topology gate -------------------------------------------------
    xcg_files = [f for f in sorted(os.listdir(gdir)) if f.endswith(".xcg")]
    topo = None
    for fn in xcg_files:
        try:
            topo = read_xcg(os.path.join(gdir, fn))
        except Exception as e:
            errors.append(f"{fn}: protobuf parse failure: {e}")
            continue
        if topo.ndim != 3 and topo.ndim != 0:
            warnings.append(f"{fn}: ndim={topo.ndim} (expected 3)")
        n_nodes = len(topo.nodes.element_types)
        ec = len(topo.nodes.element_centers)
        if ec != 3 * n_nodes:
            errors.append(f"{fn}: element_centers {ec} != 3*node_count {n_nodes}")
        # walk the shape tree: opcode knowledge + arity + index bounds
        def walk(shape, path):
            op = shape.opcode
            if op not in S.OP_NAMES and op >= 0:
                warnings.append(f"{fn}: {path}: unknown opcode {op}")
            arity = S.ARITY.get(op)
            nd = len(shape.dependencies)
            if arity == 2 and nd != 2:
                errors.append(f"{fn}: {path}: opcode {S.OP_NAMES.get(op, op)} needs 2 deps, got {nd}")
            elif arity == 1 and nd not in (0, 1):
                errors.append(f"{fn}: {path}: opcode {S.OP_NAMES.get(op, op)} expects <=1 dep, got {nd}")
            if op < 128:
                ei = shape.element_index
                if n_nodes > 0 and ei >= n_nodes:
                    errors.append(f"{fn}: {path}: element_index {ei} out of range (nodes={n_nodes})")
            for i, d in enumerate(shape.dependencies):
                walk(d, f"{path}.dep{i}")
        try:
            walk(topo.implicit_shape, "implicit_shape")
            ctx = S.leaf_centers_and_params(topo)
            prog = S.flatten_shape(topo.implicit_shape, ctx)   # also proves evaluability
            for i, nd in enumerate(prog["nodes"]):
                if any(dep >= i for dep in nd["deps"]):
                    errors.append(f"{fn}: flatten broke post-order at node {i}")
                    break
        except Exception as e:
            errors.append(f"{fn}: shape tree invalid: {e}")
        # ShapeParams arena consistency
        if topo.HasField("data"):
            for vec in topo.data.data:
                if vec.name == "ShapeParams":
                    comp = vec.components or 8
                    rows = len(vec.values) // comp
                    max_ei = 0
                    def collect(shape):
                        nonlocal max_ei
                        if shape.opcode < 128 and not shape.dependencies:
                            max_ei = max(max_ei, shape.element_index)
                        for d in shape.dependencies:
                            collect(d)
                    collect(topo.implicit_shape)
                    if rows <= max_ei:
                        errors.append(f"{fn}: ShapeParams has {rows} rows but max element_index={max_ei}")

    # --- referenced files ----------------------------------------------------
    if sysmsg is not None:
        for ref in sysmsg.referenced_files:
            if not os.path.exists(os.path.join(pkg_dir, ref)):
                errors.append(f"System references missing file {ref}")
        mode = sysmsg.meta.appearance.mode
        if mode not in (0, 1, 2, 3):
            warnings.append(f"System appearance.mode={mode} outside render enum 0..3")

    # --- .xco field gates ------------------------------------------------------
    for fn in sorted(os.listdir(gdir)):
        if not fn.endswith(".xco"):
            continue
        path = os.path.join(gdir, fn)
        try:
            vec = read_xco(path)     # raises on shape/units violations (loud, no fallback)
        except Exception as e:
            errors.append(f"{fn}: {e}")
            continue
        if not vec.size_hint:
            warnings.append(f"{fn}: size_hint absent -- dtype association ambiguous (Issue B); "
                            "consumers must not guess")
    return errors, warnings
