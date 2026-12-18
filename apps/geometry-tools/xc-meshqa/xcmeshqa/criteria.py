"""
xcmeshqa.criteria -- pass/fail evaluation of metric tables against limits.

Defaults follow industry meshing practice (ANSYS Meshing quality bands,
Altair HyperMesh "generally acceptable" values, and the criteria printed in
public sheet-metal/automotive meshing briefs); every limit is overridable on
the CLI. A metric that an element does not carry (e.g. taper for TET4) is
simply not evaluated for it.

  jacobian_ratio >= 0.5    folded elements are caught by the defect flags;
                           this gates strongly tapered/bent cells
  skewness       <= 0.5    ANSYS "good" boundary (0.25 = excellent)
  warp_deg       <= 15     common meshing-brief limit (Altair: 5 acceptable)
  aspect_ratio   <= 5      common brief limit for quads/tris
  min_angle      >= 20     sliver gate (briefs: 20-30 deg for tris)
  max_angle      <= 135    standard upper corner-angle bound
"""

from __future__ import annotations

from .quality import MetricTable, ElementResult

# A value within this band of a limit is treated as equal to it: floating-
# point noise at the boundary must not fail a gate (e.g. an analytic J ratio
# of exactly 0.5 evaluating to 0.4999999999999999).
TOL = 1e-9


def _under(value: float, limit: float) -> bool:
    """value < limit, tolerant of boundary noise."""
    return value < limit - TOL * max(1.0, abs(limit))


def _over(value: float, limit: float) -> bool:
    """value > limit, tolerant of boundary noise."""
    return value > limit + TOL * max(1.0, abs(limit))


class Criteria:
    """Evaluation limits. None disables a check."""

    def __init__(self, jacobian_min: float | None = 0.5,
                 skew_max: float | None = 0.5,
                 warp_deg_max: float | None = 15.0,
                 aspect_max: float | None = 5.0,
                 min_angle_min: float | None = 20.0,
                 max_angle_max: float | None = 135.0):
        self.jacobian_min = jacobian_min
        self.skew_max = skew_max
        self.warp_deg_max = warp_deg_max
        self.aspect_max = aspect_max
        self.min_angle_min = min_angle_min
        self.max_angle_max = max_angle_max

    def limits(self) -> dict:
        return {
            "jacobian_ratio": {"min": self.jacobian_min},
            "skewness": {"max": self.skew_max},
            "warp_deg": {"max": self.warp_deg_max},
            "aspect_ratio": {"max": self.aspect_max},
            "min_angle": {"min": self.min_angle_min},
            "max_angle": {"max": self.max_angle_max},
        }

    def check(self, r: ElementResult) -> list[dict]:
        """Violations for one element: [{metric, value, limit}]."""
        out = []
        m = r.metrics
        if self.jacobian_min is not None and "jacobian_ratio" in m \
                and _under(m["jacobian_ratio"], self.jacobian_min):
            out.append({"metric": "jacobian_ratio", "value": m["jacobian_ratio"],
                        "limit": f">= {self.jacobian_min}"})
        if self.skew_max is not None and "skewness" in m \
                and _over(m["skewness"], self.skew_max):
            out.append({"metric": "skewness", "value": m["skewness"],
                        "limit": f"<= {self.skew_max}"})
        if self.warp_deg_max is not None and "warp_deg" in m \
                and _over(m["warp_deg"], self.warp_deg_max):
            out.append({"metric": "warp_deg", "value": m["warp_deg"],
                        "limit": f"<= {self.warp_deg_max}"})
        if self.aspect_max is not None and "aspect_ratio" in m \
                and _over(m["aspect_ratio"], self.aspect_max):
            out.append({"metric": "aspect_ratio", "value": m["aspect_ratio"],
                        "limit": f"<= {self.aspect_max}"})
        if self.min_angle_min is not None and "min_angle" in m \
                and _under(m["min_angle"], self.min_angle_min):
            out.append({"metric": "min_angle", "value": m["min_angle"],
                        "limit": f">= {self.min_angle_min}"})
        if self.max_angle_max is not None and "max_angle" in m \
                and _over(m["max_angle"], self.max_angle_max):
            out.append({"metric": "max_angle", "value": m["max_angle"],
                        "limit": f"<= {self.max_angle_max}"})
        return out


DEFAULT_CRITERIA = Criteria()


def evaluate(table: MetricTable, crit: Criteria) -> dict:
    """Evaluate a metric table; returns {violations, counts, n_flagged}.

    Elements carrying a defect (zero_measure/inverted/bowtie) are never
    evaluated against criteria -- they are already hard errors.
    """
    violations = []
    counts: dict[str, int] = {}
    n_flagged = 0
    for r in table.results:
        if r.defects:
            continue
        v = crit.check(r)
        if v:
            n_flagged += 1
            for item in v:
                counts[item["metric"]] = counts.get(item["metric"], 0) + 1
                violations.append({"set": r.set, "index": r.index, "type": r.type,
                                   "region_id": r.region_id, **item})
    return {"violations": violations, "counts": counts, "n_flagged": n_flagged}
