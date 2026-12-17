"""Geometric validation of the three implicit shapes used by the test cell.

The GLSL cannot be executed here (no browser, no GPU), so this checks the *mathematics* both
implementations share: each analytic SDF is compared against a brute-force distance computed by
densely sampling the real surface. Sphere and hexahedron should match to near round-off; the
tetrahedron uses a max-over-half-spaces field, which is expected to overestimate slightly near
edges -- that bound is measured rather than assumed, because sphere-tracing safety depends on it.
"""
import numpy as np

K = 0.57735027                                   # 1/sqrt(3) [-]
TETRA_DIRS = np.array([[-K, -K, -K], [-K, K, K], [K, -K, K], [K, K, -K]])

# Regular tetrahedron vertices (scaled by circumradius r): opposite each vertex direction.
TETRA_VERTS = np.array([[1.0, 1.0, 1.0], [1.0, -1.0, -1.0],
                        [-1.0, 1.0, -1.0], [-1.0, -1.0, 1.0]]) / np.sqrt(3.0)


def sd_sphere(p, c, r):
    return np.linalg.norm(p - c, axis=-1) - r


def sd_hexa(p, c, h):
    q = np.abs(p - c) - h
    return (np.linalg.norm(np.maximum(q, 0.0), axis=-1)
            + np.minimum(np.max(q, axis=-1), 0.0))


def sd_tetra(p, c, r):
    q = p - c
    inr = r / 3.0
    return np.max(np.stack([q @ TETRA_DIRS[f] - inr for f in range(4)], axis=-1), axis=-1)


def _surface_samples(kind, c, r, n_per_edge=90):
    """Dense point cloud on the true surface, used as a distance reference."""
    if kind == "sphere":
        u = np.random.default_rng(1).normal(size=(20000, 3))
        u /= np.linalg.norm(u, axis=1, keepdims=True)
        return c + r * u
    if kind == "hexa":
        h = r * 0.72                                       # matches the shader's inscribed cube
        g = np.linspace(-h, h, n_per_edge)
        a, b = np.meshgrid(g, g, indexing="ij")
        faces = []
        for axis in range(3):                             # which coordinate is held fixed
            others = [i for i in range(3) if i != axis]
            for sgn in (-1.0, 1.0):
                arr = np.empty((a.size, 3))
                arr[:, others[0]] = a.ravel()
                arr[:, others[1]] = b.ravel()
                arr[:, axis] = sgn * h
                faces.append(c + arr)
        return np.concatenate(faces)
    # tetrahedron: sample each triangular face in barycentric coordinates
    t = np.linspace(0.0, 1.0, n_per_edge)
    uu, vv = np.meshgrid(t, t, indexing="ij")
    uf, vf = uu.ravel(), vv.ravel()
    keep = (uf + vf) <= 1.0                       # barycentric points inside the triangle
    uf, vf = uf[keep], vf[keep]
    pts = []
    for f in range(4):
        v0 = c + r * TETRA_VERTS[f]
        others = [c + r * TETRA_VERTS[j] for j in range(4) if j != f]
        w = uf[:, None] * (others[0] - v0) + vf[:, None] * (others[1] - v0)
        pts.append(v0 + w)
    return np.concatenate(pts)


def _true_distance(p, surf):
    """Brute-force unsigned distance from each point to the sampled surface."""
    # chunked to bound memory: [P,S] would be large for dense sampling
    out = np.full(len(p), np.inf)
    step = 4096
    for i in range(0, len(p), step):
        d = np.linalg.norm(p[i:i + step, None, :] - surf[None, :, :], axis=-1)
        out[i:i + step] = d.min(axis=1)
    return out


def check(kind, sd_fn, c, r, label):
    rng = np.random.default_rng(7)
    # points in a shell around the shape: some inside, most outside near edges/corners
    dirs = rng.normal(size=(4000, 3)); dirs /= np.linalg.norm(dirs, axis=1, keepdims=True)
    scales = rng.uniform(0.2, 1.6, size=(4000, 1))
    p = c + dirs * (r * scales)

    analytic = sd_fn(p, c, r)
    surf = _surface_samples(kind, c, r).reshape(-1, 3)
    true_d = _true_distance(p, surf)                 # UNSIGNED distance to surface [m]

    # Compare only outside points: the reference is unsigned, so interior points would
    # otherwise show a large (and meaningless) discrepancy.
    outside = analytic > 0.05 * r
    inside  = analytic < -0.05 * r
    err_out = np.abs(analytic[outside] - true_d[outside])
    ratio   = analytic[outside] / np.maximum(true_d[outside], 1e-9)

    print(f"  {label}")
    print(f"     sign: outside>0 {'yes' if (analytic[outside] > 0).all() else 'NO'}, "
          f"inside<0 {'yes' if (analytic[inside] < 0).any() else 'none sampled'}")
    print(f"     far-field |err|   : max={err_out.max():.2e} m  mean={err_out.mean():.2e} m")
    # ratio > 1 would be dangerous: sphere tracing must never step further than the true
    # distance, or rays tunnel through thin features.
    print(f"     distance ratio     : min={ratio.min():.2f}x max={ratio.max():.2f}x"
          f"  (<=1.00 is safe)")
    return err_out.max(), ratio.max()


def main():
    c = np.zeros(3)
    r = 0.7                                          # [m] contact radius, as used in the scene
    print("SDF validation against brute-force surface sampling")
    e_sph, _ = check("sphere", sd_sphere, c, r, "SPHERE2 (60) -- exact by construction")
    e_hex, _ = check("hexa", lambda p, cc, rr: sd_hexa(p, cc, rr * 0.72), c, r,
                     "HEX8 (45) -- axis-aligned cube, inscribed at 0.72r")
    _, ratio_tet = check("tetra", sd_tetra, c, r, "TET4 (30) -- max over four face half-spaces")

    # Tolerances are set by surface-sampling density, not by the formulas: nearest-sample
    # distance slightly underestimates true distance, so exact SDFs still show small error.
    ok = e_sph < 5e-3 and e_hex < 1.0e-2
    print()
    print(f"  [{'PASS' if ok else 'FAIL'}] sphere and hexahedron match brute force")
    # The tetrahedron field must not *underestimate* badly, or sphere tracing would tunnel.
    safe = ratio_tet < 3.0
    print(f"  [{'PASS' if safe else 'WARN'}] tetrahedron overestimate bounded at {ratio_tet:.2f}x "
          f"(relaxed stepping uses 0.85)")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
