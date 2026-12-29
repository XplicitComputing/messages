"""Bundle verification: re-hash inputs, re-resolve every link.

Reads only the bundle (manifest.cfg + rendered pages). A single flipped byte
in any input or a broken href fails loudly — X504 for digests, X505 for links.
"""
from __future__ import annotations

import re
from pathlib import Path

from .codes import Finding, Severity
from .manifest import sha256_file
from .spec import parse_cfg

_HREF_HTML = re.compile(r'href="([^"]+)"')
_LINK_MD = re.compile(r'\[[^\]]*\]\(([^)]+)\)')


def _check_links(bundle_dir: Path) -> list[Finding]:
    findings: list[Finding] = []
    for page in sorted(list(bundle_dir.rglob("*.html")) + list(bundle_dir.rglob("*.md"))):
        text = page.read_text(encoding="utf-8", errors="replace")
        hrefs = _HREF_HTML.findall(text) if page.suffix == ".html" else _LINK_MD.findall(text)
        for href in hrefs:
            target, _, frag = href.partition("#")
            if not target or "://" in href or href.startswith(("mailto:", "data:")):
                continue  # pure anchor or external — bundles contain neither by design
            resolved = (page.parent / target).resolve()
            if not resolved.exists():
                findings.append(Finding("X505", Severity.ERROR,
                                        f"broken link {href!r} in {page.relative_to(bundle_dir)}",
                                        subject=str(page)))
    return findings


def check_bundle(bundle_dir: Path) -> list[Finding]:
    bundle_dir = Path(bundle_dir)
    manifest_path = bundle_dir / "manifest.cfg"
    if not manifest_path.exists():
        return [Finding("X504", Severity.ERROR, f"no manifest.cfg in {bundle_dir}",
                        subject=str(bundle_dir))]
    values = parse_cfg(manifest_path)
    findings: list[Finding] = []
    i = 0
    while f"input.{i}.path" in values:
        rel, digest = values[f"input.{i}.path"], values.get(f"input.{i}.sha256", "")
        target = bundle_dir / str(rel)
        if not target.exists():
            findings.append(Finding("X504", Severity.ERROR,
                                    f"manifest input missing: {rel}", subject=str(target)))
        elif sha256_file(target) != digest:
            findings.append(Finding("X504", Severity.ERROR,
                                    f"digest mismatch for {rel} (input changed since build)",
                                    subject=str(target)))
        i += 1
    if not any(k.startswith("input.") for k in values):
        findings.append(Finding("X504", Severity.WARNING, "manifest records no inputs",
                                subject=str(manifest_path)))
    findings.extend(_check_links(bundle_dir))
    return findings
