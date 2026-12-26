"""FP64 reference evaluator for XC-Messages implicit shape trees (Messages::Shape).

This module is the literal numerical port of xcompute-server's ``common/sdfops.h`` and
``common/sdf3d.h`` (Inigo Quilez distance functions), evaluated over numpy point clouds.
It is the server-side truth against which the WebGL2 fragment-shader marcher (FP32) and
the browser mirror ``web/xcw_sdf.js`` are parity-tested.

Conventions that differ from naive ports -- read before touching anything:

* ``mix(v1, v2, h) = h*v1 + (1-h)*v2``  (common/sdfops.h). This is REVERSED relative to
  GLSL/IQ ``mix(a,b,t) = (1-t)a + t b``. Every smooth operator below inherits this.
* ``SUBTRACT(a, b)   = max(-a, b)``  ->  result is "b minus a" (a is the cutter).
  ``DIFFERENCE(a, b) = max(a, -b)``  ->  result is "a minus b" (b is the cutter).
  The two are mirrors of each other; do not "fix" one to match the other.
* Smooth-binary quirks measured against hard operators on a dense (a,b) grid
  (see tests/test_sdf_formulas.py for the pinned evidence):
    - SMOOTH_UNION(a,b,k): standard soft-min, k = blend width. Safe.
    - SMOOTH_DIFFERENCE: converges to hard DIFFERENCE only as k -> inf (inverse-k).
    - SMOOTH_INTERSECT: converges to hard UNION (min) as k -> inf. Misnamed; avoid.
    - SMOOTH_SUBTRACT: converges to nothing; blend term h(1-h)/k diverges as k -> 0. Avoid.
  These are filed as schema feedback in README.md ("Known sdfops.h quirks").

Opcode space (element_types.h): values < 128 are primitives, 128..999 reserved for
implicit operators (sdfops.h), 1000+ abstract/schematic (unused here). Messages::Shape
carries both in its single ``opcode`` field; the range disambiguates.

Leaf placement convention (xc-world binding between Shape and common/sdf.h):
    * ``Shape.element_index`` indexes NODE1 elements of Topology.nodes; the primitive's
      local center is ``Elements.element_centers[3*i : 3*i+2]``. Missing arena or index
      means "centered at origin".
    * ``Shape.value`` is the primary scalar (sphere radius, operator k / thickness / mix h).
    * Auxiliary parameters for multi-parameter primitives live in an optional Vector64
      named "ShapeParams" inside Topology.data (Record64), components=8, one row per
      element_index. Layouts are documented per primitive below and in README.md.
"""

import numpy as np

from xcw_bindings import Shape, Topology  # noqa: F401  (type reference only)

# ---------------------------------------------------------------------------
# opcode table -- verbatim from common/element_types.h and common/sdfops.h
# ---------------------------------------------------------------------------
UNKNOWN = 0
NODE1 = 1
PLANE3 = 28
TRI3 = 20
QUAD4 = 24
CUBOID2 = 50
SPHERE2 = 60
CAPSULE4 = 65
ELLIPSOID3 = 70
CYLINDER3 = 80
TORUS3 = 95

NO_OP = 0
INVERT = 130
ROUND, REVOLVE, EXTRUDE, ELONGATE = 140, 142, 144, 146  # declared in sdfops.h; bodies stubbed upstream
SHELL = 132
THICKEN = 134
THIN = 135
UNION = 160
SMOOTH_UNION = 161
SUBTRACT = 162
SMOOTH_SUBTRACT = 163
DIFFERENCE = 164
SMOOTH_DIFFERENCE = 165
INTERSECT = 166
SMOOTH_INTERSECT = 167
XOR = 170
MIX = 172

OP_NAMES = {
    UNKNOWN: "UNKNOWN", NODE1: "NODE1", PLANE3: "PLANE3", TRI3: "TRI3", QUAD4: "QUAD4",
    CUBOID2: "CUBOID2", SPHERE2: "SPHERE2", CAPSULE4: "CAPSULE4", ELLIPSOID3: "ELLIPSOID3",
    CYLINDER3: "CYLINDER3", TORUS3: "TORUS3",
    NO_OP: "NO_OP", INVERT: "INVERT", SHELL: "SHELL", THICKEN: "THICKEN", THIN: "THIN",
    UNION: "UNION", SMOOTH_UNION: "SMOOTH_UNION", SUBTRACT: "SUBTRACT",
    SMOOTH_SUBTRACT: "SMOOTH_SUBTRACT", DIFFERENCE: "DIFFERENCE",
    SMOOTH_DIFFERENCE: "SMOOTH_DIFFERENCE", INTERSECT: "INTERSECT",
    SMOOTH_INTERSECT: "SMOOTH_INTERSECT", XOR: "XOR", MIX: "MIX",
}

