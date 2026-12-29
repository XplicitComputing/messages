"""HTML renderer: semantic HTML5, embedded CSS only — no JS, no external resources.

Works from file://. Links to per-system pages and source assets are computed
by links.py and relative to the page being rendered.
"""
from __future__ import annotations

import html as _html
from pathlib import Path

from .links import asset_href, page_name, rel_href
from .inventory import NodeReport, ReportModel

_CSS = """body{font-family:system-ui,sans-serif;margin:2em auto;max-width:60em;padding:0 1em;color:#111}
table{border-collapse:collapse;margin:1em 0}th,td{border:1px solid #bbb;padding:.3em .6em;text-align:left}
th{background:#eee}nav a{margin-right:1em}code{background:#f4f4f4;padding:0 .2em}"""


def _e(text) -> str:
    return _html.escape(str(text))


def _table(headers: list[str], rows: list[list]) -> str:
    head = "".join(f"<th>{_e(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def _doc(title: str, body: str) -> str:
    return (f"<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
            f"<title>{_e(title)}</title><style>{_CSS}</style></head>"
            f"<body>{body}</body></html>\n")


def _node_section(node: NodeReport, from_page: Path, bundle_dir: Path) -> str:
    parts = [f"<section id=\"{node.structural_path.replace('/', '__')}\">"
             f"<h2>{_e(node.structural_path)} (<code>{_e(node.name)}</code>)</h2>"]
    if node.xcs_path:
        href = asset_href(bundle_dir, from_page, node.xcs_path)
        parts.append(f"<p>Source: <a href=\"{_e(href)}\">{_e(node.xcs_path.name)}</a>"
                     + (" <em>(dotfile fallback)</em>" if node.is_fallback else "") + "</p>")
    m = node.meta
    if m:
        parts.append(_table(["meta", "value"], [
            ["owner", _e(m.get("owner", ""))], ["series", _e(m.get("series", ""))],
            ["iteration", str(m.get("iteration", 0))],
            ["length_units", _e(m.get("length_units", ""))],
            ["geometric_length_units", _e(m.get("geometric_length_units", ""))]]))
    for script in node.scripts:
        parts.append(f"<h3>Script <code>{_e(script['name'])}</code> — {script['command_count']} commands</h3>")
        if script["algorithms"]:
            parts.append("<p>Execution order: " + ", ".join(f"<code>{_e(a)}</code>"
                                                           for a in script["algorithms"]) + "</p>")
        if script["variables"]:
            parts.append(_table(["kind", "name", "value"],
                                [[k, _e(n), _e(v)] for k, n, v in script["variables"]]))
    if node.physical_constants:
        pc = node.physical_constants
        parts.append(f"<h3>Physical constants <code>{_e(pc['name'])}</code> "
                     f"(length_units={_e(pc['length_units'])})</h3>")
        parts.append(_table(["channel", "components", "units", "values"],
                            [[_e(c["name"]), str(c["components"]), _e(c["units"]),
                              _e(repr(c["values"]))] for c in pc["channels"]]))
    if node.models:
        parts.append("<p>Models: " + ", ".join(f"<code>{_e(mo['name'])}</code>"
                                                for mo in node.models) + "</p>")
    for geo in node.geometry:
        href = asset_href(bundle_dir, from_page, geo.path)
        parts.append(f"<h3>Geometry <a href=\"{_e(href)}\">{_e(geo.name)}</a></h3>")
        parts.append(_table(["container", "count", "by_type", "by_id"],
                            [[label, str(c["count"]), _e(repr(c["by_type"])),
                              _e(repr(c["by_id"]))] for label, c in geo.counts.items()]))
    if node.fields:
        parts.append("<h3>Fields</h3>")
        rows = []
        for f in node.fields:
            href = asset_href(bundle_dir, from_page, f.path)
            rows.append([_e(f.series), str(f.iteration),
                         f"<a href=\"{_e(href)}\">{_e(f.name)}</a>", str(f.components),
                         _e(f.units), str(f.records), _e(f.association),
                         repr(round(f.stats["min"], 6)), repr(round(f.stats["max"], 6)),
                         repr(round(f.stats["mean"], 6)), repr(round(f.stats["rms"], 6))])
        parts.append(_table(["series", "iter", "key", "comp", "units", "records",
                             "association", "min", "max", "mean", "rms"], rows))
    parts.append("</section>")
    return "".join(parts)


def render_master(model: ReportModel, spec, bundle_dir: Path) -> str:
    from_page = bundle_dir / "report.html"
    body = [f"<h1>{_e(spec.title)}</h1>",
            f"<p>Root: <code>{_e(model.root_path)}</code> · nodes: {len(model.nodes)} "
            f"· inputs: {len(model.inputs)}</p>"]
    if spec.html_toc:
        links = "".join(
            f"<a href=\"{_e(rel_href(from_page, bundle_dir / 'systems' / page_name(n.structural_path, 'html')))}\">"
            f"{_e(n.structural_path)}</a>" for n in model.nodes)
        body.append(f"<nav>{links}</nav>")
    body.append("<h2>System tree</h2><ul>")
    for node in model.nodes:
        target = bundle_dir / "systems" / page_name(node.structural_path, "html")
        body.append(f"<li style=\"margin-left:{node.structural_path.count('/') * 1.5}em\">"
                    f"<a href=\"{_e(rel_href(from_page, target))}\">{_e(node.structural_path)}</a></li>")
    body.append("</ul>")
    for node in model.nodes:
        body.append(_node_section(node, from_page, bundle_dir))
    body.append("<h2 id=\"findings\">Findings</h2>")
    if model.findings:
        body.append(_table(["code", "severity", "subject", "message"],
                           [[_e(f.code), str(int(f.severity)), _e(f.subject), _e(f.message)]
                            for f in sorted(model.findings, key=lambda x: (int(x.severity), x.code))]))
    else:
        body.append("<p>(none)</p>")
    return _doc(spec.title, "".join(body))


def render_node(model: ReportModel, node: NodeReport, spec, bundle_dir: Path) -> str:
    from_page = bundle_dir / "systems" / page_name(node.structural_path, "html")
    body = [f"<h1>{_e(spec.title)} — {_e(node.structural_path)}</h1>",
            f"<p><a href=\"{_e(rel_href(from_page, bundle_dir / 'report.html'))}\">Master report</a></p>"]
    parent = node.structural_path.rsplit("/", 1)[0] if "/" in node.structural_path else None
    children = [n for n in model.nodes
                if n.structural_path.rsplit("/", 1)[0] == node.structural_path]
    nav = []
    if parent:
        target = bundle_dir / "systems" / page_name(parent, "html")
        nav.append(f"Parent: <a href=\"{_e(rel_href(from_page, target))}\">{_e(parent)}</a>")
    for child in children:
        target = bundle_dir / "systems" / page_name(child.structural_path, "html")
        nav.append(f"Child: <a href=\"{_e(rel_href(from_page, target))}\">{_e(child.structural_path)}</a>")
    if nav:
        body.append("<nav>" + "<br>".join(nav) + "</nav>")
    body.append(_node_section(node, from_page, bundle_dir))
    return _doc(f"{spec.title} — {node.structural_path}", "".join(body))
