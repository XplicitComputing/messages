"""
xcseq.gates -- the G-code family: deterministic findings that carry the exit status.

House Status semantics, shared with every AHI app: 0 Complete (green), 3 Warning (amber),
anything else Error (red). Nothing here is probabilistic -- a gate either fires on evidence in the
message or it does not.

Two gradings follow from the confirmed before/after semantics:

  * repeated algorithm names are **not** findings. Recursion and high-level iteration make
    duplication normal, so G5xx describes the *picture* (outliers worth flagging to a user) and never
    fails a gate;
  * an ordering conflict is hard only when it cannot be explained as loop-carried. An ancestor
    consuming data produced below it -- `equalization_loop` reading what its own descendant
    `force_equilibrium` writes -- is iteration, not a defect.
"""
from __future__ import annotations

import collections

from .ports import ambiguous_keys, candidate_pairs, unbound_inputs
from .project import execution_order, external_keys

# severities: ordered so aggregation is a simple max over ranks
SEV_ERROR, SEV_WARNING, SEV_INFO = "E", "W", "I"
_RANK = {SEV_INFO: 0, SEV_WARNING: 1, SEV_ERROR: 2}

# G5xx thresholds: the band in which a sequence stays comfortably readable.
# Exceeding one flags an outlier for the user; it never fails the model (§6).
NODE_BAND = 48
DEPTH_BAND = 4
ALGORITHM_BAND = 32
REPETITION_BAND = 3          # occurrences before grouping is offered rather than drawn node-by-node


class Finding:
    """One gate verdict: a code, a severity, and the evidence that produced it."""

    __slots__ = ("code", "sev", "message", "path")

    def __init__(self, code: str, sev: str, message: str, path: str = ""):
        self.code, self.sev, self.message, self.path = code, sev, message, path

    def __repr__(self) -> str:
        loc = f" @{self.path}" if self.path else ""
        return f"[{self.sev}] {self.code}{loc}: {self.message}"


def exit_status(findings) -> int:
    """Aggregate verdict under house Status semantics: error > warning > complete."""
    worst = max((_RANK[f.sev] for f in findings), default=0)
    return {0: 0, 1: 3, 2: 1}[worst]


def _subtree_executes_repeatedly(graph, path: str) -> bool:
    """True when anything inside `path`'s subtree runs more than once.

    Stored counters (`Command.exec_count`, concept.proto:80) are the evidence -- no name heuristics.
    A container whose body iterates turns ancestor-consumes-descendant-produce flow into a
    loop-carried dependency rather than an ordering violation.
    """
    scope = {path} | graph.descendants(path)
    return any(int(graph.nodes[p].command.exec_count) > 1
               for p in scope if p in graph.nodes and graph.nodes[p].command is not None)


def check_structure(graph) -> list:
    """G1xx -- the stored structure must be sound before anything else means anything."""
    out: list[Finding] = []

    # G101: cycles. Impossible by construction (protobuf nesting is a tree), so this fires only on
    # hand-edited files or sidecar-introduced sharing -- exactly when it matters.
    adj = graph.children()
    state: dict[str, int] = {}

    def dfs(p):
        state[p] = 1
        for q in adj.get(p, ()):
            if state.get(q) == 1:
                out.append(Finding("G101", SEV_ERROR, f"cycle in stored structure: {p} -> {q}", p))
            elif state.get(q, 0) == 0:
                dfs(q)
        state[p] = 2

    for p in graph.nodes:
        if state.get(p, 0) == 0:
            dfs(p)

    # G103: duplicate nonzero command ids, scoped *per script* -- matching house precedent (modelqa
    # M104 resets its seen-set inside the script loop). Ids are assigned within a solver session, so
    # two scripts each carrying id=1 is normal, not a collision.
    ids: dict[tuple[str, int], list[str]] = collections.defaultdict(list)
    for n in graph.commands():
        cid = int(n.command.id)
        if cid:                       # zero means 'unassigned', not a duplicate
            ids[(n.ident.path.split(".", 1)[0], cid)].append(n.ident.path)
    for (scr, cid), paths in ids.items():
        if len(paths) > 1:
            out.append(Finding("G103", SEV_ERROR,
                               f"duplicate Command.id {cid} at {len(paths)} nodes in {scr}",
                               paths[0]))

    for n in graph.commands():
        fn = n.command.function
        if not fn.name and (n.command.args_are_set or n.command.is_ready):
            out.append(Finding("G102", SEV_ERROR,
                               "empty function name while claiming args_are_set/is_ready",
                               n.ident.path))
        has_t, has_i = bool(n.command.region_type), bool(n.command.region_id)
        if has_t != has_i:
            out.append(Finding("G104", SEV_WARNING,
                               "region_type set without region_id (or vice versa)", n.ident.path))
    return out


