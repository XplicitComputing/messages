"""Guided coupling editing: view, make, and edit couplings within and across systems.

Every mutation previews a diff and asks for confirmation (unless --yes), then persists
through xcschema.save_system() -- old files renamed aside as fallbacks, both the binary
.xcs and the human-editable .json twin re-serialized from the modified message. The
wizard enumerates real zones from each system's topology and suggests dofs from the
property keys both sides actually declare.
"""
from __future__ import annotations

import concept_pb2
import spatial_pb2

from .couplings import pk_base, system_property_keys
from .modes import DIM_NAMES, MODE_GUIDANCE, PROTO_MODES, DOCS_ONLY_MODES, mode_name, parse_mode
from .xcschema import XcSystem, find_system, iter_systems, save_system

# ---------------------------------------------------------------- prompts -----

def prompt_choice(label: str, options: list[str], default: int = 0, *,
                  input_fn=input, out=print) -> int:
    out(f"\n{label}")
    for i, opt in enumerate(options):
        out(f"  [{i}]{'*' if i == default else ' '} {opt}")
    while True:
        raw = input_fn(f"select (default {default}): ").strip()
        if not raw:
            return default
        if raw.isdigit() and 0 <= int(raw) < len(options):
            return int(raw)
        out("  enter a number from the list")


def prompt_text(label: str, default: str = "", *, input_fn=input, out=print) -> str:
    raw = input_fn(f"{label} [{default}]: ").strip()
    return raw if raw else default


def confirm(prompt: str, *, input_fn=input, out=print) -> bool:
    raw = input_fn(f"{prompt} [y/N]: ").strip().lower()
    return raw in ("y", "yes")


# ------------------------------------------------------------- region lists ---

def list_regions(node: XcSystem) -> list[dict]:
    """Resolvable zones for a system: Meta region-id lists unioned with topology ids."""
    from .geometry import DIM_TO_ELEMENTS, DIM_TO_META_LIST
    regions: dict[tuple[int, int], dict] = {}
    if node.message is not None:
        for dim, attr in DIM_TO_META_LIST.items():
            for rid in getattr(node.message.meta, attr):
                regions.setdefault((dim, int(rid)), {"dimensionality": dim, "id": int(rid), "count": 0})
    if node.topology is not None:
        for dim, attr in DIM_TO_ELEMENTS.items():
            elements = getattr(node.topology, attr)
            for rid in set(int(v) for v in elements.element_ids):
                entry = regions.setdefault((dim, rid), {"dimensionality": dim, "id": rid, "count": 0})
                entry["count"] += sum(1 for v in elements.element_ids if int(v) == rid)
    return sorted(regions.values(), key=lambda r: (r["dimensionality"], r["id"]))


def _zone_stub(dim: int, zone_id: int, name: str | None = None,
               topology=None) -> spatial_pb2.Zone:
    zone = spatial_pb2.Zone(name=name or f"{DIM_NAMES.get(dim, 'zone')}-{zone_id}",
                            id=int(zone_id), dimensionality=int(dim))
    if topology is not None:
        from .geometry import extract_zone_geometry
        g = extract_zone_geometry(topology, zone)
        if g is not None and g.bbox_min is not None:
            zone.element_count = g.count
            b = zone.bounds
            b.dims = len(g.bbox_min)
            b.min.extend(float(v) for v in g.bbox_min)
            b.max.extend(float(v) for v in g.bbox_max)
            b.is_set = True
    return zone


# --------------------------------------------------------------- formatting ---

def format_coupling(c) -> str:
    def z(zone):
        return f"{zone.name or '?'} (id {zone.id}, {DIM_NAMES.get(int(zone.dimensionality), '?')})"
    lines = [
        f"  name:         {c.name or '<unnamed>'}",
        f"  source:       {c.source_system} :: {z(c.source_region)}",
        f"  target:       {c.target_system} :: {z(c.target_region)}",
        f"  mode:         {mode_name(int(c.sampling_mode))} ({int(c.sampling_mode)})",
        f"  dofs:         {', '.join(c.dofs) or '(none)'}",
        f"  enabled:      {c.enabled}   forward: {c.forward}   reverse: {c.reverse}",
    ]
    return "\n".join(lines)


