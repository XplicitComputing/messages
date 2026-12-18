"""
xcseq.server -- loopback HTTP view of an instruction graph.

Two decisions shape this module, both inherited from the deck's own front end:

  * **loopback only.** `ThreadingHTTPServer` binds 127.0.0.1 and nothing else, matching
    xc-hypervisor.py: a viewer for solver definitions should not be reachable from the network.
  * **the file is fixed at launch.** The API takes no path parameter, so there is no traversal surface to
    validate -- the server can only ever show what you pointed it at. That is deliberately less flexible
    than accepting `?file=`, and strictly safer.

The browser draws nothing of its own: `/view.svg` returns output from the same renderer that produces
headless screenshots, with data-* attributes for hit-testing. Geometry exists in exactly one place.
"""
from __future__ import annotations

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

WEB_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")


def graph_payload(system_path: str) -> dict:
    """Everything the panel needs about one system, in a single round trip.

    Findings are grouped by node path so a click resolves from memory -- no second request per node,
    and no chance of the picture and the inspector disagreeing. `compatible` answers the question an
    engineer actually asks while wiring: which *other* instructions touch this property key, so a port
    can be connected to something real rather than invented.
    """
    import collections

    from . import build_graph, load_system, run_gates
    from .dims import key_units
    from .ports import candidate_pairs
    from .project import external_keys

    system = load_system(system_path)
    graph = build_graph(system)
    findings = run_gates(graph, system)

    # property-key partners: pk -> {"produced_by": [...], "consumed_by": [...]}
    partners: dict[str, dict] = {}
    external = external_keys(system)
    for pk, producer, consumer in candidate_pairs(graph, external):
        entry = partners.setdefault(pk, {"produced_by": [], "consumed_by": []})
        if producer.ident.path not in entry["produced_by"]:
            entry["produced_by"].append(producer.ident.path)
        if consumer.ident.path not in entry["consumed_by"]:
            entry["consumed_by"].append(consumer.ident.path)

    units = {pk: sorted({e.units for e in ev if e.units}) for pk, ev in key_units(graph).items()}

    nodes: dict[str, dict] = {}
    for n in graph.commands():
        fn = n.command.function
        cmd = n.command
        ports = {"inputs": list(fn.inputs), "outputs": list(fn.outputs),
                 "constants": list(fn.constants), "to_be_defined": list(fn.to_be_defined)}
        nodes[n.ident.path] = {
            "algorithm": fn.name,
            "depth": n.depth,
            "parent": n.parent or "",
            "children": len(graph.descendants(n.ident.path)),
            **ports,
            # for each port, the units and who else touches that key -- what makes a connection checkable
            "port_detail": {
                side: [{"pk": pk, "units": ", ".join(units.get(pk, [])) or "",
                        "partners": partners.get(pk, {})} for pk in pks]
                for side, pks in ports.items()
            },
            "argument_types": list(fn.argument_types),
            "optional_types": list(fn.optional_types),
            "region": (f"{cmd.region_type}:{cmd.region_id}"
                       if (cmd.region_type or cmd.region_id) else ""),
            "exec_count": int(cmd.exec_count),
            "simd_size": int(cmd.simd_size),
            "cpu_capable": bool(fn.cpu_capable),
            "gpu_capable": bool(fn.gpu_capable),
        }

    by_path: dict[str, list] = {}
    for f in findings:
        if f.path:
            by_path.setdefault(f.path, []).append(
                {"code": f.code, "sev": f.sev, "message": f.message})

    algos = collections.Counter(n["algorithm"] for n in nodes.values() if n["algorithm"])
    depths = collections.Counter(n["depth"] for n in nodes.values())
    by_code: dict[str, int] = {}
    for f in findings:
        by_code[f.code] = by_code.get(f.code, 0) + 1

    return {
        "file": os.path.basename(system_path),
        "census": {
            "commands": len(graph.commands()),
            "control_edges": sum(1 for e in graph.edges if e.kind == "control"),
            "dataflow_edges": sum(1 for e in graph.edges if e.kind == "dataflow"),
        },
        # shown when nothing is selected: the whole-sequence picture and its options
        "overview": {
            "scripts": len(system.script),
            "models": [m.name for m in system.models],
            "depth_histogram": {str(k): v for k, v in sorted(depths.items())},
            "max_depth": max(depths) if depths else 0,
            "distinct_algorithms": len(algos),
            "top_algorithms": [[a, c] for a, c in algos.most_common(8)],
            "findings_by_code": dict(sorted(by_code.items())),
            "referenced_files": list(system.referenced_files),
        },
        "findings_total": {s: sum(1 for f in findings if f.sev == s) for s in ("E", "W", "I")},
        "nodes": nodes,
        "partners": partners,
        "findings_by_path": by_path,
        "unscoped_findings": [{"code": f.code, "sev": f.sev, "message": f.message}
                              for f in findings if not f.path],
    }


# --------------------------------------------------------------------------- #
#  editing over HTTP                                                           #
# --------------------------------------------------------------------------- #

#: operations the panel may request, mapped to their argument names. Anything outside this table is
#: refused: the browser drives a fixed vocabulary rather than reaching into the message freely.
EDIT_OPS = {
    "add": ("algorithm",),                 # append to a script sequence (--script/--at optional)
    "nest": ("parent", "algorithm"),       # compose under an instruction via before/after
    "remove": ("path",),
    "rename": ("path", "algorithm"),       # swap out the bound algorithm, keep bindings
    "declare": ("path", "port", "pk"),     # connect a property-key port
    "bind-region": ("path", "region_type", "region_id"),
}


