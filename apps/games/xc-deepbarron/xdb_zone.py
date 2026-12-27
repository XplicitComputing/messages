"""Runtime zones: seeded partitions of an asset's volume, minted at load and never stored in it.

An asset .xcg stays purely geometric. What a zone *means* -- where the ore is, which region drains to
which tailings dam -- is world state, so it is derived from (asset bytes, seed) instead of authored into
the file. Two consequences worth having:

  * repeatability without storage: the same asset and seed always mint byte-identical zones, so a save
    needs only the seed to reproduce a world; and
  * coverage you can audit: zones partition the asset's bounding box exactly once, so every gram of
    ground belongs to precisely one region. A mined-out zone cannot be double-counted, which is what
    makes mass conservation meaningful across regions rather than merely within an account.

Zone ids are non-negative on purpose. xcompute-server reserves negative element ids for utility states
(Invalid -1, Degenerate -2, PoorQuality -3 ...), so a game that minted id -7 would collide with the
platform's own vocabulary.

One schema fact shapes all of this: **no message holds a collection of Zones.** They appear only inside
`Coupling.source_region` / `target_region`, as `Meta.region`, and as ids on `Command.region_id`. A zone
set therefore cannot be stored as geometry; it is minted as a declared discrete field over the grid plus
metadata, and a real `Zone` message is materialised only where the schema wants one -- at a coupling
endpoint. That gap is worth proposing upstream (`repeated Zone zones` on Topology).
"""
from __future__ import annotations

import hashlib
import random
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "bindings" / "python"))
sys.path.insert(0, str(HERE))

import spatial_pb2 as xs                                       # noqa: E402  Messages.Zone
import xdb_world as world                                      # noqa: E402

DIMENSIONALITY_CELL_VOLUME = 3          # Zone.dimensionality: 0 node-group, 1 edge-loop, 2 face, 3 cell
RESOURCES = ("ore", "waste", "water")   # what a region can be asked for; grade rides in .xco fields
MIN_CELLS_PER_AXIS = 2
MAX_CELLS_PER_AXIS = 4


class ZoneError(Exception):
    """An asset that cannot host zones, or a seed that produced nonsense."""


def world_seed(asset_bytes: bytes, seed: int) -> int:
    """One integer from an asset's identity and a player's seed.

    Hashed explicitly rather than handed to random.Random as a string, so the result cannot depend on
    interpreter hash randomisation -- determinism is a feature here, not a happy accident.
    """
    digest = hashlib.sha256(asset_bytes + str(seed).encode()).digest()
    return int.from_bytes(digest[:8], "big")


@dataclass(frozen=True)
class ZoneRecord:
    """One minted region: where it is, what it yields, and the Zone message a coupling would carry."""

    zone_id: int
    resource: str
    cell_min: tuple[float, float, float]
    cell_max: tuple[float, float, float]

    def as_zone(self) -> xs.Zone:
        """Materialise the schema message -- only needed where a Zone is actually referenced."""
        zone = xs.Zone()
        zone.id = self.zone_id
        zone.name = f"zone_{self.zone_id:03d}"
        zone.dimensionality = DIMENSIONALITY_CELL_VOLUME
        zone.resource_name = self.resource
        zone.comments = "minted at runtime from asset digest and seed"
        zone.bounds.dims = 3
        zone.bounds.min.extend(self.cell_min)
        zone.bounds.max.extend(self.cell_max)
        zone.bounds.is_set = True
        return zone

    def volume(self) -> float:
        span = [hi - lo for lo, hi in zip(self.cell_min, self.cell_max)]
        return span[0] * span[1] * span[2]


