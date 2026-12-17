# Car previews: what these are

Rendered by `make_car_preview.py` on the CPU from actual simulated `Car` state -- chassis
position/orientation read directly after running distinct scenarios through `Car.step()`.
Wheel world positions are recomputed here from public API (`car.pos`, `car.quat`, each
`Wheel.mount`) rather than reaching into `step()` internals, so `xctb_vehicle.py` itself is
left untouched and its existing self-checks stay exactly as verified.

Scene geometry lives in `scenes/*.xcg` (Messages.Topology) files -- one map per scenario plus
`vehicle.xcg` for the article's own chassis and wheels. Each is written, read back, and only
then rendered, so the pictures come from the XCG path rather than from dicts in this script.
The axes indicator at the world origin draws +X red (direction of travel), +Y green (up) and
+Z blue (lateral -- the wheel spin axis).

Limitations stated plainly: wheels are drawn at design suspension length, so live spring
compression (mg/4k ~ 0.065 m) is not folded in; steering angle is not re-applied per wheel in
this snapshot renderer. Both are simplifications for a static pose image, not claims of exact
geometric fidelity to every internal detail of the running simulation.

This does NOT verify `web/index.html`'s WebGL rendering path, which still draws point-mass
primitives and remains unverified on real hardware (no browser/GPU in this environment).
