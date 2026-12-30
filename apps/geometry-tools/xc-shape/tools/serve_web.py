#!/usr/bin/env python3
"""Serve web/ with Cache-Control: no-store.

Plain `python3 -m http.server` lets browsers heuristically cache ES modules,
so a fixed renderer.js can keep serving the old build. This server disables
caching entirely -- always use it when testing xc-shape locally.
Usage: python3 tools/serve_web.py [port]   (default 8000)
"""
import functools, http.server, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "web"

class NoStoreHandler(http.server.SimpleHTTPRequestHandler):
    def send_head(self):
        # Drop conditional-request headers so clients always get a fresh 200
        # (SimpleHTTPRequestHandler would otherwise answer 304 from cache).
        # self.headers is an email.message.Message: delete, don't pop.
        for name in ("If-Modified-Since", "If-None-Match"):
            if name in self.headers:
                del self.headers[name]
        return super().send_head()

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

def main() -> int:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    handler = functools.partial(NoStoreHandler, directory=str(ROOT))
    with http.server.ThreadingHTTPServer(("127.0.0.1", port), handler) as srv:
        print(f"xc-shape web app: http://127.0.0.1:{port}/  (no-store caching)")
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0

if __name__ == "__main__":
    sys.exit(main())
