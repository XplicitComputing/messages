"""
xcviz.api -- session registry and payload builders for the web backend.

The browser never parses XC-Messages files: it asks this module, which turns
opened Sessions into (a) JSON summaries/descriptors and (b) flat binary blobs
of typed arrays that the WebGL frontend uploads straight into GPU buffers.
Wire vectors are FP32 -- mirroring xcompute-client's client-side precision --
while statistics stay FP64 server-side (xcviz.stats is the single source).

Display-surface conventions carried over from the desktop renderer:
  * explicit face set when present, else cell boundary with interior faces
    cancelled in pairs; coordinates in SI meters [m] (mesh.nodes_si);
  * quads fan-split (0-1-2, 0-2-3), polygons fan from the first vertex;
  * clip/region predicates evaluate per OWNING ELEMENT: every triangle of a
    face carries that face's centroid and region id, so whole elements keep
    or drop together on the GPU (crinkle semantics, xcviz.clip).

Binary blob layouts (little-endian), counted by summary["geometry"]:
  geometry.bin, mode "surface":
      nodes     float32 [3N]   node coordinates [m]
      tris      uint32  [3T]   vertex indices per triangle
      centroids float32 [3T]   owning-element centroid [m], repeated per fan
      regions   int32   [T]    owning element region id (-1 = unknown)
  geometry.bin, mode "points" (node-only topologies): nodes only.
  cells.bin (lazy; cell-slab overlay), TET4 subset:
      conn      uint32  [4C]   node indices per tetrahedron
      centroids float32 [3C]   cell centroid [m]

Session ids are short hashes of the resolved source path, so reopening the
same file is idempotent and a page reload can restore its session by id.
"""

from __future__ import annotations

import hashlib
import os
import threading

import numpy as np

from .clip import AXES
from .mesh import MeshError
from .session import Session, open_session
from .stats import METRICS, component_values, global_range, series_table, summarize
from . import theme

# --------------------------------------------------------------------------- #
#  display constants (conventions of the desktop GUI/renderer, served to the   #
#  browser via /api/env so neither side carries a private copy)                #
# --------------------------------------------------------------------------- #

CMAPS = ["viridis", "turbo", "plasma", "inferno", "coolwarm", "jet", "gray"]
DEFAULT_CMAP = "jet"                 # the app's default color map, by convention
PLAY_SPEEDS_MS = (500, 250, 100, 50)   # slider choices for the animation timer

# projection planes and conventional engineering views (right-handed): top
# (XY) looks down -z from +z, front (XZ) looks along +y from -y, side (YZ)
# looks along -x from +x. viewer_dirs point TOWARD the camera -- the 2-D view
# snaps to them and ranks screen-space depth for culling.
PLANES = {"XY": (0, 1), "XZ": (0, 2), "YZ": (1, 2)}
PLANE_LABELS = {"XY": ("x [m]", "y [m]"), "XZ": ("x [m]", "z [m]"),
                "YZ": ("y [m]", "z [m]")}
VIEWER_DIRS = {"XY": (0.0, 0.0, 1.0), "XZ": (0.0, -1.0, 0.0), "YZ": (1.0, 0.0, 0.0)}

HISTOGRAM_BINS = 48                  # render2d.histogram default
CONTOUR_LEVELS = 24                  # tricontourf band count -> color quantization
SLAB_HALF_THICKNESS_M = 0.003        # cell-slab band half-thickness [m] at mid-height
DEFAULT_CAP = 100_000                # triangle cap default (render limits)

# TET4 face/edge masks: the slab overlay draws whole kept cells with element
# edges, exactly as render3d.cell_slab_surface + the desktop GUI composed them.
TET4_FACES = ((0, 1, 2), (0, 1, 3), (0, 2, 3), (1, 2, 3))
TET4_EDGES = ((0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3))


class ApiError(ValueError):
    """A request could not be served from the current session state."""


# --------------------------------------------------------------------------- #
#  JSON safety                                                                  #
# --------------------------------------------------------------------------- #

def _json_safe(obj):
    """Recursively map NaN/inf floats to None -- JSON carries no NaN literal.

    Charts render nulls as gaps; statistics tables show blanks (the desktop
    app showed the same missing-frame holes).
    """
    if isinstance(obj, dict):
        return {k: _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_json_safe(v) for v in obj]
    if isinstance(obj, float) and not np.isfinite(obj):
        return None
    if isinstance(obj, (np.floating, np.integer)):
        return _json_safe(obj.item())
    return obj


