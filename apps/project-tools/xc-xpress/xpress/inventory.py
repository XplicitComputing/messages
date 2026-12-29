"""Inventory: System tree -> ReportModel (setup, geometry, data). No rendering.

Every fact in the model comes from a protobuf message or a file on disk;
nothing is inferred. Renderers consume only this module's output.
"""
from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import dataclass, field as dc_field
from pathlib import Path

from .codes import Finding, Severity
from .discover import Node, discover, iter_nodes
from .fields import FieldReport, inventory_fields
from .loaders import LoadError, load_topology
from .units import LENGTH_UNITS, UnitsError, parse_units


@dataclass
class InputFile:
    path: Path
    role: str                     # xcs | xcg | xco | json-twin


@dataclass
class GeometryReport:
    path: Path
    name: str
    ndim: int
    counts: dict                  # container -> {count, by_type, by_id}
    centers_present: bool
    measures_present: bool
    controls: dict                # grid/mesh/tree control presence + length_units


@dataclass
class NodeReport:
    structural_path: str
    directory: Path
    xcs_path: Path | None
    is_fallback: bool = False
    name: str = ""
    meta: dict = dc_field(default_factory=dict)
    scripts: list = dc_field(default_factory=list)       # {name, variables, algorithms, command_count}
    models: list = dc_field(default_factory=list)        # nested dicts
    physical_constants: dict | None = None              # {name, length_units, channels}
    couplings: list = dc_field(default_factory=list)
    conditions_count: int = 0
    notes: list = dc_field(default_factory=list)
    referenced_files: list = dc_field(default_factory=list)  # {entry, resolved, kind}
    embedded_files: list = dc_field(default_factory=list)    # {name, is_exported, digest, size}
    geometry: list[GeometryReport] = dc_field(default_factory=list)
    fields: list[FieldReport] = dc_field(default_factory=list)


@dataclass
class ReportModel:
    root_path: str                # structural path of the root node
    nodes: list[NodeReport]
    findings: list[Finding]
    inputs: list[InputFile]


def _unit_name(value: int) -> str:
    return LENGTH_UNITS.get(int(value), f"unknown({value})")


def _variables(script) -> list[tuple[str, str, object]]:
    out: list[tuple[str, str, object]] = []
    v = script.variables
    for kind, names, values in (("int", v.int_names, v.int_values),
                                ("bool", v.bool_names, v.bool_values),
                                ("double", v.double_names, v.double_values),
                                ("string", v.string_names, v.string_values)):
        out.extend((kind, n, val) for n, val in zip(names, values))
    return out


def _exec_algorithms(script) -> tuple[list[str], int]:
    """Flatten before/sequence/after into execution order (report-only census).

    exec(S) = exec(S.before) ++ S.sequence ++ exec(S.after), recursing on each
    command's own before/after. Singular sub-scripts that were never set have
    ByteSize 0 and contribute nothing.
    """
    names: list[str] = []

    def walk_command(cmd):
        for sub in cmd.before:
            walk_command(sub)
        names.append(cmd.function.name)
        for sub in cmd.after:
            walk_command(sub)

    def walk_script(s):
        if s is None or not s.ByteSize():
            return
        walk_script(s.before)
        for cmd in s.sequence:
            walk_command(cmd)
        walk_script(s.after)

    walk_script(script)
    return names, len(names)


def _model_dict(model) -> dict:
    return {"name": model.name, "dofs": list(model.dofs),
            "algorithms": list(model.algorithms),
            "available_outputs": list(model.available_outputs),
            "rules": len(model.rules),
            "sub_models": [_model_dict(m) for m in model.sub_models]}


def _container_count(container) -> int:
    if len(container.element_indices):
        return len(container.element_indices)
    if len(container.element_types):
        return len(container.element_types)
    return 0


def _geometry_report(path: Path, findings: list[Finding], subject: str) -> GeometryReport | None:
    try:
        topo = load_topology(path)
    except LoadError as exc:
        findings.append(Finding("X103", Severity.ERROR, str(exc), subject=subject))
        return None
    counts = {}
    for label, container in (("nodes", topo.nodes), ("edges", topo.edges),
                             ("faces", topo.faces), ("cells", topo.cells)):
        counts[label] = {"count": _container_count(container),
                         "by_type": dict(sorted(Counter(container.element_types).items())),
                         "by_id": dict(sorted(Counter(container.element_ids).items()))}
    controls = {}
    for label, ctrl in (("grid", topo.grid_control), ("mesh", topo.mesh_control),
                        ("tree", topo.tree_control)):
        if ctrl is not None and (ctrl.ByteSize() > 0):
            entry = {"length_units": _unit_name(ctrl.length_units)}
            controls[label] = entry
    return GeometryReport(path=path, name=topo.name or path.stem, ndim=int(topo.ndim),
                          counts=counts,
                          centers_present=bool(len(topo.nodes.element_centers)),
                          measures_present=any(bool(len(c.element_measures))
                                                for c in (topo.faces, topo.cells)),
                          controls=controls)


def inventory(root: Path) -> ReportModel:
    tree, findings = discover(Path(root))
    nodes: list[NodeReport] = []
    inputs: list[InputFile] = []
    all_names = {n.name for n in iter_nodes(tree)}
    for node in iter_nodes(tree):
        report = _node_report(node, findings, inputs, all_names)
        if report is not None:
            nodes.append(report)
    return ReportModel(root_path=tree.structural_path, nodes=nodes,
                       findings=findings, inputs=inputs)


