# xc-meshqa unit tests
import os, sys, tempfile
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..")))

from xcmeshqa import (Criteria, MeshError, audit_topology, element_metrics,
                      evaluate, load_topology, make_report)
from xcmeshqa.pipeline import run_check
from xcmeshqa.samples import SAMPLES, write_topology

TOL = 1e-9
N_PASS = 0


def check(name, ok, detail=""):
    global N_PASS
    assert ok, f"FAIL {name}: {detail}"
    N_PASS += 1
    print(f"[PASS] {name}")


def tmp_mesh(nodes, elements, name="t"):
    path = os.path.join(tempfile.mkdtemp(), f"{name}.xcg")
    write_topology(path, name, nodes, elements)
    return path

# ---------------------------------------------------------------- loader --- #
nodes, elements = SAMPLES["unit_hex"]()
path = tmp_mesh(nodes, elements)
m = load_topology(path)
check("loader.n_nodes", m.n_nodes == 8, f"n_nodes={m.n_nodes}")
check("loader.cells", len(m.cell_conn) == 1 and len(m.cell_conn[0]) == 8)
s = m.summary()
check("loader.bounds_si", np.allclose(s["bounds_si_m"]["min"], [0, 0, 0])
      and np.allclose(s["bounds_si_m"]["max"], [1, 1, 1]), str(s["bounds_si_m"]))

# length units: same solid stored in mm, explicit enum -> SI volume 1 m^3
mm = tmp_mesh(nodes * 1000.0, elements, "mm")
m_mm = load_topology(mm, length_units=0)   # 0 == mm
check("loader.mm_to_si", abs(element_metrics(m_mm).results[0].metrics["volume"] - 1.0) < TOL)

# no hint: proto3 default 0 is indistinguishable from unset -> SI assumed
m_si = load_topology(mm, length_units=None)
v_si = element_metrics(m_si).results[0].metrics["volume"]
check("loader.si_assumption", abs(v_si - 1.0e9) < 1.0, f"v={v_si}")

# stride inference: node set with 2 coords per entry in a 3-d file
import spatial_pb2
topo = spatial_pb2.Topology(name="stride", ndim=3)
ns = topo.nodes
for i, (x, y) in enumerate([(0.0, 0.0), (1.0, 0.0), (1.0, 1.0)]):
    ns.element_indices.append(i); ns.element_types.append(1); ns.element_ids.append(0)
    ns.element_centers.extend([x, y])
p2 = os.path.join(tempfile.mkdtemp(), "stride.xcg")
with open(p2, "wb") as f:
    f.write(topo.SerializeToString())
m2 = load_topology(p2)
check("loader.stride_infer", m2.n_nodes == 3 and np.allclose(m2.nodes_local[2], [1.0, 1.0, 0.0]),
      str(m2.nodes_local))

# ------------------------------------------------------------- topology --- #
a = audit_topology(load_topology(tmp_mesh(*SAMPLES["disconnected"](), "d")))
check("topo.components", a.components["count"] == 2 and sorted(a.components["sizes"]) == [8, 8],
      str(a.components))
check("topo.orphans", sorted(a.orphan_nodes) == [16, 17], str(a.orphan_nodes))

a = audit_topology(load_topology(tmp_mesh(*SAMPLES["nonmanifold"](), "nm")))
check("topo.nonmanifold", len(a.nonmanifold_edges) == 1
      and sorted(a.nonmanifold_edges[0]["cells"]) == [0, 1, 2], str(a.nonmanifold_edges))

a = audit_topology(load_topology(tmp_mesh(*SAMPLES["bad_indices"](), "bi")))
check("topo.out_of_range", len(a.out_of_range) == 1 and a.out_of_range[0]["index"] == 1
      and a.out_of_range[0]["bad_nodes"] == [999], str(a.out_of_range))

a = audit_topology(load_topology(tmp_mesh(*SAMPLES["unit_hex"](), "ok")))
check("topo.clean", a.hard_errors == 0 and a.soft_warnings == 0,
      f"hard={a.hard_errors} soft={a.soft_warnings}")

# -------------------------------------------------------------- quality --- #
def cell0(name):
    t = element_metrics(load_topology(tmp_mesh(*SAMPLES[name](), name)))
    return t.results[0].metrics

m = cell0("unit_hex")
check("q.unit_ideal", abs(m["volume"] - 1.0) < TOL and m["jacobian_ratio"] == 1.0
      and m["skewness"] < TOL and m["warp_deg"] < TOL, str(m))

t = element_metrics(load_topology(tmp_mesh(*SAMPLES["grid_hex"](), "g")))
vols = [r.metrics["volume"] for r in t.results]
check("q.grid_volume", len(vols) == 64 and abs(sum(vols) - 1.0) < TOL, f"n={len(vols)}")

m = cell0("shear_hex")
theta = np.degrees(np.arctan2(1.0, 2.0))
check("q.shear_affine", m["jacobian_ratio"] == 1.0, f"J={m['jacobian_ratio']}")
check("q.shear_angles", abs(m["min_angle"] - theta) < TOL
      and abs(m["max_angle"] - (180.0 - theta)) < TOL, str((m["min_angle"], m["max_angle"])))

m = cell0("taper_hex")
check("q.taper_exact", abs(m["jacobian_ratio"] - 0.5) < TOL and abs(m["volume"] - 0.75) < TOL,
      f"J={m['jacobian_ratio']} V={m['volume']}")

t = element_metrics(load_topology(tmp_mesh(*SAMPLES["taper_quad"](), "tq")))
m = [r for r in t.results if r.set == "faces"][0].metrics
check("q.taper_quad", abs(m["taper"] - 1.0 / 3.0) < TOL and abs(m["area"] - 0.75) < TOL,
      f"taper={m['taper']} area={m['area']}")

m = cell0("inverted_hex")
check("q.inverted", "inverted" in [d for r in element_metrics(
    load_topology(tmp_mesh(*SAMPLES["inverted_hex"](), "ih"))).results for d in r.defects],
      "no inverted defect flagged")

m = cell0("sliver_tet")
check("q.sliver_skew", m["skewness"] > 0.6, f"skew={m['skewness']}")

# -------------------------------------------------------- criteria/pipeline #
r = type("R", (), {"metrics": {"jacobian_ratio": 0.5 - 1e-16}, "defects": []})()
check("crit.boundary_tol", Criteria().check(r) == [], "boundary noise must not fail")
r = type("R", (), {"metrics": {"skewness": 0.5 + 1e-3}, "defects": []})()
check("crit.violation", len(Criteria().check(r)) == 1, "clear violation must be caught")

st, payload, table = run_check(tmp_mesh(*SAMPLES["unit_hex"](), "u"), None, Criteria(), 5)
check("pipe.complete", st == 21 and payload["status"]["name"] == "Complete", f"st={st}")
st, payload, _ = run_check(tmp_mesh(*SAMPLES["shear_hex"](), "s"), None, Criteria(), 5)
check("pipe.warning", st == 3, f"st={st}")
st, payload, _ = run_check(tmp_mesh(*SAMPLES["inverted_hex"](), "i"), None, Criteria(), 5)
check("pipe.error", st == 1, f"st={st}")

rep = make_report(21, ["x.xcg"], {"mesh": {}}, tool_version="0.1.0")
check("report.schema", rep["status"]["code"] == 21 and "tool" in rep and "inputs" in rep,
      str(list(rep)))

print(f"\n{N_PASS} tests passed")
