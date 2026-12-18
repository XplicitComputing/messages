"""
xcseq.layout -- renderer-agnostic placement of an instruction graph.

The schema's structure is a forest: `before`/`after` are containment, not references. So the honest
layout is a tidy tree over that forest -- leaves take consecutive slots, parents centre over their
children -- which guarantees non-overlap and mirrors how the message actually nests. Coordinates are
dimensionless slot units (a graph has no physical scale); the renderer maps them to pixels.

Execution order agrees with this placement rather than fighting it: `execution_order()` visits a node's
`before` children, then the node, then its `after` children, then the next sibling -- the same left-to-right
sweep a tidy tree produces. Temporal flow therefore reads across the page without a second coordinate system.

Collapse exists because of G501: a 96-node sequence is legitimate but unreadable as one flat picture. A folded
subtree becomes **one box occupying one column** -- not a box drawn on top of its still-visible children, which
would defeat the purpose while looking like it worked.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .model import CONTROL, DATAFLOW

# Geometry in slot units; the renderer maps these to pixels.
#
# Two orientations exist because a solver pipeline is not square. As a tidy tree this system runs ~4600px
# wide against ~750px tall, so fit-to-window shrinks it into an unreadable smear where six nesting levels
# are invisible -- exactly the complaint that prompted vertical flow. Vertical puts depth on X (levels read
# as columns) and order on Y: a tall, narrow canvas that suits a panel and scrolls the way reading does.
SLOT_W = 132          # horizontal orientation: pitch between adjacent leaves
ROW_H = 108           # horizontal orientation: pitch per nesting level
NODE_W = 116
NODE_H = 54

COL_W = 176           # vertical orientation: one column per nesting depth
ROW_V = 38            # vertical orientation: compact row pitch (outline density)
BOX_W_V = 158         # vertical orientation: box width
BOX_H_V = 28          # vertical orientation: box height

COLLAPSE_AT = 12      # subtrees larger than this fold into one summary node when auto-collapse is on


class Placed:
    """One drawn box: a command, or a collapsed subtree standing in for many."""

    __slots__ = ("path", "x", "y", "label", "algorithm", "collapsed",
                 "subtree_size", "depth", "severity", "w", "h")

    def __init__(self, path: str, x: int, y: int, label: str, algorithm: str,
                 collapsed: bool = False, subtree_size: int = 1, depth: int = 0,
                 severity: str = "", w: int = NODE_W, h: int = NODE_H):
        self.path, self.x, self.y = path, x, y
        self.label, self.algorithm = label, algorithm
        self.collapsed, self.subtree_size = collapsed, subtree_size
        self.depth, self.severity = depth, severity
        self.w, self.h = w, h

    def __repr__(self) -> str:
        kind = f"collapsed×{self.subtree_size}" if self.collapsed else "node"
        return f"Placed({self.label!r}, {kind}, x={self.x}, y={self.y})"


@dataclass
class LayoutEdge:
    src: str           # path of the source box (may be a collapsed summary)
    dst: str
    kind: str          # 'nest' | 'sequence' | 'dataflow'
    label: str = ""    # property key for dataflow edges


@dataclass
class Layout:
    boxes: list[Placed] = field(default_factory=list)
    edges: list[LayoutEdge] = field(default_factory=list)
    slots_wide: int = 0        # leaf columns consumed (horizontal) / rows used (vertical)
    rows_deep: int = 0         # nesting levels used
    collapsed_count: int = 0   # how many subtrees were folded away
    hidden_nodes: int = 0      # commands represented only by a summary box
    orientation: str = "horizontal"

    def width(self) -> float:
        if self.orientation == "vertical":
            return max((b.x + b.w for b in self.boxes), default=BOX_W_V) + SLOT_W
        return self.slots_wide * SLOT_W + NODE_W

    def height(self) -> float:
        if self.orientation == "vertical":
            return max((b.y + b.h for b in self.boxes), default=ROW_V) + ROW_V
        return (self.rows_deep + 1) * ROW_H + NODE_H



def _subtree_size(graph, path: str) -> int:
    """Commands in this node's subtree, inclusive of the node itself."""
    return 1 + len(graph.descendants(path))


