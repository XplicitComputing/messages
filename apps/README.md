# xc-hypervisor — AHI Hyperspace XC-Messages Apps

A hypervisor-level launcher for the XCOMPUTE augmented-human-intelligence (AHI)
app ecosystem: one dark panel that discovers every app under the messages
repository's `apps/` directory, presents them as tiles in a carousel, renders
each app's README.md with its screenshots, and executes apps through a
customizable command string.

```
python3 xc-hypervisor.py --apps-root /path/to/messages/apps
# opens http://127.0.0.1:8765 in your browser
```

Pure standard library — no install step, no dependencies. Home in the
repository: `apps/xc-hypervisor/` (promoted to the top level of `apps/`).
Run it in place with no arguments:

```bash
cd messages/apps/xc-hypervisor && python3 xc-hypervisor.py
```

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
* **Execution.** The command bar is pre-filled with a sensible first-run
  command per app and fully editable. Commands run with the app directory as
  working directory — exactly as in a terminal. Output streams into an
  in-panel console; exit codes follow the platform Status semantics used by
  every AHI app: **0 Complete** (green), **3 Warning** (amber), anything else
  **Error** (red).
* **Navigation.** Search box, category chips, ←/→ keys, carousel arrows;
  tiles scroll-snap and the focused tile centers itself.

## API (loopback only)

| route | meaning |
|---|---|
| `GET /api/apps` | manifest: title, tagline, category, path, entry, default command, screenshots, README |
| `POST /api/run` `{id, command}` | launch; returns `run_id` |
| `GET /api/run/<id>` | `{done, exit_code, output}` snapshot (output buffered to 256 KB) |
| `DELETE /api/run/<id>` | terminate a running command |
| `GET /media/<app-id>/<relpath>` | traversal-safe image serving inside the apps tree |

## Files

```
xc-hypervisor.py    server: discovery + execution registry + HTTP surface
index.html          the single dark panel (UI, markdown renderer, carousel)
test-render.js      node smoke test for the markdown renderer (optional)
```

## Notes

* The server binds to 127.0.0.1 only; commands execute with your user
  privileges — point `--apps-root` at a trusted checkout.
* `--apps-root` resolution order: explicit flag > `$XC_APPS_ROOT` >
  derived from the deck's position when it sits directly under a directory
  named `apps` (the promoted layout) > `./apps` relative to the cwd.
* GUI apps (xc-editor, xc-viz) launch fine from the deck; their windows open
  on the desktop while the console shows whatever they print.
* Curated first-run commands live in `DEFAULT_COMMANDS` (xc-hypervisor.py);
  unknown apps fall back to the entry script's default mode, `python3 <entry>`.
