# xc-editor-tui -- Terminal Editor for XC-Messages Files

`xc-editor-tui.py` is a curses terminal application for **inspecting, editing,
and saving** Xplicit Computing MESSAGES protobuf files (`.xcs` System,
`.xcg` Topology, `.xcm` Meta, `.xco` Vector64, plus raw `.pb` and JSON). It is
a port of the Tkinter GUI editor to a fully keyboard-driven TUI that runs over
SSH.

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

## Setup

```bash
# from the messages repository root
cd bindings/python && python build.py && cd ../..   # generates *_pb2 modules

# run from a directory containing the generated bindings
python3 xc-editor-tui.py [file]
```

Requires Python 3.10+, `protobuf`, and `vector_pb2.py`, `spatial_pb2.py`,
`concept_pb2.py`, `meta_pb2.py` in the working directory (or importable via
`PYTHONPATH`). The `curses` module is part of the standard library on
Linux/macOS; on Windows install `windows-curses`. A terminal with `TERM` set
is required -- it works over SSH (e.g. `TERM=xterm-256color`).

## Usage

```bash
# open a file; the root message type is guessed from the extension
python3 xc-editor-tui.py mesh.xcg
python3 xc-editor-tui.py field.xco

# start blank, or force the root type for ambiguous files
python3 xc-editor-tui.py -t System        # default root type: System
python3 xc-editor-tui.py -t Topology new_file.xcg
```

Extension -> type mapping on open: `.xco` -> `Vector64`, `.xcg` ->
`Topology`, `.xcs` -> `System`, `.xcm` -> `Meta`; anything else (or a failed
parse) prompts for the root message type from the full registry. Binary vs.
JSON is guessed from the extension and sniffed from the first bytes, with the
other format tried as fallback. Save writes back in the loaded format by
default; *Save As* lets you choose.

## Keyboard map (standard keys only; works over SSH)

```
Up/Down ....... move selection            Tab ........ switch panel focus
Enter ......... open / edit field         Left/Esc ... back one level
n/o/s/S ....... new / open / save / save-as
r ............. scan file dependencies    ? .......... help
q ............. quit
```

Two panels -- **field list** (left) and **editor** (right) -- with a
breadcrumb trail across the top; `Tab` moves focus between them. In the editor
panel:

| key | action |
|---|---|
| `e` | edit scalar / string field |
| `t` / space | toggle bool |
| `c` | clear field |
| `l` / `s` | load / save bytes field from/to a file |
| `o` | inspect a file reference (or open it if it is an XC file) |

On **repeated scalar** fields: `a` add, `d` delete, `u`/`n` move up/down,
`i`/`x` import/export text-CSV, `C` clear all. On **repeated message**
fields: `a` add, `d` delete, `u`/`n` reorder, Enter descends into the child.
The contextual help line at the bottom always shows the keys valid for the
current selection.

Repeated scalar lists above `REPEATED_UI_LIMIT` (5000) switch to a bulk mode
so huge field arrays stay usable.

## File-reference intelligence

String fields that look like file/system references (`file`, `path`,
`filename`, `directory`, `url`, `referenced_files`, ...) resolve against the
loaded file's directory and report existence, size, mtime, and MIME type.
URL schemes are reported opaquely -- **the editor never touches the network**;
there is no OS hand-off, everything stays in-terminal.

- `o` on a local XC-file reference (`.xco`/`.xcg`/`.xcs`/`.xcm`/`.pb`/`.json`)
  shows its metadata and offers to open it in the editor.
- Child `System.children` names resolve to `.xcs`/`.json` files (searching
  `meta.directory` first) and open as new documents -- walk a whole system
  tree of child `.xcs` files from one session.
- **Scan file dependencies** (`r`) walks the entire message tree and reports,
  per reference, whether it resolves; checks `System.children`
  resolvability; and flags missing required/recommended content (e.g. a
  `System` with no scripts or models, a `Model` with no algorithms) as
  WARNING/NOTE lines.
- Path prompts support tab-completion of local paths.

## Design notes

- **The schema is the application.** A type registry is built at startup by
  scanning the generated bindings for `Messages.*` descriptor classes; there
  is no hand-maintained field list to keep in sync with the `.proto` files.
  New schema messages become editable the moment the bindings are rebuilt.
- **One model, two renderings.** The TUI shares the same navigation steps
  (`Step`), type coercion, format guessing, reference inspection, and
  dependency-scan logic as its Tkinter sibling; only the presentation layer
  differs. This is why it is described as a port rather than a separate
  program.
- **Local-first, network-free.** File references are stat-ed locally; URL
  schemes are reported opaquely.
- **Names reflect intent.** `guess_format` / `load_message` for ingestion,
  `is_file_like_field` / `inspect_file_reference` for reference handling,
  `scan_file_dependencies` for the audit view, `coerce_value` for all
  string-to-field conversions.

## License

Apache-2.0 (repository terms). The XC-Messages schema and generated bindings
this editor consumes are covered by their own BSD 3-Clause license -- see
`schema/README.md` in the messages repository, which must stay alongside the
`.proto` files.