def _diff(before: str, after: str) -> str:
    import difflib
    return "\n".join(difflib.unified_diff(before.splitlines(), after.splitlines(),
                                          fromfile="before", tofile="after", lineterm=""))


def find_coupling(tree: XcSystem, name: str) -> tuple[XcSystem, object] | None:
    for node in iter_systems(tree):
        for coupling in node.couplings:
            if coupling.name == name:
                return node, coupling
    return None


# ------------------------------------------------------------------ add ------

def _pick_zone(node: XcSystem, side: str, *, input_fn, out) -> tuple[int, int]:
    regions = list_regions(node)
    if not regions:
        raise ValueError(f"system '{node.name}' exposes no resolvable zones "
                         "(no Meta region ids and no .xcg topology)")
    options = [f"{DIM_NAMES[r['dimensionality']]} id={r['id']} ({r['count']} elements)"
               for r in regions]
    idx = prompt_choice(f"{side} zone in system '{node.name}':", options, input_fn=input_fn, out=out)
    return regions[idx]["dimensionality"], regions[idx]["id"]


def _pick_mode(*, input_fn, out) -> int:
    all_modes = {**PROTO_MODES, **DOCS_ONLY_MODES}
    options = []
    for value in sorted(all_modes):
        g = MODE_GUIDANCE.get(value, {})
        note = " (documentation only)" if value in DOCS_ONLY_MODES else ""
        options.append(f"{all_modes[value]}{note} -- {g.get('description', '')}")
    idx = prompt_choice("Sampling mode:", options, default=2, input_fn=input_fn, out=out)
    return sorted(all_modes)[idx]


def add_coupling(tree: XcSystem, *, owner_name: str | None = None,
                 source_system: str | None = None, source_dim: int | None = None,
                 source_zone_id: int | None = None, target_system: str | None = None,
                 target_dim: int | None = None, target_zone_id: int | None = None,
                 mode=None, dofs: list[str] | None = None, enabled: bool = True,
                 forward: bool = True, reverse: bool = False, name: str | None = None,
                 interactive: bool = False, assume_yes: bool = False,
                 input_fn=input, out=print) -> object:
    """Create a coupling. Missing fields are prompted when interactive; else required."""
    # Coupling endpoints must expose resolvable zones; the parent that merely
    # declares couplings is not a valid endpoint.
    systems = [n for n in iter_systems(tree) if n.message is not None and list_regions(n)]
    if not systems:
        raise ValueError("no system in the tree exposes resolvable zones")
    if source_system is None and interactive:
        idx = prompt_choice("Source system:", [n.name for n in systems], input_fn=input_fn, out=out)
        source_system = systems[idx].name
    if target_system is None and interactive:
        idx = prompt_choice("Target system:", [n.name for n in systems], default=1 if len(systems) > 1 else 0,
                            input_fn=input_fn, out=out)
        target_system = systems[idx].name
    if not source_system or not target_system:
        raise ValueError("add requires --source-system and --target-system (or --guided)")
    src_node = find_system(tree, source_system)
    tgt_node = find_system(tree, target_system)
    if src_node is None or tgt_node is None:
        raise ValueError(f"unknown system(s): {source_system!r}, {target_system!r}")
    if source_dim is None or source_zone_id is None:
        if not interactive:
            raise ValueError("add requires --source-dim and --source-zone-id (or --guided)")
        source_dim, source_zone_id = _pick_zone(src_node, "Source", input_fn=input_fn, out=out)
    if target_dim is None or target_zone_id is None:
        if not interactive:
            raise ValueError("add requires --target-dim and --target-zone-id (or --guided)")
        target_dim, target_zone_id = _pick_zone(tgt_node, "Target", input_fn=input_fn, out=out)
    if mode is None:
        if not interactive:
            raise ValueError("add requires --mode (or --guided)")
        mode = _pick_mode(input_fn=input_fn, out=out)
    mode_value = parse_mode(mode)
    if dofs is None:
        common = sorted(system_property_keys(src_node) & system_property_keys(tgt_node))
        if interactive:
            raw = prompt_text("Coupled property keys (comma-separated; Enter for shared keys)",
                              ", ".join(common), input_fn=input_fn, out=out)
            dofs = [d.strip() for d in raw.split(",") if d.strip()]
        else:
            dofs = common
    owner = find_system(tree, owner_name) if owner_name else None
    if owner is None:
        # Inter-system couplings belong to the common parent; intra-system ones to the system.
        chain, node = set(), src_node
        while node is not None:
            chain.add(id(node)); node = node.parent
        node = tgt_node
        while node is not None and id(node) not in chain:
            node = node.parent
        owner = node or src_node
    coupling = concept_pb2.Coupling(
        name=name or f"{src_node.name}->{tgt_node.name}",
        source_system=src_node.name, target_system=tgt_node.name,
        source_region=_zone_stub(source_dim, source_zone_id, topology=src_node.topology),
        target_region=_zone_stub(target_dim, target_zone_id, topology=tgt_node.topology),
        sampling_mode=mode_value, dofs=list(dofs), enabled=enabled,
        forward=forward, reverse=reverse)
    out(f"\nNew coupling on '{owner.name}':")
    out(format_coupling(coupling))
    if not assume_yes and not confirm("Write this coupling?", input_fn=input_fn, out=out):
        raise SystemExit("aborted; nothing written")
    owner.message.couplings.append(coupling)
    save_system(owner)
    return coupling


