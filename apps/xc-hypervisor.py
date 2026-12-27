#!/usr/bin/env python3
"""xc-hypervisor -- a dark-panel launcher for the AHI app ecosystem.

A hypervisor-level deck that discovers every app under the messages
repository's `apps/` directory, presents them as cards in a carousel,
renders each app's README.md, and executes apps through a customizable
command string. Pure standard library: no install step, scales to 100 apps.

    python3 xc-hypervisor.py --apps-root /path/to/messages/apps
    # then open http://127.0.0.1:8765 (launched automatically)

Design notes
------------
* Discovery is convention-based: any directory under `apps/` that holds a
  README.md or a Python entry point is an app; its parent directory name
  becomes the category. New apps appear without code changes.
* Execution mirrors the platform Status semantics used across the AHI apps:
  exit 0 = Complete, exit 3 = Warning, anything else = Error.
* Every launch has an explicit working directory -- the app's own directory
  by default, or any project directory the user points it at. Apps resolve
  their file arguments against the process cwd (none of them chdir), so that
  choice decides which files are operated upon.
* The server binds to loopback only; commands run with your user privileges,
  exactly as a user in a terminal would.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import threading
import uuid
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

HERE = Path(__file__).resolve().parent
UI_FILE = HERE / "index.html"

# Curated first-run commands for the known ecosystem apps. Every command is
# editable in the UI; unknown apps fall back to "<entry> --help".
DEFAULT_COMMANDS = {
    "xc-copilot": "python3 xc-copilot.py review data/plate_flow_complete.xcs",
    "xc-fieldlab": "python3 xc-fieldlab.py demo data",
    "xc-xfer":     "python3 xc-xfer.py info data/ref.xcg",
    "xc-editor":   "python3 xc-editor-gui.py",
    "xc-meshqa":   "python3 xc-meshqa.py demo",
    "xc-modelqa":  "python3 xc-modelqa.py demo",
    "xc-viz":      "python3 xc-viz.py",
}

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"}


# --------------------------------------------------------------------------
# discovery: the apps directory is the single source of truth
# --------------------------------------------------------------------------

def _read_text(path: Path, limit: int = 200_000) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[:limit]
    except OSError:
        return ""


def _strip_markdown(text: str) -> str:
    """Reduce markdown to plain prose for card taglines."""
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)          # images
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)      # links -> label
    text = re.sub(r"[`*_>]", "", text)                        # emphasis marks
    return " ".join(text.split())


def _parse_readme(readme: str) -> tuple[str, str]:
    """Extract (title, tagline) from an app README."""
    title, tagline = "", ""
    in_code = False
    for line in readme.splitlines():
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code = not in_code
            continue
        if in_code or not stripped:
            continue
        if not title and stripped.startswith("# "):
            title = _strip_markdown(stripped[2:])
            # titles often carry an em-dash subtitle; keep the app name only
            title = re.split(r"\s+(?:—|–|--|-)\s+", title)[0].strip()
            continue
        if title and not stripped.startswith(("#", "|", ">", "!", "<div", "<p")):
            tagline = _strip_markdown(stripped)
            break
    return title, tagline[:240]


def _entry_script(app_dir: Path) -> str | None:
    """Prefer the app's own xc-*.py entry point over helper scripts."""
    scripts = sorted(p.name for p in app_dir.glob("*.py"))
    if not scripts:
        return None
    named = [s for s in scripts
             if s.startswith("xc-") and not s.startswith(("make_", "demo", "test"))]
    return (named or scripts)[0]


def _screenshots(app_dir: Path) -> list[str]:
    """Screenshot previews, if the app ships any (e.g. xc-viz/screenshots)."""
    shots = []
    for sub in ("screenshots", "images", "docs"):
        d = app_dir / sub
        if d.is_dir():
            # keep the subdirectory so /media/<app-id>/<relpath> resolves
            shots += sorted(p.relative_to(app_dir).as_posix()
                            for p in d.iterdir()
                            if p.suffix.lower() in IMAGE_EXTS)
    return shots[:8]


