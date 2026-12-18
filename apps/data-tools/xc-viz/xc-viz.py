#!/usr/bin/env python3
"""
xc-viz -- 2D/3D WebGL visualizer for XC-Messages files (*.xcs / *.xcg / *.xco).

A Python backend decodes the schema and serves typed-array blobs; a zero-
dependency browser frontend renders them with WebGL (the xcompute-client GLSL,
served from xcviz.gpu_shaders -- one source of truth for look and semantics).

Usage:
    python3 xc-viz.py                          # serve + open the browser UI
    python3 xc-viz.py --system path/system.xcs # pre-open a session on startup
    python3 xc-viz.py --geometry path/geom.xcg
    python3 xc-viz.py --port 8790 --no-browser

Session layouts (see xcviz/session.py):
    system mode    <base>/system.xcs, <base>/plate.xcg,
                   <base>/_system_data/<iteration>/*.xco
    geometry mode  <base>/plate.xcg,
                   <base>/_geometry_data/<iteration>/*.xco

Demo data:  python3 make_sample_data.py   (then open demo_system/system.xcs)
"""
import argparse
import os
import sys
import threading
import webbrowser

_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _ROOT)          # package + generated bindings live here

from xcviz.api import ApiError            # noqa: E402
from xcviz.server import serve            # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="xc-viz: WebGL visualizer for XC-Messages files.")
    parser.add_argument("--system", help="pre-open this *.xcs system setup file")
    parser.add_argument("--geometry", help="pre-open this *.xcg geometry file")
    parser.add_argument("--host", default="127.0.0.1",
                        help="bind address (default: loopback only)")
    parser.add_argument("--port", type=int, default=8790)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args(argv)

    httpd = serve(host=args.host, port=args.port)
    registry = httpd.xc_registry

    startup_sid = None
    if args.system or args.geometry:
        try:
            startup_sid, session = registry.open(system_path=args.system,
                                                 geometry_path=args.geometry)
            print(f"xc-viz: opened {session.source_path} "
                  f"(mode={session.mode}, id={startup_sid})")
        except (ApiError, OSError) as exc:
            print(f"error: cannot open session: {exc}", file=sys.stderr)
            return 1

    url = f"http://{args.host}:{httpd.server_address[1]}"
    if startup_sid:
        url += f"#s={startup_sid}"     # the UI restores the pre-opened session
    print(f"xc-viz web: {url}  (ctrl-c to stop)")
    if not args.no_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()

    try:
        httpd.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