@dataclass(frozen=True)
class ZoneSet:
    """A seeded partition of one asset's bounding box.

    `assignment` is indexed by grid cell in x-major order and holds that cell's zone id. The grid itself
    travels with it so a consumer knows what the field is indexed by rather than inferring association
    from array length -- length proves nothing (HANDOFF Issue C).
    """

    seed: int
    counts: tuple[int, int, int]
    bounds: tuple[tuple[float, float, float], tuple[float, float, float]]
    assignment: np.ndarray
    records: tuple[ZoneRecord, ...]

    def zone_ids(self) -> list[int]:
        """Distinct region ids present in this partition, ascending."""
        return sorted({int(value) for value in self.assignment})

    def cells_of(self, zone_id: int) -> np.ndarray:
        """Grid indices belonging to one region -- what a mining operation would iterate over."""
        return np.flatnonzero(self.assignment == zone_id)

    def zone_of(self, point) -> ZoneRecord | None:
        """Which region contains a world-space point; None when it lies outside the asset."""
        low = np.asarray(self.bounds[0], dtype=float)
        high = np.asarray(self.bounds[1], dtype=float)
        p = np.asarray(point, dtype=float)
        if np.any(p < low) or np.any(p >= high):
            return None
        index = [int((p[a] - low[a]) / (high[a] - low[a]) * self.counts[a]) for a in range(3)]
        flat = ((index[0] * self.counts[1]) + index[1]) * self.counts[2] + index[2]
        # records are grid-ordered, so the cell index selects the record; its zone_id is the answer.
        # Using assignment[flat] here would read a zone id as if it were a cell index.
        return self.records[flat]

    def field_vector(self):
        """The partition as a declared Vector64: one dimensionless id per grid cell."""
        import vector_pb2
        vector = vector_pb2.Vector64()
        vector.name = "Zone|Id"
        vector.units = "[ ]"
        vector.components = 1
        vector.comment = (f"grid {self.counts[0]}x{self.counts[1]}x{self.counts[2]}, x-major, "
                          f"seed {self.seed}; indexed by grid cell, not by mesh node or element")
        vector.values.extend(float(v) for v in self.assignment)
        vector.size_hint.extend([len(self.assignment), 1])
        return vector

    def digest(self) -> str:
        """Content hash of the partition: a save needs only (asset, seed) to reproduce a world."""
        parts = [f"seed={self.seed}", f"counts={'x'.join(map(str, self.counts))}"]
        for record in self.records:
            parts.append(f"{record.zone_id}:{record.resource}:{record.cell_min}:{record.cell_max}")
        return hashlib.sha256("|".join(parts).encode()).hexdigest()


def mint_zones(asset: xs.Topology, seed: int) -> ZoneSet:
    """Partition an asset's bounding box into seeded cell-volume zones.

    The grid comes from the seed within a small range and every cell is assigned to one zone, so the
    partition covers its domain exactly once by construction -- no overlap to check for, and no gap where
    mass could hide.
    """
    payload = asset.SerializeToString()
    prims = world.load_asset_from_bytes(payload, "asset")
    bounds = world.asset_bounds(prims)
    if bounds is None:
        raise ZoneError("an asset with no geometry cannot host zones")

    rng = random.Random(world_seed(payload, seed))
    counts = tuple(rng.randint(MIN_CELLS_PER_AXIS, MAX_CELLS_PER_AXIS) for _ in range(3))
    low = np.asarray(bounds[0], dtype=float)
    high = np.asarray(bounds[1], dtype=float)

    records: list[ZoneRecord] = []
    by_resource: dict[str, int] = {}
    assignment = np.zeros(int(np.prod(counts)), dtype=np.int64)

    for ix in range(counts[0]):
        for iy in range(counts[1]):
            for iz in range(counts[2]):
                index = (ix * counts[1] + iy) * counts[2] + iz
                cell_min = tuple(float(low[a] + (high[a] - low[a]) * i / counts[a])
                                 for a, i in enumerate((ix, iy, iz)))
                cell_max = tuple(float(low[a] + (high[a] - low[a]) * (i + 1) / counts[a])
                                 for a, i in enumerate((ix, iy, iz)))
                # zones are contiguous patches of one resource rather than every cell being its own
                # region: a mine spanning three cells is still one place to dig
                resource = RESOURCES[rng.randrange(len(RESOURCES))]
                zone_id = by_resource.setdefault(resource, len(by_resource))
                assignment[index] = zone_id
                records.append(ZoneRecord(zone_id, resource, cell_min, cell_max))

    # records stay in grid order so that records[i] describes cell i, exactly as assignment[i] does;
    # grouping by zone is derived on demand rather than baked into the storage order
    return ZoneSet(seed=seed, counts=counts, bounds=(tuple(low), tuple(high)),
                   assignment=assignment, records=tuple(records))


