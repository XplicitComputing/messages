"""Deterministic [xc-crosstalk] annotation of System.notes.

One block per system that declares couplings, listing each coupling's readiness
score and verdict. Re-running replaces the previous block in place (idempotent);
systems without couplings are untouched, and nothing is written when the block
would not change.
"""
from __future__ import annotations

from .couplings import CouplingView
from .xcschema import XcSystem, iter_systems, save_system

MARKER = "[xc-crosstalk]"


def _strip_block(notes: list[str]) -> list[str]:
    kept, in_block = [], False
    for line in notes:
        if line.startswith(MARKER):
            in_block = True
            continue
        if in_block and (line.startswith("  ") or line == ""):
            continue
        in_block = False
        kept.append(line)
    return kept


def annotate(tree: XcSystem, views: list[CouplingView],
             scores: dict[str, tuple[int, str]]) -> int:
    annotated = 0
    for node in iter_systems(tree):
        mine = [v for v in views if v.owner is node]
        if not mine or node.message is None:
            continue
        block = [MARKER + f" coupling readiness ({len(mine)} coupling(s))"]
        for v in sorted(mine, key=lambda v: v.name):
            score, verdict = scores.get(v.name, (None, "?"))
            block.append(f"  {v.name}: {score}/100 {verdict} (mode {v.mode})")
        notes = _strip_block(list(node.message.notes)) + block
        if list(node.message.notes) != notes:
            del node.message.notes[:]
            node.message.notes.extend(notes)
            save_system(node)
            annotated += 1
    return annotated