def fold_set(graph, collapse_at: int = COLLAPSE_AT) -> set[str]:
    """Paths whose subtree is oversized enough to warrant folding.

    Public so every front end agrees on what 'oversized' means: the SVG renderer folds by this rule and
    the TUI opens with exactly these subtrees collapsed. Two definitions would drift, and a user who
    collapses something here should find it collapsed there too.

    Guards (both learned the hard way): folds never nest -- decided top-down -- and a **root is never
    folded**, since folding the root hides the entire pipeline, which is the opposite of overview mode.
    """
    children_of = _containment(graph)
    roots = {p for p, n in graph.nodes.items() if n.command is not None and n.parent is None}
    out: set[str] = set()

    def visit(path: str):
        if path in roots or not children_of.get(path):
            return
        if _subtree_size(graph, path) > collapse_at:
            out.add(path)
            return                      # descendants are hidden anyway; folds never nest
        for k in children_of[path]:
            visit(k)

    for r in sorted(roots):
        for k in children_of.get(r, ()):
            visit(k)
    return out


def vertical_rows(graph, folded: set[str] | None = None) -> list:
    """Pre-order outline of visible commands -- the same traversal the TUI uses.

    Kept here rather than imported from xcseq.tui so the dependency stays one-way (tui already depends on
    layout for fold_set); a cycle would make either module unimportable on its own.
    """
    folded = set(fold_set(graph)) if folded is None else set(folded)
    kids: dict[str, list[str]] = {}
    for n in graph.commands():
        if n.parent is not None:
            kids.setdefault(n.parent, []).append(n.ident.path)

    out: list[tuple] = []

    def visit(path: str, depth: int):
        node = graph.nodes[path]
        children = kids.get(path, [])
        is_folded = path in folded and bool(children)
        out.append((path, depth, node.algorithm or "<unnamed>", is_folded,
                    len(graph.descendants(path)) if is_folded else 0))
        if not is_folded:
            for k in children:
                visit(k, depth + 1)

    for r in sorted(p for p, n in graph.nodes.items()
                    if n.command is not None and n.parent is None):
        visit(r, 0)
    return out


def layout_vertical(graph, *, collapse: bool | None = None,
                    severities: dict[str, str] | None = None) -> Layout:
    """Outline-flow placement: depth on X, execution order on Y.

    Every visible command gets one row, so nothing is hidden by folding unless the caller folded it --
    which is what makes all six nesting levels *visible* rather than collapsed away. Edges reuse the same
    anchor logic as horizontal mode; only the geometry differs.
    """
    sev = severities or {}
    auto_folds = fold_set(graph) if collapse else set()
    out = Layout(orientation="vertical")

    # pass the fold set explicitly: vertical_rows() defaults to fold_set(), which would silently
    # re-fold everything even when the caller asked for full detail
    rows = vertical_rows(graph, auto_folds)
    for i, (path, depth, algorithm, is_folded, hidden) in enumerate(rows):
        node = graph.nodes[path]
        label = f"{algorithm}  (+{hidden} nested)" if is_folded else algorithm
        out.boxes.append(Placed(path, depth * COL_W, i * ROW_V, label, algorithm,
                                collapsed=is_folded,
                                subtree_size=1 + len(graph.descendants(path)),
                                depth=depth, severity=sev.get(path, ""),
                                w=BOX_W_V, h=BOX_H_V))

    # containment and sibling order come from the message; dataflow is derived (see attach_dataflow)
    for e in graph.edges:
        if e.src.path not in {b.path for b in out.boxes} or e.dst.path not in {b.path for b in out.boxes}:
            continue
        kind = "nest" if e.label == "nest" else ("sequence" if e.kind == CONTROL else e.kind)
        out.edges.append(LayoutEdge(e.src.path, e.dst.path,
                                    DATAFLOW if e.kind == DATAFLOW else kind, e.label))
    for e in graph.dataflow():
        paths = {b.path for b in out.boxes}
        if e.src.path in paths and e.dst.path in paths:
            out.edges.append(LayoutEdge(e.src.path, e.dst.path, DATAFLOW, e.label))

    out.slots_wide = len(out.boxes)
    out.rows_deep = max((b.depth for b in out.boxes), default=0)
    return out


