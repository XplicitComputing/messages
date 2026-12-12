"""
xcviz.clip -- crinkle clipping of display surfaces.

A *crinkle* cut keeps whole elements whose centroid passes the clip
predicate, instead of slicing triangles at the boundary: the result stays
conformal to the mesh (no interpolated geometry), which is what "crinkle"
means in VTK-style clipping. Predicates are evaluated in SI meters, so global
physical quantities stay SI regardless of the file's local length units.

A ClipSet is the conjunction of its clips: a triangle survives iff every
active predicate keeps its centroid.
"""

from __future__ import annotations

import numpy as np


class ClipError(ValueError):
    """A clip specification is invalid."""


class ClipPlane:
    """Half-space keeper: keeps points with dot(normal, p - origin) >= 0.

    origin : point on the plane [m]
    normal : outward direction of the KEPT side [unitless]; normalized here
    """

    def __init__(self, origin, normal):
        self.origin = np.asarray(origin, dtype=np.float64)
        n = np.asarray(normal, dtype=np.float64)
        norm = float(np.linalg.norm(n))
        if norm == 0.0:
            raise ClipError("clip plane normal must be non-zero")
        self.normal = n / norm

    def keeps(self, p) -> bool:
        return bool(np.dot(self.normal, np.asarray(p, dtype=np.float64) - self.origin) >= 0.0)


class ClipBox:
    """Axis-aligned box keeper: keeps points with lo <= p <= hi [m]."""

    def __init__(self, lo, hi):
        lo = np.asarray(lo, dtype=np.float64)
        hi = np.asarray(hi, dtype=np.float64)
        if lo.shape != (3,) or hi.shape != (3,):
            raise ClipError("clip box bounds must be -vectors")
        if np.any(lo > hi):
            raise ClipError(f"clip box lower bound exceeds upper: {lo} vs {hi}")
        self.lo, self.hi = lo, hi

    def keeps(self, p) -> bool:
        q = np.asarray(p, dtype=np.float64)
        return bool(np.all(q >= self.lo) and np.all(q <= self.hi))


class ClipSet:
    """Conjunction of clips; empty set keeps everything."""

    def __init__(self, clips=None):
        self.clips = list(clips) if clips else []

    @property
    def active(self) -> bool:
        return bool(self.clips)

    def keeps(self, p) -> bool:
        return all(c.keeps(p) for c in self.clips)


# unit axis helpers for the GUI's normal presets
AXES = {"+X": (0, +1.0), "-X": (0, -1.0),
        "+Y": (1, +1.0), "-Y": (1, -1.0),
        "+Z": (2, +1.0), "-Z": (2, -1.0)}
