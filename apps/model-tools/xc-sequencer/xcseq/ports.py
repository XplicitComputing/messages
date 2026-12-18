"""
xcseq.ports -- property keys, and the policy that decides who feeds whom.

A property-key is a property tag plus optional modifier stages joined by '|' (and ',')
-- ICCFD11-2022-0802 §4.1 -- so 'Distance|Gradient' is one key with two stages, not two keys.
Parsing keeps the stages intact because they carry dimensional meaning later (M5).

The resolution policy exists because producers are *not* unique: in the measured mesh-gen system
four commands emit 'Distance'. Guessing silently would fabricate edges, so this module resolves by
a stated rule and reports every ambiguity for G203 to surface.
"""
from __future__ import annotations

import re

# stage delimiters used when serializing property keys across sessions (§4.1)
_STAGE_SPLIT = re.compile(r"[|,]")


def parse_pk(pk: str) -> tuple[str, ...]:
    """Split a serialized property-key into (property, *modifiers).

    Empty stages are dropped so 'A||B' and 'A|B' agree; the base key is stage 0.
    """
    return tuple(s for s in _STAGE_SPLIT.split(pk or "") if s)


def format_pk(stages) -> str:
    """Inverse of parse_pk: stages joined by the canonical '|' delimiter."""
    return "|".join(stages)


def base_key(pk: str) -> str:
    """The property stage alone -- 'Distance|Gradient' -> 'Distance'.

    Used for dimensional grouping (M5): modifiers transform dimensions, they do not change which
    physical quantity is at stake.
    """
    stages = parse_pk(pk)
    return stages[0] if stages else ""


def nearest_preceding(candidates, consumer, order_index: dict[str, int]):
    """Resolution policy: the producer closest *before* the consumer in execution order.

    Rationale: a key cannot be consumed before it is produced within one pass, so among candidates
    that precede the consumer we take the nearest -- the same rule an engineer would apply by eye.
    Candidates running later are excluded rather than trusted; if none precedes, the edge is left to
    the gates (G201/G401) instead of being invented.
    """
    ci = order_index.get(consumer.ident.path)
    best, best_dist = None, None
    for n in candidates:
        pi = order_index.get(n.ident.path)
        if pi is None:
            continue
        if ci is not None and pi > ci:      # produced after consumption: cannot feed it here
            continue
        dist = (ci - pi) if ci is not None else 0
        if best_dist is None or dist < best_dist:
            best, best_dist = n, dist
    return best


def ambiguous_keys(graph) -> dict[str, list[str]]:
    """Keys emitted by more than one command -- the raw material for G203.

    Reported as {key: [producer paths]} so a user can see *which* commands collide rather than
    being told only that something is ambiguous.
    """
    out: dict[str, list[str]] = {}
    for n in graph.commands():
        for o in n.command.function.outputs:
            out.setdefault(o, []).append(n.ident.path)
    return {k: v for k, v in out.items() if len(v) > 1}


def candidate_pairs(graph, external: set[str]):
    """Every (key, producer, consumer) relation the message asserts, in any order.

    Resolution decides which producer *feeds* a consumer; this reports what was asserted at all.
    The distinction matters for gating: a loop-carried flow is real structure that the forward-only
    policy will not draw as an edge, so gates must consult candidates or they would never see
    iteration to annotate.
    """
    producers: dict[str, list] = {}
    for n in graph.commands():
        for o in n.command.function.outputs:
            if o not in external:
                producers.setdefault(o, []).append(n)

    out = []
    for consumer in graph.commands():
        bound_here = {v.name for v in consumer.command.data.data}
        for pk in consumer.command.function.inputs:
            if pk in external or pk in bound_here:
                continue
            for producer in producers.get(pk, ()):
                if producer.ident.path != consumer.ident.path:
                    out.append((pk, producer, consumer))
    return out


def unbound_inputs(graph, external: set[str]) -> list[tuple[str, str]]:
    """Inputs bound to no producer and no external source -- the raw material for G201.

    A key produced anywhere in the graph, or supplied by script Variables / Command data, is
    considered bound; anything else is a port left hanging.
    """
    produced = {o for n in graph.commands() for o in n.command.function.outputs}
    out: list[tuple[str, str]] = []
    for n in graph.commands():
        bound_here = {v.name for v in n.command.data.data}
        for pk in n.command.function.inputs:
            if pk not in produced and pk not in external and pk not in bound_here:
                out.append((n.ident.path, pk))
    return out
