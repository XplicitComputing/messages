"""Raw-text renderer: ASCII only, fixed-width tables, no markup.

Suitable for terminals, print, and CI logs. Carries the same facts as the
Markdown/HTML renderers; link targets appear as plain relative paths since
raw text cannot hyperlink.
"""
from __future__ import annotations

import os
from pathlib import Path

from .links import page_name, slug
from .inventory import NodeReport, ReportModel


def _table(headers: list[str], rows: list[list[str]], width: int) -> list[str]:
    cols = len(headers)
    widths = [len(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = min(max(widths[i], len(str(cell))), max(16, width // cols))
    def fmt(row):
        return " | ".join(str(c)[:widths[i]].ljust(widths[i]) for i, c in enumerate(row)).rstrip()
    out = [fmt(headers), "-+-" .join("-" * w for w in widths)]
    out.extend(fmt(r) for r in rows)
    return out


def _heading(text: str, width: int, level: int = 1) -> list[str]:
    bar = "=" if level == 1 else "-"
    return [text[:width], bar * min(len(text), width)]


def _node_lines(node: NodeReport, bundle_dir: Path, width: int) -> list[str]:
    lines = _heading(f"{node.structural_path} ({node.name})", width, 2)
    if node.xcs_path:
        rel = os.path.relpath(node.xcs_path, start=bundle_dir).replace(os.sep, "/")
        lines.append(f"source: {rel}")
        lines.append(f"page:   systems/{page_name(node.structural_path, 'text')}")
    m = node.meta
    if m:
        lines += _table(["meta", "value"], [
            ["owner", m.get("owner", "")], ["series", m.get("series", "")],
            ["iteration", str(m.get("iteration", 0))],
            ["length_units", m.get("length_units", "")],
            ["geometric_length_units", m.get("geometric_length_units", "")]], width)
    for script in node.scripts:
        lines.append(f"script {script['name']}: {script['command_count']} commands")
        if script["algorithms"]:
            lines.append("  order: " + ", ".join(script["algorithms"]))
        for kind, name, value in script["variables"]:
            lines.append(f"  var[{kind}] {name} = {value}")
    if node.physical_constants:
        pc = node.physical_constants
        lines.append(f"physical_constants {pc['name']} (length_units={pc['length_units']})")
        lines += _table(["channel", "components", "units", "values"],
                        [[c["name"], str(c["components"]), c["units"], repr(c["values"])[:40]]
                         for c in pc["channels"]], width)
    if node.models:
        lines.append("models: " + ", ".join(mo["name"] for mo in node.models))
    for geo in node.geometry:
        rel = os.path.relpath(geo.path, start=bundle_dir).replace(os.sep, "/")
        lines.append(f"geometry {geo.name} ({rel})")
        rows = [[label, str(c["count"]), repr(c["by_type"])] for label, c in geo.counts.items()]
        lines += _table(["container", "count", "by_type"], rows, width)
    if node.fields:
        lines.append("fields:")
        lines += _table(["series", "iter", "key", "comp", "units", "records", "assoc", "min", "max", "mean", "rms"],
                        [[f.series, str(f.iteration), f.name, str(f.components), f.units,
                          str(f.records), f.association,
                          repr(round(f.stats["min"], 6)), repr(round(f.stats["max"], 6)),
                          repr(round(f.stats["mean"], 6)), repr(round(f.stats["rms"], 6))]
                         for f in node.fields], width)
    return lines


def render_master(model: ReportModel, spec, bundle_dir: Path) -> str:
    w = spec.text_width
    lines = _heading(spec.title, w)
    lines.append(f"root: {model.root_path}   nodes: {len(model.nodes)}   inputs: {len(model.inputs)}")
    lines += _heading("System tree", w, 2)
    for node in model.nodes:
        depth = node.structural_path.count("/")
        lines.append(f"{'  ' * depth}- {node.structural_path}  [systems/{page_name(node.structural_path, 'text')}]"
                     f"  ({'fallback' if node.is_fallback else 'current'} .xcs)")
    for node in model.nodes:
        lines += _node_lines(node, bundle_dir, w)
    lines += _heading("Findings", w, 2)
    for f in sorted(model.findings, key=lambda x: (int(x.severity), x.code)):
        lines.append(f"[{f.code}] sev={int(f.severity)} {f.subject}: {f.message}")
    if not model.findings:
        lines.append("(none)")
    return "\n".join(lines) + "\n"


def render_node(model: ReportModel, node: NodeReport, spec, bundle_dir: Path) -> str:
    w = spec.text_width
    lines = _heading(f"{spec.title} — {node.structural_path}", w)
    lines.append(f"master report: ../report.txt")
    lines += _node_lines(node, bundle_dir, w)
    return "\n".join(lines) + "\n"
