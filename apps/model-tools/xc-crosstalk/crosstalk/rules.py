"""The I8xx rule engine: every declared coupling checked against real zones.

Standards: 'strict' (pre-solve gate for production runs) and 'relaxed' (exploratory).
Each finding carries a recommendation -- the guidance half of xc-crosstalk.
"""
from __future__ import annotations

from .codes import Finding, Severity
from .couplings import CouplingView, all_views, pk_base, system_property_keys
from .modes import DIM_NAMES, MODE_GUIDANCE, is_documented, mode_name
from .xcschema import XcSystem

DERIVATIVE_MODIFIERS = ("Gradient", "Normal", "Flux", "Derivative")


def _common_ancestor(a: XcSystem | None, b: XcSystem | None) -> XcSystem | None:
    if a is None or b is None:
        return None
    chain = set()
    node = a
    while node is not None:
        chain.add(id(node))
        node = node.parent
    node = b
    while node is not None:
        if id(node) in chain:
            return node
        node = node.parent
    return None


def _check_identity(view: CouplingView, out: list[Finding]) -> None:
    c = view.coupling
    if not c.source_system and (c.source_uid or c.source_region.name):
        out.append(Finding("I814", Severity.WARNING,
                           f"coupling '{view.name}' identifies its source by uid only; "
                           "uids are valid within a session, names persist",
                           subject=view.name,
                           recommendation="Set source_system to the persistent system name."))
    if not c.target_system and (c.target_uid or c.target_region.name):
        out.append(Finding("I814", Severity.WARNING,
                           f"coupling '{view.name}' identifies its target by uid only",
                           subject=view.name,
                           recommendation="Set target_system to the persistent system name."))
    if (c.source_uid or c.target_uid) and c.source_system and c.target_system:
        out.append(Finding("I814", Severity.INFO,
                           f"coupling '{view.name}' carries session uids alongside names; "
                           "names are the persistent key",
                           subject=view.name, detail={"source_uid": c.source_uid,
                                                      "target_uid": c.target_uid}))


def _check_resolution(view: CouplingView, out: list[Finding]) -> None:
    c = view.coupling
    for side, node, g in (("source", view.source_node, view.src_geom),
                          ("target", view.target_node, view.tgt_geom)):
        if node is None:
            out.append(Finding("I801", Severity.ERROR,
                               f"coupling '{view.name}': {side} system "
                               f"'{getattr(c, side + '_system')}' not found in the project tree",
                               subject=view.name,
                               recommendation="Fix the system name or add the system to the tree."))
        elif g is None:
            out.append(Finding("I801", Severity.ERROR,
                               f"coupling '{view.name}': {side} region "
                               f"'{getattr(c, side + '_region').name}' (id "
                               f"{getattr(c, side + '_region').id}) does not resolve in "
                               f"system '{node.name}'",
                               subject=view.name,
                               recommendation="Run `regions <project> <system>` and pick a zone "
                                              "that exists; or attach the .xcg geometry."))
        elif g.source == "snapshot":
            out.append(Finding("I801", Severity.WARNING,
                               f"coupling '{view.name}': {side} region resolved only from the "
                               "embedded snapshot (no matching topology elements)",
                               subject=view.name,
                               recommendation="Verify the zone id/dimensionality against the .xcg; "
                                              "snapshot bounds may be stale."))


def _check_mode(view: CouplingView, out: list[Finding]) -> None:
    mode = view.mode
    if not is_documented(mode):
        out.append(Finding("I810", Severity.ERROR,
                           f"coupling '{view.name}': sampling_mode {mode} is in neither the "
                           "proto vocabulary (0-7) nor the documented table",
                           subject=view.name, detail={"sampling_mode": mode},
                           recommendation="Use a named mode: 1:1, nearest, distance, least-square, "
                                          "projected, view-factor, immersed."))
    elif mode == 8:
        out.append(Finding("I810", Severity.WARNING,
                           f"coupling '{view.name}': sampling_mode 8 ('contact') appears in the "
                           "documentation but not in the proto comment (0-7)",
                           subject=view.name, detail={"sampling_mode": mode},
                           recommendation="Confirm with xcompute-server that value 8 means contact; "
                                          "consider 'nearest' if it does not."))
    elif mode == 0:
        out.append(Finding("I810", Severity.INFO,
                           f"coupling '{view.name}': sampling_mode is 'default'; the server picks "
                           "a mapping at solve time",
                           subject=view.name,
                           recommendation="Name a mode explicitly for reproducible coupling."))
    guidance = MODE_GUIDANCE.get(mode)
    if not guidance:
        return
    for side, g in (("source", view.src_geom), ("target", view.tgt_geom)):
        if g is not None and g.dimensionality not in guidance["dims"]:
            sev = Severity.ERROR if mode in (5, 6) else Severity.WARNING
            out.append(Finding("I802", sev,
                               f"coupling '{view.name}': {side} zone dimensionality "
                               f"{g.dimensionality} ({DIM_NAMES.get(g.dimensionality, '?')}) is not "
                               f"designed for mode '{mode_name(mode)}'",
                               subject=view.name,
                               recommendation=f"Pick a {DIM_NAMES.get(next(iter(guidance['dims'])), 'compatible')} "
                                              "zone, or change the sampling mode."))


