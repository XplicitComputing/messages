"""
xcmq.demo -- xc-modelqa self-test.

Builds a clean system and a defective system (one of each defect class)
in memory, runs the full audit on both, and verifies the *exact* finding
code counts. Also round-trips the defective system through serialization
to prove the audit is stable across the wire. Prints PASS/FAIL per check
and returns 0 only when every check passes.
"""

from __future__ import annotations

import os

import concept_pb2

from .audit import run_audit
from .report import make_report, write_report
from .system import build_view

# exact expected finding counts for the defective system (see make_broken_system)
EXPECTED_BROKEN = {
    # structure
    "M101": 1,   # parallel arrays disagree (2 int names vs 1 value)
    "M102": 1,   # duplicate double variable name 'T'
    "M103": 1,   # empty script name
    "M104": 1,   # duplicate command id 7
    "M105": 1,   # region_id without region_type
    "M106": 1,   # empty function name with is_ready
    # references
    "M201": 1,   # algorithm 'unknown_alg' not bound
    "M202": 1,   # unbound input 'missing_pk'
    "M203": 1,   # constant 'alpha' absent from variables/data
    "M204": 1,   # condition 'ghost_cond' not bound
    "M205": 1,   # coupling source_system matches nothing
    "M206": 1,   # sampling_mode 99 out of range
    "M207": 1,   # enabled coupling without forward/reverse
    "M208": 1,   # enabled coupling with empty target region
    "M210": 1,   # meta property key matches no vector (INFO)
    # dimensional
    "M301": 1,   # unparseable units 'kg m s^2 xyz'
    "M302": 1,   # 'T' used as K and N
    "M305": 1,   # no nonzero length_units -> SI assumed (INFO)
    # IEEE-754 / plausibility
    "M401": 1,   # NaN in physical constant 'rho'
    "M501": 1,   # negative 'density' (advisory)
}


def make_clean_system() -> concept_pb2.System:
    """A well-formed system: every reference resolves, every unit string
    parses, the same key always carries the same dimensions."""
    sys = concept_pb2.System()
    m = sys.meta
    m.name = "clean_system"
    m.owner = "xc-modelqa"
    m.length_units = 2  # meters
    m.properties.append("T")

    sc = sys.script.add()
    sc.name = "solver"
    v = sc.variables
    v.double_names.extend(["T", "p"])
    v.double_values.extend([300.0, 101325.0])
    v.double_descriptions.extend(["temperature [K]", "pressure [Pa]"])
    v.int_names.append("n_iter")
    v.int_values.append(100)

    c0 = sc.sequence.add()
    c0.id = 1
    c0.function.name = "advect"
    c0.function.inputs.append("T")
    c0.function.outputs.append("T_adv")
    c0.args_are_set = True
    c0.is_ready = True
    t = c0.data.data.add()
    t.name, t.units = "T", "K"
    t.values.extend([300.0, 310.0])

    c1 = sc.sequence.add()
    c1.id = 2
    c1.function.name = "diffuse"
    c1.function.inputs.append("T_adv")
    c1.function.constants.append("alpha")
    c1.args_are_set = True
    c1.is_ready = True
    ta = c1.data.data.add()
    ta.name, ta.units = "T_adv", "K"
    ta.values.extend([305.0, 306.0])
    al = c1.data.data.add()
    al.name, al.units = "alpha", "m^2/s"
    al.values.append(1e-5)

    sc2 = sys.script.add()
    sc2.name = "conditions"
    v2 = sc2.variables
    v2.double_names.append("T_fix")
    v2.double_values.append(350.0)
    c2 = sc2.sequence.add()
    c2.id = 1
    c2.function.name = "fix_T"
    c2.function.inputs.append("T_fix")
    c2.region_type = 2
    c2.region_id = 5
    c2.args_are_set = True

    mo = sys.models.add()
    mo.name = "heat"
    mo.dofs.append("T")
    mo.algorithms.extend(["advect", "diffuse"])
    mo.available_outputs.append("T")
    mo.compatible_conditions.append("fix_T")

    rho = sys.physical_constants.data.add()
    rho.name, rho.units = "rho", "kg/m^3"
    rho.values.append(1.2)

    cp = sys.couplings.add()
    cp.source_system = "clean_system"
    cp.target_system = "child_a"
    cp.sampling_mode = 2  # nearest
    cp.forward = True
    cp.enabled = True
    cp.source_region.name = "wall"
    cp.target_region.name = "wall_c"
    sys.children.append("child_a")
    return sys


