"""Variant materialization (spec §4.5) — thin orchestration over the verified wire layer.

M0 scope: physical_constants overrides via xcsedit (script.variables overrides arrive with
the protobuf bindings in M1; the codec semantics are already fixed by converge's system_variables()).
"""
from __future__ import annotations

import os
from pathlib import Path

from . import xcsedit as X
from .codes import finding


def build_variant(baseline_path, run_id: str, variant_rel_dir: str, *,
                  ref_rewrites: dict[str, str] | None = None,
                  const_overrides: dict[str, list[float]] | None = None,
                  probe_root=None):
    """(variant_xcs_bytes, mirror_json_bytes, findings) for one parameter point.

    variant_rel_dir  project-root-relative directory of the run (e.g. "_studies/s/runs/s00001_r00001")
    ref_rewrites     old referenced_files value -> new relative path from the VARIANT's directory
    const_overrides  property-key name -> replacement doubles (component count must match)
    """
    buf = Path(baseline_path).read_bytes()
    edited = X.edit_system(
        buf,
        name=run_id,
        directory=f"{variant_rel_dir.strip('/')}/",     # platform convention: trailing slash
        drop_session=True,                              # uid/parent are session-scoped; server reassigns
        ref_rewrites=ref_rewrites or None,
        const_overrides=const_overrides or None,
    )
    summary = X.summarize(edited)
    mirror = X.mirror_json(summary)

    findings = []
    # S302: any referenced file that does not resolve from the variant's directory is
    # preserved verbatim (Demo4a precedent: a source STL already dangles in production).
    # Path-frame discipline (§3): probe references in the PROJECT frame, never the process CWD.
    probe_dir = (Path(probe_root) / variant_rel_dir) if probe_root else Path(variant_rel_dir)
    for ref in summary.get("referencedFiles", []):
        if not os.path.exists(os.path.normpath(os.path.join(probe_dir, ref))):
            findings.append(finding("S302", f"reference '{ref}' unresolvable from {variant_rel_dir} — preserved verbatim"))
    return edited, mirror, findings


def geometry_rewrites(baseline_xcs: Path, variant_dir_abs: Path) -> dict[str, str]:
    """Map each co-located baseline reference to its relative path from the variant directory.

    Only references that resolve against the BASELINE's directory are rewritten; anything
    else is left for build_variant to flag (S302) and preserve.
    """
    base_dir = baseline_xcs.parent
    summary = X.summarize(base_dir.joinpath(baseline_xcs.name).read_bytes())
    rewrites: dict[str, str] = {}
    for ref in summary.get("referencedFiles", []):
        candidate = (base_dir / ref)
        if candidate.exists():
            rewrites[ref] = os.path.relpath(candidate.resolve(), variant_dir_abs.resolve())
    return rewrites


# ---------------------------------------------------------------- M2: Script.variables path (pb2-based)

def ensure_bindings():
    """Put bindings/python on sys.path; raise a helpful error if build.py hasn't run."""
    import sys
    p = Path(__file__).resolve().parent.parent / "bindings" / "python"
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
    try:
        import concept_pb2  # noqa: F401
    except ImportError as e:
        raise ImportError("protobuf bindings missing — run `python3 bindings/build.py` first") from e


def _bucket_kinds(variables):
    """{name: kind} across a Variables message's four typed buckets (bool checked before int!)."""
    kinds = {}
    for names, kind in ((variables.int_names, "int"), (variables.bool_names, "bool"),
                        (variables.double_names, "double"), (variables.string_names, "string")):
        for n in names:
            kinds[n] = kind
    return kinds


def script_variable_kinds(baseline_path) -> dict:
    """Merged view of every Script.variables name → type bucket (converge system_variables order)."""
    ensure_bindings()
    import concept_pb2
    system = concept_pb2.System()
    system.ParseFromString(Path(baseline_path).read_bytes())
    kinds = {}
    for script in system.script:
        kinds.update(_bucket_kinds(script.variables))
    return kinds


def validate_script_overrides(baseline_path, overrides: dict) -> list:
    """Fail-fast pre-check BEFORE any run materializes (§plan discipline — no partial sweeps).

    Every parameter must exist in some Script.variables bucket; the codec-inferred value type
    must match the bucket kind (bool-before-int dispatch — Python bool subclasses int).
    """
    from .codes import finding
    kinds = script_variable_kinds(baseline_path)
    findings = []
    for name, val in overrides.items():
        if name not in kinds:
            findings.append(finding("S105", f"parameter '{name}' absent from baseline Script.variables — refusing to invent semantics"))
        else:
            kind = "bool" if isinstance(val, bool) else ("int" if isinstance(val, int) else ("double" if isinstance(val, float) else "string"))
            if kind != kinds[name]:
                findings.append(finding("S301", f"parameter '{name}': value type {kind} ≠ baseline bucket {kinds[name]}"))
    return findings


def build_variant_script(baseline_path, run_id: str, variant_rel_dir: str, *,
                         overrides: dict, ref_rewrites: dict | None = None, probe_root=None):
    """(variant_xcs_bytes, mirror_json_bytes, findings) via official bindings (M2 script path).

    Byte-preservation guarantee: cross-validation on 47 Demo4a production files showed official
    deterministic serialization reproduces every file byte-exact — so parse→edit→serialize keeps
    untouched regions identical with the same guarantee the TLV lane gives the constants path.
    Session fields (uid/parent) are zeroed; proto3 default-skipping drops them from output (§4.5 step 2).
    """
    ensure_bindings()
    import concept_pb2
    from . import xcsedit as X
    from .codes import finding

    buf = Path(baseline_path).read_bytes()
    system = concept_pb2.System()
    system.ParseFromString(buf)

    # §4.5 step 2 — identity fields; zeroing drops them on serialize (proto3 skips defaults)
    system.meta.name = run_id
    system.meta.directory = f"{variant_rel_dir.strip('/')}/"
    system.meta.uid = 0
    system.meta.parent = 0

    # D5 — geometry linked, never copied: rewrite matching refs in place
    if ref_rewrites:
        for i, ref in enumerate(system.referenced_files):
            if ref in ref_rewrites:
                system.referenced_files[i] = ref_rewrites[ref]

    # §4.5 step 3 — apply overrides to EVERY bucket occurrence across scripts (merged-view semantics)
    findings = []
    for name, newval in overrides.items():
        hit = False
        for script in system.script:
            v = script.variables
            if isinstance(newval, bool):
                pairs = [(v.bool_names, v.bool_values)]
            elif isinstance(newval, int):
                pairs = [(v.int_names, v.int_values)]
            elif isinstance(newval, float):
                pairs = [(v.double_names, v.double_values)]
            else:
                pairs = [(v.string_names, v.string_values)]
            for names, values in pairs:
                for i, n in enumerate(names):
                    if n == name:
                        values[i] = newval
                        hit = True
        if not hit:
            findings.append(finding("S301", f"parameter '{name}' vanished between validation and application"))

    edited = system.SerializeToString(deterministic=True)
    mirror = X.mirror_json(X.summarize(edited))

    # S302 probe in the PROJECT frame (§3 path discipline) — same rule as the constants path
    summary = X.summarize(edited)
    pdir = (Path(probe_root) / variant_rel_dir) if probe_root else Path(variant_rel_dir)
    import os as _os
    for ref in summary.get("referencedFiles", []):
        if not _os.path.exists(_os.path.normpath(_os.path.join(pdir, ref))):
            findings.append(finding("S302", f"reference '{ref}' unresolvable from {variant_rel_dir} — preserved verbatim"))
    return edited, mirror, findings