# ----------------------------------------------------------------- edit ------

def edit_coupling(tree: XcSystem, name: str, *, mode=None, source_zone_id: int | None = None,
                  target_zone_id: int | None = None, dofs: list[str] | None = None,
                  enabled: bool | None = None, forward: bool | None = None,
                  reverse: bool | None = None, interactive: bool = False,
                  assume_yes: bool = False, input_fn=input, out=print) -> object:
    found = find_coupling(tree, name)
    if found is None:
        raise ValueError(f"no coupling named '{name}' in the tree")
    owner, coupling = found
    before = format_coupling(coupling)
    if interactive:
        mode = parse_mode(prompt_text("Sampling mode", mode_name(int(coupling.sampling_mode)),
                                     input_fn=input_fn, out=out))
        raw = prompt_text("Coupled property keys (comma-separated)", ", ".join(coupling.dofs),
                          input_fn=input_fn, out=out)
        dofs = [d.strip() for d in raw.split(",") if d.strip()]
        enabled = prompt_text("Enabled (y/n)", "y" if coupling.enabled else "n",
                              input_fn=input_fn, out=out).lower().startswith("y")
    if mode is not None:
        coupling.sampling_mode = parse_mode(mode)
    if dofs is not None:
        del coupling.dofs[:]
        coupling.dofs.extend(dofs)
    if source_zone_id is not None:
        coupling.source_region.CopyFrom(_zone_stub(int(coupling.source_region.dimensionality),
                                                   source_zone_id))
    if target_zone_id is not None:
        coupling.target_region.CopyFrom(_zone_stub(int(coupling.target_region.dimensionality),
                                                   target_zone_id))
    if enabled is not None:
        coupling.enabled = bool(enabled)
    if forward is not None:
        coupling.forward = bool(forward)
    if reverse is not None:
        coupling.reverse = bool(reverse)
    out("\nDiff:")
    out(_diff(before, format_coupling(coupling)) or "  (no changes)")
    if not assume_yes and not confirm(f"Save changes to '{name}' on '{owner.name}'?",
                                      input_fn=input_fn, out=out):
        raise SystemExit("aborted; nothing written")
    save_system(owner)
    return coupling


def set_enabled(tree: XcSystem, name: str, enabled: bool) -> object:
    found = find_coupling(tree, name)
    if found is None:
        raise ValueError(f"no coupling named '{name}' in the tree")
    owner, coupling = found
    coupling.enabled = bool(enabled)
    save_system(owner)
    return coupling


def remove_coupling(tree: XcSystem, name: str, *, assume_yes: bool = False,
                    input_fn=input, out=print) -> None:
    found = find_coupling(tree, name)
    if found is None:
        raise ValueError(f"no coupling named '{name}' in the tree")
    owner, coupling = found
    if not assume_yes and not confirm(f"Remove coupling '{name}' from '{owner.name}'? "
                                      "(previous file kept as fallback)", input_fn=input_fn, out=out):
        raise SystemExit("aborted; nothing written")
    owner.message.couplings.remove(coupling)
    save_system(owner)