# --------------------------------------------------------------------------- #
#  display surface assembly                                                     #
# --------------------------------------------------------------------------- #

def display_surface(mesh):
    """The unclipped display surface as GPU-ready typed arrays.

    Returns a dict with mode "surface" (nodes/tris/centroids/regions) or
    "points" for node-only topologies (no cells, no explicit faces). Clip and
    region filtering are NOT applied here -- they run on the GPU from the
    centroids/regions attributes (whole-element crinkle semantics), so one
    upload serves every clip state.

    tris       uint32 [3T]  vertex indices, fan-split per face convention
    centroids  float32 [3T] owning-ELEMENT centroid [m], repeated across the
               triangles of a fan split (quads stay conformal as a unit)
    regions    int32   [T]  owning element id (-1 = unknown)
    """
    nodes = np.ascontiguousarray(mesh.nodes_si, dtype=np.float32)   # [m]

    if mesh.face_conn is not None:
        faces = [np.asarray(f) for f in mesh.face_conn]
        face_ids = ([int(i) for i in mesh.face_ids]
                    if mesh.face_ids is not None else [-1] * len(faces))
    elif mesh.cell_conn:
        try:
            faces, _areas, owners = mesh.boundary_faces(with_owner=True)
        except MeshError as exc:
            raise ApiError(str(exc)) from exc
        face_ids = owners
    else:
        return {"mode": "points", "nodes": nodes}

    x = mesh.nodes_si                                             # [m]
    tris, centroids, regions = [], [], []
    for f, fid in zip(faces, face_ids):
        idx = [int(i) for i in f]
        c = x[idx].mean(axis=0).astype(np.float32)                # element centroid [m]
        if len(idx) == 3:
            tris.append(idx)
            centroids.append(c)
            regions.append(int(fid))
        elif len(idx) == 4:                    # fan-split the quad (0-1-2, 0-2-3)
            tris += [idx[:3], [idx[0], idx[2], idx[3]]]
            centroids += [c, c]
            regions += [int(fid)] * 2
        else:                                  # polygon: fan from the first vertex
            for k in range(1, len(idx) - 1):
                tris.append([idx[0], idx[k], idx[k + 1]])
                centroids.append(c)
                regions.append(int(fid))

    return {
        "mode": "surface",
        "nodes": nodes,
        "tris": np.asarray(tris, dtype=np.uint32).reshape(-1),
        "centroids": np.asarray(centroids, dtype=np.float32).reshape(-1),
        "regions": np.asarray(regions, dtype=np.int32),
    }


def cells_blob(mesh):
    """TET4 subset for the cell-slab overlay: conn uint32 [4C] + centroids f32 [3C].

    Returns (conn, centroids) or (None, None) when the mesh carries no TET4s.
    The slab band itself is selected client-side at mid-height
    +/- SLAB_HALF_THICKNESS_M along Z (desktop parity: a fixed thin band).
    """
    if not mesh.cell_conn or mesh.cell_types is None:
        return None, None
    conn = np.asarray([c for c, t in zip(mesh.cell_conn, mesh.cell_types)
                       if int(t) == 30], dtype=np.uint32)     # TET4 only
    if conn.size == 0:
        return None, None
    conn = conn.reshape(-1, 4)
    centroids = np.ascontiguousarray(
        mesh.nodes_si[conn].mean(axis=1), dtype=np.float32)   # [m]
    return np.ascontiguousarray(conn.reshape(-1)), centroids


def geometry_bytes(surface: dict) -> bytes:
    """Serialize a display_surface() dict into its binary blob (layout above)."""
    parts = [surface["nodes"].tobytes()]
    if surface["mode"] == "surface":
        parts += [surface["tris"].tobytes(),
                  surface["centroids"].tobytes(),
                  surface["regions"].tobytes()]
    return b"".join(parts)


def frame_bytes(field) -> bytes:
    """One field frame as FP32 per-node interleaved values (N*C, little-endian)."""
    return np.ascontiguousarray(field.values, dtype=np.float32).tobytes()


