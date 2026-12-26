#!/usr/bin/env python3
"""
editor_server -- the HTTP surface of xc-editor-gui.

Pure standard library (like xc-hypervisor): a loopback-only JSON API over the
schema-aware document model in editor_core, plus static serving of the web/
front-end. One controller == one open document session; every mutation runs
under a lock and answers with a fresh state snapshot, so browser tabs can
never observe a half-applied edit.

Wire protocol:
  GET  /api/state                  -> {ok, state, editor} full UI snapshot
  POST /api/command {op, ...args}  -> {ok, ...op-specific, state, editor}
Business failures (bad value, missing file, unparseable document) are
expected user-correctable outcomes: they answer HTTP 200 with ok=false and a
code the front-end maps to a dialog. Only malformed requests get 4xx.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

from editor_core import (
    NUMERIC_TYPES,
    REPEATED_UI_LIMIT,
    MessageDocument,
    MessageParseError,
    bytes_info,
    build_type_registry,
    default_scalar_value,
    field_kind,
    field_type_text,
    guess_format,
    inspect_file_reference,
    is_file_like_field,
    message_is_set,
    message_preview,
    preview_field,
    scan_file_dependencies,
    short_repr,
)

WEB_DIR = Path(__file__).resolve().parent / "web"

STATIC_TYPES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}


def _bulk_summary(fld, values) -> str:
    """
    Text block for repeated scalars above REPEATED_UI_LIMIT: identity plus a
    bounded numeric sample (min/max over at most 100k values).
    """
    lines = [
        f"Large repeated field: {fld.name}",
        f"length: {len(values)}",
        f"type: {field_type_text(fld)}",
    ]

    if len(values) > 0:
        lines.append(f"first: {short_repr(values[0])}")
        lines.append(f"last: {short_repr(values[-1])}")

        if fld.type in NUMERIC_TYPES:
            sample = values[: min(len(values), 100_000)]
            try:
                lines.append(f"min(sample): {min(sample)}")
                lines.append(f"max(sample): {max(sample)}")
            except Exception:
                pass

    return "\n".join(lines)


class EditorController:
    """
    The editing session: one document, the currently selected field, and the
    command dispatch table. This is the Tkinter widget class's old job --
    minus widgets.
    """

    def __init__(self, doc: MessageDocument, registry: Optional[dict] = None):
        self.doc = doc
        self.registry = registry if registry is not None else build_type_registry()
        self.selected_field: Optional[str] = None
        self.shutdown_hook = None          # set by the entry point, if wanted
        self._lock = threading.RLock()

        self._ops = {
            "new": self._op_new,
            "open": self._op_open,
            "save": self._op_save,
            "suggest_save": self._op_suggest_save,
            "descend": self._op_descend,
            "jump": self._op_jump,
            "select": self._op_select,
            "set_field": self._op_set_field,
            "clear_field": self._op_clear_field,
            "bytes_load": self._op_bytes_load,
            "bytes_save": self._op_bytes_save,
            "repeated_add": self._op_repeated_add,
            "repeated_remove": self._op_repeated_remove,
            "repeated_move": self._op_repeated_move,
            "repeated_set": self._op_repeated_set,
            "repeated_clear": self._op_repeated_clear,
            "repeated_import": self._op_repeated_import,
            "repeated_export": self._op_repeated_export,
            "inspect_reference": self._op_inspect_reference,
            "open_reference": self._op_open_reference,
            "scan": self._op_scan,
            "list_dir": self._op_list_dir,
            "shutdown": self._op_shutdown,
        }

    # -- public entry points ---------------------------------------------------

    def state_public(self) -> dict:
        """Snapshot for GET /api/state (and the tail of every command)."""
        with self._lock:
            return {"ok": True, "state": self._snapshot(), "editor": self._editor_payload()}

    def command(self, op: str, params: dict) -> dict:
        """
        Run one named operation and answer with a fresh snapshot. Exceptions
        from the model layer become coded error envelopes; the document is
        left consistent because every mutation validates before it touches.
        """
        handler = self._ops.get(op)
        if handler is None:
            return {"ok": False, "code": "unknown_op", "error": f"Unknown command {op!r}"}

        try:
            with self._lock:
                extra = handler(params) or {}
                return {"ok": True, **extra,
                        "state": self._snapshot(),
                        "editor": self._editor_payload()}
        except MessageParseError as exc:
            return {"ok": False, "code": "parse_failed",
                    "error": str(exc), "attempted": exc.attempted}
        except FileNotFoundError as exc:
            return {"ok": False, "code": "not_found", "error": str(exc)}
        except IndexError as exc:
            return {"ok": False, "code": "index_out_of_range", "error": str(exc)}
        except (ValueError, TypeError) as exc:
            return {"ok": False, "code": "bad_value", "error": str(exc)}
        except OSError as exc:
            return {"ok": False, "code": "io_error", "error": str(exc)}
        except Exception as exc:                      # last resort, never silent
            return {"ok": False, "code": "error", "error": f"{type(exc).__name__}: {exc}"}

    # -- snapshot builders -------------------------------------------------------

    def _snapshot(self) -> dict:
        doc = self.doc
        msg = doc.current_message()
        full_name = msg.DESCRIPTOR.full_name

        fields = []
        for fld in msg.DESCRIPTOR.fields:
            fields.append({
                "name": fld.name,
                "kind": field_kind(fld),
                "type_text": field_type_text(fld),
                "preview": preview_field(msg, fld),
                "file_like": is_file_like_field(fld, full_name),
            })

        return {
            "registry": list(self.registry),
            "doc": {
                "path": str(doc.load_path) if doc.load_path else None,
                "format": doc.input_format,
                "dirty": doc.dirty,
                "root_type": doc.root_type_name,
                "base_dir": str(doc.base_dir),
            },
            "breadcrumb": doc.breadcrumb_labels(),
            "message": {
                "type_full": full_name,
                "type_name": msg.DESCRIPTOR.name,
                "fields": fields,
            },
        }

    def _editor_payload(self) -> Optional[dict]:
        """
        Everything the editor panel needs for the selected field, computed
        server-side so no protobuf knowledge leaks into the browser. None
        when the selection no longer exists on the current message.
        """
        name = self.selected_field
        if not name:
            return None

        doc = self.doc
        try:
            fld = doc.field_of(name)
        except ValueError:
            self.selected_field = None
            return None

        msg = doc.current_message()
        full_name = msg.DESCRIPTOR.full_name
        kind = field_kind(fld)

        payload = {
            "field": name,
            "kind": kind,
            "type_text": field_type_text(fld),
            "file_like": is_file_like_field(fld, full_name),
        }

        if kind == "message":
            sub = getattr(msg, name)
            payload["populated"] = message_is_set(msg, fld)
            payload["fields_set"] = len(sub.ListFields())

        elif kind == "bool":
            payload["value"] = "true" if bool(getattr(msg, name)) else "false"

        elif kind == "bytes":
            payload["bytes_text"] = bytes_info(bytes(getattr(msg, name) or b""))

        elif kind in ("string", "scalar"):
            raw = getattr(msg, name)
            text = "" if raw is None else str(raw)
            payload["value"] = text
            # What Clear applies: the type default for scalars, empty for strings.
            payload["clear_value"] = "" if kind == "string" else str(default_scalar_value(fld))
            if kind == "string" and payload["file_like"]:
                payload["file_info"] = inspect_file_reference(
                    text, name, full_name, doc.base_dir
                )

        elif kind == "repeated_message":
            values = getattr(msg, name)
            payload["count"] = len(values)
            payload["items"] = [message_preview(v) for v in values]

        else:  # repeated_scalar
            values = getattr(msg, name)
            count = len(values)
            large = count > REPEATED_UI_LIMIT
            payload["count"] = count
            payload["large"] = large
            if large:
                payload["summary"] = _bulk_summary(fld, values)
            else:
                payload["values_preview"] = [str(v) for v in values]

        return payload

    # -- parameter helpers ---------------------------------------------------------

    @staticmethod
    def _req(params: dict, key: str):
        if key not in params or params[key] is None:
            raise ValueError(f"Missing required parameter {key!r}")
        return params[key]

    @staticmethod
    def _path_param(params: dict, key: str = "path") -> Path:
        raw = str(EditorController._req(params, key)).strip()
        if not raw:
            raise ValueError(f"Empty {key!r}")
        return Path(raw).expanduser()

    # -- file operations ---------------------------------------------------------------

    def _op_new(self, params: dict) -> dict:
        type_name = str(params.get("type") or self.doc.root_type_name)
        if type_name not in self.registry:
            raise ValueError(f"Unknown message type {type_name!r}")
        self.doc.new(self.registry[type_name])
        self.selected_field = None
        return {}

    def _op_open(self, params: dict) -> dict:
        path = self._path_param(params)
        type_name = params.get("type")
        if type_name is not None and str(type_name) not in self.registry:
            raise ValueError(f"Unknown message type {str(type_name)!r}")
        self.doc.open(path, type_name=str(type_name) if type_name else None,
                      registry=self.registry)
        self.selected_field = None
        return {}

    def _op_save(self, params: dict) -> dict:
        doc = self.doc
        raw_path = params.get("path")

        if raw_path is None or not str(raw_path).strip():
            # Plain Save reuses the loaded file; a never-saved document must ask.
            if doc.load_path is None:
                name, fmt = doc.suggest_save_path()
                return {"ok": False, "code": "need_path",
                        "error": "No file loaded -- choose a save location.",
                        "suggestion": {"name": name, "format": fmt}}
            saved = doc.save(doc.load_path, doc.input_format)
            return {"saved": str(saved), "format": doc.input_format}

        path = self._path_param(params)
        fmt = params.get("format") or guess_format(path)
        if fmt not in ("binary", "json"):
            raise ValueError(f"Unknown format {fmt!r}")
        saved = doc.save(path, fmt)
        return {"saved": str(saved), "format": fmt}

    def _op_suggest_save(self, params: dict) -> dict:
        name, fmt = self.doc.suggest_save_path()
        return {"suggestion": {"name": name, "format": fmt}}

    # -- navigation ------------------------------------------------------------------------

    def _op_descend(self, params: dict) -> dict:
        name = str(self._req(params, "name"))
        index = params.get("index")
        self.doc.descend(name, int(index) if index is not None else None)
        self.selected_field = None
        return {}

    def _op_jump(self, params: dict) -> dict:
        self.doc.jump_to(int(params.get("level", 0)))
        self.selected_field = None
        return {}

    def _op_select(self, params: dict) -> dict:
        name = str(self._req(params, "name"))
        self.doc.field_of(name)               # validates against current message
        self.selected_field = name
        return {}

    # -- single-field mutations ---------------------------------------------------------------

    def _op_set_field(self, params: dict) -> dict:
        name = str(self._req(params, "name"))
        if "value" not in params:
            raise ValueError("Missing required parameter 'value'")
        self.doc.set_field(name, params["value"])
        return {}

    def _op_clear_field(self, params: dict) -> dict:
        name = str(self._req(params, "name"))
        self.doc.clear_field(name)
        return {}

    def _op_bytes_load(self, params: dict) -> dict:
        name = str(self._req(params, "name"))
        path = self._path_param(params)
        self.doc.load_bytes_from_file(name, path)
        return {"loaded": str(path)}

    def _op_bytes_save(self, params: dict) -> dict:
        name = str(self._req(params, "name"))
        path = self._path_param(params)
        self.doc.save_bytes_to_file(name, path)
        return {"saved": str(path)}

    # -- repeated-field mutations -----------------------------------------------------------------

    def _op_repeated_add(self, params: dict) -> dict:
        name = str(self._req(params, "name"))
        count = self.doc.repeated_add(name, params.get("value"))
        return {"count": count}

    def _op_repeated_remove(self, params: dict) -> dict:
        name = str(self._req(params, "name"))
        index = int(self._req(params, "index"))
        self.doc.repeated_remove(name, index)
        return {}

    def _op_repeated_move(self, params: dict) -> dict:
        name = str(self._req(params, "name"))
        index = int(self._req(params, "index"))
        delta = int(self._req(params, "delta"))
        self.doc.repeated_move(name, index, delta)
        return {}

    def _op_repeated_set(self, params: dict) -> dict:
        name = str(self._req(params, "name"))
        index = int(self._req(params, "index"))
        if "value" not in params:
            raise ValueError("Missing required parameter 'value'")
        self.doc.repeated_set(name, index, params["value"])
        return {}

    def _op_repeated_clear(self, params: dict) -> dict:
        name = str(self._req(params, "name"))
        self.doc.repeated_clear(name)
        return {}

    def _op_repeated_import(self, params: dict) -> dict:
        name = str(self._req(params, "name"))
        path = self._path_param(params)
        count = self.doc.repeated_import(name, path)
        return {"imported": count}

    def _op_repeated_export(self, params: dict) -> dict:
        name = str(self._req(params, "name"))
        path = self._path_param(params)
        count = self.doc.repeated_export(name, path)
        return {"exported": count}

    # -- file references and audit ------------------------------------------------------------------

    def _op_inspect_reference(self, params: dict) -> dict:
        name = str(self._req(params, "name"))
        index = params.get("index")
        value = self.doc.reference_value(name, int(index) if index is not None else None)
        full_name = self.doc.current_message().DESCRIPTOR.full_name
        info = inspect_file_reference(value, name, full_name, self.doc.base_dir)
        return {"info": info}

    def _op_open_reference(self, params: dict) -> dict:
        name = str(self._req(params, "name"))
        index = params.get("index")
        path, _info = self.doc.open_reference(
            name, int(index) if index is not None else None, registry=self.registry
        )
        # The document itself was replaced; the old selection no longer applies.
        self.selected_field = None
        return {"opened": str(path)}

    def _op_scan(self, params: dict) -> dict:
        sections = scan_file_dependencies(self.doc)
        return {"sections": [
            {"title": s.title,
             "lines": [{"text": l.text, "tag": l.tag} for l in s.lines]}
            for s in sections
        ]}

    def _op_list_dir(self, params: dict) -> dict:
        """
        Directory listing for the in-app path picker. Empty path means "start
        somewhere sensible": the document base directory, else the cwd.
        Dotfiles are listed -- hidden twins are provenance snapshots.
        """
        raw = str(params.get("path") or "").strip()
        if not raw:
            directory = self.doc.base_dir
        else:
            directory = Path(raw).expanduser()
            if not directory.is_absolute():
                directory = self.doc.base_dir / directory

        if not directory.exists():
            raise FileNotFoundError(f"Directory does not exist:\n{directory}")
        if not directory.is_dir():
            raise ValueError(f"Not a directory:\n{directory}")

        entries = []
        for child in sorted(directory.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
            entries.append({"name": child.name, "is_dir": child.is_dir()})

        resolved = directory.resolve()
        parent = str(resolved.parent) if resolved != resolved.parent else None
        return {"dir": {"path": str(resolved), "parent": parent}, "entries": entries}

    def _op_shutdown(self, params: dict) -> dict:
        if self.shutdown_hook is None:
            raise ValueError("No shutdown hook registered")
        # Shut down from a helper thread: calling it inline would deadlock the
        # request handler that serve_forever() is waiting on.
        threading.Thread(target=self.shutdown_hook, daemon=True).start()
        return {"stopping": True}


# -----------------------------------------------------------------------------
# HTTP surface.
# -----------------------------------------------------------------------------

def make_handler(controller: EditorController):
    """Build the request handler bound to one controller session."""

    class EditorRequestHandler(BaseHTTPRequestHandler):
        server_version = "xc-editor-gui"

        # -- response helpers -------------------------------------------------

        def _send(self, status: int, body: bytes, content_type: str):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _send_json(self, obj: dict, status: int = 200):
            self._send(status, json.dumps(obj).encode("utf-8"), "application/json")

        def _read_body(self) -> dict:
            try:
                length = int(self.headers.get("Content-Length", 0))
            except ValueError:
                length = 0
            if length <= 0:
                raise ValueError("empty request body")
            try:
                obj = json.loads(self.rfile.read(length).decode("utf-8"))
            except Exception as exc:
                raise ValueError(f"invalid JSON body: {exc}") from exc
            if not isinstance(obj, dict):
                raise ValueError("request body must be a JSON object")
            return obj

        # -- routes ---------------------------------------------------------------

        def do_GET(self):
            route = urlparse(self.path).path

            if route == "/api/state":
                self._send_json(controller.state_public())
                return

            static = STATIC_TYPES.get(route)
            if static is not None:
                filename, content_type = static
                path = WEB_DIR / filename          # fixed whitelist: no traversal
                if path.is_file():
                    self._send(200, path.read_bytes(), content_type)
                else:
                    self._send_json({"ok": False, "code": "not_found",
                                     "error": f"missing static file {filename}"}, 404)
                return

            self._send_json({"ok": False, "code": "not_found",
                             "error": f"no route {route}"}, 404)

        def do_POST(self):
            if urlparse(self.path).path != "/api/command":
                self._send_json({"ok": False, "code": "not_found",
                                 "error": "POST only /api/command"}, 404)
                return

            try:
                params = self._read_body()
            except ValueError as exc:
                self._send_json({"ok": False, "code": "bad_request", "error": str(exc)}, 400)
                return

            op = params.get("op")
            if not isinstance(op, str):
                self._send_json({"ok": False, "code": "bad_request",
                                 "error": "missing string 'op'"}, 400)
                return

            result = controller.command(op, {k: v for k, v in params.items() if k != "op"})
            status = 400 if not result.get("ok") and result.get("code") == "unknown_op" else 200
            self._send_json(result, status)

        def do_HEAD(self):
            self.do_GET()

    return EditorRequestHandler


def serve(controller: EditorController, host: str = "127.0.0.1", port: int = 0) -> ThreadingHTTPServer:
    """
    Start listening (port 0 picks a free ephemeral port). The caller owns the
    returned server: serve_forever() until shutdown, then server_close().
    """
    httpd = ThreadingHTTPServer((host, port), make_handler(controller))
    return httpd
