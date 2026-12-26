# xc-editor-gui -- Browser Editor for XC-Messages Files

`xc-editor-gui.py` is a **Python back-end + browser front-end** application for
**inspecting, editing, and saving** Xplicit Computing MESSAGES protobuf files
(`.xcs` System, `.xcg` Topology, `.xcm` Meta, `.xco` Vector64, plus raw `.pb`
and JSON). It replaces the original Tkinter desktop build; the document model,
file-reference intelligence, and dependency scan are unchanged in behavior --
only the rendering technology moved from widgets to a web page.

It is a schema-agnostic demonstration that the open XC-Messages schema alone
is enough to build a usable file tool: the generated libxcmessages bindings
*are* the schema knowledge. Every message type in the `Messages.*` registry --
`System`, `Topology`, `Meta`, `Vector64`, `Record64`, `SparseMatrix`, ... --
is editable without touching editor code.

```
open .xcg/.xco/.xcs/.xcm/.pb/.json  ->  protobuf message (binary or JSON)
                                   ->  navigate nested / repeated fields (breadcrumb trail)
                                   ->  edit scalars, strings, bools, bytes,
                                       repeated scalars, repeated messages
                                   ->  save in the loaded format (or choose)
                                   ->  inspect file references, scan dependencies
```

## Architecture -- one model, many renderings

The same principle that links this app to its curses sibling `xc-editor-tui`
(now taken literally: the shared model is a module, not a copy-paste habit).

| layer | file | knows about |
|---|---|---|
| model | `editor_core.py` | protobuf descriptors, type registry, navigation cursor (`Step`), coercion, format guessing, reference resolution, dependency scan. Nothing of HTTP or pixels. |
| transport | `editor_server.py` | stdlib-only loopback JSON API + static serving over a locked single-document session (`EditorController`). |
| view | `web/index.html`, `web/app.js`, `web/style.css` | rendering snapshots and issuing commands. No protobuf knowledge; the server computes every schema-derived fact (field kinds, previews, bulk summaries, reference inspections). |
| entry | `xc-editor-gui.py` | CLI compatibility, dependency guidance, browser launch, exit-code semantics. |

The front-end is vanilla HTML/CSS/JS: no build step, no CDN, no framework --
it works offline and renders with the Tkinter original's exact dark palette.

## Setup

```bash
# from the messages repository root
cd bindings/python && python build.py && cd ../..   # generates *_pb2 modules

# run from a directory containing the generated bindings
python3 xc-editor-gui.py [file]
```

Requires Python 3.10+ and `protobuf` -- nothing else (the HTTP server is the
standard library). The app directory ships symlinks to `bindings/python`, so
running in place works out of the box; otherwise put `vector_pb2.py`,
`spatial_pb2.py`, `concept_pb2.py`, `meta_pb2.py` on `PYTHONPATH`.

## Usage

```bash
# open a file; the root message type is guessed from the extension
python3 xc-editor-gui.py mesh.xcg
python3 xc-editor-gui.py field.xco

# start blank, or force the root type for ambiguous files
python3 xc-editor-gui.py -t System        # default root type: System
python3 xc-editor-gui.py -t Topology new_file.xcg

# headless / remote host: print the URL instead of launching a browser
python3 xc-editor-gui.py --no-browser --port 8765 mesh.xcg
```

The server binds to `127.0.0.1` by default (it has full user filesystem
access, so loopback-only is the safe posture), picks a free ephemeral port,
prints its URL, and tries to open your browser. The CLI contract is unchanged
from the Tkinter build, so launcher commands such as xc-hypervisor's
`"xc-editor": "python3 xc-editor-gui.py"` keep working.

Exit codes follow platform semantics: **0** Complete, **3** Warning (started
with a file that would not open -- the editor still serves; retry via Open in
the UI), anything else Error. Stop with Ctrl+C or the Quit button.

Extension -> type mapping on open: `.xco` -> `Vector64`, `.xcg` -> `Topology`,
`.xcs` -> `System`, `.xcm` -> `Meta`; anything else (or a failed parse) prompts
for the root message type from the full registry. Binary vs. JSON is guessed
from the extension and sniffed from the first bytes, with the other format
tried as fallback. Save writes back in the loaded format by default; *Save As*
lets you choose (the format follows the chosen suffix).

## Interface

- **Toolbar**: New (asks for root type), Open…, Save (Ctrl+S), Save As…,
  References (dependency scan), About, Quit. A badge shows the active format.
- **Breadcrumb bar**: click any chip to jump back up the navigation stack.
- **Field table** (left): every field of the current message with its protobuf
  type and value preview; a green dot marks file-like fields. Click selects,
  double-click descends into messages or acts on string references. The panel
  splitter drags.