def _check_geometry(view: CouplingView, standard: str, out: list[Finding]) -> None:
    m = view.metrics
    if not view.src_geom or not view.tgt_geom:
        return
    guidance = MODE_GUIDANCE.get(view.mode, {})
    overlap = m.get("overlap_fraction")
    if overlap is not None and overlap <= 0.0:
        sev = Severity.ERROR if view.mode in (1, 5, 8) else Severity.WARNING
        out.append(Finding("I803", sev,
                           f"coupling '{view.name}': source and target bounding boxes do not "
                           "overlap at all",
                           subject=view.name, detail={"overlap_fraction": overlap},
                           recommendation="Check the zone ids and that both geometries share one "
                                          "coordinate frame."))
    gap = m.get("min_gap")
    hs = view.src_geom.characteristic_h
    ht = view.tgt_geom.characteristic_h
    h_min = min((h for h in (hs, ht) if h), default=None)
    if gap is not None and h_min:
        tol = {"zero": 0.05 * h_min, "small": 0.5 * h_min}.get(guidance.get("gap_class", "any"))
        if tol is not None and gap > tol:
            sev = Severity.ERROR if guidance["gap_class"] == "zero" else Severity.WARNING
            out.append(Finding("I804", sev,
                               f"coupling '{view.name}': minimum interface gap {gap:.4g} exceeds "
                               f"the {guidance['gap_class']}-gap tolerance {tol:.4g} for mode "
                               f"'{mode_name(view.mode)}'",
                               subject=view.name, detail={"min_gap": gap, "tolerance": tol},
                               recommendation="Close the gap (shared interface mesh) or switch to a "
                                              "gap-tolerant mode such as 'nearest'."))
    hr = m.get("h_ratio")
    lo, hi = (0.5, 2.0) if standard == "strict" else (1 / 3, 3.0)
    if hr is not None and not (lo <= hr <= hi):
        out.append(Finding("I805", Severity.WARNING,
                           f"coupling '{view.name}': element-size ratio h_source/h_target = "
                           f"{hr:.3g} outside [{lo:g}, {hi:g}] ({standard})",
                           subject=view.name, detail={"h_ratio": hr},
                           recommendation="Refine the coarser interface mesh; coupling stability "
                                          "depends on interface mesh quality."))
    if view.mode == 1 and m.get("count_ratio") not in (None, 1.0):
        out.append(Finding("I806", Severity.ERROR,
                           f"coupling '{view.name}': '1:1' mode but element counts differ "
                           f"({view.src_geom.count} vs {view.tgt_geom.count})",
                           subject=view.name, detail={"count_ratio": m.get("count_ratio")},
                           recommendation="Use identical interface meshes for 1:1, or switch to "
                                          "'nearest' / 'least-square'."))
    if view.mode == 4 and m.get("count_ratio") not in (None,) and \
            not (0.25 <= m["count_ratio"] <= 4.0):
        out.append(Finding("I806", Severity.WARNING,
                           f"coupling '{view.name}': least-squares fit with element-count ratio "
                           f"{m['count_ratio']:.3g} is poorly conditioned",
                           subject=view.name, detail={"count_ratio": m["count_ratio"]},
                           recommendation="Balance the interface mesh densities."))
    if view.mode == 6 and gap is not None and gap <= 0.0:
        out.append(Finding("I811", Severity.WARNING,
                           f"coupling '{view.name}': view-factor surfaces are coincident; "
                           "self-view / obstruction cannot be ruled out",
                           subject=view.name, detail={"min_gap": gap},
                           recommendation="Separate the radiating surfaces or verify no shared "
                                          "elements between the two zones."))
    mr = m.get("measure_ratio")
    if mr is not None and not (0.1 <= mr <= 10.0):
        out.append(Finding("I812", Severity.WARNING,
                           f"coupling '{view.name}': mean element measure ratio {mr:.3g} implies "
                           "implausible flux scaling across the interface",
                           subject=view.name, detail={"measure_ratio": mr},
                           recommendation="Check that both zones use the same dimensionality class."))


