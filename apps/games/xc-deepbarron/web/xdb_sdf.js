// xdb_sdf.js -- FP64 mirror of xdb_world.primitive_sdf (the Python reference).
//
// Parity contract: tests/web_parity_test.py evaluates the same primitives and sample
// points through this module and xdb_world.asset_sdf and requires agreement to ~1e-9.
// The WebGL2 fragment shader in index.html is a third mirror in FP32 (presentation only);
// it must not drift from these formulas without re-running the parity suite.
//
// Primitives: box (size = three half-extents), sphere (size = radius),
// cylinder along +Y (size = radius, half-height). Union is min over primitives.
(function (global) {
  "use strict";

  function norm3(x, y, z) { return Math.sqrt(x * x + y * y + z * z); }

  function sdfSphere(p, prim) {
    const dx = p[0] - prim.center[0], dy = p[1] - prim.center[1], dz = p[2] - prim.center[2];
    return norm3(dx, dy, dz) - prim.size[0];
  }

  function sdfBox(p, prim) {
    const dx = Math.abs(p[0] - prim.center[0]) - prim.size[0];
    const dy = Math.abs(p[1] - prim.center[1]) - prim.size[1];
    const dz = Math.abs(p[2] - prim.center[2]) - prim.size[2];
    const ox = Math.max(dx, 0), oy = Math.max(dy, 0), oz = Math.max(dz, 0);
    return norm3(ox, oy, oz) + Math.min(Math.max(dx, dy, dz), 0);
  }

  function sdfCylinder(p, prim) {
    const dx = p[0] - prim.center[0], dy = p[1] - prim.center[1], dz = p[2] - prim.center[2];
    const radial = norm3(dx, 0, dz) - prim.size[0];      // axis is world +Y
    const axial = Math.abs(dy) - prim.size[1];
    return Math.min(Math.max(radial, axial), 0)
         + norm3(Math.max(radial, 0), Math.max(axial, 0), 0);
  }

  function primitiveSdf(p, prim) {
    switch (prim.kind) {
      case "sphere": return sdfSphere(p, prim);
      case "box": return sdfBox(p, prim);
      case "cylinder": return sdfCylinder(p, prim);
      default: throw new Error("unknown primitive kind " + prim.kind);
    }
  }

  function assetSdf(p, prims) {
    let d = Infinity;
    for (const prim of prims) d = Math.min(d, primitiveSdf(p, prim));
    return d;
  }

  // -- drill bits (mirror of xdb_excavate.bit_sdf) -----------------------------------------
  function unitAxis(axis) {
    const n = norm3(axis[0], axis[1], axis[2]);
    if (n === 0) throw new Error("drill axis must be non-zero");
    return [axis[0] / n, axis[1] / n, axis[2] / n];
  }

  function sdRoundCone(p, a, b, r1, r2) {
    const ba = [b[0] - a[0], b[1] - a[1], b[2] - a[2]];
    const l2 = ba[0] * ba[0] + ba[1] * ba[1] + ba[2] * ba[2];
    const rr = r1 - r2, a2 = l2 - rr * rr, il2 = 1 / l2;
    const pa = [p[0] - a[0], p[1] - a[1], p[2] - a[2]];
    const y = pa[0] * ba[0] + pa[1] * ba[1] + pa[2] * ba[2];
    const z = y - l2;
    const qx = pa[0] * l2 - ba[0] * y, qy = pa[1] * l2 - ba[1] * y, qz = pa[2] * l2 - ba[2] * y;
    const x2 = qx * qx + qy * qy + qz * qz, y2 = y * y * l2, z2 = z * z * l2;
    const k = (rr === 0 ? 0 : Math.sign(rr) * rr * rr * x2);
    if (Math.sign(z) * a2 * z2 > k) return Math.sqrt(x2 + z2) * il2 - r2;
    if (Math.sign(y) * a2 * y2 < k) return Math.sqrt(x2 + y2) * il2 - r1;
    return (Math.sqrt(x2 * a2 * il2) + y * rr) * il2 - r1;
  }

  function bitSdf(p, origin, axis, bit) {
    const a = unitAxis(axis);
    const rel = [p[0] - origin[0], p[1] - origin[1], p[2] - origin[2]];
    if (bit.kind === "sphere") return norm3(rel[0], rel[1], rel[2]) - bit.radius_m;
    const along = rel[0] * a[0] + rel[1] * a[1] + rel[2] * a[2];
    if (bit.kind === "capsule") {
      const t = Math.max(0, Math.min(along, bit.length_m));
      return norm3(rel[0] - a[0] * t, rel[1] - a[1] * t, rel[2] - a[2] * t) - bit.radius_m;
    }
    if (bit.kind === "cylinder") {
      const radial = norm3(rel[0] - a[0] * along, rel[1] - a[1] * along, rel[2] - a[2] * along)
                   - bit.radius_m;
      const axial = Math.max(-along, along - bit.length_m);
      return Math.min(Math.max(radial, axial), 0) + norm3(Math.max(radial, 0), Math.max(axial, 0), 0);
    }
    if (bit.kind === "cone") {
      const tip = [origin[0] + a[0] * bit.length_m, origin[1] + a[1] * bit.length_m,
                   origin[2] + a[2] * bit.length_m];
      return sdRoundCone(p, origin, tip, bit.radius_m, bit.tip_radius_m || 0);
    }
    throw new Error("unknown drill-bit kind " + bit.kind);
  }

  function holeUnion(p, holes) {
    let d = Infinity;
    for (const h of holes) d = Math.min(d, bitSdf(p, h.origin, h.axis, h.bit));
    return d;
  }

  // net field: max(planet, -hole_union), then min with waste-built structure boxes
  function netSdf(p, prims, holes, structures) {
    let d = assetSdf(p, prims);
    if (holes && holes.length) d = Math.max(d, -holeUnion(p, holes));
    for (const s of structures || []) {
      const dx = Math.abs(p[0] - s.center[0]) - s.half_extents[0];
      const dy = Math.abs(p[1] - s.center[1]) - s.half_extents[1];
      const dz = Math.abs(p[2] - s.center[2]) - s.half_extents[2];
      d = Math.min(d, norm3(Math.max(dx, 0), Math.max(dy, 0), Math.max(dz, 0))
                      + Math.min(Math.max(dx, dy, dz), 0));
    }
    return d;
  }

  const api = { sdfSphere, sdfBox, sdfCylinder, primitiveSdf, assetSdf,
                bitSdf, holeUnion, netSdf };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  global.XdbSdf = api;
})(typeof window !== "undefined" ? window : globalThis);
