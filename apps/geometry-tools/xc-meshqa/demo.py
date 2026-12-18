"""
xcmeshqa.demo -- end-to-end verification of xc-meshqa against exact values.

Builds the reference mesh set, runs the full audit/metrics/criteria pipeline
on every sample, and verifies the results against analytically derived
numbers (plus independent re-implementations of a few metrics as cross-
checks). Exits 0 only if every check passes.
"""

from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import tempfile

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from xcmeshqa import __version__  # noqa: E402
from xcmeshqa.criteria import Criteria  # noqa: E402
from xcmeshqa.quality import element_metrics  # noqa: E402
from xcmeshqa.report import STATUS_NAMES  # noqa: E402
from xcmeshqa.samples import SAMPLES, write_topology  # noqa: E402
from xcmeshqa.pipeline import run_check  # noqa: E402

TOL = 1e-9

# --------------------------------------------------------------------------- #
#  independent re-implementations (cross-checks, deliberately separate code)   #
# --------------------------------------------------------------------------- #

_HEX_S = np.array([[-1, -1, -1], [1, -1, -1], [1, 1, -1], [-1, 1, -1],
                   [-1, -1, 1], [1, -1, 1], [1, 1, 1], [-1, 1, 1]], dtype=np.float64)


def _hex_map(pts: np.ndarray, xi: float, eta: float, zeta: float) -> np.ndarray:
    """Trilinear hex map p(xi,eta,zeta), coded independently of quality.py."""
    c = np.array([xi, eta, zeta])
    w = np.prod(1.0 + _HEX_S * c, axis=1) / 8.0
    return w @ pts


def hex_jacobian_ratio_fd(pts: np.ndarray, h: float = 1e-6) -> float:
    """min/max |det J| at the eight corners via central finite differences."""
    dets = []
    for corner in _HEX_S:
        J = np.empty((3, 3))
        for k in range(3):
            dp = [0.0, 0.0, 0.0]
            dp[k] = h
            J[:, k] = (_hex_map(pts, *np.array(corner) + np.array(dp)) -
                       _hex_map(pts, *np.array(corner) - np.array(dp))) / (2 * h)
        dets.append(abs(float(np.linalg.det(J))))
    return min(dets) / max(dets)


def hex_volume_divergence(pts: np.ndarray) -> float:
    """|V| via the divergence theorem over the six canonical faces, with each
    face normal re-oriented against the cell centroid (independent of the
    Gauss-Jacobian integration used by quality.py)."""
    faces = ((0, 3, 2, 1), (4, 5, 6, 7), (0, 4, 7, 3),
             (1, 2, 6, 5), (0, 1, 5, 4), (2, 3, 7, 6))
    centroid = pts.mean(axis=0)
    vol = 0.0
    for f in faces:
        p = pts[list(f)]
        n = np.cross(p[1] - p[0], p[2] - p[0])
        if float(np.dot(n, p.mean(axis=0) - centroid)) < 0.0:
            n = -n
        vol += float(np.dot(p.mean(axis=0), n))
    return abs(vol) / 3.0


def quad_warp_deg_indep(pts: np.ndarray) -> float:
    """Larger diagonal-split angle of a quad, coded independently.

    The two triangle normals of each split are oriented consistently against
    the quad's vector area (a different mechanism than the tool's vertex-
    ordering convention), so the measured angle is the true deviation from
    planar rather than its supplement.
    """
    ref = sum(np.cross(pts[i], pts[(i + 1) % 4]) for i in range(4))  # vector area
    angs = []
    for (a, b) in ((0, 2), (1, 3)):
        c = (a + 1) % 4
        d = (b + 1) % 4
        n1 = np.cross(pts[c] - pts[a], pts[b] - pts[a])
        n2 = np.cross(pts[d] - pts[b], pts[a] - pts[b])
        if float(np.dot(n1, ref)) < 0.0:
            n1 = -n1
        if float(np.dot(n2, ref)) < 0.0:
            n2 = -n2
        cos = float(np.dot(n1, n2)) / (np.linalg.norm(n1) * np.linalg.norm(n2))
        angs.append(math.degrees(math.acos(max(-1.0, min(1.0, cos)))))
    return max(angs)


def poly_skew_indep(pts: np.ndarray, theta_e: float) -> float:
    """Equiangle skewness of a polygon, coded independently."""
    n = len(pts)
    worst = 0.0
    for i in range(n):
        v1 = pts[(i - 1) % n] - pts[i]
        v2 = pts[(i + 1) % n] - pts[i]
        cos = float(np.dot(v1, v2)) / (np.linalg.norm(v1) * np.linalg.norm(v2))
        ang = math.degrees(math.acos(max(-1.0, min(1.0, cos))))
        worst = max(worst, abs(ang - theta_e))
    return worst / (180.0 - theta_e)


