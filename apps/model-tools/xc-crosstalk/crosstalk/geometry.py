"""Interface geometry: zone extraction from Topology and pairwise interface metrics.

Zones are not stored on Topology; a Zone resolves by dimensionality class
(nodes/edges/faces/cells) and region id (Elements.element_ids), cross-checked against
Meta.{groups,loops,surfaces,volumes}. The coupling's embedded Zone is a snapshot used
only when the topology cannot supply geometry. All lengths are in the geometry's own
units; cross-system unit agreement is checked separately (I813).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

DIM_TO_ELEMENTS = {0: "nodes", 1: "edges", 2: "faces", 3: "cells"}
# Meta region-id lists, by dimensionality class.
DIM_TO_META_LIST = {0: "groups", 1: "loops", 2: "surfaces", 3: "volumes"}


@dataclass
class ZoneGeometry:
    zone_name: str
    zone_id: int
    dimensionality: int
    count: int                            # elements resolved in this zone
    centers: np.ndarray | None            # [count, ndim] element barycenters (m, local units)
    measures: np.ndarray | None           # [count] scalar measure per element (L / L^2 / L^3)
    bbox_min: np.ndarray | None = None
    bbox_max: np.ndarray | None = None
    source: str = "topology"              # 'topology' | 'snapshot'

    @property
    def centroid(self) -> np.ndarray | None:
        return self.centers.mean(axis=0) if self.centers is not None and len(self.centers) else None

    @property
    def mean_measure(self) -> float | None:
        return float(np.mean(self.measures)) if self.measures is not None and len(self.measures) else None

    @property
    def characteristic_h(self) -> float | None:
        """Element size h: L for edges, sqrt(area) for faces, cbrt(volume) for cells."""
        m = self.mean_measure
        if m is None or m <= 0:
            return None
        return {1: m, 2: math.sqrt(m), 3: m ** (1 / 3)}.get(self.dimensionality)


def _select_indices(elements, zone) -> list[int]:
    """Positions into the Elements arrays for this zone.

    Zone.elements is an optional explicit set of element indices; otherwise every
    element whose region id equals Zone.id. Explicit values match element_indices
    first; if none match and all are in range, they are read as positions.
    """
    n = len(elements.element_indices)
    if zone.elements:
        wanted = set(int(v) for v in zone.elements)
        by_value = [i for i, v in enumerate(elements.element_indices) if int(v) in wanted]
        if by_value:
            return by_value
        if all(0 <= v < n for v in wanted):
            return sorted(wanted)
        return []
    return [i for i, rid in enumerate(elements.element_ids) if int(rid) == int(zone.id)]


def extract_zone_geometry(topology, zone) -> ZoneGeometry | None:
    """Resolve a coupling's embedded Zone against a Topology. None when unresolved."""
    if topology is None or zone is None:
        return None
    attr = DIM_TO_ELEMENTS.get(int(zone.dimensionality))
    if attr is None:
        return None
    elements = getattr(topology, attr)
    positions = _select_indices(elements, zone)
    if not positions:
        return None
    ndim = int(topology.ndim) or 3
    centers = None
    if len(elements.element_centers) >= ndim * max(positions) + ndim:
        arr = np.asarray(elements.element_centers, dtype=np.float64).reshape(-1, ndim)
        centers = arr[positions]
    measures = None
    mvals = np.asarray(elements.element_measures, dtype=np.float64)
    if len(mvals) == len(elements.element_indices):
        measures = mvals[positions]
    elif ndim > 1 and len(mvals) == ndim * len(elements.element_indices):
        measures = np.linalg.norm(mvals.reshape(-1, ndim)[positions], axis=1)
    bbox_min = centers.min(axis=0) if centers is not None else None
    bbox_max = centers.max(axis=0) if centers is not None else None
    return ZoneGeometry(zone_name=zone.name, zone_id=int(zone.id),
                        dimensionality=int(zone.dimensionality), count=len(positions),
                        centers=centers, measures=measures,
                        bbox_min=bbox_min, bbox_max=bbox_max)