# arity per opcode: 0 = leaf/primitive, 1 = unary operator, 2 = binary operator
ARITY = {
    PLANE3: 0, TRI3: 0, QUAD4: 0, CUBOID2: 0, SPHERE2: 0, CAPSULE4: 0, ELLIPSOID3: 0,
    CYLINDER3: 0, TORUS3: 0, NODE1: 0,
    NO_OP: 1, INVERT: 1, SHELL: 1, THICKEN: 1, THIN: 1, ROUND: 1, REVOLVE: 1, EXTRUDE: 1, ELONGATE: 1,
    UNION: 2, SMOOTH_UNION: 2, SUBTRACT: 2, SMOOTH_SUBTRACT: 2, DIFFERENCE: 2,
    SMOOTH_DIFFERENCE: 2, INTERSECT: 2, SMOOTH_INTERSECT: 2, XOR: 2, MIX: 2,
}

PRIMITIVES = {PLANE3, TRI3, QUAD4, CUBOID2, SPHERE2, CAPSULE4, ELLIPSOID3, CYLINDER3, TORUS3}
UNARY_OPS = {INVERT, SHELL, THICKEN, THIN, NO_OP}
BINARY_OPS = {UNION, SMOOTH_UNION, SUBTRACT, SMOOTH_SUBTRACT, DIFFERENCE,
              SMOOTH_DIFFERENCE, INTERSECT, SMOOTH_INTERSECT, XOR, MIX}

SMOOTH_FLOOR = 1e-2  # sdfops.h: radius = max(radius, 1.e-2)


# ---------------------------------------------------------------------------
# operators -- literal ports of common/sdfops.h
# ---------------------------------------------------------------------------
def mix(v1, v2, h):
    """common/sdfops.h convention: h*v1 + (1-h)*v2. NOT the GLSL/IQ order."""
    return h * v1 + (1.0 - h) * v2


def sdf_invert(d):
    return -d


def sdf_shell(d, t):
    return np.abs(d) - t


def sdf_thicken(d, t):
    return d - t


def sdf_thin(d, t):
    return d + t


def sdf_union(a, b):
    return np.minimum(a, b)


def sdf_smooth_union(a, b, k):
    # header: -log(exp(-a/k) + exp(-b/k)) * k. Evaluated via logaddexp on the negated
    # scaled distances: mathematically identical, overflow-safe for large |d|/k (fp32 shaders).
    k = max(k, SMOOTH_FLOOR)
    na, nb = -a / k, -b / k
    m = np.maximum(na, nb)
    return -(m + np.log(np.exp(na - m) + np.exp(nb - m))) * k


def sdf_subtract(a, b):
    """max(-a, b): result is 'b minus a' -- a is the cutter (see module docstring)."""
    return np.maximum(-a, b)


def sdf_smooth_subtract(a, b, k):
    k = max(k, SMOOTH_FLOOR)
    h = np.clip(0.5 - 0.5 * (b + a) * k, 0.0, 1.0)
    return mix(b, -a, h) + h * (1.0 - h) / k


def sdf_difference(a, b):
    """max(a, -b): result is 'a minus b' -- b is the cutter."""
    return np.maximum(a, -b)


def sdf_smooth_difference(a, b, k):
    k = max(k, SMOOTH_FLOOR)
    h = np.clip(0.5 - 0.5 * (b + a) * k, 0.0, 1.0)
    return mix(-b, a, h) + h * (1.0 - h) / k


def sdf_intersect(a, b):
    return np.maximum(a, b)


def sdf_smooth_intersect(a, b, k):
    k = max(k, SMOOTH_FLOOR)
    h = np.clip(0.5 - 0.5 * (b - a) * k, 0.0, 1.0)
    return mix(b, a, h) + h * (1.0 - h) / k


def sdf_xor(a, b):
    return np.maximum(np.minimum(a, b), -np.maximum(a, b))


def unary_operator(op, d, k):
    if op == INVERT:
        return sdf_invert(d)
    if op == SHELL:
        return sdf_shell(d, k)
    if op == THIN:
        return sdf_thin(d, k)
    if op == THICKEN:
        return sdf_thicken(d, k)
    return d  # NO_OP and unimplemented stubs pass through (sdfops.h default)