# --------------------------------------------------------------------------- #
#  checks                                                                      #
# --------------------------------------------------------------------------- #

class Check:
    def __init__(self, name: str, ok: bool, detail: str):
        self.name, self.ok, self.detail = name, ok, detail


def _cells(table):
    return [r for r in table.results if r.set == "cells"]


def _cell(table, i: int) -> dict:
    return _cells(table)[i].metrics


def run_demo(outdir: str | None = None) -> int:
    outdir = outdir or os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_runs", "demo_out")
    datadir = os.path.join(outdir, "data")
    os.makedirs(datadir, exist_ok=True)

    # 1. build the reference set
    for name, builder in SAMPLES.items():
        nodes, elements = builder()
        write_topology(os.path.join(datadir, f"{name}.xcg"), name, nodes, elements)

    crit = Criteria()
    checks: list[Check] = []

    def add(name: str, ok: bool, detail: str) -> None:
        checks.append(Check(name, bool(ok), detail))

    # -- unit_hex: every metric exactly ideal -------------------------------- #
    status, payload, table = run_check(os.path.join(datadir, "unit_hex.xcg"), None, crit, 5)
    m = _cell(table, 0)
    add("unit_hex.status", status == 21,
        f"status={STATUS_NAMES[status]} (want Complete)")
    add("unit_hex.volume", abs(m["volume"] - 1.0) < TOL, f"volume={m['volume']!r} m^3 (want 1)")
    add("unit_hex.jacobian", abs(m["jacobian_ratio"] - 1.0) < TOL,
        f"jacobian_ratio={m['jacobian_ratio']!r} (want 1)")
    add("unit_hex.skewness", m["skewness"] < TOL, f"skewness={m['skewness']!r} (want 0)")
    add("unit_hex.warp", m["warp_deg"] < TOL and m["warp"] < TOL,
        f"warp={m['warp']!r}, warp_deg={m['warp_deg']!r} (want 0)")
    add("unit_hex.aspect", abs(m["aspect_ratio"] - 1.0) < TOL,
        f"aspect_ratio={m['aspect_ratio']!r} (want 1)")
    add("unit_hex.angles", abs(m["min_angle"] - 90.0) < TOL and abs(m["max_angle"] - 90.0) < TOL,
        f"min_angle={m['min_angle']!r}, max_angle={m['max_angle']!r} (want 90/90)")

    # -- grid_hex: 64 perfect cubes, total volume exactly 1 ------------------ #
    status, payload, table = run_check(os.path.join(datadir, "grid_hex.xcg"), None, crit, 5)
    vols = [r.metrics["volume"] for r in _cells(table)]
    add("grid_hex.status", status == 21, f"status={STATUS_NAMES[status]} (want Complete)")
    add("grid_hex.count", len(vols) == 64, f"cells={len(vols)} (want 64)")
    add("grid_hex.ideal", max(abs(v - 1.0 / 64.0) for v in vols) < TOL,
        f"max |V - 1/64| = {max(abs(v - 1/64) for v in vols):.3e} m^3")
    add("grid_hex.total_volume", abs(sum(vols) - 1.0) < TOL, f"sum V = {sum(vols)!r} m^3 (want 1)")

    # -- shear_hex: affine shear -> J ratio exactly 1, exact skew ----------- #
    status, payload, table = run_check(os.path.join(datadir, "shear_hex.xcg"), None, crit, 5)
    theta = math.degrees(math.atan2(1.0, 2.0))  # corner angle of the parallelogram faces
    m = _cell(table, 0)
    add("shear_hex.status", status == 3, f"status={STATUS_NAMES[status]} (want Warning)")
    add("shear_hex.jacobian_affine", abs(m["jacobian_ratio"] - 1.0) < TOL,
        f"jacobian_ratio={m['jacobian_ratio']!r} (affine map -> want 1)")
    add("shear_hex.skewness_exact",
        abs(m["skewness"] - (90.0 - theta) / 90.0) < TOL,
        f"skewness={m['skewness']!r} (want {(90.0 - theta) / 90.0:.12f})")
    add("shear_hex.angles_exact",
        abs(m["min_angle"] - theta) < TOL and abs(m["max_angle"] - (180.0 - theta)) < TOL,
        f"min_angle={m['min_angle']!r} (want {theta:.6f}), max_angle={m['max_angle']!r} (want {180 - theta:.6f})")
    vnames = sorted({v["metric"] for v in payload["criteria"]["violations"]})
    add("shear_hex.violations", vnames == ["max_angle", "skewness"],
        f"violated metrics={vnames} (want max_angle, skewness)")

    # -- taper_hex: exact analytic values ------------------------------------ #
    status, payload, table = run_check(os.path.join(datadir, "taper_hex.xcg"), None, crit, 5)
    m = _cell(table, 0)
    add("taper_hex.status", status == 21, f"status={STATUS_NAMES[status]} (want Complete: gate passes)")
    # det J(xi,eta,zeta) = 1/8 * [(1-zeta) + (b-a)(1+zeta)] with a=t/2, b=1-t/2:
    # corners give 1/4 (bottom) and (b-a)/4 (top); V = int det J = (1+b-a)/2.
    add("taper_hex.jacobian_exact", abs(m["jacobian_ratio"] - 0.5) < TOL,
        f"jacobian_ratio={m['jacobian_ratio']!r} (analytic want 0.5)")
    add("taper_hex.volume_exact", abs(m["volume"] - 0.75) < TOL,
        f"volume={m['volume']!r} m^3 (analytic want 0.75)")

    # -- taper_quad: exact HyperMesh taper on a trapezoid --------------------- #
    status, payload, table = run_check(os.path.join(datadir, "taper_quad.xcg"), None, crit, 5)
    m = [r for r in table.results if r.set == "faces"][0].metrics
    theta_q = math.degrees(math.atan(4.0))
    add("taper_quad.status", status == 21, f"status={STATUS_NAMES[status]} (want Complete)")
    add("taper_quad.area_exact", abs(m["area"] - 0.75) < TOL,
        f"area={m['area']!r} m^2 (analytic want 0.75)")
    add("taper_quad.taper_exact", abs(m["taper"] - 1.0 / 3.0) < TOL,
        f"taper={m['taper']!r} (analytic want 1/3 = {1/3:.12f})")
    add("taper_quad.jacobian_exact", abs(m["jacobian_ratio"] - 0.5) < TOL,
        f"jacobian_ratio={m['jacobian_ratio']!r} (analytic want 0.5)")
    add("taper_quad.angles_exact",
        abs(m["min_angle"] - theta_q) < TOL and abs(m["max_angle"] - (180.0 - theta_q)) < TOL,
        f"min_angle={m['min_angle']!r} (want {theta_q:.6f}), max_angle={m['max_angle']!r}")

    # -- warp_hex: independent cross-checks ---------------------------------- #
    status, payload, table = run_check(os.path.join(datadir, "warp_hex.xcg"), None, crit, 5)
    m = _cell(table, 0)
    nodes, _ = SAMPLES["warp_hex"]()
    x = nodes  # local units == meters here
    want_warp_deg = quad_warp_deg_indep(x[[4, 5, 6, 7]])
    want_jratio = hex_jacobian_ratio_fd(x)
    want_vol = hex_volume_divergence(x)
    add("warp_hex.status", status == 3, f"status={STATUS_NAMES[status]} (want Warning: warp > 15 deg)")
    add("warp_hex.warp_deg_xcheck",
        abs(m["warp_deg"] - want_warp_deg) < 1e-9,
        f"warp_deg={m['warp_deg']!r} (independent {want_warp_deg:.9f})")
    add("warp_hex.jacobian_xcheck",
        abs(m["jacobian_ratio"] - want_jratio) < 1e-6,
        f"jacobian_ratio={m['jacobian_ratio']!r} (finite-difference {want_jratio:.9f})")
    add("warp_hex.volume_xcheck",
        abs(m["volume"] - want_vol) < 1e-9,
        f"volume={m['volume']!r} m^3 (divergence theorem {want_vol:.9f})")

    # -- sliver_tet: exact skewness and volume -------------------------------- #
    status, payload, table = run_check(os.path.join(datadir, "sliver_tet.xcg"), None, crit, 5)
    m = _cell(table, 0)
    nodes, _ = SAMPLES["sliver_tet"]()
    want_skew = max(poly_skew_indep(nodes[[0, 1, 2]], 60.0),
                    poly_skew_indep(nodes[[0, 1, 3]], 60.0),
                    poly_skew_indep(nodes[[0, 2, 3]], 60.0),
                    poly_skew_indep(nodes[[1, 2, 3]], 60.0))
    want_vol = abs(float(np.linalg.det(
        np.stack([nodes[1] - nodes[0], nodes[2] - nodes[0], nodes[3] - nodes[0]])))) / 6.0
    add("sliver_tet.status", status == 3, f"status={STATUS_NAMES[status]} (want Warning)")
    add("sliver_tet.skewness_xcheck",
        abs(m["skewness"] - want_skew) < 1e-9 and m["skewness"] > 0.6,
        f"skewness={m['skewness']!r} (independent {want_skew:.9f}, gate limit 0.5)")
    add("sliver_tet.volume_exact",
        abs(m["volume"] - want_vol) < TOL,
        f"volume={m['volume']!r} m^3 (want {want_vol:.9f})")

    # -- inverted_hex: hard defect ------------------------------------------- #
    status, payload, table = run_check(os.path.join(datadir, "inverted_hex.xcg"), None, crit, 5)
    defects = [d for d in payload["quality"]["defects"] if "inverted" in d["defects"]]
    add("inverted_hex.status", status == 1, f"status={STATUS_NAMES[status]} (want Error)")
    add("inverted_hex.defect", len(defects) == 1,
        f"inverted elements={len(defects)} (want 1)")

    # -- disconnected: two components + two orphans --------------------------- #
    status, payload, table = run_check(os.path.join(datadir, "disconnected.xcg"), None, crit, 5)
    comp = payload["topology_audit"]["components"]
    add("disconnected.status", status == 3, f"status={STATUS_NAMES[status]} (want Warning)")
    add("disconnected.components", comp["count"] == 2 and sorted(comp["sizes"]) == [8, 8],
        f"components={comp} (want two of 8 nodes)")
    add("disconnected.orphans", len(payload["topology_audit"]["orphan_nodes"]) == 2,
        f"orphans={payload['topology_audit']['orphan_nodes']} (want [16, 17])")

    # -- nonmanifold: three cubes on one edge --------------------------------- #
    status, payload, table = run_check(os.path.join(datadir, "nonmanifold.xcg"), None, crit, 5)
    nm = payload["topology_audit"]["nonmanifold_edges"]
    add("nonmanifold.status", status == 3, f"status={STATUS_NAMES[status]} (want Warning)")
    add("nonmanifold.edge",
        len(nm) == 1 and sorted(nm[0]["cells"]) == [0, 1, 2],
        f"nonmanifold edges={nm} (want exactly the shared edge of cells 0,1,2)")

    # -- bad_indices: out-of-range element is reported, not fatal to loading -- #
    status, payload, table = run_check(os.path.join(datadir, "bad_indices.xcg"), None, crit, 5)
    oor = payload["topology_audit"]["out_of_range"]
    add("bad_indices.status", status == 1, f"status={STATUS_NAMES[status]} (want Error)")
    add("bad_indices.flagged",
        len(oor) == 1 and oor[0]["set"] == "cells" and oor[0]["index"] == 1,
        f"out_of_range={oor} (want cells/1)")

    # -- length units: same solid in mm, explicit enum ------------------------ #
    with tempfile.TemporaryDirectory() as td:
        nodes, elements = SAMPLES["unit_hex"]()
        mm_path = os.path.join(td, "unit_hex_mm.xcg")
        write_topology(mm_path, "unit_hex_mm", nodes * 1000.0, elements)  # [mm]
        s_mm, p_mm, t_mm = run_check(mm_path, 2, crit, 5)  # 2 == mm
        s_si, p_si, t_si = run_check(mm_path, None, crit, 5)  # no hint: SI assumed
        add("units.mm_explicit",
            abs(_cell(t_mm, 0)["volume"] - 1.0) < TOL,
            f"volume={_cell(t_mm, 0)['volume']!r} m^3 with --length-units mm (want 1)")
        add("units.si_assumption",
            abs(_cell(t_si, 0)["volume"] - 1.0e9) < 1.0,
            f"volume={_cell(t_si, 0)['volume']!r} m^3 without hint "
            f"(no control block: SI assumed, want 1e9)")

    # -- CLI smoke test: entry point, report and csv -------------------------- #
    with tempfile.TemporaryDirectory() as td:
        rep = os.path.join(td, "report.json")
        csvp = os.path.join(td, "table.csv")
        proc = subprocess.run(
            [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "xc-meshqa.py"),
             "check", os.path.join(datadir, "unit_hex.xcg"), "--report", rep, "--csv", csvp],
            capture_output=True, text=True)
        ok = proc.returncode == 0
        detail = f"exit={proc.returncode}"
        if ok:
            with open(rep) as fin:
                repj = json.load(fin)
            ok = repj["status"]["code"] == 21 and os.path.isfile(csvp) \
                and len(open(csvp).read().strip().splitlines()) == 2
            detail += f", report status={repj['status']['name']}, csv rows=2"
        add("cli.smoke", ok, detail)

    # -- summary --------------------------------------------------------------- #
    lines = [f"xc-meshqa {__version__} demo -- verification against exact values",
             f"data: {datadir}", ""]
    n_pass = 0
    for c in checks:
        mark = "PASS" if c.ok else "FAIL"
        n_pass += c.ok
        lines.append(f"[{mark}] {c.name:<28} {c.detail}")
    lines += ["", f"{n_pass}/{len(checks)} checks passed"]
    text = "\n".join(lines) + "\n"
    logpath = os.path.join(outdir, "demo.log")
    with open(logpath, "w") as fout:
        fout.write(text)
    print(text, end="")
    print(f"log: {logpath}")
    return 0 if n_pass == len(checks) else 1


if __name__ == "__main__":
    raise SystemExit(run_demo(sys.argv[1] if len(sys.argv) > 1 else None))
