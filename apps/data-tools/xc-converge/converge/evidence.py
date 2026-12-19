"""Evidence records: what was measured, from which bytes, and why it can be trusted.

Placement follows the project's file policy -- small files intrinsic to a system live in
that system, larger supporting material is referenced, and anything shared between systems
hangs off their common parent.  A study spans several runs, so:

    <common-parent>/_converge_data/<study-id>/study.json   the family record (shared)
                                  /            study.md     human report
                                              study.csv    one row per level
    <each-level>/_converge_data/<study-id>/qoi.json        that run's reduction (intrinsic)

The directory name begins with '_' exactly as _system_data and _geometry_data do, so
System::load and importDirectory skip it: the evidence travels with the project without
ever being mistaken for a system.  xc-converge writes new files only -- it never rewrites
a .xcs, which stays owned by xcompute-server.

Study identity is a content hash of the inputs, not a timestamp: identical bytes produce
the same record (idempotent), and any change produces a new one, so history is auditable
rather than overwritten in place.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .codes import Finding, Severity
from .xcschema import sha256

SERIES = "_converge_data"          # '_' prefix: reserved for data, skipped by the server


@dataclass
class EvidenceRecord:
    study_id: str
    root: Path                     # common parent that owns the shared record
    paths: dict[str, Path]         # kind -> written file
    findings: list[Finding]


# --- identity and provenance -------------------------------------------------

def _canonical(payload: dict) -> bytes:
    """Stable bytes for hashing: sorted keys, no incidental whitespace."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()


def study_id(levels_payload: list[dict], qoi_key: str, domain: str) -> str:
    """Content-addressed identity: same inputs and question => same id.

    Paths are deliberately excluded -- an evidence record must denote the same engineering
    on any machine, so identity comes from measured values plus the hashes of the bytes
    that produced them, never from where those bytes happened to live.
    """
    digest = hashlib.sha256(_canonical({
        "qoi": qoi_key, "domain": domain,
        "levels": [{"h": lv.get("h"), "qoi": lv.get("qoi"), "units": lv.get("units")}
                   for lv in levels_payload]})).hexdigest()
    slug = "".join(c if c.isalnum() else "_" for c in qoi_key)[:24].strip("_") or "qoi"
    return f"{slug}_{digest[:12]}"


def input_hashes(paths: list[Path]) -> dict[str, str]:
    """SHA-256 of every byte the record depends on, keyed by path as written."""
    return {str(p): sha256(Path(p)) for p in sorted(set(map(str, paths))) if Path(p).is_file()}


def common_parent(paths: list[Path]) -> Path:
    """Lowest directory containing every level -- where shared material belongs."""
    resolved = [Path(p).resolve() for p in paths]
    return Path(os.path.commonpath([str(r) for r in resolved])) if len(resolved) > 1 else resolved[0]


def series_dir(owner: Path, study: str) -> Path:
    return owner / SERIES / study


# --- rendering ---------------------------------------------------------------

def to_csv(levels: list[dict]) -> str:
    buf = io.StringIO()
    fields = ["label", "path", "h", "length_unit", "qoi", "units", "h_source"]
    writer = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    for row in levels:
        writer.writerow({k: row.get(k) for k in fields})
    return buf.getvalue()


def to_markdown(record: dict, study: dict) -> str:
    lines = [f"# Convergence evidence — {record['quantity_of_interest']}", "",
             f"*study id:* `{record['study_id']}`  *generated:* {record['generated_utc']}  "
             f"*tool:* xc-converge {record.get('tool_version', '')}", "",
             f"Domain **{study['domain']}**; refinement ratios "
             f"r(coarse→mid) = {study['ratios'].get('r21')}, r(mid→fine) = "
             f"{study['ratios'].get('r32')}"
             + ("" if study["ratios"].get("uniform", True) else " *(non-uniform)*"), "",
             "| level | h [unit] | value | units | h source |", "|---|---:|---:|---|---|"]
    for lv in record["levels"]:
        qoi = "n/a" if lv.get("qoi") is None else f"{lv['qoi']:+.9g}"
        lines.append(f"| {lv['label']} | {lv['h']:.6g} | {qoi} | {lv.get('units') or '-'} "
                     f"| {lv.get('h_source', '')} |")

    lines += ["", f"**Observed order p** = {study['observed_order']:.9g}",
              f"**Extrapolated value** = {study['extrapolated']:+.9g}", ""]
    if study.get("gci_percent"):
        lines += ["| standard | GCI_fine [%] |", "|---|---:|"]
        for key, val in study["gci_percent"].items():
            lines.append(f"| {key} | {val:.6g} |")
        lines.append("")
    if isinstance(study.get("asymptotic_ratio"), float):
        lines += [f"Asymptotic ratio = {study['asymptotic_ratio']:.6g} "
                  f"(unity means every level is in the asymptotic range).", ""]

    if record.get("findings"):
        lines += ["## Findings", "", "| severity | code | subject | message |", "|---|---|---|---|"]
        for f in record["findings"]:
            sev = {0: "info", 1: "error", 3: "warning"}.get(f["severity"], str(f["severity"]))
            lines.append(f"| {sev} | {f['code']} | {f.get('subject', '')} | {f['message']} |")
        lines.append("")

    lines += ["## Provenance", "",
              "Every input below was hashed before reduction; `xc-converge evidence --verify` "
              "re-checks them.", "", "| file | sha256 |", "|---|---|"]
    for path, digest in sorted(record.get("inputs", {}).items()):
        lines.append(f"| `{path}` | `{digest[:16]}…` |")
    return "\n".join(lines) + "\n"


