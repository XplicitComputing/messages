# xc-xpress — report assembly from XC-Messages systems

Assembles engineering reports from a system (and its subsystems') **setup**
(scripts, variables, physical constants, models, couplings) and **data**
(`_system_data` / `_geometry_data` `.xco` fields), read-only over the open
[XC-Messages](https://xplicitcomputing.com/docs/tutor/xcmessages.html) schema.
It solves no physics and never writes an input file.

## Quick start

```bash
python3 xc-xpress.py info   path/to/system.xcs          # census: nodes, scripts, geometry, fields
python3 xc-xpress.py build  path/to/system.xcs --out _reports/my-report
python3 xc-xpress.py build  path/to/system.xcs --out _reports/html-only --format html
python3 xc-xpress.py check  _reports/my-report          # re-hash inputs + verify every link
python3 xc-xpress.py demo                                # bundled synthetic fixtures (bare launch)
```

## Output formats — selected by flags

`--format` is repeatable or comma-separated and **overrides** the cfg
`format.*` keys; with no flag, the cfg decides, defaulting to all formats:

| flag | output |
|---|---|
| `text` | `report.txt` — raw text: ASCII only, fixed-width tables (terminals, print, CI logs) |
| `markdown` | `report.md` — common-subset Markdown with links |
| `html` | `report.html` — semantic HTML5, embedded CSS only, no JS/external resources (`file://`-safe) |
| `json` | `report.json` — structured mirror of the inventory (derived view; `.xcs` always wins) |

Every enabled format also gets one page per system under `systems/`
(`Demo4a__demo4__Actuator.md`, …). All formats carry the same facts;
Markdown and HTML link to per-system pages and to source assets (`.xcs`,
`.xcg`, `.xco`) via relative paths — assets are linked in place, never
copied. Raw text lists the same targets as plain relative paths.
`manifest.cfg` records a SHA-256 digest for every input file.

## Configuration — `.cfg` `<key>=<value>` pairs only

```cfg
report.title=Actuator subsystem report
report.root=../../Demo4a/Demo4a.xcs
format.text=true
format.markdown=true
format.html=true
text.width=100
markdown.toc=true
html.toc=true
link.assets=source
section.data.fields=Distance;Temperature
```

No TOML/JSON/YAML specs. Unknown keys are X501 warnings and ignored.

## Findings (X-codes)

X1xx tree/discovery · X2xx setup completeness · X3xx geometry · X4xx data
(incl. X402 missing `size_hint`, X404 ambiguous field association — reported,
never guessed) · X5xx spec/bundle (`check` digest/link failures are errors).
Exit codes: **0** Complete, **3** Warning, anything else Error.

## Build & test

```bash
python3 bindings/build.py     # protoc -> bindings/python (vendored schema/)
bash tests/run_tests.sh       # hermetic: synthetic fixtures only
```

Design and rationale: `PLAN-xc-xpress.md` at the workspace root.