def apply_edit(system_path: str, op: str, args: dict) -> dict:
    """Apply one mutation and report the result plus fresh gates.

    Deliberately narrow: a fixed operation table, loopback only, and the file chosen at launch. The panel
    can build instructions; it cannot wander the filesystem or invent schema fields.
    """
    from . import (EditError, add_to_sequence, bind_region, declare_port, load_system,
                   nest, remove, rename_command, save_system)

    if op not in EDIT_OPS:
        raise EditError(f"unknown operation {op!r}; allowed: {', '.join(sorted(EDIT_OPS))}")
    missing = [k for k in EDIT_OPS[op] if args.get(k) in (None, "")]
    if missing:
        raise EditError(f"{op} requires: {', '.join(missing)}")

    system = load_system(system_path)
    if op == "add":
        change = add_to_sequence(system, args["algorithm"], script=int(args.get("script", 0)),
                                 at=int(args["at"]) if args.get("at") not in (None, "") else None)
    elif op == "nest":
        change = nest(system, args["parent"], args["algorithm"], slot=args.get("slot", "before"),
                      at=int(args["at"]) if args.get("at") not in (None, "") else None)
    elif op == "remove":
        change = remove(system, args["path"])
    elif op == "rename":
        change = rename_command(system, args["path"], args["algorithm"])
    elif op == "declare":
        change = declare_port(system, args["path"], args["port"], args["pk"])
    else:  # bind-region
        change = bind_region(system, args["path"], int(args["region_type"]), int(args["region_id"]))

    save_system(system, system_path)          # the launch-time file is the only writable target
    return {"ok": True, "change": str(change), **graph_payload(system_path)}


def render_view(system_path: str, *, collapse=None, show_dataflow: bool = True,
                orientation: str = "vertical") -> str:
    """Interactive SVG for the panel -- same renderer as headless output.

    Vertical is the default here because a solver pipeline is tall and narrow in execution order; the
    horizontal tidy tree stays available for anyone who wants the DAG shape.
    """
    from . import (build_graph, layout, layout_vertical, load_system, render, run_gates,
                   severities_by_path)

    system = load_system(system_path)
    graph = build_graph(system)
    place = layout_vertical if orientation == "vertical" else layout
    lay = place(graph,
                collapse=None if collapse is None else bool(collapse),
                severities=severities_by_path(run_gates(graph, system)))
    note = (f"{len(graph.commands())} instructions | {lay.collapsed_count} subtree(s) folded"
            if lay.collapsed_count else f"{len(graph.commands())} instructions")
    return render(lay, title=os.path.basename(system_path), subtitle=note,
                  show_dataflow=show_dataflow, interactive=True)


class Handler(BaseHTTPRequestHandler):
    """Serves the panel and two read-only endpoints; never writes, never reads arbitrary paths."""

    system_path: str = ""
    quiet = True                      # keep test output clean

    def _send(self, body: bytes, ctype: str, code: int = 200):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self):                                  # noqa: N802 (http.server API)
        url = urlparse(self.path)
        qs = parse_qs(url.query)
        try:
            if url.path in ("/", "/index.html"):
                page = os.path.join(WEB_DIR, "index.html")
                if not os.path.isfile(page):
                    return self._send(b"web/index.html missing", "text/plain", 500)
                with open(page, "rb") as fh:
                    return self._send(fh.read(), "text/html; charset=utf-8")
            if url.path == "/view.svg":
                collapse = qs.get("collapse", [None])[0]
                svg = render_view(self.system_path,
                                  collapse=None if not collapse else collapse == "on",
                                  show_dataflow=qs.get("dataflow", ["1"])[0] != "0",
                                  orientation=qs.get("orientation", ["vertical"])[0])
                return self._send(svg.encode(), "image/svg+xml; charset=utf-8")
            if url.path == "/api/graph":
                body = json.dumps(graph_payload(self.system_path)).encode()
                return self._send(body, "application/json")
            return self._send(b"not found", "text/plain", 404)
        except Exception as exc:                       # a viewer must not crash the thread
            return self._send(f"error: {exc}".encode(), "text/plain", 500)

    def do_POST(self):                                 # noqa: N802 (http.server API)
        """Apply one edit from the panel; loopback only, fixed file, fixed operation table."""
        if urlparse(self.path).path != "/api/edit":
            return self._send(b"not found", "text/plain", 404)
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
            result = apply_edit(self.system_path, body.get("op", ""), body.get("args", {}))
            return self._send(json.dumps(result).encode(), "application/json")
        except Exception as exc:                       # a bad edit must not kill the server thread
            return self._send(json.dumps({"ok": False, "error": str(exc)}).encode(),
                              "application/json", 400)

    def log_message(self, fmt, *args):                 # silence per-request logging by default
        if not self.quiet:
            super().log_message(fmt, *args)


def serve(system_path: str, port: int = 8770) -> tuple[ThreadingHTTPServer, str]:
    """Start the loopback server; returns (server, url). Caller runs serve_forever()."""
    if not os.path.isfile(system_path):
        raise FileNotFoundError(f"no such system file: {system_path}")

    handler = type("BoundHandler", (Handler,), {"system_path": os.path.abspath(system_path)})
    httpd = ThreadingHTTPServer(("127.0.0.1", port), handler)
    url = f"http://127.0.0.1:{httpd.server_address[1]}"
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    return httpd, url