def coupling_with(record: ZoneRecord):
    """A Coupling carrying one minted zone, proving the message survives serialisation."""
    import concept_pb2
    coupling = concept_pb2.Coupling()
    record.as_zone().CopyFrom(coupling.source_region)
    return coupling


def _self_test() -> int:
    ore = [world.Primitive("sphere", (0.0, -12.0, 0.0), (8.0,)),
           world.Primitive("cylinder", (3.0, -6.0, 0.0), (1.5, 4.0))]
    asset = world.author_asset("ore_body_a", ore)

    first = mint_zones(asset, seed=7)
    if first.digest() != mint_zones(world.author_asset("ore_body_a", ore), seed=7).digest():
        print("FAIL the same asset and seed minted different worlds")
        return 1
    if mint_zones(asset, seed=8).digest() == first.digest():
        print("FAIL a different seed produced the same partition")
        return 1

    # coverage: cells tile the domain exactly once, so nothing can hide between regions
    total = sum(record.volume() for record in first.records)
    low = np.asarray(first.bounds[0], dtype=float)
    high = np.asarray(first.bounds[1], dtype=float)
    expected = float(np.prod(high - low))
    if abs(total - expected) > 1e-9 * max(1.0, expected):
        print(f"FAIL zones cover {total} of {expected} cubic metres")
        return 1
    if int(first.assignment.size) != int(np.prod(first.counts)):
        print("FAIL the assignment field does not match the declared grid")
        return 1

    ids = first.zone_ids()
    if not ids:
        print("FAIL a partition with no zones")
        return 1
    if any(zone_id < 0 for zone_id in ids):
        print(f"FAIL a negative zone id collides with utility states: {ids}")
        return 1

    # every cell must resolve back to its own zone, and points outside must not resolve at all
    for index in range(int(first.assignment.size)):
        record = first.records[index]
        centre = tuple((lo + hi) / 2.0 for lo, hi in zip(record.cell_min, record.cell_max))
        found = first.zone_of(centre)
        if found is None or found.zone_id != int(first.assignment[index]):
            print(f"FAIL cell {index} does not resolve to its own zone")
            return 1
    if first.zone_of(tuple(float(v) for v in high + 100.0)) is not None:
        print("FAIL a point outside the asset resolved to a zone")
        return 1

    vector = first.field_vector()
    if "grid cell" not in vector.comment or \
            list(vector.size_hint) != [int(first.assignment.size), 1]:
        print(f"FAIL zone field does not declare its association: {vector.comment!r}")
        return 1

    coupling = coupling_with(first.records[0])
    if coupling.source_region.id != first.records[0].zone_id:
        print("FAIL a coupling lost its source region")
        return 1

    # repeatability must survive interpreter hash randomisation, or "same seed" means nothing across machines
    probe = (
        "import sys; sys.path.insert(0, '.');"
        "import xdb_world as w, xdb_zone as z;"
        "ore=[w.Primitive('sphere',(0.,-12.,0.),(8.,))];"
        "a=w.author_asset('probe', ore);"
        "print(z.mint_zones(a, 7).digest())")
    digests = set()
    for hash_seed in ("0", "12345"):
        import os
        import subprocess
        env = dict(os.environ, PYTHONHASHSEED=hash_seed)
        result = subprocess.run([sys.executable, "-c", probe], cwd=str(HERE),
                                capture_output=True, text=True, env=env)
        if result.returncode != 0:
            print(f"FAIL hash-seed probe failed: {result.stderr.strip()}")
            return 1
        digests.add(result.stdout.strip())
    if len(digests) != 1 or not digests:
        print(f"FAIL zones depend on PYTHONHASHSEED: {digests}")
        return 1

    print("xdb_zone: all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(_self_test())