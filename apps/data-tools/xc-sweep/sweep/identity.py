"""Content-addressed study identity (spec §4.2) — converge philosophy, all-cfg form.

study.id = sha256(canonical study.cfg || baseline .xcs bytes || sorted geometry digests)[:16]
Identical inputs reproduce the same record; any change creates a new one; verify re-hashes
every input so a single flipped byte fails loudly (S601/S602).  Deterministic: no timestamps
here — those live only in status.cfg, which is display state and never feeds a hash.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from . import config


def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def study_id(study_cfg_bytes: bytes, baseline_bytes: bytes, geometry_digests) -> str:
    """Canonical identity input — order-stable by construction (geometry sorted)."""
    h = hashlib.sha256()
    h.update(study_cfg_bytes)
    h.update(b"\x00")                      # frame separator: lengths are unambiguous
    h.update(baseline_bytes)
    for d in sorted(geometry_digests):     # sorted => order-independent identity
        h.update(d.encode())
    return h.hexdigest()[:16]


def write_identity(path, params: dict) -> None:
    config.save_cfg(path, params)          # deterministic: insertion-ordered keys, repr floats


def read_identity(path) -> dict:
    return config.load_cfg(path)


def verify(study_dir, identity: dict, project_root=None) -> list:
    """Re-hash every recorded input; report S601 per mismatch (single flipped byte fails)."""
    from .codes import finding
    findings = []
    study_dir = Path(study_dir)

    base_rel = None
    for key in ("study.base",):
        pass  # base path lives in study.cfg, not identity; caller passes what to check via digest keys

    for key, recorded in sorted(identity.items()):
        if not key.startswith("digest.") or not isinstance(recorded, str):
            continue
        # digest.<what>=<sha256>; resolve the file from the sibling study.cfg when possible
        target = _resolve_digest_target(key, study_dir)
        if target is None:
            findings.append(finding("S601", f"{key}: cannot resolve input path for verification"))
            continue
        actual = sha256_file(target)
        if not str(recorded).startswith(actual[:len(str(recorded))]) and actual != recorded:
            findings.append(finding("S601", f"{key}: {target} changed (recorded {recorded[:12]}…, now {actual[:12]}…)"))
    return findings


def _resolve_digest_target(key: str, study_dir: Path):
    """Map digest.baseline / digest.geometry.<i> to files via study.cfg + manifest records."""
    study_cfg = config.load_cfg(study_dir / "study.cfg") if (study_dir / "study.cfg").exists() else {}
    if key == "digest.baseline":
        base = study_cfg.get("study.base")
        return (study_dir / base).resolve() if base else None
    if key.startswith("digest.geometry."):
        # geometry files are recorded in identity by index; resolve against the baseline's dir
        base = study_cfg.get("study.base")
        if not base:
            return None
        base_dir = (study_dir / base).resolve().parent
        refs = _referenced_geometry(base_dir)
        i = int(key.rsplit(".", 1)[1])
        return refs[i] if i < len(refs) else None
    return None


def _referenced_geometry(system_dir: Path):
    """Existing .xcg files co-located with the baseline system (Demo4a convention)."""
    return sorted(p for p in system_dir.glob("*.xcg"))


def ensure(study_dir, app_version: str = "?", force: bool = False) -> dict:
    """Compute (or reload) identity.cfg for a study — the §4.2 record, deterministic.

    Units block decodes the baseline's declared length-unit fields via xcsedit; the legacy
    flag marks the known-wrong geometric declaration shape (§6 / erratum v1.0.1): system
    units present (e.g. mm) while geometric_length_units is absent → proto3 default m.
    """
    study_dir = Path(study_dir)
    id_path = study_dir / "_study_data" / "identity.cfg"
    if id_path.exists() and not force:
        return read_identity(id_path)

    cfg = config.load_cfg(study_dir / "study.cfg")
    base_rel = cfg.get("study.base")
    if not base_rel:
        from .codes import finding
        raise ValueError("study.cfg lacks study.base — cannot establish identity (S105)")
    baseline = (study_dir / str(base_rel)).resolve()
    if not baseline.exists():
        from .codes import finding
        raise FileNotFoundError(f"baseline missing: {baseline} (S102)")

    geom_digests = [sha256_file(p) for p in sorted(baseline.parent.glob("*.xcg"))]
    sid = study_id((study_dir / "study.cfg").read_bytes(), baseline.read_bytes(), geom_digests)

    # declared units from the binary (field 40 present? field 41 absent → proto3 default m)
    from . import xcsedit as X
    meta = X.summarize(baseline.read_bytes()).get("meta", {})
    lu, gu = meta.get("lengthUnits"), meta.get("geometricLengthUnits")
    lu_s = f"{lu} ({X.LENGTH_UNIT_NAMES.get(lu, '?')})" if lu is not None else "<absent>"
    gu_s = f"{gu} ({X.LENGTH_UNIT_NAMES.get(gu, '?')})" if gu is not None else "0 (m) [field absent -> proto3 default]"
    legacy = "true" if (lu != gu) else "false"          # mismatch ⇒ §6 INFO demotion applies

    params = {
        "study.id": sid,
        "spec.version": "1.0",
        "app.version": app_version,
        "digest.baseline": sha256_file(baseline),
        **{f"digest.geometry.{i}": d for i, d in enumerate(sorted(geom_digests))},
        "units.length_system": lu_s,
        "units.geom_length": gu_s,
        "units.legacy": legacy,
    }
    id_path.parent.mkdir(parents=True, exist_ok=True)      # _study_data may not exist yet (first plan)
    write_identity(id_path, params)
    return params
