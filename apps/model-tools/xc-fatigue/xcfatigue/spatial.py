"""Spatial hot-spots: per-node Miner damage over a Topology.

House convention (xc-fieldlab): nodal fields live in separate .xco files,
not embedded in the mesh. A history bundle is therefore a directory of
``<node_id>.xco`` scalar stress histories, one per node in
``Topology.nodes.element_indices``.

Zones are *derived*, never stored separately: ``Elements.element_ids``
is the parallel region-identifier array (unique within each element type),
so grouping by it recovers the zones without a second copy that could go
out of sync. Explicit zone expressions live in ``Messages::Meta`` --
``repeated Visual media``, each carrying a ``Zone region`` -- and override
the implicit derivation when a .xcm file is supplied.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

import meta_pb2  # generated XC-Messages binding (see bindings/python)
import spatial_pb2  # generated XC-Messages binding (see bindings/python)

from .damage import DamageResult, assess_history
from .io import IOError_, read_history
from .sn import SNTable


def load_topology(path: str) -> spatial_pb2.Topology:
    if not os.path.isfile(path):
        raise IOError_(f"no such file: {path}")
    topo = spatial_pb2.Topology()
    try:
        with open(path, "rb") as fin:
            topo.ParseFromString(fin.read())
    except Exception as exc:
        raise IOError_(f"cannot parse Topology from {path}: {exc}") from exc
    return topo


def node_ids(topo: spatial_pb2.Topology) -> list[int]:
    ids = list(topo.nodes.element_indices)
    if not ids:
        raise IOError_("topology has no nodes.element_indices; cannot census nodes")
    return ids


def read_history_bundle(directory: str, ids: list[int]) -> dict[int, "History"]:
    """Load ``<node_id>.xco`` for every id; report all missing at once."""
    if not os.path.isdir(directory):
        raise IOError_(f"history bundle is not a directory: {directory}")
    histories = {}
    missing = []
    for node_id in ids:
        path = os.path.join(directory, f"{node_id}.xco")
        if os.path.isfile(path):
            histories[node_id] = read_history(path)
        else:
            missing.append(node_id)
    if missing:
        shown = ", ".join(map(str, missing[:8])) + ("..." if len(missing) > 8 else "")
        raise IOError_(f"missing history files for {len(missing)} node(s): {shown}")
    return histories


@dataclass
class NodeDamage:
    node_id: int
    damage_per_block: float
    life_blocks: float | None
    unassessable: int


def assess_nodes(histories: dict[int, "History"], table: SNTable, **kwargs) -> list[NodeDamage]:
    """Assess every node's history; results sorted by node id."""
    out = []
    for node_id in sorted(histories):
        result: DamageResult = assess_history(histories[node_id].values_pa, table, **kwargs)
        out.append(NodeDamage(node_id, result.damage_per_block,
                              result.life_blocks, result.unassessable))
    return out


# Elements kind -> Zone.dimensionality (0:node-group, 1:edge-loop,
# 2:face-surface, 3:cell-volume).
_KIND_DIM = {"nodes": 0, "edges": 1, "faces": 2, "cells": 3}


@dataclass
class ZoneSpec:
    name: str
    elements: list[int]
    region_id: int | None = None
    dimensionality: int = 0


def derive_zones(topo: spatial_pb2.Topology, kind: str = "nodes") -> list[ZoneSpec]:
    """Recover zones by grouping ``element_indices`` on parallel ``element_ids``.

    An absent ``element_ids`` array means one implicit region 0 (the
    xc-xfer convention); a present-but-mismatched array is corrupt and an
    error. Zones are returned sorted by region id, elements in mesh order.
    """
    if kind not in _KIND_DIM:
        raise ValueError(f"unknown element kind: {kind!r}")
    elems = getattr(topo, kind)
    indices = list(elems.element_indices)
    if not indices:
        return []
    region_ids = list(elems.element_ids)
    if not region_ids:
        region_ids = [0] * len(indices)
    elif len(region_ids) != len(indices):
        raise IOError_(
            f"{kind}: element_ids count {len(region_ids)} != "
            f"element_indices count {len(indices)}"
        )
    grouped: dict[int, list[int]] = {}
    for node_id, region in zip(indices, region_ids):
        grouped.setdefault(int(region), []).append(int(node_id))
    return [
        ZoneSpec(name=f"{kind}/region {region}", elements=elements,
                 region_id=region, dimensionality=_KIND_DIM[kind])
        for region, elements in sorted(grouped.items())
    ]


def load_meta_zones(path: str, valid_ids: set[int]) -> list[ZoneSpec]:
    """Explicit zones from a Meta (.xcm) file's Visual.region entries."""
    if not os.path.isfile(path):
        raise IOError_(f"no such file: {path}")
    meta = meta_pb2.Meta()
    try:
        with open(path, "rb") as fin:
            meta.ParseFromString(fin.read())
    except Exception as exc:
        raise IOError_(f"cannot parse Meta from {path}: {exc}") from exc
    zones = []
    for i, visual in enumerate(meta.media):
        zone = visual.region
        if not zone.elements:
            continue  # a Visual without an explicit region expresses no zone
        unknown = sorted(set(int(e) for e in zone.elements) - valid_ids)
        if unknown:
            raise IOError_(f"{path}: Visual {i} references unknown node(s): {unknown}")
        zones.append(ZoneSpec(
            name=zone.name or f"visual {i}",
            elements=[int(e) for e in zone.elements],
            region_id=int(zone.id) if zone.id else None,
            dimensionality=int(zone.dimensionality),
        ))
    return zones


def resolve_zones(topo: spatial_pb2.Topology, meta_path: str | None = None):
    """Explicit Meta zones override implicit element_ids derivation."""
    if meta_path:
        return load_meta_zones(meta_path, set(node_ids(topo))), "explicit:Meta"
    return derive_zones(topo), "implicit:element_ids"


def zone_summary(zones: list[ZoneSpec], results: list[NodeDamage]) -> list[dict]:
    by_id = {r.node_id: r for r in results}
    summaries = []
    for zone in zones:
        damages = [by_id[i].damage_per_block for i in zone.elements]
        worst = max(zone.elements, key=lambda i: by_id[i].damage_per_block)
        summaries.append({
            "name": zone.name,
            "n_nodes": len(zone.elements),
            "max_damage": max(damages),
            "mean_damage": sum(damages) / len(damages),
            "worst_node": worst,
        })
    return summaries


def rank_hotspots(results: list[NodeDamage], top: int | None = None) -> list[NodeDamage]:
    ranked = sorted(results, key=lambda r: (-r.damage_per_block, r.node_id))
    return ranked if top is None else ranked[:top]
