"""
xcmeshqa.pipeline -- the full check, as a pure function of one file.

run_check() loads a Topology, audits its topology, measures every element in
SI, evaluates the criteria, and folds everything into a provenance payload.
It performs no printing; the CLI (xc-meshqa.py) owns all console rendering,
and the demo verifies the returned values against exact numbers.
"""

from __future__ import annotations

from . import __version__
from .criteria import Criteria, evaluate
from .mesh import load_topology
from .quality import element_metrics
from .report import make_report
from .topology import audit_topology

# platform Status codes (common/status.h) -- the CLI exit code mirrors these
STATUS_COMPLETE, STATUS_WARNING, STATUS_ERROR = 21, 3, 1


def run_check(mesh_path: str, length_units: int | None = None,
              crit: Criteria | None = None, worst_n: int = 5) -> tuple[int, dict, object]:
    """Full audit + metrics + criteria for one Topology file.

    Returns (status_code, payload, table):
      status_code -- 21 Complete / 3 Warning / 1 Error (see module docstring)
      payload     -- provenance report dict (ready for write_report)
      table       -- MetricTable with the per-element results

    Status policy:
      Error   out-of-range indices, repeated node indices, zero-measure or
              inverted elements (hard defects a solver cannot use)
      Warning criteria violations, non-manifold edges, orphan nodes,
              duplicate elements, multiple connected components
    """
    mesh = load_topology(mesh_path, length_units=length_units)
    audit = audit_topology(mesh)
    table = element_metrics(mesh)
    verdict = evaluate(table, crit) if crit else {"violations": [], "counts": {}, "n_flagged": 0}

    n_defects = sum(len(r.defects) for r in table.results)
    hard = audit.hard_errors + n_defects
    soft = audit.soft_warnings + len(verdict["violations"])
    if hard:
        status = STATUS_ERROR
    elif soft:
        status = STATUS_WARNING
    else:
        status = STATUS_COMPLETE

    payload = make_report(
        status, [mesh_path],
        {
            "mesh": mesh.summary(),
            "topology_audit": audit.to_dict(),
            "quality": {"statistics": table.statistics(),
                        "defects": [{"set": r.set, "index": r.index, "type": r.type,
                                     "region_id": r.region_id, "defects": r.defects}
                                    for r in table.results if r.defects]},
            "criteria": {"limits": crit.limits(), **verdict} if crit
                        else {"limits": {}, "violations": [], "counts": {}, "n_flagged": 0},
        },
        tool_version=__version__,
    )
    return status, payload, table