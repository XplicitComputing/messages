#!/usr/bin/env python3
"""
XCMessages GUI Editor -- Python back-end, browser front-end.

A web application for inspecting, editing, and saving Xplicit Computing
MESSAGES protobuf files (.xcs System, .xcg Topology, .xcm Meta, .xco
Vector64, plus raw .pb and JSON).

Architecture (one model, two renderings -- the same principle that links this
app to its curses sibling xc-editor-tui):

  editor_core.py    schema-aware document model: type registry, navigation,
                    coercion, file-reference intelligence, dependency scan.
                    Knows protobuf; knows nothing of HTTP or pixels.
  editor_server.py  loopback JSON API + static serving (stdlib only), over a
                    locked single-document session held by EditorController.
  web/              the front-end: vanilla HTML/CSS/JS, no build step, no CDN.

The generated bindings (*_pb2 modules) *are* the schema knowledge: every
Messages.* type is editable without touching editor code. Run this script in a
directory containing vector_pb2.py, spatial_pb2.py, concept_pb2.py,
meta_pb2.py -- or make them importable via PYTHONPATH.

Usage (unchanged from the Tkinter original, so launcher commands keep working):

  python3 xc-editor-gui.py [file] [-t RootType]

The server binds to 127.0.0.1 by default and prints its URL; pass --no-browser
to suppress auto-launch (SSH/headless), --port N for a fixed port.
Exit codes follow platform semantics: 0 Complete, 3 Warning (started with an
unopenable file), anything else Error.
"""
import argparse
import sys
import webbrowser
from pathlib import Path

# Dependency checks live here, once, with guidance -- editor_core stays a
# plain importable library (its binding imports are lazy).
try:
    from google.protobuf import json_format  # noqa: F401  (runtime presence check)
except Exception as exc:
    print("Failed to import Google protobuf runtime:", exc)
    sys.exit(1)

try:
    import vector_pb2      # noqa: F401  (pre-warm; build_type_registry imports lazily)
    import spatial_pb2     # noqa: F401
    import concept_pb2     # noqa: F401
    import meta_pb2        # noqa: F401
except Exception as exc:
    print("Failed to import generated Messages bindings:", exc)
    print("Run this script in the folder containing:")
    print("  vector_pb2.py")
    print("  spatial_pb2.py")
    print("  concept_pb2.py")
    print("  meta_pb2.py")
    sys.exit(1)

from editor_core import MessageDocument, MessageParseError, build_type_registry
from editor_server import EditorController, serve


def main():
    parser = argparse.ArgumentParser(
        description="Graphical editor for Xplicit Computing MESSAGES protobuf files "
                    "(Python back-end, browser front-end)."
    )
    parser.add_argument("file", nargs="?",
                        help="Optional input .xcs/.xcg/.xcm/.xco/.pb/.json file.")
    parser.add_argument("-t", "--type", default="System",
                        help="Root protobuf message type for new files and ambiguous "
                             "opens. Default: System.")
    parser.add_argument("--host", default="127.0.0.1",
                        help="Bind address (default 127.0.0.1; loopback only is the "
                             "safe posture -- this server has full user filesystem access).")
    parser.add_argument("--port", type=int, default=0,
                        help="Port to bind (default: any free ephemeral port).")
    parser.add_argument("--no-browser", action="store_true",
                        help="Print the URL but do not try to launch a browser.")
    args = parser.parse_args()

    registry = build_type_registry()
    initial_type = args.type if args.type in registry else "System"
    doc = MessageDocument(registry[initial_type])

    # A file that will not open at startup is a warning, not a failure: the
    # editor still runs, and the UI can retry with a user-chosen root type.
    exit_code = 0
    if args.file:
        try:
            doc.open(Path(args.file), registry=registry)
        except (MessageParseError, OSError) as exc:
            exit_code = 3
            # flush=True: launchers capture stdout/stderr through pipes, which
            # are block-buffered -- warnings must surface immediately.
            print(f"Warning: could not open {args.file}:\n{exc}", file=sys.stderr, flush=True)
            print("Starting blank; use Open in the UI to retry with another type.",
                  file=sys.stderr, flush=True)

    controller = EditorController(doc, registry=registry)
    httpd = serve(controller, host=args.host, port=args.port)
    controller.shutdown_hook = httpd.shutdown   # wired so the UI's Quit works

    display_host = "127.0.0.1" if args.host in ("0.0.0.0", "::") else args.host
    url = f"http://{display_host}:{httpd.server_address[1]}/"
    print(f"xc-editor-gui serving {url}  (Ctrl+C to stop)", flush=True)

    if not args.no_browser:
        try:
            webbrowser.open(url)     # best effort; headless hosts simply skip it
        except Exception:
            pass

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()

    sys.exit(exit_code)


if __name__ == "__main__":
    main()