def snapshot_geometry(zone) -> ZoneGeometry | None:
    """Fallback geometry from the coupling's embedded Zone bounds (no element data)."""
    if zone is None or not zone.HasField("bounds"):
        return None
    b = zone.bounds
    if not b.is_set or len(b.min) < 3 or len(b.max) < 3:
        return None
    lo = np.asarray(b.min[:3], dtype=np.float64)
    hi = np.asarray(b.max[:3], dtype=np.float64)
    return ZoneGeometry(zone_name=zone.name, zone_id=int(zone.id),
                        dimensionality=int(zone.dimensionality), count=int(zone.element_count),
                        centers=None, measures=None, bbox_min=lo, bbox_max=hi,
                        source="snapshot")


def _bbox_overlap_fraction(a: ZoneGeometry, b: ZoneGeometry) -> float | None:
    """Projected-footprint overlap: intersection area over the smaller footprint.

    Planar interface zones have zero-thickness bounding boxes, so a volumetric
    overlap is degenerate. Project both boxes onto the coordinate plane
    perpendicular to the thinnest axis of their union and compare footprints;
    for volume zones this remains a (documented) projected-footprint proxy.
    """
    if a.bbox_min is None or b.bbox_min is None:
        return None
    extents = np.maximum(a.bbox_max, b.bbox_max) - np.minimum(a.bbox_min, b.bbox_min)
    drop = int(np.argmin(extents))                       # thinnest axis ~ interface normal
    axes = [i for i in range(len(extents)) if i != drop]
    lo = np.maximum(a.bbox_min[axes], b.bbox_min[axes])
    hi = np.minimum(a.bbox_max[axes], b.bbox_max[axes])
    inter = float(np.prod(np.clip(hi - lo, 0.0, None)))
    area_a = float(np.prod(a.bbox_max[axes] - a.bbox_min[axes]))
    area_b = float(np.prod(b.bbox_max[axes] - b.bbox_min[axes]))
    denom = min(area_a, area_b)
    return float(inter / denom) if denom > 0 else None


def _min_centroid_distance(a: np.ndarray, b: np.ndarray, chunk: int = 4096) -> float:
    best = math.inf
    for i in range(0, len(a), chunk):
        d2 = ((a[i:i + chunk, None, :] - b[None, :, :]) ** 2).sum(axis=2)
        best = min(best, float(np.sqrt(d2.min())))
    return best


def interface_metrics(src: ZoneGeometry | None, tgt: ZoneGeometry | None) -> dict:
    """Pairwise interface metrics. Missing geometry yields None fields, never guesses."""
    out: dict = {"overlap_fraction": None, "centroid_distance": None,
                 "min_gap": None, "h_ratio": None, "measure_ratio": None,
                 "count_ratio": None}
    if src is None or tgt is None:
        return out
    out["overlap_fraction"] = _bbox_overlap_fraction(src, tgt)
    if src.centers is not None and tgt.centers is not None:
        out["centroid_distance"] = float(np.linalg.norm(src.centroid - tgt.centroid))
        out["min_gap"] = _min_centroid_distance(src.centers, tgt.centers)
    hs, ht = src.characteristic_h, tgt.characteristic_h
    if hs and ht:
        out["h_ratio"] = float(hs / ht)
    ms, mt = src.mean_measure, tgt.mean_measure
    if ms is not None and mt is not None and mt > 0:
        out["measure_ratio"] = float(ms / mt)
    if src.count and tgt.count:
        out["count_ratio"] = float(src.count / tgt.count)
    return out


# --- Analytic view factors (verification truth for the view-factor mode) -------------

def view_factor_coaxial_disks(r1: float, r2: float, separation: float) -> float:
    """F_ij between two coaxial parallel disks of radii r1, r2 at distance L."""
    if separation <= 0 or r1 <= 0 or r2 <= 0:
        raise ValueError("radii and separation must be positive")
    R1, R2 = r1 / separation, r2 / separation
    S = 1.0 + (1.0 + R2 ** 2) / R1 ** 2
    return 0.5 * (S - math.sqrt(S * S - 4.0 * (R2 / R1) ** 2))


def view_factor_concentric_spheres(r_inner: float, r_outer: float) -> tuple[float, float]:
    """(F inner->outer, F outer->inner) for concentric spheres; inner sees only outer."""
    if not (0 < r_inner < r_outer):
        raise ValueError("need 0 < r_inner < r_outer")
    return 1.0, (r_inner / r_outer) ** 2