def _node_report(node: Node, findings: list[Finding], inputs: list[InputFile],
                 all_names: set[str]) -> NodeReport | None:
    if node.message is None or node.xcs_path is None:
        return None
    msg = node.message
    rep = NodeReport(structural_path=node.structural_path, directory=node.directory,
                     xcs_path=node.xcs_path, is_fallback=node.is_fallback, name=node.name)
    inputs.append(InputFile(node.xcs_path, "xcs"))
    twin = node.xcs_path.with_suffix(".json")
    if twin.exists() and not twin.name.startswith("."):
        inputs.append(InputFile(twin, "json-twin"))  # advisory only; .xcs wins
    meta = msg.meta
    rep.meta = {"name": meta.name, "owner": meta.owner, "comments": meta.comments,
                "series": meta.series, "iteration": int(meta.iteration),
                "length_units": _unit_name(meta.length_units),
                "geometric_length_units": _unit_name(meta.geometric_length_units),
                "uid_present": bool(meta.uid), "parent_present": bool(meta.parent)}
    for transform_label, values in (("local_transform", msg.local_transform),
                                    ("local_rate", msg.local_rate),
                                    ("local_accel", msg.local_accel)):
        if values and len(values) != 16:
            findings.append(Finding("X204", Severity.WARNING,
                                    f"{transform_label} has {len(values)} entries, expected 16",
                                    subject=node.structural_path))
    for script in msg.script:
        algorithms, count = _exec_algorithms(script)
        if not algorithms:
            findings.append(Finding("X201", Severity.WARNING,
                                    f"script {script.name!r} has an empty sequence",
                                    subject=node.structural_path))
        rep.scripts.append({"name": script.name, "variables": _variables(script),
                            "algorithms": algorithms, "command_count": count})
    rep.models = [_model_dict(m) for m in msg.models]
    pc = msg.physical_constants
    if pc.ByteSize() > 0:
        rep.physical_constants = {
            "name": pc.name, "length_units": _unit_name(pc.length_units),
            "channels": [{"name": ch.name, "components": int(ch.components) or 1,
                          "units": ch.units, "values": list(ch.values)}
                         for ch in pc.data]}
    rep.couplings = [{"source_system": c.source_system, "target_system": c.target_system,
                      "enabled": bool(c.enabled), "forward": bool(c.forward),
                      "reverse": bool(c.reverse), "sampling_mode": int(c.sampling_mode)}
                     for c in msg.couplings]
    for coupling in rep.couplings:
        if coupling["target_system"] and coupling["target_system"] not in all_names:
            findings.append(Finding("X203", Severity.WARNING,
                                    f"coupling target {coupling['target_system']!r} is not "
                                    f"in this tree", subject=node.structural_path))
    rep.conditions_count = len(msg.conditions)
    rep.notes = list(msg.notes)
    for entry in msg.referenced_files:
        resolved = Path(entry) if Path(entry).is_absolute() else node.directory / entry
        ok = resolved.exists()
        if not ok:
            findings.append(Finding("X202", Severity.INFO,
                                    f"referenced_file {entry!r} does not resolve from "
                                    f"{node.directory}", subject=node.structural_path))
        rep.referenced_files.append({"entry": entry, "resolved": resolved if ok else None,
                                     "kind": resolved.suffix.lstrip(".") if ok else "?"})
    for embedded in msg.embedded_files:
        rep.embedded_files.append({
            "name": embedded.name, "is_exported": bool(embedded.is_exported),
            "digest": hashlib.sha256(bytes(embedded.payload)).hexdigest(),
            "size": len(embedded.payload)})
    # Geometry: every resolved .xcg among referenced_files.
    for ref in rep.referenced_files:
        if ref["resolved"] is not None and ref["resolved"].suffix == ".xcg":
            inputs.append(InputFile(ref["resolved"], "xcg"))
            geo = _geometry_report(ref["resolved"], findings, node.structural_path)
            if geo is not None:
                rep.geometry.append(geo)
    if not node.children and not rep.geometry:
        findings.append(Finding("X301", Severity.WARNING,
                                f"leaf system {node.structural_path} has no resolvable .xcg",
                                subject=node.structural_path))
    counts = {"node-indexed": 0, "face-indexed": 0, "element-indexed": 0}
    if rep.geometry:
        g = rep.geometry[0].counts
        counts = {"node-indexed": g["nodes"]["count"],
                  "face-indexed": g["faces"]["count"],
                  "element-indexed": g["cells"]["count"]}
    rep.fields = inventory_fields(node.directory, counts)
    for fr in rep.fields:
        inputs.append(InputFile(fr.path, "xco"))
        findings.extend(fr.findings)
        if fr.units:
            try:
                parse_units(fr.units)
            except UnitsError as exc:
                findings.append(Finding("X406", Severity.WARNING,
                                        f"{fr.name}: unparseable units {fr.units!r} ({exc})",
                                        subject=str(fr.path)))
    if not rep.fields:
        findings.append(Finding("X401", Severity.INFO,
                                f"{node.structural_path} has no _system_data/_geometry_data fields",
                                subject=node.structural_path))
    return rep