# --- writing -----------------------------------------------------------------

def write_study(study, levels_payload: list[dict], qoi_key: str, domain: str,
                extra: dict | None = None) -> EvidenceRecord:
    """Write the shared record at the common parent and a small intrinsic one per level."""
    findings: list[Finding] = []
    paths = [Path(lv["path"]) for lv in levels_payload if lv.get("path")]
    root = common_parent(paths) if paths else Path.cwd()

    record_json = {
        "tool": "xc-converge", "tool_version": _version(),
        "quantity_of_interest": qoi_key, "domain": domain,
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "levels": levels_payload,
    }
    sid = study_id(levels_payload, qoi_key, domain)

    from . import convergence as conv
    study_dict = conv.to_json(study)
    record_json.update({k: v for k, v in study_dict.items()
                        if k not in {"levels", "quantity_of_interest", "domain", "tool"}})
    record_json["study_id"] = sid
    record_json["status"] = status_of(study.exit_code)
    record_json["inputs"] = input_hashes([Path(lv["path"]) for lv in levels_payload]
                                         and _all_inputs(levels_payload))
    if extra:
        record_json.update(extra)

    shared = series_dir(root, sid)
    shared.mkdir(parents=True, exist_ok=True)
    written: dict[str, Path] = {}

    json_path = shared / "study.json"
    json_path.write_text(json.dumps(record_json, indent=2, sort_keys=True) + "\n")
    written["json"] = json_path

    csv_path = shared / "study.csv"
    csv_path.write_text(to_csv(levels_payload))
    written["csv"] = csv_path

    md_path = shared / "study.md"
    md_path.write_text(to_markdown(record_json, study_dict))
    written["markdown"] = md_path

    # intrinsic per-level record: small, belongs to that run alone
    for lv in levels_payload:
        level_dir = Path(lv.get("path", root))
        if not level_dir.is_dir():
            continue
        dest = series_dir(level_dir, sid)
        dest.mkdir(parents=True, exist_ok=True)
        p = dest / "qoi.json"
        p.write_text(json.dumps({"study_id": sid, "quantity_of_interest": qoi_key,
                                 "level": {k: lv.get(k) for k in
                                           ("label", "h", "h_source", "length_unit",
                                            "qoi", "units")}}, indent=2, sort_keys=True) + "\n")
        written[f"level:{lv['label']}"] = p

    return EvidenceRecord(study_id=sid, root=root, paths=written, findings=findings)


def _all_inputs(levels_payload: list[dict]) -> list[Path]:
    """Every file a level actually consumed: setup, topology and field data."""
    from .xcschema import _state
    out: list[Path] = []
    for lv in levels_payload:
        d = Path(lv.get("path", "."))
        st = _state(d, d.name, 0)
        for p in (st.xcs, st.topology, *st.fields):
            if p is not None:
                out.append(Path(p))
    return out


PLATFORM_STATUS = {0: 21, 3: 3, 1: 1}        # deck exit code -> platform Status enumeration
PLATFORM_NAMES = {21: "Complete", 3: "Warning", 1: "Error"}


def status_of(exit_code: int) -> dict:
    """Exit codes are the deck's contract; records keep the platform's own enumeration."""
    code = PLATFORM_STATUS.get(exit_code, 1)
    return {"code": code, "name": PLATFORM_NAMES.get(code, "Undefined"), "exit_code": exit_code}


def _version() -> str:
    from . import __version__
    return __version__


def verify(record_path: Path | str) -> list[Finding]:
    """Re-hash every recorded input; a changed byte is an error, not a warning."""
    out: list[Finding] = []
    record = json.loads(Path(record_path).read_text())
    for path, digest in sorted(record.get("inputs", {}).items()):
        p = Path(path)
        if not p.is_file():
            out.append(Finding("E604", Severity.ERROR, f"recorded input is missing: {path}",
                               subject=str(p)))
        elif sha256(p) != digest:
            out.append(Finding("E605", Severity.ERROR,
                               f"recorded input changed since the study was written: {path}",
                               subject=str(p), detail={"expected": digest, "actual": sha256(p)}))
    if not out:
        out.append(Finding("E606", Severity.INFO,
                           f"all {len(record.get('inputs', {}))} recorded inputs verified",
                           subject=record.get("study_id", "")))
    return out


def find_records(owner: Path | str) -> list[Path]:
    """Every study record under a project tree (walks _converge_data directories)."""
    owner = Path(owner)
    return sorted(p for p in owner.rglob(f"{SERIES}/*/study.json") if p.is_file())