def check_references(graph, system) -> list:
    """G2xx -- ports must resolve to something real."""
    external = external_keys(system)
    out: list[Finding] = []

    for path, pk in unbound_inputs(graph, external):
        out.append(Finding("G201", SEV_WARNING,
                           f"input {pk!r} bound to no producer and no source", path))

    for key, producers in ambiguous_keys(graph).items():
        out.append(Finding("G203", SEV_WARNING,
                           f"property key {key!r} produced by {len(producers)} commands "
                           f"(nearest-preceding policy applied)", producers[0]))
    return out


def check_order(graph, system) -> list:
    """G401 -- dataflow must not run against the computed execution order.

    This gate inspects *candidate* relations rather than resolved edges on purpose. The resolution
    policy draws only forward wiring (a producer that runs later cannot feed a consumer in one pass),
    so a loop-carried relation would otherwise be silently dropped before any gate could see it --
    hiding exactly the iteration this app exists to express.

    Hard only where producer attribution is unambiguous *and* the flow cannot be explained as
    iteration; everything else is annotated.
    """
    order = {p: i for i, p in enumerate(execution_order(graph))}
    ambig = ambiguous_keys(graph)
    out: list[Finding] = []
    seen: set[tuple[str, str]] = set()

    for pk, producer, consumer in candidate_pairs(graph, external_keys(system)):
        if producer.ident.path not in order or consumer.ident.path not in order:
            continue
        if order[producer.ident.path] <= order[consumer.ident.path]:
            continue                       # producer precedes consumer: sound
        key = (pk, consumer.ident.path)
        if key in seen:
            continue
        seen.add(key)
        loop_carried = _subtree_executes_repeatedly(graph, consumer.ident.path)
        ambiguous = len(ambig.get(pk, [])) > 1
        sev = SEV_WARNING if (loop_carried or ambiguous) else SEV_ERROR
        why = "loop-carried dependency" if loop_carried else (
            "ambiguous producer attribution" if ambiguous else "unexplained")
        out.append(Finding("G401", sev,
                           f"{pk!r}: consumer precedes producer ({why})",
                           consumer.ident.path))
    return out


def check_complexity(graph) -> list:
    """G5xx -- outliers worth flagging to a user, never failures.

    A 96-node, depth-6 mesh-generation sequence is legitimate; it simply cannot be read as one flat
    picture. These findings tell the editor to offer overview/collapse mode instead of rendering hair
    and calling it a defect.
    """
    cmds = graph.commands()
    out: list[Finding] = []

    n_nodes, max_depth = len(cmds), max((n.depth for n in cmds), default=0)
    algos = collections.Counter(n.algorithm for n in cmds if n.algorithm)
    outliers = {"nodes": (n_nodes, NODE_BAND), "depth": (max_depth, DEPTH_BAND),
                "algorithms": (len(algos), ALGORITHM_BAND)}
    exceeded = [f"{k}={v}>{band}" for k, (v, band) in outliers.items() if v > band]
    if exceeded:
        out.append(Finding("G501", SEV_INFO,
                           "complexity outlier -- overview mode recommended ("
                           + ", ".join(exceeded) + ")"))

    repeated = {a: c for a, c in algos.items() if c >= REPETITION_BAND}
    if repeated:
        top = sorted(repeated.items(), key=lambda kv: -kv[1])[:5]
        out.append(Finding("G502", SEV_INFO,
                           "recurring subsequences detected -- consider grouping ("
                           + ", ".join(f"{a}×{c}" for a, c in top) + ")"))
    return out


def run_gates(graph, system) -> list:
    """Every deterministic gate, in the order a user would want to read them."""
    from .dims import check_dimensions

    findings: list[Finding] = []
    findings += check_structure(graph)
    findings += check_references(graph, system)
    findings += check_order(graph, system)
    findings += check_dimensions(graph)      # G3xx: unit algebra along the keys that carry data
    findings += check_complexity(graph)      # informational last: describes, never blocks
    return findings