def binary_operator(op, a, b, k):
    if op == UNION:
        return sdf_union(a, b)
    if op == SMOOTH_UNION:
        return sdf_smooth_union(a, b, k)
    if op == SUBTRACT:
        return sdf_subtract(a, b)
    if op == SMOOTH_SUBTRACT:
        return sdf_smooth_subtract(a, b, k)
    if op == DIFFERENCE:
        return sdf_difference(a, b)
    if op == SMOOTH_DIFFERENCE:
        return sdf_smooth_difference(a, b, k)
    if op == INTERSECT:
        return sdf_intersect(a, b)
    if op == SMOOTH_INTERSECT:
        return sdf_smooth_intersect(a, b, k)
    if op == XOR:
        return sdf_xor(a, b)
    if op == MIX:
        return mix(a, b, k)
    return a  # sdfops.h default


# ---------------------------------------------------------------------------
# primitives -- literal ports of common/sdf3d.h (local space; center added by caller)
# ---------------------------------------------------------------------------
def prim_sphere(p, r):
    """sdf3d.h sphere(pos, s) = length(p) - s."""
    return np.linalg.norm(p, axis=-1) - r


def prim_ellipsoid(p, radii):
    """sdf3d.h ellipsoid: k0*(k0-1)/k1 with k0=|p/r|, k1=|p/r^2| (approximate SDF)."""
    r = np.asarray(radii, dtype=np.float64)
    q = p / r
    rr = p / (r * r)
    k0 = np.linalg.norm(q, axis=-1)
    k1 = np.linalg.norm(rr, axis=-1)
    return k0 * (k0 - 1.0) / k1


def prim_capsule(p, a, b, r):
    """sdf3d.h capsule: segment a-b radius r."""
    pa = p - a
    ba = b - a
    h = np.clip(np.sum(pa * ba, axis=-1) / np.dot(ba, ba), 0.0, 1.0)
    return np.linalg.norm(pa - ba * h[..., None], axis=-1) - r