- **Editor panel** (right): context-sensitive controls per field kind --
  scalars/strings (with Browse / Open-reference actions and live reference
  inspection), bool checkboxes, bytes (load/save from file, hex preview),
  repeated scalars (add/remove/reorder/set by index, CSV import, text export;
  bulk summary above `REPEATED_UI_LIMIT` = 5000 values), and repeated messages
  (add/remove/reorder/open child). Enter applies; Esc closes dialogs.
- **Status bar**: location | format | modified, plus the document base
  directory. Unsaved changes guard open/new/quit and tab close.

## File-reference intelligence

String fields that look like file/system references (`file`, `path`,
`filename`, `directory`, `url`, `referenced_files`, ...) resolve against the
loaded file's directory and report existence, size, mtime, and MIME type.
URL schemes are reported opaquely -- **the editor never touches the network**.

- Child `System.children` names resolve to `.xcs`/`.json` files (searching
  `meta.directory` first) and open as the new document -- walk a whole system
  tree of child `.xcs` files from one session.
- Any existing local XC file referenced by a string field opens *inside the
  editor* the same way.
- **References** walks the entire message tree and reports, per reference,
  whether it resolves; checks `System.children` resolvability; and flags
  missing required/recommended content (e.g. a `System` with no scripts or
  models, a `Model` with no algorithms) as color-coded WARNING/NOTE lines.

## Deviations from the Tkinter original (deliberate)

1. **No OS hand-off.** The desktop build launched `xdg-open`/the browser for
   non-XC references; this build *inspects only*. The server may run on a
   remote host where such hand-offs are meaningless or unsafe, and the TUI
   sibling already set the precedent ("no OS hand-off"). XC-file references
   open in the editor instead -- now for any XC extension, not just `.xcg`.
2. **File dialogs became an in-app path picker** with a server-side directory
   browser (Open / Save As / Import / Export / bytes load-save / Browse).
3. **messageboxes became toasts, modals, and native confirms**; destructive
   actions still ask first, with the original wording.
4. **New asks for the root type** (preselected with the current one) instead
   of silently reusing it -- fewer "why is my new file a System?" moments.
5. `screenshots/` still shows the legacy Tkinter UI; regenerating browser
   captures needs a headless-browser tool that this repo does not yet ship,
   and `make_screenshots.py` is marked legacy accordingly.

## HTTP API (loopback only)

| route | meaning |
|---|---|
| `GET /api/state` | `{ok, state, editor}` -- full UI snapshot (registry, document provenance, breadcrumb, field rows, selected-field editor payload) |
| `POST /api/command` | `{op, ...params}` -> `{ok, ..., state, editor}`; every mutation answers with a fresh snapshot under the session lock, so tabs never observe half-applied edits |

Operations: `new`, `open`, `save`, `suggest_save`, `descend`, `jump`,
`select`, `set_field`, `clear_field`, `bytes_load`, `bytes_save`,
`repeated_add/remove/move/set/clear/import/export`, `inspect_reference`,
`open_reference`, `scan`, `list_dir`, and `shutdown` (graceful server stop,
wired to the Quit button).

Business failures (bad value, missing file, unparseable document) answer
HTTP 200 with `ok:false` and a stable code (`parse_failed`, `not_found`,
`need_path` + suggestion, `index_out_of_range`, `bad_value`, `io_error`) that
the front-end maps to the dialog it belongs to; only malformed requests get
4xx.

## Testing

```bash
python3 smoke_test.py
```

Verifies all three layers without a browser: the document model (navigation,
coercion guards, repeated ops, bytes round-trips, reference resolution, scan
sections, bulk summaries, byte-deterministic saves), the live HTTP API
(envelopes, error codes, static routing, a full user journey over the wire),
and the entry point as a launcher runs it (URL through a pipe, exit codes 0/3).

## Design notes

- **The schema is the application.** A type registry is built at startup by
  scanning the generated bindings for `Messages.*` descriptor classes; there
  is no hand-maintained field list to keep in sync with the `.proto` files.
  New schema messages become editable the moment the bindings are rebuilt.
- **The server computes, the browser renders.** Field kinds, previews, bulk
  summaries, and reference inspections are all derived server-side from
  protobuf descriptors; `app.js` contains no type logic to drift out of sync.
- **Determinism is a feature.** Binary saves are byte-identical for identical
  documents; JSON output preserves proto field names with stable ordering.
- **Local-first, network-free.** File references are stat-ed locally; URL
  schemes are reported opaquely; nothing is ever handed to another application.
- **Names reflect intent.** `guess_format` / `load_message` for ingestion,
  `is_file_like_field` / `inspect_file_reference` for reference handling,
  `scan_file_dependencies` for the audit view, `coerce_value` for all
  string-to-field conversions, `MessageDocument.jump_to` for the breadcrumb.

## License

Apache-2.0 (repository terms). The XC-Messages schema and generated bindings
this editor consumes are covered by their own BSD 3-Clause license -- see
`schema/README.md` in the messages repository, which must stay alongside the
`.proto` files.
