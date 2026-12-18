"""
xcseq.project -- projection P: a Messages::System onto an editable instruction graph.

The schema already stores the graph (concept.proto:91-92 `before`/`after`, :111 `sequence`);
this module reads it without rewriting it. Nodes borrow their Command from the live message, so
the projection is lossless by construction and injection I is simply "write the edits back" --
there is no intermediate to lose fidelity in.

Execution semantics live in exactly one function, `execution_order()`. Per the schema author:
before/after are optional solver sequences that make the pipeline recursive or iterative at a high
level, typically called once before and/or after the sequence at hand. Should Command-level
invocation ever need to differ from Script-level, this is the single line to change -- not the
gates built on top of it.
"""
from __future__ import annotations

import collections

from .model import CONTROL, DATAFLOW, Edge, Graph, Node, NodeID  # noqa: F401 (re-exported)


def project(system) -> Graph:
    """Walk Script.sequence and recursive before/after into nodes + control edges.

    Nesting is containment (one 'nest' edge parent->child); consecutive siblings in a sequence are
    ordered (one 'sequence' edge). Dataflow is deliberately absent here -- it is derived separately
    under an explicit resolution policy, so inference can never be mistaken for stored structure.
    """
    g = Graph()

    def walk(cmd, path: str, depth: int, parent: str | None):
        g.nodes[path] = Node(NodeID(path), cmd, depth, parent,
                             algorithm=cmd.function.name)
        if parent is not None:
            g.edges.append(Edge(NodeID(parent), NodeID(path), CONTROL, "nest"))
        for i, ch in enumerate(list(cmd.before)):
            walk(ch, f"{path}.before[{i}]", depth + 1, path)
        for i, ch in enumerate(list(cmd.after)):
            walk(ch, f"{path}.after[{i}]", depth + 1, path)

    def walk_script(sc, prefix: str):
        # Script.before/after are singular sub-solvers (concept.proto:113-114) that run once around
        # the sequence at hand -- composition, not repetition.
        if sc.HasField("before"):
            for j, cmd in enumerate(sc.before.sequence):
                walk(cmd, f"{prefix}.before.sequence[{j}]", 0, None)
        prev = None
        for j, cmd in enumerate(sc.sequence):
            p = f"{prefix}.sequence[{j}]"
            walk(cmd, p, 0, None)
            if prev is not None:
                g.edges.append(Edge(NodeID(prev), NodeID(p), CONTROL, "sequence"))
            prev = p
        if sc.HasField("after"):
            for j, cmd in enumerate(sc.after.sequence):
                walk(cmd, f"{prefix}.after.sequence[{j}]", 0, None)

    for si, sc in enumerate(system.script):
        walk_script(sc, f"script[{si}]")
    return g


def execution_order(g: Graph) -> list[str]:
    """Canonical execution order implied by before/after composition.

        exec(S) = exec(S.before) ++ S.sequence ++ exec(S.after)
        exec(C) = exec(C.before) ++ C.body     ++ exec(C.after)      # recursing on both

    Because sub-solvers and nested commands compose by the same rule, recursion yields a *total*
    order computable statically -- which is why ordering findings are genuine evidence rather than
    artifacts of inference. Iteration arises from composition; it never requires a cycle in stored
    structure.
    """
    # Partition each node's control edges once, by label: nesting (`nest`) versus document order
    # (`sequence`). Classifying per lookup would make this O(E^2).
    before_of: dict[str, list[str]] = collections.defaultdict(list)
    after_of: dict[str, list[str]] = collections.defaultdict(list)
    next_of: dict[str, str] = {}
    for e in g.edges:
        if e.kind != CONTROL:
            continue
        if e.label == "nest" and ".before[" in e.dst.path:
            before_of[e.src.path].append(e.dst.path)
        elif e.label == "nest":
            after_of[e.src.path].append(e.dst.path)
        elif e.label == "sequence":
            next_of[e.src.path] = e.dst.path

    order: list[str] = []
    seen: set[str] = set()

    def visit(path: str):
        # Stored structure is acyclic by construction; the guard only defends against a hand-edited
        # file, and G101 reports that case rather than hanging here.
        if path in seen:
            return
        seen.add(path)
        for b in before_of.get(path, ()):
            visit(b)
        order.append(path)              # the instruction runs after its `before`
        for a in after_of.get(path, ()):
            visit(a)
        nxt = next_of.get(path)
        if nxt is not None:
            visit(nxt)

    roots = sorted(p for p, n in g.nodes.items()
                   if n.command is not None and n.parent is None)
    for r in roots:                     # document order among roots
        visit(r)
    return order


def external_keys(system) -> set[str]:
    """Property keys supplied from outside the algorithm chain.

    Script Variables (int/bool/double/string parallel arrays) and per-Command data vectors are
    bindings, not products; treating them as producers would fabricate edges.
    """
    out: set[str] = set()
    for sc in system.script:
        v = sc.variables
        out |= set(v.double_names) | set(v.int_names)
        out |= set(v.bool_names) | set(v.string_names)
    return out


def attach_dataflow(g: Graph, system, resolve) -> list[Edge]:
    """Derive dataflow edges by property-key producer -> consumer matching.

    `resolve` is the policy from xcseq.ports: it decides which producer feeds a consumer when
    several emit the same key, and reports ambiguity instead of hiding it. Keys bound to script
    Variables or Command.data count as externally supplied and are excluded, so only genuine
    algorithm-to-algorithm flux appears in the graph.
    """
    external = external_keys(system)
    producers: dict[str, list[Node]] = collections.defaultdict(list)
    for n in g.commands():
        for o in n.command.function.outputs:
            if o not in external:
                producers[o].append(n)

    order_index = {p: i for i, p in enumerate(execution_order(g))}
    edges: list[Edge] = []
    for consumer in g.commands():
        bound_here = {v.name for v in consumer.command.data.data}
        for pk in consumer.command.function.inputs:
            if pk in external or pk in bound_here:
                continue
            cands = producers.get(pk, [])
            if not cands:
                continue                      # unbound input: a gate finding (G201), not an edge
            src = resolve(cands, consumer, order_index)
            if src is not None and src.ident.path != consumer.ident.path:
                edges.append(Edge(src.ident, consumer.ident, DATAFLOW, pk))
    return edges
