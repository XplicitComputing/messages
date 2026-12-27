# AHI Hyperspace 

## Hypervisor for XC-Messages Apps

<img src="ahi.png" alt="augmented human (or tuna) intelligence" width="480">

A hypervisor-level launcher for the XCOMPUTE augmented-human-intelligence (AHI)
auto-app ecosystem: a panel that discovers every app under the sea...ahem...messages
repository's `apps/` directory, presents them as tiles in a carousel, renders
each app's README.md with its screenshots, and executes apps through a
customizable command string.

```
python3 xc-hypervisor.py --apps-root /path/to/messages/apps
# opens http://127.0.0.1:8765 in your browser
```

Pure standard library — no install step, no dependencies. Home in the
repository: `apps/xc-hypervisor.py`, promoted to the top level of `apps/`
beside `index.html`. Run it in place with no arguments:

```bash
cd messages/apps && python3 xc-hypervisor.py
```

The deck reads its own checkout, so it always knows when that checkout last
changed: the footer reports **last update** — the HEAD commit date where git is
present, else the newest mtime among the deck's files (hover for the exact
instant and which of the two it is).

## What it does

* **Discovery by convention.** Any directory under `apps/` holding a
  README.md or a Python entry point is an app; its parent directory name
  becomes the category (`copilot`, `mesh-check`, `visualization`, …). New
  apps — up to the planned 30–100 — appear in the deck with no code changes.
  The deck **excludes itself** from discovery (a promoted deck would
  otherwise list its own directory, and launching a second instance from
  inside would collide on the port).
* **Featured panel.** The focused/centered tile drives a large preview
  (screenshot if the app ships one, e.g. xc-viz) and a rendered README.md
  (headings, tables, code fences, lists, links; relative images resolve
  through the `/media` route).
* **Screenshot gallery.** Apps ship their previews under `screenshots/`
  (hero first by name order). The featured panel shows one at a time with a
  filmstrip of thumbnails underneath; click any thumbnail to switch, click
  the preview (or a thumbnail's zoom) for the full-size lightbox where
  ←/→ browse shots and Esc closes.
* **Working directory.** Every launch has one, and the deck shows it above the
  command bar: an editable path plus a listing of what that directory holds.
  XC-Messages files are tagged with their schema (`concept`, `spatial`,
  `vector`, `meta`) — click a folder to enter it, click a file to drop its name
  into the command. The default is the app's own directory; **USE** applies a
  new one (relative paths resolve against the app directory), **APP DIR**
  restores the default. While a custom directory is active the field turns
  amber. This matters because no AHI app calls `chdir`: each resolves its file
  arguments against the process cwd, so this choice decides which files are
  operated upon. Choices are per-app and session-only — nothing is written to
  disk.
* **Execution.** The command bar is pre-filled with a sensible first-run
  command per app and fully editable. Commands run in the working directory
  above — exactly as in a terminal, where you would `cd` first; the console
  echoes `cd <dir> && <command>` so every transcript records what it touched.
  Output streams into an in-panel console; exit codes follow the platform
  Status semantics used by every AHI app: **0 Complete** (green),
  **3 Warning** (amber), anything else **Error** (red).
* **Provenance.** The footer carries the last-update date of this checkout
  (git HEAD by default), with relative age at a glance and the exact instant on
  hover. Each file chip in the working-directory listing carries its own size
  and last-modified stamp, so "what will be operated upon" and "when it last
  changed" are read off the same row.
* **Navigation.** Search box, category chips, ←/→ keys, carousel arrows;
  tiles scroll-snap and the focused tile centers itself.

## API (loopback only)

| route | meaning |
|---|---|
| `GET /api/apps` | manifest: title, tagline, category, path, entry, default command, screenshots, README |
| `GET /api/status` | `{updated: {iso, source}, apps, root}` — provenance stamp behind the footer date (`source`: `git`, `files`, or `unknown`) |
| `GET /api/cwd?id=<app-id>` | working directory + whether it deviates from the app dir + bounded file listing (schema-tagged) |
| `POST /api/cwd` `{id, path}` | change the working directory; empty `path` restores the app's own. Relative paths resolve against the app dir |
| `POST /api/run` `{id, command}` | launch in that app's working directory; returns `run_id` and `cwd` |
| `GET /api/run/<id>` | `{done, exit_code, command, cwd, output}` snapshot (output buffered to 256 KB) |
| `DELETE /api/run/<id>` | terminate a running command |
| `GET /media/<app-id>/<relpath>` | traversal-safe image serving inside the apps tree |

## Files

```
xc-hypervisor.py    server: discovery + execution registry + HTTP surface
index.html          the single dark panel (UI, markdown renderer, carousel,
                    screenshot filmstrip + lightbox)
termshot.py         terminal screenshot studio shared by the app generators
test-render.js      node smoke test for the markdown renderer (optional)
```

## Screenshots

Every app under `apps/` ships previews in its own `screenshots/` directory;
the deck discovers them by convention (`_screenshots()` reads
`screenshots/`, `images/`, `docs/`, hero first, at most eight) and serves
them through `/media/<app-id>/<relpath>`.

Each app also carries a `make_screenshots.py` that regenerates its set from
the app's own output -- never a re-implementation:

* **terminal apps** (xc-copilot, xc-fieldlab, xc-xfer, xc-meshqa,
  xc-modelqa) and the **curses editor** (xc-editor-tui) run under a pty;
  `termshot.py` emulates the screen with pyte and lays the buffer out as a
  dark-panel PNG in the deck palette. TUI shots script their keys.
* **the Tkinter editor** (xc-editor-gui) boots a virtual X screen (Xvfb, or
  the system Xorg with a locally built `dummy_drv.so`), opens the editor on
  a sample file and grabs the root window with Pillow.
* **xc-viz** draws through its own matplotlib entry points; note that its
  generator first needs `make_sample_data.py`, which in turn reads the
  uncommitted `data_src/` source mesh -- the committed screenshots remain
  authoritative for that app.

Regenerate one app with:

```bash
cd messages/apps/<category>/<app> && python3 make_screenshots.py
```

Requires: Python 3.10+, `pyte`, `Pillow` (and `Xvfb`/Xorg for the GUI editor).

## Notes

* The server binds to 127.0.0.1 only; commands execute with your user
  privileges — point `--apps-root` at a trusted checkout. Working directories
  add no new exposure: the command bar already runs arbitrary commands, and
  directory listings are capped at 400 entries.
* `--apps-root` resolution order: explicit flag > `$XC_APPS_ROOT` >
  derived from the deck's position when it sits under a directory named `apps`
  (promoted flat as `apps/xc-hypervisor.py`, or promoted into its own
  `apps/<deck>/`) > `./apps` relative to the cwd.
* The deck never lists itself: that is `discover(self_dir=HERE)`, independent of
  how the apps root above is resolved.
* GUI apps (xc-editor, xc-viz) launch fine from the deck; their windows open
  on the desktop while the console shows whatever they print.
* Curated first-run commands live in `DEFAULT_COMMANDS` (xc-hypervisor.py);
  unknown apps fall back to the entry script's default mode, `python3 <entry>`.
