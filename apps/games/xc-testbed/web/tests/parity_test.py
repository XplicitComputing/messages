"""Cross-language parity: the browser kernel must agree with the tested Python one.

A session played in WebGL is later promoted to a real numerical study. If the two kernels
drift, the studied physics silently stops being the played physics -- so agreement is
asserted here rather than assumed. Both engines run an identical scenario and their final
states are compared component-wise.
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
APP  = os.path.normpath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, APP)

from xctb_physics import World as PyWorld          # noqa: E402

# One scenario, described once, executed by both engines.
SCENARIO = dict(pos=(0.0, 25.0, 0.0), vel=(3.0, 0.0, 0.0),
                mass=12.0, area=0.45, cd=0.45, cl=0.10, rad=0.20)
STEPS = 600

JS_SNIPPET = """
// with `node -e`, extra arguments land after argv[0]; take the last one as the kernel path
const kernelPath = process.argv[process.argv.length - 1];
const { World } = require(kernelPath);
const w = new World(1);
w.setBody(0, { x: %PX%, y: %PY%, z: %PZ%, vx: %VX%, vy: %VY%, vz: %VZ%,
               mass: %MASS%, area: %AREA%, cd: %CD%, cl: %CL%, rad: %RAD% });
for (let i = 0; i < %STEPS%; i++) { w.step(); }
const s = w.snapshot();
process.stdout.write(JSON.stringify({ time: s.time, steps: s.steps,
                                      pos: s.pos, vel: s.vel }));
"""


def run_python():
    w = PyWorld(1)
    w.set_state(0, pos=SCENARIO["pos"], vel=SCENARIO["vel"], mass=SCENARIO["mass"],
                area=SCENARIO["area"], cd=SCENARIO["cd"], cl=SCENARIO["cl"],
                rad=SCENARIO["rad"])
    for _ in range(STEPS):
        w.step()
    return {"time": w.time, "steps": w.steps,
            "pos": list(w.pos.reshape(-1)), "vel": list(w.vel.reshape(-1))}


def run_js():
    s = SCENARIO
    code = (JS_SNIPPET
            .replace("%PX%", repr(s["pos"][0])).replace("%PY%", repr(s["pos"][1]))
            .replace("%PZ%", repr(s["pos"][2]))
            .replace("%VX%", repr(s["vel"][0])).replace("%VY%", repr(s["vel"][1]))
            .replace("%VZ%", repr(s["vel"][2]))
            .replace("%MASS%", repr(s["mass"])).replace("%AREA%", repr(s["area"]))
            .replace("%CD%", repr(s["cd"])).replace("%CL%", repr(s["cl"]))
            .replace("%RAD%", repr(s["rad"])).replace("%STEPS%", str(STEPS)))
    kernel = os.path.join(HERE, "..", "physics.js")
    out = subprocess.run(["node", "-e", code, kernel], capture_output=True, text=True,
                         check=True).stdout
    return json.loads(out)


def main():
    py, js = run_python(), run_js()

    if py["steps"] != js["steps"] or abs(py["time"] - js["time"]) > 1e-12:
        print(f"  [FAIL] step/time bookkeeping: py={py['steps']},{py['time']} "
              f"js={js['steps']},{js['time']}")
        return 1

    worst_abs, worst_rel = 0.0, 0.0
    for field in ("pos", "vel"):
        for a, b in zip(py[field], js[field]):
            d = abs(a - b)
            worst_abs = max(worst_abs, d)
            scale = max(abs(a), 1e-30)
            worst_rel = max(worst_rel, d / scale)

    # Float64 in both engines; only summation order and pow-vs-multiply can differ.
    tol_abs, tol_rel = 1e-9, 1e-12          # [m], [m/s] scaled
    ok = worst_abs < tol_abs or worst_rel < tol_rel
    print(f"  [{'PASS' if ok else 'FAIL'}] python vs javascript kernel parity")
    print(f"         final position  py=({py['pos'][0]:.9f}, {py['pos'][1]:.9f}, "
          f"{py['pos'][2]:.9f}) m")
    print(f"                         js=({js['pos'][0]:.9f}, {js['pos'][1]:.9f}, "
          f"{js['pos'][2]:.9f}) m")
    print(f"         worst deviation abs={worst_abs:.3e}  rel={worst_rel:.3e}")

    # determinism inside the browser engine as well
    again = run_js()
    det = again["pos"] == js["pos"] and again["vel"] == js["vel"]
    print(f"  [{'PASS' if det else 'FAIL'}] javascript kernel is deterministic")

    return 0 if (ok and det) else 1


if __name__ == "__main__":
    raise SystemExit(main())
