"""Tree discovery: System.children -> directories, recursively.

Child <name> resolves to <parent-dir>/<name>/<name>.xcs (verified on Demo4a).
A dotfile fallback .<name>.xcs is usable but flagged (X105). Cycles and
missing children are findings, never crashes. Meta.uid is session-scoped and
is never used as identity — structural path + file digest are.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .codes import Finding, Severity
from .loaders import LoadError, load_system


@dataclass
class Node:
    structural_path: str            # "Demo4a/demo4/Actuator" — identity
    directory: Path
    xcs_path: Path | None = None
    message: object | None = None   # concept_pb2.System when parsed
    is_fallback: bool = False       # loaded from a dotfile fallback
    children: list["Node"] = field(default_factory=list)

    @property
    def name(self) -> str:
        if self.message is not None and self.message.meta.name:
            return self.message.meta.name
        return self.directory.name


def _resolve_root(root: Path) -> tuple[Path, Path]:
    """Accept a .xcs file or a system directory; return (directory, xcs path)."""
    if root.is_file():
        return root.parent, root
    stem = root.name
    for cand in (root / f"{stem}.xcs", root / f".{stem}.xcs"):
        if cand.exists():
            return root, cand
    others = sorted(p for p in root.glob("*.xcs") if not p.name.startswith("."))
    if others:
        return root, others[0]
    raise LoadError(f"{root}: no .xcs file found")


def discover(root: Path) -> tuple[Node, list[Finding]]:
    findings: list[Finding] = []
    directory, xcs_path = _resolve_root(Path(root))
    root_node = _visit(directory, xcs_path, "", findings, seen=set())
    return root_node, findings


def _visit(directory: Path, xcs_path: Path, parent_path: str,
           findings: list[Finding], seen: set[str]) -> Node:
    structural = f"{parent_path}/{directory.name}" if parent_path else directory.name
    node = Node(structural_path=structural, directory=directory,
                xcs_path=xcs_path, is_fallback=xcs_path.name.startswith("."))
    key = str(directory.resolve())
    if key in seen:
        findings.append(Finding("X102", Severity.ERROR,
                                f"cycle in children graph at {structural}",
                                subject=structural))
        return node
    seen.add(key)
    try:
        node.message = load_system(xcs_path)
    except LoadError as exc:
        findings.append(Finding("X103", Severity.ERROR, str(exc), subject=structural))
        return node
    if node.is_fallback:
        findings.append(Finding("X105", Severity.WARNING,
                                f"no current .xcs; dotfile fallback used for {structural}",
                                subject=str(xcs_path)))
    seen_names: set[str] = set()
    for child_name in list(node.message.children):
        if child_name in seen_names:
            findings.append(Finding("X102", Severity.ERROR,
                                    f"duplicate child name {child_name!r} under {structural}",
                                    subject=structural))
            continue
        seen_names.add(child_name)
        child_dir = directory / child_name
        cand = child_dir / f"{child_name}.xcs"
        fallback = child_dir / f".{child_name}.xcs"
        if cand.exists():
            node.children.append(_visit(child_dir, cand, structural, findings, seen))
        elif fallback.exists():
            node.children.append(_visit(child_dir, fallback, structural, findings, seen))
        else:
            findings.append(Finding("X101", Severity.WARNING,
                                    f"child {child_name!r} named by {structural} but "
                                    f"{child_dir}/{child_name}.xcs does not exist",
                                    subject=structural))
    return node


def iter_nodes(node: Node):
    yield node
    for child in node.children:
        yield from iter_nodes(child)
