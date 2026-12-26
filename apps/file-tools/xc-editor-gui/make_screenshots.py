#!/usr/bin/env python3
"""
make_screenshots -- generate the deck screenshots headlessly.

LEGACY: this script captures the *Tkinter* build of xc-editor-gui, which has
since been rewritten as a Python back-end + browser front-end. Running it now
would grab an empty X screen (the editor no longer opens a window); the
generator for the web UI needs a headless-browser capture tool this repo does
not yet ship. The committed screenshots/ remain authoritative, and the Tkinter
source is recoverable from git history.

Historical behavior: xc-editor-gui was a Tkinter app, so every image was a
real window capture -- the script booted a virtual X screen, opened the editor
on a sample file and grabbed the root window with Pillow. Display resolution
order:

  1. --display N / $XC_SHOT_DISPLAY   use it as-is
  2. Xvfb on PATH                     boot -screen 0 1280x820x24
  3. Xorg + a dummy video driver      boot with the embedded config below;
     dummy_drv.so is searched at $XC_DUMMY_MODULE, then <workspace>/xbuild/
     modules/drivers/, then /usr/lib/xorg/modules/drivers/ (build one with:
     xf86-video-dummy sources + gcc -shared against /usr/include/xorg)
  4. $DISPLAY                         best effort

Without any of these the script prints guidance and exits 0 -- the committed
screenshots/ stay authoritative.

Run from this directory:  python3 make_screenshots.py [--display N]
Outputs into ./screenshots/ (the hypervisor previews them per app).
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from PIL import ImageGrab

DEVNULL = subprocess.DEVNULL

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "screenshots"
W, H = 1280, 820                      # the editor's own window geometry
DISPLAY_NUM = ":99"

# a virtual screen exactly the size of the editor window: the root grab is
# then the window itself, no desktop chrome in frame
XORG_CONF = f"""\
Section "ServerFlags"
    Option "AutoAddGPU" "off"
    Option "AutoAddDevices" "false"
EndSection

Section "Monitor"
    Identifier   "mon0"
    HorizSync    30.0 - 100.0
    VertRefresh  50.0 - 95.0
    Modeline "{W}x{H}@60" 108.00 1280 1312 1416 1600 820 821 824 1125 -HSync +VSync
EndSection

Section "Device"
    Identifier "dummy0"
    Driver     "dummy"
    VideoRam   65536
EndSection

Section "Screen"
    Identifier "screen0"
    Device     "dummy0"
    Monitor    "mon0"
    DefaultDepth 24
    SubSection "Display"
        Depth   24
        Virtual {W} {H}
        Modes   "{W}x{H}@60"
    EndSubSection
EndSection

Section "ServerLayout"
    Identifier "layout0"
    Screen     "screen0"
EndSection
"""

SHOTS = [
    # hero first: the System view shows the schema's breadth at a glance
    ("00_hero_system.png", "../../copilot/xc-copilot/data/plate_flow_complete.xcs"),
    ("01_topology.png", "../../mesh-check/xc-meshqa/data/grid_hex.xcg"),
    ("02_vector.png", "../../data-review/xc-fieldlab/data/linear_T.xco"),
]


def _wait_socket(name, timeout=20.0):
    """Poll for the server socket; stale sockets from dead servers are dropped."""
    sock_dir = Path("/tmp/.X11-unix")
    sock_dir.mkdir(parents=True, exist_ok=True)
    path = sock_dir / name
    deadline = time.time() + timeout
    while time.time() < deadline:
        if path.exists():
            return True
        time.sleep(0.2)
    return False


def _dummy_module_dir():
    """Where a locally built dummy_drv.so might live."""
    env = os.environ.get("XC_DUMMY_MODULE")
    if env and Path(env).is_file():
        return str(Path(env).parent.parent)
    for cand in (ROOT.parents[3] / "xbuild" / "modules",
                 Path("/usr/lib/xorg/modules")):
        if (cand / "drivers" / "dummy_drv.so").is_file():
            return str(cand)
    return None


def boot_display(forced=None):
    """Return (display_name, teardown) or (None, None) when nothing works."""
    if forced:
        return forced, lambda: None
    if os.environ.get("XC_SHOT_DISPLAY"):
        return os.environ["XC_SHOT_DISPLAY"], lambda: None
    stale = Path("/tmp/.X11-unix/X99")
    stale.unlink(missing_ok=True)               # a dead server leaves one behind
    if shutil.which("Xvfb"):
        print("boot: Xvfb", flush=True)
        proc = subprocess.Popen(["Xvfb", DISPLAY_NUM, "-screen",
                                 f"0 {W}x{H}x24", "-nolisten", "tcp"],
                                stdout=DEVNULL, stderr=DEVNULL)
        if _wait_socket("X99"):
            return DISPLAY_NUM, proc.terminate
    moddir = _dummy_module_dir()
    xorg = shutil.which("Xorg")
    if moddir and xorg:
        print(f"boot: Xorg + dummy driver ({moddir})", flush=True)
        conf = tempfile.NamedTemporaryFile("w", suffix=".conf", delete=False)
        conf.write(XORG_CONF)
        conf.close()
        proc = subprocess.Popen([xorg, DISPLAY_NUM, "-config", conf.name,
                                 "-modulepath", moddir,
                                 "-logfile", conf.name + ".log"],
                                stdout=DEVNULL, stderr=DEVNULL)
        if _wait_socket("X99"):
            return DISPLAY_NUM, proc.terminate
        print("boot: Xorg died; see", conf.name + ".log", flush=True)
    if os.environ.get("DISPLAY"):
        return os.environ["DISPLAY"], lambda: None
    return None, None


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("--display", default=None,
                        help="X display to grab from (default: auto)")
    args = parser.parse_args()

    display, teardown = boot_display(args.display)
    if display is None:
        print("no X display available: set --display / $XC_SHOT_DISPLAY, "
              "install Xvfb, or provide a dummy_drv.so (see module docstring)")
        return 0
    try:
        env = dict(os.environ, DISPLAY=display)
        for name, sample in SHOTS:
            editor = subprocess.Popen(
                ["python3", "xc-editor-gui.py", sample], cwd=ROOT, env=env,
                stdout=DEVNULL, stderr=DEVNULL)
            time.sleep(3.5)                       # let Tk map and paint
            path = OUT / name
            path.parent.mkdir(parents=True, exist_ok=True)
            ImageGrab.grab(xdisplay=display).save(path)
            print(f"wrote {path.relative_to(ROOT)}")
            editor.terminate()
            editor.wait(timeout=10)
    finally:
        teardown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
