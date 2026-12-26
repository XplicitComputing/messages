#!/usr/bin/env python3
"""xc-minefield3d-gui.py - serve the WebGL client (GUI side of the apps/ gui+tui pair).

Mirrors apps/editor's GUI entry pattern: stdlib http.server rooted at this app directory;
open /web/index.html (?demo=1 for the Python-exported snapshot mode, read-only inspection).
--selftest boots an ephemeral server in-process and verifies key files serve with expected
markers - a headless CI hook that needs no browser or GPU.
"""
import argparse
import functools
import http.server
import os
import threading
import urllib.request

APP_DIR = os.path.dirname(os.path.abspath(__file__))

class QuietHandler(http.server.SimpleHTTPRequestHandler):
    """Silenced request logging (selftest output stays readable)."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=APP_DIR, **kwargs)
    def log_message(self, fmt, *args): pass

def serve(port=8000, open_browser=True, demo=False):
    import webbrowser
    url = f"http://localhost:{port}/web/index.html" + ("?demo=1" if demo else "")
    try:
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), QuietHandler)
    except OSError as e:
        print(f"cannot bind port {port}: {e} (try --port 8080)")
        return 1
    print(f"serving minefield3d from {APP_DIR}")
    print(f"open: {url}")
    if open_browser:
        try: webbrowser.open(url)
        except Exception: pass                                    # headless hosts: URL printed above
    try: srv.serve_forever()
    except KeyboardInterrupt: print("\nserving stopped")
    finally: srv.server_close()
    return 0

def selftest():
    """Headless verification: every client file serves with its expected marker."""
    checks = [("/web/index.html", '<canvas id="view">'),
              ("/web/game.js", "MS3D"),
              ("/web/renderer.js", "MSRender"),
              ("/web/app.js", "flagMode")]                        # UI-completion markers
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), QuietHandler)
    port = srv.server_address[1]                                  # ephemeral [-]
    th = threading.Thread(target=srv.serve_forever, daemon=True); th.start()
    try:
        for path, marker in checks:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5) as r:
                body = r.read().decode("utf-8", "replace")
                assert r.status == 200 and marker in body, f"{path}: missing {marker!r}"
    finally:
        srv.shutdown(); srv.server_close()
    print(f"GUI selftest OK - served {len(checks)} files with expected markers (port {port})")
    return 0

def browser_selftest():
    """Real shader-compile gate: headless Chromium loads the client and reports its diag line.

    Exit 2 = environment skip (no playwright/chromium); non-zero otherwise on real failure.
    This is the compile check this sandbox lacks — desk-checking GLSL shipped a bad overload once.
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("browser selftest SKIPPED (pip install playwright && python -m playwright install chromium)")
        return 2
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), QuietHandler)
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True); th.start()
    try:
        with sync_playwright() as p:
            try:
                b = p.chromium.launch(args=["--no-sandbox", "--enable-unsafe-swiftshader"])
            except Exception as e:                      # container restrictions etc.
                print(f"browser selftest SKIPPED (chromium launch failed: {str(e)[:80]})")
                return 2
            pg = b.new_page(viewport={"width": 640, "height": 480})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(f"http://127.0.0.1:{port}/web/index.html?diag=1")
            pg.wait_for_timeout(2500)
            diag = pg.eval_on_selector("#diag", "el => el.textContent")
            status = pg.eval_on_selector("#status", "el => el.textContent")
            b.close()
        assert not errs, f"page errors: {errs[:2]}"
        assert "fatal" not in diag and "BOOT ERROR" not in status, f"boot failed: {diag} / {status}"
        assert "GL:" in diag, f"no GL diagnostics line: {diag!r}"
        print(f"browser selftest OK — shaders compiled; diag: {diag}")
        return 0
    finally:
        srv.shutdown(); srv.server_close()

def main():
    ap = argparse.ArgumentParser(description="minefield3d GUI launcher (serves the WebGL client)")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--demo", action="store_true", help="open ?demo=1 snapshot mode")
    ap.add_argument("--selftest", action="store_true", help="headless serve-and-verify, then exit")
    ap.add_argument("--browser-selftest", action="store_true",
                    help="compile the real shaders in headless Chromium (exit 2 = env skip)")
    a = ap.parse_args()
    if a.browser_selftest: return browser_selftest()
    return selftest() if a.selftest else serve(a.port, not a.no_browser, a.demo)

if __name__ == "__main__":
    raise SystemExit(main())