def prim_torus(p, axis, major, minor):
    """sdf3d.h torus generalized to an arbitrary unit axis (y-axis form when axis=(0,1,0)).

    sdf3d.h: q = (length(p.xy) - t.x, p.z); return length(q) - t.y. Here the ring plane
    is orthogonal to ``axis``; major = ring radius t.x, minor = tube radius t.y.
    """
    axis = np.asarray(axis, dtype=np.float64)
    axis = axis / np.linalg.norm(axis)
    # build orthonormal basis (u, v) spanning the ring plane
    helper = np.array([1.0, 0.0, 0.0]) if abs(axis[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u = np.cross(axis, helper)
    u /= np.linalg.norm(u)
    v = np.cross(axis, u)
    q = np.stack([np.sum(p * u, axis=-1), np.sum(p * v, axis=-1)], axis=-1)
    # NOTE: axis=-1 is mandatory here; without it numpy returns the Frobenius norm over
    # the whole batch (a scalar) -- caught by tests/parity_test.mjs against the JS mirror.
    ring = np.stack([np.linalg.norm(q, axis=-1) - major, np.sum(p * axis, axis=-1)], axis=-1)
    return np.linalg.norm(ring, axis=-1) - minor


def prim_cuboid(p, b):
    """sdf3d.h cuboid: half extents b."""
    q = np.abs(p) - b
    outside = np.linalg.norm(np.maximum(q, 0.0), axis=-1)
    return outside + np.minimum(np.max(q, axis=-1), 0.0)


def prim_plane(p, n, h):
    """sdf3d.h plane: dot(p, n) + h (n normalized)."""
    return np.sum(p * np.asarray(n, dtype=np.float64), axis=-1) + h


# ---------------------------------------------------------------------------
# Shape-tree evaluation
# ---------------------------------------------------------------------------
class LeafContext:
    """Resolved per-leaf data: centers from Topology.nodes, aux params from ShapeParams."""

    def __init__(self, centers=None, params=None):
        # centers: (n_nodes, 3) float64 or None; params: (n_rows, 8) float64 or None
        self.centers = np.asarray(centers, dtype=np.float64) if centers is not None else None
        self.params = np.asarray(params, dtype=np.float64) if params is not None else None

    def center_of(self, element_index):
        if self.centers is None or element_index is None or element_index >= len(self.centers):
            return np.zeros(3)
        return self.centers[element_index]

    def params_of(self, element_index):
        if self.params is None or element_index is None or element_index >= len(self.params):
            return np.zeros(8)
        return self.params[element_index]


def _leaf_distance(shape, p, ctx):
    op = shape.opcode
    val = float(shape.value)
    ei = int(shape.element_index)  # proto3 scalar: no presence; arena membership decides (see LeafContext)
    c = ctx.center_of(ei)
    q = p - c  # primitives are evaluated in local space about their node center
    par = ctx.params_of(ei)

    if op == SPHERE2:                       # value = radius
        return prim_sphere(q, val)
    if op == ELLIPSOID3:                    # params[0:3] = radii (rx, ry, rz)
        return prim_ellipsoid(q, par[0:3])
    if op == CAPSULE4:                      # a = center; params[0:3] = b endpoint; value = r
        return prim_capsule(q, np.zeros(3), par[0:3], val)
    if op == TORUS3:                        # params[0:3] = axis, params[3] = major; value = minor(tube)
        return prim_torus(q, par[0:3], float(par[3]), val)
    if op == CUBOID2:                       # params[0:3] = half extents
        return prim_cuboid(np.abs(q), np.abs(par[0:3]))
    if op == PLANE3:                        # params[0:3] = normal (normalized); value = h offset
        n = par[0:3]
        nn = np.linalg.norm(n)
        if nn > 0:
            n = n / nn
        return prim_plane(q, n, val)
    raise ValueError(f"unknown or unsupported primitive opcode {op} "
                     f"(element_index={shape.element_index})")


def eval_shape(shape, pts, ctx=None):
    """Evaluate a Messages::Shape tree at points (N,3) -> (N,) float64 distances."""
    if ctx is None:
        ctx = LeafContext()
    pts = np.asarray(pts, dtype=np.float64).reshape(-1, 3)
    op = shape.opcode
    deps = shape.dependencies

    if op in PRIMITIVES or (op < 128 and not deps):
        return _leaf_distance(shape, pts, ctx)

    k = float(shape.value)
    if op in UNARY_OPS:
        if len(deps) != 1:
            raise ValueError(f"opcode {OP_NAMES.get(op, op)} expects 1 dependency, got {len(deps)}")
        return unary_operator(op, eval_shape(deps[0], pts, ctx), k)

    if op in BINARY_OPS:
        if len(deps) != 2:
            raise ValueError(f"opcode {OP_NAMES.get(op, op)} expects 2 dependencies, got {len(deps)}")
        a = eval_shape(deps[0], pts, ctx)
        b = eval_shape(deps[1], pts, ctx)
        return binary_operator(op, a, b, k)

    raise ValueError(f"opcode {op} ({OP_NAMES.get(op, '?')}) is not an xc-world primitive or operator")


def leaf_centers_and_params(topology):
    """Extract (centers, params_arena) from a Topology per the placement convention."""
    centers = None
    nodes = topology.nodes
    if len(nodes.element_types) > 0:
        n = len(nodes.element_types)
        types = np.asarray(nodes.element_types, dtype=np.int64)
        bad = np.nonzero(types != NODE1)[0]
        if bad.size:
            raise ValueError(f"Topology.nodes contains non-NODE1 elements at {bad[:8].tolist()}...; "
                             "xc-world leaves require NODE1")
        ec = np.asarray(nodes.element_centers, dtype=np.float64)
        if ec.size != 3 * n:
            raise ValueError(f"element_centers length {ec.size} != 3 * node count {n}")
        centers = ec.reshape(n, 3)

    params = None
    if topology.HasField("data"):
        for vec in topology.data.data:
            if vec.name == "ShapeParams":
                vals = np.asarray(vec.values, dtype=np.float64)
                comp = vec.components if vec.components else 8
                if vals.size % comp != 0:
                    raise ValueError(f"ShapeParams length {vals.size} not a multiple of components={comp}")
                params = vals.reshape(-1, comp)
    return LeafContext(centers=centers, params=params)


# ---------------------------------------------------------------------------
# flattening -- post-order program shared by the shader uploader, editor and parity fixtures
# ---------------------------------------------------------------------------
def flatten_shape(shape, ctx=None):
    """Depth-first (post-order) flatten of a Shape tree into an integer-indexed program.

    Returns dict: {"nodes": [{"op", "value", "deps": [i,...], "center": [x,y,z]|None,
                              "params": [8 floats] | None}], } where every dep index is
    strictly less than the node's own index (post-order invariant). This exact structure
    is what web/xcw_sdf.js evaluates and what the WebGL2 program texture carries.
    """
    if ctx is None:
        ctx = LeafContext()
    nodes = []

    def walk(s):
        # children are appended first, so their indices are strictly lower than ours
        child_indices = [walk(d) for d in s.dependencies]
        idx = len(nodes)
        entry = {"op": int(s.opcode), "value": float(s.value), "deps": child_indices,
                 "center": None, "params": None}
        if not child_indices and entry["op"] < 128:
            ei = int(s.element_index)
            entry["center"] = [float(x) for x in ctx.center_of(ei)]
            entry["params"] = [float(x) for x in ctx.params_of(ei)]
        nodes.append(entry)
        return idx

    walk(shape)
    return {"nodes": nodes}


def eval_flat(program, pts):
    """Evaluate a flattened program (from flatten_shape) at points (N,3). FP64 mirror of the shader."""
    pts = np.asarray(pts, dtype=np.float64).reshape(-1, 3)
    out = np.empty((len(pts), len(program["nodes"])), dtype=np.float64)
    for i, nd in enumerate(program["nodes"]):
        op = int(nd["op"])
        k = float(nd["value"])
        if op < 128 and not nd["deps"]:
            c = np.asarray(nd["center"], dtype=np.float64) if nd.get("center") else np.zeros(3)
            par = np.asarray(nd["params"], dtype=np.float64) if nd.get("params") else np.zeros(8)
            q = pts - c
            if op == SPHERE2:
                out[:, i] = prim_sphere(q, k)
            elif op == ELLIPSOID3:
                out[:, i] = prim_ellipsoid(q, par[0:3])
            elif op == CAPSULE4:
                out[:, i] = prim_capsule(q, np.zeros(3), par[0:3], k)
            elif op == TORUS3:
                out[:, i] = prim_torus(q, par[0:3], float(par[3]), k)
            elif op == CUBOID2:
                out[:, i] = prim_cuboid(np.abs(q), np.abs(par[0:3]))
            elif op == PLANE3:
                n = par[0:3]
                nn = np.linalg.norm(n)
                out[:, i] = prim_plane(q, n / nn if nn > 0 else n, k)
            else:
                raise ValueError(f"unknown primitive opcode {op} at node {i}")
        elif op in UNARY_OPS:
            if not nd["deps"]:
                raise ValueError(f"node {i}: NO_OP/unary opcode {op} with no dependency (empty shape tree?)")
            out[:, i] = unary_operator(op, out[:, nd["deps"][0]], k)
        elif op in BINARY_OPS:
            a = out[:, nd["deps"][0]]
            b = out[:, nd["deps"][1]]
            out[:, i] = binary_operator(op, a, b, k)
        else:
            raise ValueError(f"opcode {op} at node {i} is neither primitive nor operator")
    return out[:, -1]


def gradient(program, pts, eps=1e-6):
    """Central-difference SDF gradient (normal direction), FP64."""
    pts = np.asarray(pts, dtype=np.float64).reshape(-1, 3)
    g = np.empty_like(pts)
    for ax in range(3):
        off = np.zeros(3)
        off[ax] = eps
        g[:, ax] = (eval_flat(program, pts + off) - eval_flat(program, pts - off)) / (2 * eps)
    n = np.linalg.norm(g, axis=-1, keepdims=True)
    return g / np.where(n > 0, n, 1.0)


def surface_radius(program, directions, r_min, r_max, iterations=64):
    """Radial bisection for the star-shaped surface radius along each direction.

    Valid when the world is star-shaped about the origin (true for xc-world planets:
    features are unions/subtractions of blobs anchored near a base sphere). Used to emit
    SurfaceRadius.xco heightfields for games that want a cheap radial proxy instead of
    marching the full tree.
    """
    dirs = np.asarray(directions, dtype=np.float64).reshape(-1, 3)
    lo = np.full(len(dirs), float(r_min))
    hi = np.full(len(dirs), float(r_max))
    # ensure bracket: expand until sign change (defensive; worlds are pre-bracketed by generator)
    for _ in range(8):
        d_lo = eval_flat(program, dirs * lo[:, None])
        if np.any(d_lo > 0):
            lo = np.where(d_lo > 0, lo * 0.5, lo)
    for _ in range(iterations):
        mid = 0.5 * (lo + hi)
        dm = eval_flat(program, dirs * mid[:, None])
        inside = dm < 0
        lo = np.where(inside, mid, lo)
        hi = np.where(inside, hi, mid)
    return 0.5 * (lo + hi)
