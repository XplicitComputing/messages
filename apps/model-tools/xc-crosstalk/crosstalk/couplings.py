"""Coupling resolution: bind a declared Coupling to real systems and zone geometry."""
from __future__ import annotations

from dataclasses import dataclass, field

from . import geometry as geom
from .xcschema import XcSystem, find_system, iter_systems


def system_property_keys(node: XcSystem) -> set[str]:
    """Every property key a system declares: Meta.properties plus model outputs/dofs."""
    if node.message is None:
        return set()
    keys = set(node.message.meta.properties)

    def walk(model):
        keys.update(model.available_outputs)
        keys.update(model.extra_properties)
        keys.update(model.dofs)
        for sub in model.sub_models:
            walk(sub)

    for model in node.message.models:
        walk(model)
    return keys


def pk_base(key: str) -> str:
    """Base quantity of a serialized property key, e.g. 'Pressure|Normal' -> 'Pressure'."""
    return key.split("|", 1)[0].strip()


@dataclass
class CouplingView:
    coupling: object                       # concept_pb2.Coupling
    owner: XcSystem                        # system declaring the coupling
    source_node: XcSystem | None = None
    target_node: XcSystem | None = None
    src_geom: geom.ZoneGeometry | None = None
    tgt_geom: geom.ZoneGeometry | None = None
    metrics: dict = field(default_factory=dict)

    @property
    def name(self) -> str:
        return self.coupling.name or "<unnamed>"

    @property
    def mode(self) -> int:
        return int(self.coupling.sampling_mode)


def resolve_coupling(tree: XcSystem, owner: XcSystem, coupling) -> CouplingView:
    view = CouplingView(coupling=coupling, owner=owner)
    view.source_node = find_system(tree, coupling.source_system) if coupling.source_system else None
    view.target_node = find_system(tree, coupling.target_system) if coupling.target_system else None
    if view.source_node is not None:
        view.src_geom = (geom.extract_zone_geometry(view.source_node.topology, coupling.source_region)
                         or geom.snapshot_geometry(coupling.source_region))
    if view.target_node is not None:
        view.tgt_geom = (geom.extract_zone_geometry(view.target_node.topology, coupling.target_region)
                         or geom.snapshot_geometry(coupling.target_region))
    view.metrics = geom.interface_metrics(view.src_geom, view.tgt_geom)
    return view


def all_views(tree: XcSystem) -> list[CouplingView]:
    views = []
    for node in iter_systems(tree):
        for coupling in node.couplings:
            views.append(resolve_coupling(tree, node, coupling))
    return views
