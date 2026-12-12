# xc-editor-gui -- Graphical Editor for XC-Messages Files

`xc-editor-gui.py` is a Python/Tkinter application for **inspecting, editing,
and saving** Xplicit Computing MESSAGES protobuf files (`.xcs` System,
`.xcg` Topology, `.xcm` Meta, `.xco` Vector64, plus raw `.pb` and JSON).

It is a schema-agnostic demonstration that the open XC-Messages schema alone
is enough to build a usable file tool: the generated libxcmessages bindings
*are* the schema knowledge. Every message type in the `Messages.*` registry --
`System`, `Topology`, `Meta`, `Vector64`, `Record64`, `SparseMatrix`, ... --
is editable without touching editor code.

```
open .xcg/.xco/.xcs/.xcm/.pb/.json  ->  protobuf message (binary or JSON)
                                   ->  navigate nested / repeated fields (tree)
                                   ->  edit scalars, strings, bools, bytes,
                                       repeated scalars, repeated messages
                                   ->  save in the loaded format (or choose)
                                   ->  inspect file references, scan dependencies
```

## Setup

```bash
# from the messages repository root
cd bindings/python && python build.py && cd ../..   # generates *_pb2 modules

# run from a directory containing the generated bindings
python3 xc-editor-gui.py [file]
```

Requires Python 3.10+, `protobuf`, Tk (`sudo apt install python3-tk`), and
`vector_pb2.py`, `spatial_pb2.py`, `concept_pb2.py`, `meta_pb2.py` in the
working directory (or importable via `PYTHONPATH`).

## Usage

```bash
# open a file; the root message type is guessed from the extension
python3 xc-editor-gui.py mesh.xcg
python3 xc-editor-gui.py field.xco

# start blank, or force the root type for ambiguous files
python3 xc-editor-gui.py -t System        # default root type: System
python3 xc-editor-gui.py -t Topology new_file.xcg
```

Extension -> type mapping on open: `.xco` -> `Vector64`, `.xcg` ->
`Topology`, `.xcs` -> `System`, `.xcm` -> `Meta`; anything else (or a failed
parse) prompts for the root message type from the full registry. Binary vs.
JSON is guessed from the extension and sniffed from the first bytes, with the
other format tried as fallback. Save writes back in the loaded format by
default; *Save As* lets you choose.

## Interface

- **Menu bar / toolbar**: New, Open, Save, Save As, Scan File Dependencies.
- **Tree panel**: nested and repeated message fields with per-field protobuf
type and value preview; double-click descends into messages or opens a file
reference.
- **Editor panel**: context-sensitive controls per field type -- scalars,
strings (with browse / open-reference actions), bool checkboxes, bytes
(load/save from file), repeated scalars, and repeated messages
(add / remove / reorder / open child).
- **Breadcrumb bar**: click any level to jump back up the navigation stack.
- Dark theme; unsaved-change guards on open/new/quit.

Repeated scalar lists above `REPEATED_UI_LIMIT` (5000) switch to a bulk mode
so huge field arrays stay usable.

## File-reference intelligence

String fields that look like file/system references (`file`, `path`,
`filename`, `directory`, `url`, `referenced_files`, ...) resolve against the
loaded file's directory and report existence, size, mtime, and MIME type.
URL schemes are reported opaquely -- **the editor never touches the network**.

- Double-click / *Open reference* on a local `.xcg` loads it back into the
  editor; other files hand off to the OS default application
  (`xdg-open` / `open` / `os.startfile`); http(s) URLs open in the browser.
- Child `System.children` names resolve to `.xcs`/`.json` files (searching
  `meta.directory` first) and open as new documents -- walk a whole system
tree of child `.xcs` files from one window.
- **Scan File Dependencies** walks the entire message tree and reports, per
  reference, whether it resolves; checks `System.children` resolvability; and
  flags missing required/recommended content (e.g. a `System` with no scripts
  or models, a `Model` with no algorithms) as WARNING/NOTE lines.

## Design notes

- **The schema is the application.** A type registry is built at startup by
  scanning the generated bindings for `Messages.*` descriptor classes; there
  is no hand-maintained field list to keep in sync with the `.proto` files.
  New schema messages become editable the moment the bindings are rebuilt.
- **Local-first, network-free.** File references are stat-ed locally; URL
  schemes are reported opaquely. Only explicit user actions (double-click on
  a reference) hand off to the OS/browser.
- **Names reflect intent.** `guess_format` / `load_message` for ingestion,
  `is_file_like_field` / `inspect_file_reference` for reference handling,
  `scan_file_dependencies` for the audit view, `coerce_value` for all
  string-to-field conversions.

## License

Apache-2.0 (repository terms). The XC-Messages schema and generated bindings
this editor consumes are covered by their own BSD 3-Clause license -- see
`schema/README.md` in the messages repository, which must stay alongside the
`.proto` files.