# A leading underscore marks internals -- shared libraries, build scratch -- using
# the same convention the schema itself uses for _system_data and _geometry_data.
# Such directories are never apps, however many .py files they happen to hold.
def _is_internal(name: str) -> bool:
    return name.startswith(".") or name.startswith("_")


def _is_app(d: Path) -> bool:
    return d.is_dir() and not _is_internal(d.name) and (
        (d / "README.md").is_file() or any(d.glob("*.py")))


def discover(apps_root: Path, self_dir: Path | None = None) -> list[dict]:
    """Walk apps/<category>/<app> (and bare apps/<app>) into a manifest.

    The promoted deck lives at apps/xc-hypervisor/, so it would otherwise
    discover itself; self_dir excludes the deck's own directory (launching
    a second instance from inside the deck would collide on the port).
    """
    apps = []
    if not apps_root.is_dir():
        return apps
    for entry in sorted(apps_root.iterdir()):
        if _is_internal(entry.name):
            continue
        if entry.is_file():
            continue
        # two shapes: apps/<app> directly, or apps/<category>/<app>
        groups = [entry] if _is_app(entry) else sorted(
            d for d in entry.iterdir() if _is_app(d))
        category = "root" if _is_app(entry) else entry.name
        for app_dir in groups:
            if self_dir is not None and app_dir.resolve() == self_dir:
                continue  # the hypervisor never lists itself
            readme = _read_text(app_dir / "README.md")
            title, tagline = _parse_readme(readme)
            name = app_dir.name
            apps.append({
                "id": f"{category}/{name}",
                "name": name,
                "title": title or name,
                "tagline": tagline,
                "category": category,
                "path": str(app_dir),
                "entry": _entry_script(app_dir),
                # curated first-run command, else the app's default mode
                "default_command": DEFAULT_COMMANDS.get(
                    name) or (f"python3 {_entry_script(app_dir)}"
                              if _entry_script(app_dir) else ""),
                "screenshots": _screenshots(app_dir),
                "readme": readme,
            })
    return apps


# --------------------------------------------------------------------------
# workspace: the directory a command runs in -- i.e. what it operates upon
# --------------------------------------------------------------------------

# XC-Messages file kinds, per the schema's own extensions (docs Section I)
XC_EXTS = {".xcs": "concept", ".xcg": "spatial",
           ".xco": "vector",  ".xcm": "meta"}
LIST_LIMIT = 400          # entries retained per directory listing


