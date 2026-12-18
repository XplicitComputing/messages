"""
xcviz.server -- stdlib HTTP surface for the xc-viz web frontend.

One loopback server, two duties (the same split as xc-hypervisor):
  * static: serve web/ (index.html, css, ES modules) with traversal-safe paths;
  * API:    JSON descriptors and binary typed-array blobs built by xcviz.api
            from opened XC-Messages sessions.

The browser is a pure renderer: every schema decode, statistic and SI
conversion happens here in Python, so the frontend holds no duplicated
conventions (shaders, style bits and theme tokens are served from their
Python homes via /api/env).

Security note (as with the deck): binds 127.0.0.1 by default; /api/open reads
files from the server's filesystem with your user privileges -- point it at a
trusted checkout only.
"""

from __future__ import annotations

import json
import mimetypes
import os
import re
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .api import (ApiError, SessionRegistry, cells_blob, demos_payload, env_payload,
                  frame_bytes, geometry_bytes, display_surface, parse_component,
                  series_payload, stats_payload, summary_payload)

HERE = os.path.dirname(os.path.abspath(__file__))
APP_ROOT = os.path.dirname(HERE)
WEB_DIR = os.path.join(APP_ROOT, "web")

_SESSION_RE = re.compile(r"^/api/session/([0-9a-f]{12})(/.*)?$")


def make_handler(registry: SessionRegistry):
    """Build the request handler class bound to a registry (hypervisor style)."""

    env = env_payload()          # static per process: shaders, bits, tokens

    class Handler(BaseHTTPRequestHandler):
        server_version = "xc-viz"
        protocol_version = "HTTP/1.1"     # keep-alive: the UI makes many small calls

        # -- response helpers -------------------------------------------------- #

        def _send(self, code: int, body: bytes, ctype: str, extra=None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, code: int, obj):
            self._send(code, json.dumps(obj).encode(), "application/json")

        def _error(self, code: int, message: str):
            self._json(code, {"error": message})

        def _static(self, relpath: str) -> None:
            """Serve a file under web/, refusing any path that escapes it."""
            root = os.path.realpath(WEB_DIR)
            full = os.path.realpath(os.path.join(root, relpath.lstrip("/")))
            if not (full == root or full.startswith(root + os.sep)):
                self._error(403, "path outside the web directory")
                return
            if os.path.isdir(full):
                full = os.path.join(full, "index.html")
            if not os.path.isfile(full):
                self._error(404, f"no such file: {relpath}")
                return
            ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype in ("application/javascript",):
                ctype += "; charset=utf-8"
            with open(full, "rb") as fin:
                self._send(200, fin.read(), ctype)

        # -- routing ------------------------------------------------------------- #

        def do_GET(self):
            url = urllib.parse.urlparse(self.path)
            path, query = url.path, urllib.parse.parse_qs(url.query)
            try:
                if path == "/" or path == "/index.html":
                    self._static("index.html")
                elif path.startswith("/api/"):
                    self._api_get(path, query)
                else:
                    self._static(path.lstrip("/"))
            except ApiError as exc:
                self._error(400, str(exc))
            except (BrokenPipeError, ConnectionResetError):
                pass        # a reload mid-flight; nothing to answer

        def do_POST(self):
            url = urllib.parse.urlparse(self.path)
            try:
                if url.path == "/api/open":
                    length = int(self.headers.get("Content-Length") or 0)
                    body = json.loads(self.rfile.read(length) or b"{}")
                    self._open_session(body)
                else:
                    self._error(404, f"no such route: {url.path}")
            except ApiError as exc:
                self._error(400, str(exc))
            except json.JSONDecodeError:
                self._error(400, "malformed JSON body")
            except (BrokenPipeError, ConnectionResetError):
                pass

        def _open_session(self, body: dict) -> None:
            system_path = body.get("system") or None
            geometry_path = body.get("geometry") or None
            if bool(system_path) == bool(geometry_path):
                raise ApiError("provide exactly one of 'system' (.xcs) or "
                               "'geometry' (.xcg)")
            sid, session = registry.open(system_path=system_path,
                                         geometry_path=geometry_path)
            self._json(200, registry.cached_summary(sid, session))

        def _api_get(self, path: str, query: dict) -> None:
            if path == "/api/env":
                self._json(200, env)
            elif path == "/api/demos":
                self._json(200, demos_payload(os.path.join(APP_ROOT, "data")))
            else:
                m = _SESSION_RE.match(path)
                if not m:
                    self._error(404, f"no such route: {path}")
                    return
                sid, sub = m.group(1), m.group(2) or ""
                try:
                    session = registry.get(sid)
                except ApiError:
                    self._error(404, f"no such session: {sid}")
                    return

                def want(name):     # single-use query parameter helper
                    vals = query.get(name)
                    return vals[0] if vals else None

                if sub == "":
                    self._json(200, registry.cached_summary(sid, session))
                elif sub == "/geometry.bin":
                    surf = display_surface(session.mesh)
                    self._send(200, geometry_bytes(surf), "application/octet-stream")
                elif sub == "/cells.bin":
                    conn, centroids = cells_blob(session.mesh)
                    if conn is None:
                        raise ApiError("session mesh carries no TET4 cells")
                    blob = conn.tobytes() + centroids.tobytes()
                    self._send(200, blob, "application/octet-stream")
                elif sub == "/frame":
                    field, it = want("field"), want("iteration")
                    if not field or it is None:
                        raise ApiError("frame needs 'field' and 'iteration'")
                    frame = session.frame(field, int(it))
                    if frame is None:
                        raise ApiError(f"no frame for {field!r} at iteration {it}")
                    self._send(200, frame_bytes(frame), "application/octet-stream")
                elif sub == "/stats":
                    field, it = want("field"), want("iteration")
                    if not field or it is None:
                        raise ApiError("stats needs 'field' and 'iteration'")
                    self._json(200, stats_payload(session, field, int(it),
                                                  parse_component(want("component"))))
                elif sub == "/ranges":
                    field = want("field")
                    if not field:
                        raise ApiError("ranges needs 'field'")
                    lo, hi = registry.global_range_cached(
                        sid, session, field, parse_component(want("component")))
                    self._json(200, {"lo": lo, "hi": hi})
                elif sub == "/series":
                    field = want("field")
                    if not field:
                        raise ApiError("series needs 'field'")
                    self._json(200, series_payload(session, field,
                                                   parse_component(want("component"))))
                else:
                    self._error(404, f"no such route: {path}")

        def log_message(self, fmt, *args):     # quiet by default; -v opts in
            if os.environ.get("XC_VIZ_VERBOSE"):
                super().log_message(fmt, *args)

    return Handler


def serve(host: str = "127.0.0.1", port: int = 8790,
          registry: SessionRegistry | None = None) -> ThreadingHTTPServer:
    """Bind the xc-viz server; returns it unstarted (caller runs/serves)."""
    registry = registry or SessionRegistry()
    httpd = ThreadingHTTPServer((host, port), make_handler(registry))
    httpd.xc_registry = registry          # exposed for CLI pre-open + tests
    return httpd