# --------------------------------------------------------------------------- #
#  payload builders                                                             #
# --------------------------------------------------------------------------- #

def summary_payload(sid: str, session: Session) -> dict:
    """JSON descriptor of an opened session: everything the UI needs to plan.

    Carries the mesh summary (SI bounds, units provenance), iteration list,
    per-field metadata, region ids for the filter combo, geometry/cells blob
    descriptors, notes, and parsed Messages::System metadata when present.
    """
    mesh = session.mesh
    surface_mode, geometry_error = "points", None
    n_tris = 0
    if mesh is not None:
        try:
            surf = display_surface(mesh)
            surface_mode = surf["mode"]
            n_tris = len(surf.get("tris", [])) // 3
        except ApiError as exc:
            # degenerate topology (e.g. unsupported cell types): say so rather
            # than mislabel the mesh a point cloud -- geometry.bin will fail too
            geometry_error = str(exc)
    conn, _cen = (cells_blob(mesh) if mesh is not None else (None, None))

    fields = {}
    for name in session.field_names():
        s = session.series[name]
        first = next(iter(s.frames.values()), None)
        fields[name] = {
            "units": s.units,
            "components": first.components if first else s.components,
            "iterations": s.iterations,
        }

    region_ids: set[int] = set()
    if mesh is not None:
        if mesh.n_cells:
            region_ids |= {int(i) for i in mesh.cell_ids}
        if mesh.face_ids is not None and len(mesh.face_ids):
            region_ids |= {int(i) for i in mesh.face_ids}

    return _json_safe({
        "id": sid,
        "mode": session.mode,
        "source": os.path.basename(session.source_path),
        "path": session.source_path,
        "mesh": mesh.summary() if mesh is not None else None,
        "iterations": list(session.iterations),
        "fields": fields,
        "region_ids": sorted(region_ids),
        "notes": [{"level": n.level, "text": n.text} for n in session.notes],
        "system": session.system_summary(),
        "geometry": {"mode": surface_mode,
                     "n_nodes": mesh.n_nodes if mesh is not None else 0,
                     "n_tris": n_tris,
                     "error": geometry_error},
        "cells": {"n_tet4": int(conn.size // 4) if conn is not None else 0},
    })


def stats_payload(session: Session, field_name: str, iteration: int,
                  component) -> dict:
    """Descriptive statistics of one selection (xcviz.stats is the source)."""
    frame = session.frame(field_name, iteration)
    if frame is None:
        raise ApiError(f"no frame for {field_name!r} at iteration {iteration}")
    try:
        values = component_values(frame, component)
    except ValueError as exc:
        raise ApiError(str(exc)) from exc
    units = session.series[field_name].units if field_name in session.series else ""
    return _json_safe({"stats": summarize(values), "units": units,
                       "field": field_name, "iteration": iteration,
                       "component": component})


def series_payload(session: Session, field_name: str, component) -> dict:
    """Per-iteration statistics table for the charts-vs-iteration view."""
    if field_name not in session.series:
        raise ApiError(f"no such field: {field_name!r}")
    try:
        table = series_table(session, field_name, component)
    except ValueError as exc:      # e.g. magnitude on a scalar field
        raise ApiError(str(exc)) from exc
    return _json_safe({"iterations": table["iterations"],
                       "metrics": table["metrics"], "counts": table["counts"],
                       "units": session.series[field_name].units,
                       "field": field_name, "component": component})


def parse_component(text) -> int | str:
    """Component selection as 'magnitude' or an int index (API convention)."""
    if text in ("magnitude", None):
        return "magnitude"
    try:
        return int(text)
    except (TypeError, ValueError):
        raise ApiError(f"invalid component: {text!r}") from None


# --------------------------------------------------------------------------- #
#  registry                                                                     #
# --------------------------------------------------------------------------- #

class SessionRegistry:
    """Opened sessions keyed by a short hash of the resolved source path.

    Sessions are immutable once opened (xcviz.session fills them eagerly), so
    reads need no lock; only opening and the range cache mutate state. The
    global color-range cache keeps `global_range` off the seek hot path --
    it scans every frame of a series, which is exactly what "locked across
    iterations" means but too slow to redo per redraw.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._sessions: dict[str, Session] = {}
        self._summaries: dict[str, dict] = {}     # sid -> summary payload (cached)
        self._ranges: dict[tuple[str, str, object], tuple[float, float]] = {}

    @staticmethod
    def _sid(path: str) -> str:
        return hashlib.sha1(os.path.abspath(path).encode()).hexdigest()[:12]

    def open(self, system_path: str | None = None,
             geometry_path: str | None = None) -> tuple[str, Session]:
        """Open (or reuse) a session; returns (id, Session)."""
        path = system_path or geometry_path
        if not path:
            raise ApiError("provide exactly one of system (.xcs) or geometry (.xcg)")
        sid = self._sid(path)
        with self._lock:
            if sid in self._sessions:
                return sid, self._sessions[sid]
            try:
                session = open_session(system_path=system_path,
                                       geometry_path=geometry_path)
            except ValueError as exc:      # SessionError/MeshError/FieldError family
                raise ApiError(str(exc)) from exc
            except OSError as exc:         # unreadable file, bad directory
                raise ApiError(f"{path}: {exc}") from exc
            self._sessions[sid] = session
            return sid, session

    def get(self, sid: str) -> Session:
        with self._lock:
            session = self._sessions.get(sid)
        if session is None:
            raise ApiError(f"no such session: {sid}")
        return session

    def cached_summary(self, sid: str, session: Session) -> dict:
        """Summary payload, computed once per session.

        Surface extraction and cell counting are O(faces)/O(cells); sessions
        are immutable after open, so the descriptor is pure cache material.
        """
        with self._lock:
            hit = self._summaries.get(sid)
            if hit is None:
                hit = summary_payload(sid, session)
                self._summaries[sid] = hit
            return hit

    def global_range_cached(self, sid: str, session: Session, field_name: str,
                            component) -> tuple[float, float]:
        """global_range over ALL iterations, cached per (session, field, comp)."""
        key = (sid, field_name, str(component))
        with self._lock:
            hit = self._ranges.get(key)
            if hit is None:
                hit = global_range(session, field_name, component)
                self._ranges[key] = hit
            return hit


def env_payload(registry_version_note: str = "") -> dict:
    """Static environment for the frontend: /api/env.

    Theme tokens (xcviz.theme), style bitfield values and GLSL sources
    (xcviz.style_bits / gpu_shaders) are served from their Python homes --
    the browser holds no duplicated constants, so conventions cannot drift.
    """
    from . import __version__, gpu_shaders as gs   # lazy: avoids an import cycle
    return _json_safe({
        "version": __version__,
        "theme": {"light": theme.LIGHT, "dark": theme.DARK,
                  "clear_dark": list(theme.DARK_CLEAR),
                  "clear_light": list(theme.LIGHT_CLEAR),
                  "marker": theme.MARKER},
        "style_bits": gs.style_bits_dict(),
        "attribute_locations": dict(gs.ATTRIBUTE_LOCATIONS),
        "shaders": {"vertex": gs.VERTEX_SRC, "fragment": gs.FRAGMENT_SRC},
        "cmaps": list(CMAPS), "default_cmap": DEFAULT_CMAP,
        "play_speeds_ms": list(PLAY_SPEEDS_MS),
        "planes": {k: list(v) for k, v in PLANES.items()},
        "plane_labels": PLANE_LABELS,
        "viewer_dirs": VIEWER_DIRS,
        "clip_axes": AXES,
        "histogram_bins": HISTOGRAM_BINS,
        "contour_levels": CONTOUR_LEVELS,
        "slab_half_thickness_m": SLAB_HALF_THICKNESS_M,
        "default_cap": DEFAULT_CAP,
        "metrics": list(METRICS),
    })


def demos_payload(data_dir: str) -> list[dict]:
    """Bundled demo sessions under data/, discovered by extension convention."""
    out = []
    for root, _dirs, files in os.walk(data_dir):
        for fname in sorted(files):
            if fname.lower().endswith((".xcs", ".xcg")) and not fname.startswith("."):
                full = os.path.join(root, fname)
                rel = os.path.relpath(full, data_dir)
                out.append({"label": rel, "path": full,
                            "kind": "system" if fname.lower().endswith(".xcs") else "geometry"})
    return _json_safe(sorted(out, key=lambda d: d["label"]))