def _list_dir(path: Path, limit: int = LIST_LIMIT) -> dict:
    """Inventory a working directory: what a launch here would operate upon.

    Directories sort first; XC-Messages files carry their schema tag so the
    deck can highlight them. Listings are bounded to keep JSON small."""
    try:
        kids = sorted(path.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
    except OSError as exc:
        return {"entries": [], "truncated": False,
                "error": f"cannot list directory: {exc}"}
    entries, truncated = [], False
    for kid in kids:
        if len(entries) >= limit:
            truncated = True
            break
        try:
            st = kid.stat()
            is_dir = kid.is_dir()
            entries.append({
                "name": kid.name,
                "dir": is_dir,
                "size": 0 if is_dir else st.st_size,   # [bytes]
                "mtime": int(st.st_mtime),             # [s since epoch]
                "schema": XC_EXTS.get(kid.suffix.lower()),
            })
        except OSError:
            continue                                   # vanished mid-listing
    return {"entries": entries, "truncated": truncated}


class Workdirs:
    """Per-app working directory; the app's own directory is the default.

    Overrides are session state held in memory -- nothing is written to disk,
    and restarting the deck restores every app to its own directory."""

    def __init__(self, apps: list[dict]):
        self._home = {a["id"]: Path(a["path"]) for a in apps}
        self._chosen: dict[str, Path] = {}
        self._lock = threading.Lock()

    def get(self, app_id: str) -> Path | None:
        """Effective working directory, or None for an unknown app."""
        with self._lock:
            return self._chosen.get(app_id) or self._home.get(app_id)

    def set(self, app_id: str, raw: str | None) -> tuple[dict, int]:
        """Point an app at a new directory; empty/None restores the default.

        Relative paths resolve against the app's own directory. Returns the
        same (payload, status) pair as describe(), so one code path answers."""
        if app_id not in self._home:
            return {"error": "unknown app"}, 404
        home = self._home[app_id]
        with self._lock:
            if not (raw or "").strip():
                self._chosen.pop(app_id, None)         # back to the app directory
            else:
                target = Path(raw.strip()).expanduser()
                if not target.is_absolute():           # relative: against home
                    target = home / target
                target = target.resolve()
                if not target.is_dir():
                    return {"error": f"not a directory: {target}"}, 400
                self._chosen[app_id] = target
        return self.describe(app_id)

    def describe(self, app_id: str) -> tuple[dict, int]:
        """(payload, status) for the API: cwd + whether it deviates + listing."""
        home = self._home.get(app_id)
        if home is None:
            return {"error": "unknown app"}, 404
        cwd = self.get(app_id)
        assert cwd is not None                         # home exists => cwd does
        payload = {"id": app_id, "cwd": str(cwd),
                   "is_default": cwd == home}
        return {**payload, **_list_dir(cwd)}, 200


# --------------------------------------------------------------------------
# provenance: when the tree on screen last changed -- one truth, shown once
# --------------------------------------------------------------------------

def _git_stamp(apps_root: Path) -> str | None:
    """Committer date of HEAD as ISO-8601, or None outside a git work tree.

    Git is the authority on when an XC-Messages checkout last changed; it also
    survives tarballs that lost their mtimes."""
    try:
        done = subprocess.run(["git", "-C", str(apps_root), "log", "-1",
                               "--format=%cI"],
                              capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() or None if done.returncode == 0 else None


def _last_update(apps_root: Path) -> dict:
    """When this deck's content was last updated.

    Git first; an extracted bundle with no history falls back to the newest mtime
    of the deck's own files. `source` lets the UI say which truth it holds."""
    iso = _git_stamp(apps_root)
    if iso:
        return {"iso": iso, "source": "git"}
    mine = [p for p in (UI_FILE, Path(__file__)) if p.is_file()]
    newest = max((p.stat().st_mtime for p in mine), default=None)  # [s since epoch]
    if newest is None:
        return {"iso": None, "source": "unknown"}
    iso = (datetime.fromtimestamp(newest, tz=timezone.utc)
           .astimezone().isoformat(timespec="seconds"))
    return {"iso": iso, "source": "files"}


# --------------------------------------------------------------------------
# execution: a small process registry with bounded output buffers
# --------------------------------------------------------------------------

class RunRegistry:
    """Tracks launched commands; polls return incremental output snapshots."""

    MAX_BUFFER = 256_000  # bytes of retained output per run

    def __init__(self):
        self._runs: dict[str, dict] = {}
        self._lock = threading.Lock()

    def start(self, app: dict, command: str, cwd: Path | None = None) -> dict:
        """Launch `command` in the given working directory (app dir by default)."""
        run_id = uuid.uuid4().hex[:12]
        cwd = cwd or Path(app["path"])
        try:
            argv = shlex.split(command, posix=(os.name != "nt"))
        except ValueError as exc:
            return {"error": f"cannot parse command: {exc}"}
        if not argv:
            return {"error": "empty command"}
        popen_kwargs = dict(cwd=str(cwd), stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, bufsize=1)
        if os.name == "nt":
            # the shell re-parses the string; argv splitting is POSIX-only
            popen_kwargs["args"] = command
            popen_kwargs["shell"] = True
        else:
            popen_kwargs["args"] = argv
        try:
            proc = subprocess.Popen(**popen_kwargs)
        except OSError as exc:
            return {"error": f"launch failed: {exc}"}

        run = {"proc": proc, "command": command, "cwd": str(cwd), "chunks": [],
               "size": 0, "done": False, "exit_code": None}
        with self._lock:
            self._runs[run_id] = run
        threading.Thread(target=self._pump, args=(run_id, proc),
                         daemon=True).start()
        return {"run_id": run_id, "cwd": str(cwd)}

    def _pump(self, run_id: str, proc: subprocess.Popen) -> None:
        run = self._runs[run_id]
        try:
            for line in proc.stdout:  # type: ignore[union-attr]
                with self._lock:
                    if run["size"] < self.MAX_BUFFER:
                        run["chunks"].append(line)
                        run["size"] += len(line)
        finally:
            code = proc.wait()
            with self._lock:
                run["done"], run["exit_code"] = True, code

    def snapshot(self, run_id: str) -> dict | None:
        with self._lock:
            run = self._runs.get(run_id)
            if run is None:
                return None
            return {"done": run["done"], "exit_code": run["exit_code"],
                    "command": run["command"], "cwd": run["cwd"],
                    "output": "".join(run["chunks"])}

    def stop(self, run_id: str) -> bool:
        with self._lock:
            run = self._runs.get(run_id)
        if run is None or run["done"]:
            return False
        run["proc"].terminate()
        return True


# --------------------------------------------------------------------------
# HTTP surface: one JSON API + the single-panel UI
# --------------------------------------------------------------------------

def make_handler(apps: list[dict], runs: RunRegistry, workdirs: Workdirs,
                 updated: dict, apps_root: Path):
    """Build the request handler; `updated` is the deck's provenance stamp."""
    by_id = {a["id"]: a for a in apps}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # keep the console clean
            pass

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code: int = 200) -> None:
            self._send(code, json.dumps(obj).encode(), "application/json")

        def do_GET(self):
            route = urlparse(self.path).path
            if route == "/api/apps":
                return self._json(apps)
            if route == "/api/status":
                # deck-level facts for the footer: provenance and scope
                return self._json({"updated": updated, "apps": len(apps), "root": str(apps_root)})
            if route == "/api/cwd":
                # app ids carry slashes, so they travel as a query parameter
                asked = parse_qs(urlparse(self.path).query).get("id", [""])[0]
                payload, code = workdirs.describe(asked)
                return self._json(payload, code)
            if route.startswith("/api/run/"):
                snap = runs.snapshot(route.rsplit("/", 1)[-1])
                return self._json(snap or {"error": "unknown run"},
                                  200 if snap else 404)
            if route.startswith("/media/"):
                return self._media(unquote(route[len("/media/"):]))
            if route in ("/", "/index.html"):
                return self._send(200, UI_FILE.read_bytes(), "text/html; charset=utf-8")
            self._send(404, b"not found", "text/plain")

        def do_POST(self):
            route = urlparse(self.path).path
            if route not in ("/api/run", "/api/cwd"):
                return self._send(404, b"not found", "text/plain")
            length = int(self.headers.get("Content-Length", 0))
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
            except json.JSONDecodeError:
                return self._json({"error": "bad json"}, 400)
            if route == "/api/cwd":
                # an empty path restores the app's own directory
                payload, code = workdirs.set(body.get("id", ""), body.get("path"))
                return self._json(payload, code)
            app = by_id.get(body.get("id", ""))
            if app is None:
                return self._json({"error": "unknown app"}, 404)
            # the working directory decides which files this launch operates on
            command = (body.get("command") or app["default_command"]).strip()
            result = runs.start(app, command, workdirs.get(app["id"]))
            self._json(result, 200 if "run_id" in result else 400)

        def do_DELETE(self):
            route = urlparse(self.path).path
            if route.startswith("/api/run/"):
                stopped = runs.stop(route.rsplit("/", 1)[-1])
                return self._json({"stopped": stopped})
            self._send(404, b"not found", "text/plain")

        def _media(self, rel: str) -> None:
            """Serve images from within the apps tree, traversal-safe.

            App ids carry a category slash ("visualization/xc-viz"), so the
            id is matched as a longest prefix of the requested path."""
            rel = unquote(rel).strip("/")
            app_id = next((k for k in sorted(by_id, key=len, reverse=True)
                           if rel == k or rel.startswith(k + "/")), None)
            app = by_id.get(app_id) if app_id else None
            if app is None:
                return self._send(404, b"not found", "text/plain")
            target = (Path(app["path"]) / rel[len(app_id):].lstrip("/")).resolve()
            try:
                target.relative_to(Path(app["path"]).resolve())
            except ValueError:
                return self._send(403, b"forbidden", "text/plain")
            if not target.is_file():
                return self._send(404, b"not found", "text/plain")
            ctype = {"png": "image/png", "jpg": "image/jpeg",
                     "jpeg": "image/jpeg", "gif": "image/gif",
                     "webp": "image/webp", "svg": "image/svg+xml"
                     }.get(target.suffix.lstrip("."), "application/octet-stream")
            self._send(200, target.read_bytes(), ctype)

    return Handler


def _default_apps_root() -> Path:
    """Resolution order: $XC_APPS_ROOT, then the deck's position, else ./apps.

    The deck is promoted into apps/ in either of two shapes -- a bare file at
    apps/xc-hypervisor.py (HERE *is* the apps root) or its own directory at
    apps/<deck>/ (the parent is). Both are recognised; anything else falls back
    to ./apps relative to the cwd, as documented.

    Self-exclusion is a separate concern and lives in discover(self_dir=HERE):
    this function only decides which tree to scan."""
    env = os.environ.get("XC_APPS_ROOT")
    if env:
        return Path(env).expanduser().resolve()
    if HERE.name == "apps":            # promoted flat: <repo>/apps/xc-hypervisor.py
        return HERE
    if HERE.parent.name == "apps":     # promoted dir:  <repo>/apps/<deck>/
        return HERE.parent
    return Path.cwd() / "apps"         # deck copied elsewhere: documented fallback


def main() -> int:
    parser = argparse.ArgumentParser(description="AHI hyperspace app deck")
    parser.add_argument("--apps-root", default=None,
                        help="path to the messages repository apps/ directory "
                             "(default: $XC_APPS_ROOT, else derived from the "
                             "deck's position when promoted under apps/)")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    apps_root = (Path(args.apps_root).expanduser().resolve()
                 if args.apps_root else _default_apps_root())
    if not UI_FILE.is_file():
        print(f"error: {UI_FILE} not found next to xc-hypervisor.py", file=sys.stderr)
        return 1

    apps = discover(apps_root, self_dir=HERE)
    if not apps:
        print(f"warning: no apps discovered under {apps_root}", file=sys.stderr)
    runs = RunRegistry()
    workdirs = Workdirs(apps)
    updated = _last_update(apps_root)      # resolved once; it cannot drift mid-session
    try:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(apps, runs, workdirs, updated, apps_root))
    except OSError as exc:
        print(f"error: cannot bind 127.0.0.1:{args.port} ({exc}); "
              f"is another deck already running?", file=sys.stderr)
        return 1
    url = f"http://127.0.0.1:{args.port}"
    stamp = (updated["iso"] or "unknown").replace("T", " ")[:16]
    print(f"xc-hypervisor: {len(apps)} app(s) from {apps_root}"
          f"  [updated {stamp} via {updated['source']}]")
    for a in apps:
        print(f"  [{a['category']}] {a['title']}")
    print(f"deck: {url}  (ctrl-c to stop)")
    if not args.no_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