def layout(graph, *, collapse: bool | None = None,
           collapse_at: int = COLLAPSE_AT, severities: dict[str, str] | None = None) -> Layout:
    """Place every visible command (or summary box) without overlap.

    `collapse` defaults to auto: fold oversized subtrees only when the graph is large enough that a flat
    picture would be unreadable -- i.e. exactly when G501 fires. `severities` maps node path -> worst gate
    severity ('E'/'W'/'I') so the renderer can colour without layout re-running gates; callers get it from
    `run_gates`, which keeps gating and drawing independent.
    """
    cmds = graph.commands()
    if collapse is None:
        collapse = len(cmds) > COLLAPSE_AT
    sev_by_path = severities or {}

    children_of = _containment(graph)
    roots = [p for p, n in graph.nodes.items()
             if n.command is not None and n.parent is None]
    roots.sort()                            # document order keeps the picture stable

    out = Layout()
    slot = 0                                # next free leaf column

    # the folding rule lives in fold_set() so every front end shares one definition
    auto_folds = fold_set(graph, collapse_at) if collapse else set()

    def folds(path: str) -> bool:
        return path in auto_folds

    def place(path: str, depth: int) -> Placed:
        nonlocal slot
        node = graph.nodes[path]
        size = _subtree_size(graph, path)

        if folds(path):
            # one column for the whole subtree; descendants are not drawn at all
            x = slot * SLOT_W
            slot += 1
            out.collapsed_count += 1
            out.hidden_nodes += size - 1
            box = Placed(path, x, depth * ROW_H,
                         f"{node.algorithm or '<unnamed>'}\n+{size - 1} nested",
                         node.algorithm, collapsed=True, subtree_size=size,
                         depth=depth, severity=sev_by_path.get(path, ""))
            out.boxes.append(box)
            return box

        kids = children_of.get(path, [])
        if kids:
            xs = [place(k, depth + 1).x for k in kids]
            x = (min(xs) + max(xs)) // 2     # centre over children
        else:
            x, slot = slot * SLOT_W, slot + 1

        box = Placed(path, x, depth * ROW_H, node.algorithm or "<unnamed>",
                     node.algorithm, collapsed=False, subtree_size=size,
                     depth=depth, severity=sev_by_path.get(path, ""))
        out.boxes.append(box)
        return box

    for r in roots:
        place(r, 0)

    # edges: containment and sibling order come from the message; dataflow is derived.
    visible = {b.path for b in out.boxes}

    def anchor(path: str) -> str:
        """Map a command to the box that draws it (a summary when collapsed)."""
        if path in visible:
            return path
        # walk up until we hit something drawn
        cur = graph.nodes.get(path)
        while cur is not None and cur.parent:
            if cur.parent in visible:
                return cur.parent
            cur = graph.nodes.get(cur.parent)
        return path

    for e in graph.edges:
        src, dst = anchor(e.src.path), anchor(e.dst.path)
        if src == dst or src not in visible or dst not in visible:
            continue                        # internal to a collapsed subtree: hidden by design
        out.edges.append(LayoutEdge(src, dst, "nest" if e.label == "nest" else "sequence",
                                    e.label))
    for e in graph.dataflow():
        src, dst = anchor(e.src.path), anchor(e.dst.path)
        if src != dst and src in visible and dst in visible:
            out.edges.append(LayoutEdge(src, dst, "dataflow", e.label))

    out.slots_wide = max(slot, 1)
    out.rows_deep = max((b.depth for b in out.boxes), default=0)
    return out


def _containment(graph) -> dict[str, list[str]]:
    """Direct children per node, in document order (before-children before after-children)."""
    kids: dict[str, list[str]] = {}
    for n in graph.commands():
        if n.parent is None:
            continue
        kids.setdefault(n.parent, []).append(n.ident.path)
    return kids
