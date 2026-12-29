"""
xcforge.gates -- the acceptance pipeline: deterministic checks that carry the
exit code, and the manifest ledger that conserves provenance across stages.

House Status semantics (shared with every AHI app and honored by the
hypervisor's console): 0 Complete (green), 3 Warning (amber), anything else
Error (red). LLM content is advisory -- a rejected proposal can only ever
raise a warning, never fail a gate that the deterministic layer passed.

The gates re-check the contract at every stage transition, so an app cannot
lose or corrupt its way from build/ into apps/: structure and coherence are
re-verified after install too (the hypervisor echo gate mirrors discovery).
"""
from __future__ import annotations

import datetime as _dt
import json
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from . import contract

# exit codes: house Status semantics
COMPLETE, WARNING, ERROR = 0, 3, 1

MANIFEST_NAME = "forge_manifest.json"


@dataclass
class GateResult:
    """One gate's verdict; details are human-readable evidence lines."""

    name: str
    status: str                      # "pass" | "warn" | "fail"
    details: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.status == "pass"


def exit_status(results: list[GateResult]) -> int:
    """Aggregate verdict under house Status semantics: fail > warn > pass."""
    if any(r.status == "fail" for r in results):
        return ERROR
    if any(r.status == "warn" for r in results):
        return WARNING
    return COMPLETE


# ---------------------------------------------------------------------------
# the gates themselves (each returns a GateResult; none raises)
# ---------------------------------------------------------------------------

def structure_gate(app_dir: Path) -> GateResult:
    """Required layout present and non-empty (contract.check_structure)."""
    problems = contract.check_structure(Path(app_dir))
    return GateResult("structure",
                      "pass" if not problems else "fail", problems)


def syntax_gate(app_dir: Path) -> GateResult:
    """Every first-party .py compiles; vendored bindings are upstream's charge."""
    app_dir = Path(app_dir)
    bad: list[str] = []
    skip_dirs = {"bindings", "test_runs", "__pycache__", ".git"}
    for py in sorted(app_dir.rglob("*.py")):
        if any(part in skip_dirs for part in py.relative_to(app_dir).parts):
            continue
        try:
            compile(py.read_text(encoding="utf-8"), str(py), "exec")
        except SyntaxError as exc:
            bad.append(f"{py.relative_to(app_dir)}: line {exc.lineno}: {exc.msg}")
    return GateResult("syntax", "pass" if not bad else "fail", bad)


def coherence_gate(app_dir: Path, name: str | None = None,
                   package: str | None = None) -> GateResult:
    """Namespace agreement: dir == entry == README title == package (spec-pinned)."""
    problems = contract.check_coherence(Path(app_dir), name=name, package=package)
    return GateResult("coherence", "pass" if not problems else "fail", problems)


def unittests_gate(app_dir: Path, timeout: float = 180.0) -> GateResult:
    """The staged app's own test suite must pass (skips count as passes)."""
    cmd = [sys.executable, "-m", "unittest", "discover", "-s", "tests"]
    try:
        p = subprocess.run(cmd, cwd=str(app_dir), capture_output=True,
                           text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return GateResult("unittests", "fail",
                          [f"suite exceeded {timeout:.0f}s -- rejected"])
    tail = (p.stderr or p.stdout).strip().splitlines()[-6:]
    if p.returncode == 0:
        ran = next((l for l in reversed(tail) if l.startswith("Ran ")), "")
        return GateResult("unittests", "pass", [ran] if ran else [])
    return GateResult("unittests", "fail",
                      [f"exit {p.returncode}"] + tail)


def hypervisor_echo_gate(app_dir: Path, name: str | None = None) -> GateResult:
    """Would the deck actually show and launch this app? (discovery mirror).

    Re-implements the stable subset of apps/xc-hypervisor.py discovery:
    is_app, entry resolution, README title/tagline parsing. The category chip
    will be the installed parent folder's name -- reported, not judged here.
    """
    app_dir = Path(app_dir)
    details: list[str] = []
    if not contract.is_app_dir(app_dir):
        return GateResult("hypervisor_echo", "fail",
                          ["not an app by hypervisor rules (no README.md or *.py)"])
    entry = contract.resolve_entry_script(app_dir)
    target = name or app_dir.name
    if entry != f"{target}.py":
        return GateResult("hypervisor_echo", "fail",
                          [f"entry resolves to {entry!r}, expected {target + '.py'!r}"])
    readme = (app_dir / "README.md").read_text(encoding="utf-8",
                                               errors="replace") \
        if (app_dir / "README.md").is_file() else ""
    title, tagline = contract.parse_readme_title_tagline(readme)
    if not title:
        return GateResult("hypervisor_echo", "fail",
                          ["README yields no card title"])
    details.append(f"card: '{title}' -- {tagline[:80] or '(no tagline)'}")
    details.append(f"launch: python3 {entry}")
    return GateResult("hypervisor_echo", "pass", details)


def run_gates(app_dir: Path, name: str | None = None,
              package: str | None = None,
              skip_unittests: bool = False) -> list[GateResult]:
    """The full acceptance pipeline in order; structure first (cheap, fatal)."""
    app_dir = Path(app_dir)
    results = [structure_gate(app_dir), syntax_gate(app_dir),
               coherence_gate(app_dir, name=name, package=package)]
    if skip_unittests:
        results.append(GateResult("unittests", "warn",
                                  ["skipped by request -- install would be unverified"]))
    else:
        results.append(unittests_gate(app_dir))
    results.append(hypervisor_echo_gate(app_dir, name=name))
    return results


def format_results(results: list[GateResult]) -> str:
    """Human-readable gate table (house console voice)."""
    marks = {"pass": "PASS", "warn": "WARN", "fail": "FAIL"}
    lines = []
    for r in results:
        lines.append(f"  [{marks[r.status]}] {r.name}")
        for d in r.details[:6]:
            lines.append(f"         {d}")
    verdict = {COMPLETE: "Complete", WARNING: "Warning",
               ERROR: "Error"}[exit_status(results)]
    lines.append(f"verdict: {verdict} (exit {exit_status(results)})")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# the manifest ledger: provenance conserved from SPEC through INSTALL
# ---------------------------------------------------------------------------

def new_manifest(spec, llm_info: dict | None = None) -> dict:
    """Fresh ledger for a staged app; stamped at generation time."""
    return {
        "spec": {"name": spec.name, "category": spec.category,
                 "package": spec.resolved_package(), "tagline": spec.tagline,
                 "commands": spec.command_names()},
        "forge_version": __import__("xcforge").__version__,
        "created_at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
        "llm": llm_info or {"mode": "offline", "server": None, "model": None},
        "gates": [],
        "slots": {"adopted": [], "rejected": []},
        "installed": None,
    }


def record_gates(manifest: dict, results: list[GateResult]) -> dict:
    manifest["gates"] = [{"name": r.name, "status": r.status,
                          "details": r.details} for r in results]
    return manifest


def stamp_install(manifest: dict, apps_root: Path) -> dict:
    manifest["installed"] = {
        "apps_root": str(apps_root),
        "at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
    }
    return manifest


def write_manifest(app_dir: Path, manifest: dict) -> Path:
    path = Path(app_dir) / MANIFEST_NAME
    path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return path


def read_manifest(app_dir: Path) -> dict | None:
    path = Path(app_dir) / MANIFEST_NAME
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
