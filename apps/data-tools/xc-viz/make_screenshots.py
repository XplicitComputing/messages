#!/usr/bin/env python3
"""
make_screenshots -- generate the README screenshots through the live web app.

Every image is captured from the running frontend (Chromium + WebGL) and driven
through the app's own automation hooks (window.xcViz in web/js/main.js), so a
screenshot is never a re-implementation: it is the app's own output, exactly as
the repository convention requires.

    pip install playwright && python3 -m playwright install chromium-headless-shell
    python3 make_screenshots.py            # writes screenshots/

Demo data: committed sessions under data/ are used when present; otherwise a
traveling-wave iteration set is synthesized in a temp tree over the committed
ball.xcg geometry through make_sample_data's field construction (one source of
truth), so shots work from a clean checkout. The system-info shot requires a
real *.xcs and is skipped without one -- honestly, not faked.
"""
import os
import shutil
import sys
import tempfile
import threading

_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _ROOT)

from make_sample_data import _write_iterations      # shared field construction
from xcviz.api import SessionRegistry
from xcviz.server import serve

OUT = os.path.join(_ROOT, "screenshots")
DATA = os.path.join(_ROOT, "data")
VIEWPORT = {"width": 1280, "height": 800}


# --------------------------------------------------------------------------- #
#  session tree                                                                 #
# --------------------------------------------------------------------------- #

def build_sessions(tmp: str) -> dict:
    """Resolve label -> absolute session path for the shot list."""
    sessions = {}

    ball = os.path.join(DATA, "demo_geometry", "ball.xcg")
    if not os.path.isfile(ball):
        sys.exit("error: committed demo geometry data/demo_geometry/ball.xcg is missing")
    geom_dir = os.path.join(tmp, "geom")
    os.makedirs(geom_dir)
    shutil.copy(ball, os.path.join(geom_dir, "ball.xcg"))
    _write_iterations(os.path.join(geom_dir, "ball.xcg"),
                      os.path.join(geom_dir, "_geometry_data"), force=True,
                      n_iters=8)
    sessions["ball"] = os.path.join(geom_dir, "ball.xcg")

    nodes = os.path.join(DATA, "demo_points", "ball_nodes.xcg")
    if os.path.isfile(nodes):
        pts_dir = os.path.join(tmp, "points")
        os.makedirs(pts_dir)
        shutil.copy(nodes, os.path.join(pts_dir, "ball_nodes.xcg"))
        _write_iterations(os.path.join(pts_dir, "ball_nodes.xcg"),
                          os.path.join(pts_dir, "_geometry_data"), force=True,
                          n_iters=4)
        sessions["points"] = os.path.join(pts_dir, "ball_nodes.xcg")

    system_xcs = os.path.join(DATA, "demo_system", "system.xcs")
    if os.path.isfile(system_xcs):
        sessions["system"] = system_xcs      # used only by the system-info shot
    return sessions


# --------------------------------------------------------------------------- #
#  shots: (filename, session label, JS steps driven through window.xcViz)       #
# --------------------------------------------------------------------------- #

SHOTS = [
    ("00_hero_3d.png", "ball", ["xcViz.iteration(4)"]),
    ("01_clip_plane_z.png", "ball", ["xcViz.clipPlane('+Z', 0.55)"]),
    ("02_projection_yz_histogram.png", "ball",
     ["xcViz.view('2D')", "xcViz.plane('YZ')", "xcViz.iteration(3)"]),
    ("03_vector_magnitude.png", "ball",
     ["xcViz.view('3D')", "xcViz.select('velocity', 'magnitude')"]),
    ("04_region_colors.png", "ball", ["xcViz.colorByRegion(true)"]),
    ("05_point_cloud.png", "points",
     ["xcViz.select('temperature', 0)", "xcViz.iteration(2)"]),
]

DIALOG_SHOTS = [
    # (filename, opener JS, dialog element to capture)
    ("06_series_chart.png", "xcViz.seriesDialog()", "#series-dialog"),
]


def main() -> int:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        sys.exit("error: playwright is required for web screenshots:\n"
                 "  pip install playwright && python3 -m playwright install chromium-headless-shell")

    tmp = tempfile.mkdtemp(prefix="xcviz-shots-")
    sessions = build_sessions(tmp)

    # pre-open every session server-side; the UI restores by hash id (#s=<sid>)
    registry = SessionRegistry()
    sids = {}
    for label, path in sessions.items():
        if label == "system":
            sid, _s = registry.open(system_path=path)
        else:
            sid, _s = registry.open(geometry_path=path)
        sids[label] = sid

    httpd = serve(port=0, registry=registry)
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    try:
        with sync_playwright() as p:
            try:
                browser = p.chromium.launch(args=[
                    "--use-gl=angle", "--use-angle=swiftshader",
                    "--enable-unsafe-swiftshader", "--no-sandbox"])
            except Exception as exc:
                sys.exit(
                    "error: Chromium could not start in this environment "
                    f"({type(exc).__name__}).\nThe session tree and server came up fine; "
                    "only the browser is missing.\nRun on a machine with a working "
                    "playwright chromium install, or keep the committed screenshots.")
            page = browser.new_page(viewport=VIEWPORT)

            def goto(label):
                """Fresh boot on a pre-opened session, hooks ready.

                The reload matters: navigating between #s=<id> hashes is a
                same-document change and would NOT re-run the app's boot.
                """
                page.goto(f"{base}/#s={sids[label]}", wait_until="networkidle")
                page.reload(wait_until="networkidle")
                page.wait_for_function("window.xcViz !== undefined", timeout=15000)

            def capture(name):
                os.makedirs(OUT, exist_ok=True)
                path = os.path.join(OUT, name)
                page.locator("#scene-row").screenshot(path=path)
                print(f"wrote {os.path.relpath(path, _ROOT)}")

            for name, label, steps in SHOTS:
                goto(label)
                for js in steps:
                    page.evaluate(js)          # playwright awaits the hook promises
                capture(name)

            for name, opener, element in DIALOG_SHOTS:
                goto("ball")
                page.evaluate(opener)
                page.wait_for_selector(element, state="visible", timeout=10000)
                os.makedirs(OUT, exist_ok=True)
                path = os.path.join(OUT, name)
                page.locator(element).screenshot(path=path)
                print(f"wrote {os.path.relpath(path, _ROOT)}")
                page.evaluate(f"document.querySelector('{element}').close()")

            if "system" in sids:
                # system info needs a real *.xcs; open it by server-side path
                import json as _json
                page.goto(f"{base}/", wait_until="networkidle")
                page.reload(wait_until="networkidle")
                page.wait_for_function("window.xcViz !== undefined", timeout=15000)
                page.evaluate(f"xcViz.open({_json.dumps(sessions['system'])}, 'system')")
                page.evaluate("xcViz.systemInfoDialog()")
                page.wait_for_selector("#system-info-dialog", state="visible",
                                       timeout=10000)
                path = os.path.join(OUT, "07_system_info.png")
                page.locator("#system-info-dialog").screenshot(path=path)
                print(f"wrote {os.path.relpath(path, _ROOT)}")

            browser.close()
    finally:
        httpd.shutdown()
        httpd.server_close()
        shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
