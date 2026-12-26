"""Pin the numerical contract of xcw_sdf against common/sdfops.h and sdf3d.h.

These are exact-invariant tests in the house style (xc-testbed asserts exact invariants,
not fuzzy tolerances): hand-computed vectors for the hard operators, limit behaviour for
the smooth family, and *pinned quirks* -- measured behaviours of sdfops.h that differ from
Inigo Quilez's canonical forms. If upstream ever fixes a quirk, these tests fail loudly
and the README schema-feedback note gets updated; they must not silently drift.
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np
import xcw_sdf as S
from xcw_bindings import Shape, Topology

FAILS = []


def check(name, cond, detail=""):
    if cond:
        print(f"  pass  {name}")
    else:
        print(f"  FAIL  {name}  {detail}")
        FAILS.append(name)


print("== hard operators: hand-computed vectors from sdfops.h ==")
a = np.array([-1.0, 2.0]); b = np.array([3.0, -4.0])
check("UNION = min", list(S.sdf_union(a, b)) == [min(-1, 3), min(2, -4)])
check("SUBTRACT(a,b) = max(-a,b)  ('b minus a')",
      list(S.sdf_subtract(a, b)) == [max(1.0, 3.0), max(-2.0, -4.0)])
check("DIFFERENCE(a,b) = max(a,-b)  ('a minus b')",
      list(S.sdf_difference(a, b)) == [max(-1.0, -3.0), max(2.0, 4.0)])
check("SUBTRACT and DIFFERENCE are mirrors (not equal)",
      not np.allclose(S.sdf_subtract(a, b), S.sdf_difference(a, b)))
check("INTERSECT = max", list(S.sdf_intersect(a, b)) == [max(-1.0, 3.0), max(2.0, -4.0)])
check("XOR = max(min,-max)",
      list(S.sdf_xor(a, b)) == [max(min(-1.0, 3.0), -max(-1.0, 3.0)),
                                max(min(2.0, -4.0), -max(2.0, -4.0))])
check("INVERT/SHELL/THICKEN/THIN",
      S.sdf_invert(np.array([2.0]))[0] == -2.0
      and S.sdf_shell(np.array([-3.0]), 1.0)[0] == 2.0
      and S.sdf_thicken(np.array([3.0]), 1.0)[0] == 2.0
      and S.sdf_thin(np.array([3.0]), 1.0)[0] == 4.0)
check("mix is the sdfops.h order h*v1+(1-h)*v2",
      abs(S.mix(2.0, 6.0, 0.25) - (0.25 * 2 + 0.75 * 6)) < 1e-15)

print("== SMOOTH_UNION: standard soft-min, k = width ==")
x = np.linspace(-3, 3, 401); y = np.linspace(-3, 3, 401)
A, B = np.meshgrid(x, y); A = A.ravel(); B = B.ravel()
k_small, k_big = 0.05, 1.0
d_small = np.abs(S.sdf_smooth_union(A, B, k_small) - np.minimum(A, B)).max()
d_big = np.abs(S.sdf_smooth_union(A, B, k_big) - np.minimum(A, B)).max()
check("k->small approaches hard min", d_small < 0.05, f"dev={d_small}")
check("deviation grows with k (swelling)", d_big > d_small * 2, f"{d_small} vs {d_big}")
check("smin <= min everywhere (outward swelling bound)",
      bool(np.all(S.sdf_smooth_union(A, B, 0.3) <= np.minimum(A, B) + 1e-12)))

print("== pinned sdfops.h quirks (measured on a dense grid) ==")
hard_diff = np.maximum(A, -B)
dev_k10 = np.abs(S.sdf_smooth_difference(A, B, 10.0) - hard_diff).max()
dev_k100 = np.abs(S.sdf_smooth_difference(A, B, 100.0) - hard_diff).max()
check("SMOOTH_DIFFERENCE converges to DIFFERENCE as k->inf (inverse-k)",
      dev_k100 < dev_k10 * 0.2 and dev_k100 < 0.01, f"{dev_k10} -> {dev_k100}")
hard_union = np.minimum(A, B)
dev_i100 = np.abs(S.sdf_smooth_intersect(A, B, 100.0) - hard_union).max()
check("QUIRK: SMOOTH_INTERSECT converges to UNION (min), not intersect",
      dev_i100 < 0.01)
hard_sub = np.maximum(-A, B)
dev_s_small = np.abs(S.sdf_smooth_subtract(A, B, 1e-2) - hard_sub).max()
check("QUIRK: SMOOTH_SUBTRACT blend floor diverges as k->0 (never a soft subtract)",
      dev_s_small > 5.0, f"dev={dev_s_small}")

print("== primitives ==")
p = np.array([[3.0, 4.0, 0.0], [0.0, 0.0, -2.5]])
check("sphere exact |p|-r (second point is inside: negative)",
      np.allclose(S.prim_sphere(p, 5.0), [0.0, -2.5], atol=1e-15))
q = np.array([[1.0, 0.0, 0.0]])
# point projects onto the segment interior -> distance is -radius
check("capsule: interior projection gives -r",
      abs(S.prim_capsule(q, np.zeros(3), np.array([2.0, 0, 0]), 0.5)[0] + 0.5) < 1e-15)
q2 = np.array([[4.0, 0.0, 0.0]])
check("capsule: beyond endpoint b gives |p-b|-r",
      abs(S.prim_capsule(q2, np.zeros(3), np.array([2.0, 0, 0]), 0.5)[0] - 1.5) < 1e-15)
check("cuboid corner outside",
      abs(float(S.prim_cuboid(np.array([[3.0, 4.0, 12.0]]), np.array([1.0, 1.0, 1.0]))[0])
          - float(np.linalg.norm([2.0, 3.0, 11.0]))) < 1e-12)
n = np.array([[0.0, 1.0, 0.0]])
check("plane signed distance",
      abs(S.prim_plane(np.array([[0.0, 3.0, -7.0]]), n[0], -1.0)[0] - 2.0) < 1e-15)

print("== tree evaluation ==")
topo = Topology(name="t", ndim=3)
topo.nodes.element_types.extend([S.NODE1, S.NODE1])
topo.nodes.element_centers.extend([0., 0., 0., 2., 0., 0.])
root = topo.implicit_shape
root.opcode = S.SMOOTH_UNION; root.value = 0.3
s1 = Shape(); s1.opcode = S.SPHERE2; s1.value = 1.0; s1.element_index = 0
s2 = Shape(); s2.opcode = S.SPHERE2; s2.value = 1.0; s2.element_index = 1
root.dependencies.add().CopyFrom(s1)
root.dependencies.add().CopyFrom(s2)
ctx = S.leaf_centers_and_params(topo)
pts = np.array([[0., 0., 0.], [4., 0., 0.]])
d = S.eval_shape(root, pts, ctx)
k = 0.3
exp0 = -np.log(np.exp(1 / k) + np.exp(-1 / k)) * k   # a=-1,b=+1 at origin
check("tree eval matches analytic smin", abs(d[0] - exp0) < 1e-12, f"{d[0]} vs {exp0}")
prog = S.flatten_shape(root, ctx)
d2 = S.eval_flat(prog, pts)
check("flatten/eval parity to machine precision",
      np.allclose(d, d2, rtol=0, atol=1e-15))
for i, nd in enumerate(prog["nodes"]):
    if any(dep >= i for dep in nd["deps"]):
        check("post-order invariant", False, f"node {i}")
        break
else:
    check("post-order invariant (deps < self)", True)

print()
if FAILS:
    print(f"test_sdf_formulas: {len(FAILS)} FAILURE(S): {FAILS}")
    sys.exit(1)
print("test_sdf_formulas: all checks passed")
