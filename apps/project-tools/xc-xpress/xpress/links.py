"""Link model: page slugs, relative hrefs, stable anchors.

One home for all linking so renderers never hand-build hrefs. Every link is
relative to the linking page's directory; no absolute paths, no external URLs.
Source assets are linked in place (never copied) — see PLAN §6.4.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

_EXT = {"text": ".txt", "markdown": ".md", "html": ".html"}


def slug(structural_path: str) -> str:
    """Demo4a/demo4/Actuator -> Demo4a__demo4__Actuator (collision-free)."""
    return re.sub(r"[^A-Za-z0-9]+", "_", structural_path).strip("_")


def page_name(structural_path: str, fmt: str) -> str:
    return f"{slug(structural_path)}{_EXT[fmt]}"


def anchor(section: str, structural_path: str | None = None) -> str:
    base = section.lower().replace(" ", "-")
    return f"{base}-{slug(structural_path)}" if structural_path else base


def rel_href(from_file: Path, to_file: Path) -> str:
    """Relative href from one bundle file to another (posix separators)."""
    return os.path.relpath(to_file, start=from_file.parent).replace(os.sep, "/")


def asset_href(bundle_root: Path, from_page: Path, source_path: Path) -> str:
    """Relative href from a bundle page to an input file outside the bundle."""
    return os.path.relpath(source_path, start=from_page.parent).replace(os.sep, "/")
