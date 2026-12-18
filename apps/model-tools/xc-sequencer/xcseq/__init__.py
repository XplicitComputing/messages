"""
xcseq -- instruction sequences as connected graphs, over the open XC-Messages schema.

The public surface is deliberately small: load a System, project it to a graph, gate it, edit or
render it. Everything derives from the four canonical protos -- no schema changes, no competing data
model (§1 of the plan).
"""
from __future__ import annotations

import json
import os

from .edit import (Change, EditError, add_to_sequence, bind_region, declare_port,
                   new_command, nest, remove, rename_command, resolve)
from .gates import (ALGORITHM_BAND, DEPTH_BAND, NODE_BAND, SEV_ERROR, SEV_INFO,
                    SEV_WARNING, Finding, check_complexity, check_order, check_references,
                    check_structure, exit_status, run_gates)
from .dims import STAGE_UNITS, Evidence, check_dimensions, expected_for_stages, key_units
from .layout import (BOX_H_V, BOX_W_V, COLLAPSE_AT, COL_W, NODE_H, NODE_W, ROW_H, ROW_V,
                     SLOT_W, Layout, Placed, layout, layout_vertical)
from .render_svg import render
from .model import CONTROL, DATAFLOW, Edge, Graph, Node, NodeID
from .ports import (ambiguous_keys, base_key, candidate_pairs, format_pk, nearest_preceding,
                    parse_pk, unbound_inputs)
from .project import attach_dataflow, execution_order, external_keys, project

__version__ = "0.3.0"


class SequencerError(Exception):
    """A file could not be read as a Messages::System."""


def load_system(path: str):
    """Load a System from binary *.xcs or the JSON form xc-viz ships.

    Both encodings are first-class in XC-Messages (docs §I: '*.xcs or *.json'), so the app accepts
    either without conversion -- and returns the live message, which edits mutate in place so
    untouched bytes survive serialization.
    """
    try:
        from google.protobuf import json_format
        import concept_pb2
    except ImportError as exc:                      # pragma: no cover - environment guard
        raise SequencerError(
            f"protobuf bindings unavailable ({exc}); regenerate with python3 bindings/build.py")

    if not os.path.isfile(path):
        raise SequencerError(f"no such file: {path}")
    with open(path, "rb") as fh:
        raw = fh.read()
    system = concept_pb2.System()
    try:
        if path.endswith(".json"):
            json_format.ParseDict(json.loads(raw.decode()), system)
        else:
            system.ParseFromString(raw)
    except Exception as exc:
        raise SequencerError(f"{path} is not a readable Messages::System: {exc}")
    return system


def save_system(system, path: str) -> None:
    """Serialize back in the encoding it arrived in (surgical writes only)."""
    from google.protobuf import json_format
    if path.endswith(".json"):
        open(path, "w").write(json_format.MessageToJson(system, preserving_proto_field_name=False))
    else:
        with open(path, "wb") as fh:
            fh.write(system.SerializeToString())


def build_graph(system):
    """Project a System and attach derived dataflow edges under the stated policy."""
    g = project(system)
    order = {p: i for i, p in enumerate(execution_order(g))}
    g.edges.extend(attach_dataflow(
        g, system,
        lambda cands, cons, _oi: nearest_preceding(cands, cons, order)))
    return g


_SEV_RANK = {SEV_INFO: 0, SEV_WARNING: 1, SEV_ERROR: 2}


def severities_by_path(findings) -> dict:
    """Worst gate severity per node path -- what the renderer colours by.

    Kept here so layout and rendering stay independent of gating: they receive a plain mapping
    rather than calling gates themselves, which would couple drawing to audit semantics.
    """
    out: dict[str, str] = {}
    for f in findings:
        if not f.path:
            continue
        cur = out.get(f.path)
        if cur is None or _SEV_RANK[f.sev] > _SEV_RANK[cur]:
            out[f.path] = f.sev
    return out


__all__ = [
    "ALGORITHM_BAND", "COLLAPSE_AT", "CONTROL", "DATAFLOW", "DEPTH_BAND", "Change", "Edge",
    "EditError", "Finding", "Graph", "NODE_BAND", "NODE_H", "NODE_W", "Node", "NodeID",
    "ROW_H", "SLOT_W", "SEV_ERROR", "SEV_INFO", "SEV_WARNING",
    "SequencerError", "add_to_sequence", "ambiguous_keys", "attach_dataflow", "base_key",
    "bind_region", "build_graph", "candidate_pairs", "check_complexity", "check_order",
    "check_references", "check_structure", "declare_port", "exit_status", "execution_order",
    "external_keys", "format_pk", "load_system", "nearest_preceding", "new_command", "nest",
    "parse_pk", "project", "remove", "render", "resolve", "run_gates", "save_system",
    "severities_by_path", "STAGE_UNITS", "Evidence", "check_dimensions", "expected_for_stages",
    "key_units", "rename_command", "unbound_inputs", "layout", "layout_vertical", "__version__",
]