def _check_dofs(view: CouplingView, out: list[Finding]) -> None:
    c = view.coupling
    if not c.dofs:
        return
    src_keys = system_property_keys(view.source_node) if view.source_node else set()
    tgt_keys = system_property_keys(view.target_node) if view.target_node else set()
    for dof in c.dofs:
        missing = [side for side, keys in (("source", src_keys), ("target", tgt_keys))
                   if keys and dof not in keys]
        if missing:
            out.append(Finding("I807", Severity.ERROR,
                               f"coupling '{view.name}': coupled property key '{dof}' is not "
                               f"declared by the {' and '.join(missing)} system",
                               subject=view.name, detail={"dof": dof, "missing_from": missing},
                               recommendation="Add the key to Meta.properties or a Model's "
                                              "available_outputs on the missing side."))
        # I808: same base quantity declared as a derivative on one side, plain value on other.
        for side_keys, other_keys in ((src_keys, tgt_keys), (tgt_keys, src_keys)):
            mine = [k for k in side_keys if pk_base(k) == pk_base(dof)]
            theirs = [k for k in other_keys if pk_base(k) == pk_base(dof)]
            def _is_deriv(k): return any(m in k.split("|")[1:] for m in DERIVATIVE_MODIFIERS)
            if mine and theirs and any(_is_deriv(k) for k in mine) != any(_is_deriv(k) for k in theirs):
                out.append(Finding("I808", Severity.WARNING,
                                   f"coupling '{view.name}': '{pk_base(dof)}' is declared as a "
                                   "derivative on one side and a plain value on the other; the two "
                                   "sides exchange different dimensional objects",
                                   subject=view.name, detail={"dof": dof},
                                   recommendation="Couple matching quantities (value-to-value or "
                                                  "gradient-to-gradient)."))
                break
    families = MODE_GUIDANCE.get(view.mode, {}).get("pk_families", [])
    if families and not any(pk_base(d) in families for d in c.dofs):
        out.append(Finding("I809", Severity.WARNING,
                           f"coupling '{view.name}': mode '{mode_name(view.mode)}' usually couples "
                           f"{', '.join(families)}, but dofs are {list(c.dofs)}",
                           subject=view.name, detail={"dofs": list(c.dofs)},
                           recommendation="Confirm the physics pairing; this is advisory only."))


def _check_units_and_ownership(view: CouplingView, out: list[Finding]) -> None:
    s, t = view.source_node, view.target_node
    if s and t and s.message is not None and t.message is not None:
        us, ut = int(s.message.meta.geometric_length_units), int(t.message.meta.geometric_length_units)
        if us != ut:
            out.append(Finding("I813", Severity.ERROR,
                               f"coupling '{view.name}': geometric length units disagree "
                               f"(source {us}, target {ut}); interface geometry is not comparable",
                               subject=view.name, detail={"source_units": us, "target_units": ut},
                               recommendation="Convert one geometry to the other's length units before "
                                              "coupling."))
    if s and t and s is not t:
        ancestor = _common_ancestor(s, t)
        if ancestor is not None and view.owner is not ancestor:
            out.append(Finding("I815", Severity.WARNING,
                               f"coupling '{view.name}' links two systems but is declared on "
                               f"'{view.owner.name}' instead of their common parent "
                               f"'{ancestor.name}'",
                               subject=view.name,
                               recommendation="Move inter-system couplings onto the parent system; "
                                              "children own only intra-system couplings."))


def run_checks(tree: XcSystem, standard: str = "strict") -> tuple[list[CouplingView], list[Finding]]:
    views = all_views(tree)
    findings: list[Finding] = []
    for view in views:
        _check_identity(view, findings)
        _check_resolution(view, findings)
        _check_mode(view, findings)
        _check_geometry(view, standard, findings)
        _check_dofs(view, findings)
        _check_units_and_ownership(view, findings)
    return views, findings
