"""Markdown renderer (common subset only): headings, tables, links, fences.

Links to per-system pages and source assets are computed by links.py and are
relative to the page being rendered. Raw-text parity: same facts as render_text.
"""
from __future__ import annotations

from pathlib import Path

from .links import anchor, asset_href, page_name, rel_href
from .inventory import NodeReport, ReportModel


def _esc(text) -> str:
    return str(text).replace("|", "\\|")


def _table(headers: list[str], rows: list[list]) -> list[str]:
    out = ["| " + " | ".join(_esc(h) for h in headers) + " |",
           "|" + "|".join("---" for _ in headers) + "|"]
    out += ["| " + " | ".join(_esc(c) for c in row) + " |" for row in rows]
    return out


def _node_section(model: ReportModel, node: NodeReport, from_page: Path,
                  bundle_dir: Path) -> list[str]:
    lines = [f"## {node.structural_path} (`{node.name}`)", ""]
    if node.xcs_path:
        href = asset_href(bundle_dir, from_page, node.xcs_path)
        lines.append(f"Source: [{node.xcs_path.name}]({href})"
                     + (" *(dotfile fallback)*" if node.is_fallback else ""))
        lines.append("")
    m = node.meta
    if m:
        lines += _table(["meta", "value"], [
            ["owner", m.get("owner", "")], ["series", m.get("series", "")],
            ["iteration", m.get("iteration", 0)],
            ["length_units", m.get("length_units", "")],
            ["geometric_length_units", m.get("geometric_length_units", "")]],)
        lines.append("")
    for script in node.scripts:
        lines.append(f"### Script `{script['name']}` — {script['command_count']} commands")
        if script["algorithms"]:
            lines.append("Execution order: " + ", ".join(f"`{a}`" for a in script["algorithms"]))
        if script["variables"]:
            lines += _table(["kind", "name", "value"],
                            [[k, n, v] for k, n, v in script["variables"]])
        lines.append("")
    if node.physical_constants:
        pc = node.physical_constants
        lines.append(f"### Physical constants `{pc['name']}` (length_units={pc['length_units']})")
        lines += _table(["channel", "components", "units", "values"],
                        [[c["name"], c["components"], c["units"], repr(c["values"])]
                         for c in pc["channels"]])
        lines.append("")
    if node.models:
        lines.append("Models: " + ", ".join(f"`{mo['name']}`" for mo in node.models))
        lines.append("")
    for geo in node.geometry:
        href = asset_href(bundle_dir, from_page, geo.path)
        lines.append(f"### Geometry [{geo.name}]({href})")
        lines += _table(["container", "count", "by_type", "by_id"],
                        [[label, c["count"], repr(c["by_type"]), repr(c["by_id"])]
                         for label, c in geo.counts.items()])
        lines.append("")
    if node.fields:
        lines.append("### Fields")
        rows = []
        for f in node.fields:
            href = asset_href(bundle_dir, from_page, f.path)
            rows.append([f.series, f.iteration, f"[{f.name}]({href})", f.components,
                         f.units, f.records, f.association,
                         repr(round(f.stats["min"], 6)), repr(round(f.stats["max"], 6)),
                         repr(round(f.stats["mean"], 6)), repr(round(f.stats["rms"], 6))])
        lines += _table(["series", "iter", "key", "comp", "units", "records",
                         "association", "min", "max", "mean", "rms"], rows)
        lines.append("")
    return lines


def render_master(model: ReportModel, spec, bundle_dir: Path) -> str:
    from_page = bundle_dir / "report.md"
    lines = [f"# {spec.title}", "",
             f"Root: `{model.root_path}` · nodes: {len(model.nodes)} · inputs: {len(model.inputs)}", ""]
    if spec.markdown_toc:
        lines += ["## Contents", ""]
        for node in model.nodes:
            target = bundle_dir / "systems" / page_name(node.structural_path, "markdown")
            lines.append(f"- [{node.structural_path}]({rel_href(from_page, target)})")
        lines += ["- [Findings](#findings)", ""]
    lines += ["## System tree", ""]
    for node in model.nodes:
        depth = node.structural_path.count("/")
        target = bundle_dir / "systems" / page_name(node.structural_path, "markdown")
        lines.append(f"{'  ' * depth}- [{node.structural_path}]({rel_href(from_page, target)})"
                     + (" *(fallback .xcs)*" if node.is_fallback else ""))
    lines.append("")
    for node in model.nodes:
        lines += _node_section(model, node, from_page, bundle_dir)
    lines += ["## Findings", ""]
    if model.findings:
        lines += _table(["code", "severity", "subject", "message"],
                        [[f.code, int(f.severity), f.subject, f.message]
                         for f in sorted(model.findings, key=lambda x: (int(x.severity), x.code))])
    else:
        lines.append("(none)")
    return "\n".join(lines) + "\n"


def render_node(model: ReportModel, node: NodeReport, spec, bundle_dir: Path) -> str:
    from_page = bundle_dir / "systems" / page_name(node.structural_path, "markdown")
    lines = [f"# {spec.title} — {node.structural_path}", "",
             f"[Master report]({rel_href(from_page, bundle_dir / 'report.md')})", ""]
    parent = node.structural_path.rsplit("/", 1)[0] if "/" in node.structural_path else None
    children = [n for n in model.nodes
                if n.structural_path.rsplit("/", 1)[0] == node.structural_path]
    if parent:
        target = bundle_dir / "systems" / page_name(parent, "markdown")
        lines.append(f"Parent: [{parent}]({rel_href(from_page, target)})")
    for child in children:
        target = bundle_dir / "systems" / page_name(child.structural_path, "markdown")
        lines.append(f"Child: [{child.structural_path}]({rel_href(from_page, target)})")
    if parent or children:
        lines.append("")
    lines += _node_section(model, node, from_page, bundle_dir)
    return "\n".join(lines) + "\n"
