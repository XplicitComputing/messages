"""Report configuration: flat dotted .cfg <key>=<value> pairs only.

No TOML, JSON, or YAML specs. The codec mirrors the house dialect (converge /
sweep): whole-line # or ; comments, type inferred from the literal. Unknown
keys are X501 warnings and ignored — forward compatibility by design.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field as dc_field
from pathlib import Path

from .codes import Finding, Severity

_LINE = re.compile(r"^\s*([A-Za-z_][\w.\-/]*)\s*=\s*(.*?)\s*$")
KNOWN_PREFIXES = ("report.", "section.", "format.", "text.", "markdown.", "html.", "link.")
ALL_FORMATS = ["text", "markdown", "html", "json"]
ALIASES = {"txt": "text", "md": "markdown", "htm": "html"}


def infer(text: str):
    t = text.strip().strip('"').strip("'")
    low = t.lower()
    if low in ("true", "false"):
        return low == "true"
    try:
        return int(t)
    except ValueError:
        pass
    try:
        return float(t)
    except ValueError:
        return t


def parse_cfg(path: Path) -> dict[str, object]:
    values: dict[str, object] = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", ";")):
            continue
        m = _LINE.match(line)
        if m:  # non-matching lines (e.g. [section] headers) are skipped by design
            values[m.group(1)] = infer(m.group(2))
    return values


@dataclass
class ReportSpec:
    title: str = "XC-Messages report"
    root: Path | None = None
    iterations: str = "latest"          # latest | all | 0,2,3 (v1: all series inventoried; policy recorded)
    formats: list[str] = dc_field(default_factory=lambda: list(ALL_FORMATS))
    text_width: int = 100
    markdown_toc: bool = True
    html_toc: bool = True
    link_assets: str = "source"         # source (link in place) | copy (deferred)
    sections: dict = dc_field(default_factory=dict)   # section id -> {include, systems, fields, reduce}
    raw: dict = dc_field(default_factory=dict)


def load_spec(path: Path) -> tuple[ReportSpec, list[Finding]]:
    findings: list[Finding] = []
    raw = parse_cfg(path)
    for key in raw:
        if not key.startswith(KNOWN_PREFIXES):
            findings.append(Finding("X501", Severity.WARNING,
                                    f"unknown spec key {key!r} ignored", subject=str(path)))
    spec = ReportSpec(raw=raw)
    if isinstance(raw.get("report.title"), str):
        spec.title = raw["report.title"]
    if isinstance(raw.get("report.root"), str):
        spec.root = (Path(path).parent / raw["report.root"]).resolve()
    if isinstance(raw.get("report.iterations"), str):
        spec.iterations = raw["report.iterations"]
    for fmt in ALL_FORMATS:
        value = raw.get(f"format.{fmt}")
        if isinstance(value, bool) and not value:
            if fmt in spec.formats:
                spec.formats.remove(fmt)
    if isinstance(raw.get("text.width"), int):
        spec.text_width = max(40, raw["text.width"])
    if isinstance(raw.get("markdown.toc"), bool):
        spec.markdown_toc = raw["markdown.toc"]
    if isinstance(raw.get("html.toc"), bool):
        spec.html_toc = raw["html.toc"]
    if isinstance(raw.get("link.assets"), str) and raw["link.assets"] in ("source", "copy"):
        spec.link_assets = raw["link.assets"]
    for key, value in raw.items():
        parts = key.split(".")
        if len(parts) >= 3 and parts[0] == "section":
            spec.sections.setdefault(parts[1], {})[parts[2]] = value
    return spec, findings


def resolve_formats(cli_formats: list[str] | None, spec: ReportSpec) -> list[str]:
    """CLI --format flags win over cfg format.* keys; default is all formats."""
    if not cli_formats:
        return [f for f in ALL_FORMATS if f in spec.formats]
    out: list[str] = []
    for item in cli_formats:
        for token in str(item).replace(",", " ").split():
            fmt = ALIASES.get(token.lower(), token.lower())
            if fmt not in ALL_FORMATS:
                raise ValueError(f"unknown --format {token!r} (choose from: {', '.join(ALL_FORMATS)})")
            if fmt not in out:
                out.append(fmt)
    return out
