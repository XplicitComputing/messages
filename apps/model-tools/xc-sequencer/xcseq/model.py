"""
xcseq.model -- the instruction graph: nodes, edges, and stable identity.

A Messages::System already *is* a graph; this module gives it an editable view without
inventing a competing data model. Two rules govern everything here:

  * **identity is structural.** `Command.id` is documented (concept.proto:83) as valid only
    within one server session, so it cannot anchor edits across saves. A node's identity is its
    path in the message tree -- 'script[0].sequence[3].before[1]' -- which names the same
    instruction every time an unchanged file is read. `id` is carried along as metadata only.
  * **edges come in two kinds and are never conflated.** Control edges are stored (sequence order,
    before/after composition); dataflow edges are derived from property-key matching. Rendering
    them alike would launder inference into fact.
"""
from __future__ import annotations

import collections
from dataclasses import dataclass, field

# edge kinds: the schema's own vocabulary, kept distinct on purpose
CONTROL = "control"      # stored in the message: sequence order or before/after nesting
DATAFLOW = "dataflow"    # derived from property-key producer -> consumer matching


@dataclass(frozen=True)
class NodeID:
    """Structural path of a Command within its System (see module docstring)."""
    path: str


@dataclass
class Node:
    """One instruction: a borrowed reference into the message, never a copy.

    Borrowing keeps the graph lossless by construction -- edits land on the very protobuf object
    that will be serialized, so untouched bytes survive (the app's conservation law).
    """
    ident: NodeID
    command: object = None
    depth: int = 0                 # nesting level under its script root
    parent: str | None = None      # path of the enclosing Command, if nested
    algorithm: str = ""            # Function.name, cached for reporting


@dataclass
class Edge:
    src: NodeID                    # producer / predecessor
    dst: NodeID                    # consumer / successor
    kind: str                      # CONTROL | DATAFLOW
    label: str = ""                # property-key for dataflow; 'sequence'/'nest' for control


@dataclass
class Graph:
    """Nodes keyed by path, plus the edge list that relates them."""
    nodes: dict[str, Node] = field(default_factory=dict)
    edges: list[Edge] = field(default_factory=list)

    # -- queries ---------------------------------------------------------- #

    def commands(self) -> list[Node]:
        """Nodes that actually carry a Command (script markers excluded)."""
        return [n for n in self.nodes.values() if n.command is not None]

    def children(self, kind: str = CONTROL) -> dict[str, list[str]]:
        """Adjacency by edge kind; control adjacency yields the containment tree."""
        adj: dict[str, list[str]] = collections.defaultdict(list)
        for e in self.edges:
            if e.kind == kind:
                adj[e.src.path].append(e.dst.path)
        return adj

    def descendants(self, path: str) -> set[str]:
        """Every node nested below `path` (control edges only).

        Used to recognise iteration: a container whose subtree executes repeatedly makes
        ancestor-consumes-descendant-produce flow *loop-carried*, not broken.
        """
        adj = self.children()
        seen: set[str] = set()
        stack = list(adj.get(path, ()))
        while stack:
            p = stack.pop()
            if p in seen:
                continue
            seen.add(p)
            stack.extend(adj.get(p, ()))
        return seen

    def ancestors(self, path: str) -> set[str]:
        """Chain of enclosing containers, innermost first."""
        out: set[str] = set()
        cur = self.nodes.get(path)
        while cur is not None and cur.parent:
            out.add(cur.parent)
            cur = self.nodes.get(cur.parent)
        return out

    def dataflow(self) -> list[Edge]:
        return [e for e in self.edges if e.kind == DATAFLOW]