def make_broken_system() -> concept_pb2.System:
    """A system with exactly one instance of each defect class."""
    sys = concept_pb2.System()
    m = sys.meta
    m.name = "broken_system"
    # meta.length_units left at 0 -> assumed-SI (M305)

    sc = sys.script.add()
    sc.name = ""                                   # M103
    v = sc.variables
    v.double_names.extend(["T", "T"])              # M102
    v.double_values.extend([300.0, 400.0])
    v.int_names.extend(["a", "b"])                 # M101 (vs 1 value)
    v.int_values.append(1)

    c0 = sc.sequence.add()
    c0.id = 7
    c0.function.name = "advect"
    c0.function.inputs.extend(["T", "missing_pk"])  # M202 (missing_pk)
    c0.function.constants.append("alpha")            # M203
    c0.args_are_set = True
    c0.region_id = 5                                 # M105
    t = c0.data.data.add()
    t.name, t.units = "T", "K"
    t.values.append(300.0)

    c1 = sc.sequence.add()
    c1.id = 7                                        # M104
    c1.function.name = ""                            # M106 (is_ready below)
    c1.is_ready = True

    mo = sys.models.add()
    mo.name = "heat"
    mo.algorithms.extend(["advect", "unknown_alg"])  # M201
    mo.compatible_conditions.append("ghost_cond")    # M204

    cp = sys.couplings.add()
    cp.source_system = "other_system"                # M205
    cp.target_system = "broken_system"
    cp.sampling_mode = 99                            # M206
    cp.enabled = True                                # M207 (no fwd/rev)
    cp.source_region.name = "wall"
    # target_region.name left empty                  # M208

    pc = sys.physical_constants
    t2 = pc.data.add()
    t2.name, t2.units = "T", "N"                     # M302 (T: K vs N)
    t2.values.append(10.0)
    w = pc.data.add()
    w.name, w.units = "weird", "kg m s^2 xyz"        # M301
    r = pc.data.add()
    r.name, r.units = "rho", "kg/m^3"
    r.values.extend([1.2, float("nan")])             # M401
    d = pc.data.add()
    d.name, d.units = "density", "kg/m^3"
    d.values.append(-1.0)                            # M501

    m.properties.append("ghost_pk")                  # M210
    return sys


def _check(label: str, ok: bool, detail: str = "") -> bool:
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}" + (f" -- {detail}" if detail and not ok else ""))
    return ok


def run_demo(outdir: str | None = None) -> int:
    all_ok = True
    print("xc-modelqa demo -- verification against exact finding counts")
    print()

    # 1. clean system: zero findings, status Complete(21)
    clean = make_clean_system()
    res_c = run_audit(build_view(clean))
    all_ok &= _check("clean system: no findings",
                     not res_c.findings,
                     f"got {[(f.code, f.severity) for f in res_c.findings]}")
    all_ok &= _check("clean system: status Complete (21)", res_c.status_code == 21,
                     f"got {res_c.status_code}")

    # 2. defective system: exact code counts
    broken = make_broken_system()
    res_b = run_audit(build_view(broken))
    got = res_b.by_code()
    missing = {k: v for k, v in EXPECTED_BROKEN.items() if got.get(k, 0) != v}
    extra = {k: v for k, v in got.items() if k not in EXPECTED_BROKEN}
    all_ok &= _check("broken system: exact finding counts",
                     not missing and not extra,
                     f"mismatch={missing} unexpected={extra}")
    all_ok &= _check("broken system: status Error (1)", res_b.status_code == 1,
                     f"got {res_b.status_code}")

    # 3. wire round-trip: audit is stable across serialization
    blob = broken.SerializeToString()
    again = concept_pb2.System()
    again.ParseFromString(blob)
    res_r = run_audit(build_view(again))
    all_ok &= _check("wire round-trip: identical findings",
                     res_r.by_code() == got and res_r.status_code == res_b.status_code,
                     f"got {res_r.by_code()}")

    # 4. artifacts for inspection
    if outdir:
        os.makedirs(outdir, exist_ok=True)
        for name, msg in (("clean_system.xcs", clean), ("broken_system.xcs", broken)):
            with open(os.path.join(outdir, name), "wb") as fout:
                fout.write(msg.SerializeToString())
        write_report(os.path.join(outdir, "clean_report.json"),
                     make_report(res_c.status_code, [], {"findings": [f.to_dict() for f in res_c.findings]}))
        write_report(os.path.join(outdir, "broken_report.json"),
                     make_report(res_b.status_code, [], {"findings": [f.to_dict() for f in res_b.findings]}))
        print(f"\nartifacts written to {outdir}/")

    print()
    print("demo result:", "PASS" if all_ok else "FAIL")
    return 0 if all_ok else 1