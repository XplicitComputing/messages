"""
xccopilot.review -- the review flow: deterministic gates plus LLM semantics.

Two layers, deliberately separated:

  * **deterministic checks** (always run, no model needed) catch what a schema
    can prove: missing references, unit mismatches between system and geometry,
    ragged variable arrays, duplicate names, non-finite values, couplings that
    point at systems or regions that do not exist. These carry the exit code.
  * **LLM semantic review** (when a server is available) reads the same brief
    a human reviewer would and reports physical-plausibility findings --
    missing boundary conditions for a region, an incompressible model on a
    compressible regime, a twin coupling that transfers the wrong dofs. LLM
    findings are advisory: they are capped at 'warning' so a hallucination can
    never fail a gate that the deterministic layer passed.

A digital twin is just a project of coupled systems: review_project() builds
one brief per system and adds cross-system coupling resolution on top.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, field

import concept_pb2  # generated XC-Messages binding (see bindings/python)

from .context import SystemBrief, build_brief, census_geometry, load_system
from .llm import LLMError, OfflineLLM
from .schema_doc import LENGTH_UNIT_NAMES, plausibility

SEVERITIES = ("error", "warning", "info")

SYSTEM_PROMPT_REVIEW = """You are xc-copilot, a CAE simulation reviewer for the XCOMPUTE platform.
Review the SYSTEM BRIEF below as a domain expert would. Look for:
- physical inconsistencies (regime vs model choice, missing driving parameters);
- boundary conditions or regions that no condition covers;
- digital-twin coupling problems (wrong dofs transferred, direction mismatches);
- values whose units look wrong given their magnitude.
Do NOT repeat findings already listed in DETERMINISTIC FINDINGS.
Reply with ONLY one JSON object. Do not think out loud, do not emit any preamble or markdown; the first character of your reply must be "{". Both keys are required -- use an empty findings list when there is nothing to report:
{"findings": [{"severity": "error|warning|info", "check": "short id", "message": "one sentence, cite the field"}], "summary": "one or two sentences"}"""


@dataclass
class Finding:
    check: str          # short id, e.g. "D3-unit-mismatch" or "llm-regime"
    severity: str       # error | warning | info
    message: str
    field: str = ""     # dotted path when applicable
    source: str = "deterministic"  # deterministic | llm

    def to_dict(self) -> dict:
        return {"check": self.check, "severity": self.severity,
                "message": self.message, "field": self.field, "source": self.source}


# --------------------------------------------------------------------------- #
#  deterministic checks                                                        #
# --------------------------------------------------------------------------- #

def _deterministic(brief: SystemBrief, sys_msg: concept_pb2.System,
                   project_systems: dict[str, SystemBrief] | None) -> list[Finding]:
    f: list[Finding] = []

    # D1 -- identity. (Units need no gate: an undeclared system resolves to
    # the SI default, meters -- see context.build_brief.)
    if not brief.name or brief.name == "unnamed":
        f.append(Finding("D1-no-name", "error", "system has no meta.name; it cannot be referenced by couplings", "meta.name"))

    # D2 -- referenced files exist and parse
    for g in brief.geometry:
        if "file not found" in g.notes:
            f.append(Finding("D2-missing-reference", "error",
                             f"referenced geometry '{g.filename}' not found", ".xcg reference"))
        elif "unparseable" in g.notes or ("no nodes or elements" in g.notes):
            f.append(Finding("D2-bad-geometry", "error",
                             f"referenced geometry '{g.filename}' is empty or unparseable: {g.notes[-1]}",
                             g.filename))
        elif g.notes:
            f.append(Finding("D2-geometry-note", "warning", f"{g.filename}: {g.notes[0]}", g.filename))

    # D3 -- unit consistency: an explicit system declaration contradicted by
    # an explicit geometry declaration. A default (unit_source == "default_SI")
    # is the SI fallback, not a declaration: geometry local units may
    # legitimately differ from the system's and are transformed to SI at the
    # brief boundary, so only declaration-vs-declaration conflicts are errors.
    if brief.unit_source != "default_SI":
        for g in brief.geometry:
            if g.unit_source != "default_SI" and g.length_units != brief.length_units:
                f.append(Finding(
                    "D3-unit-mismatch", "error",
                    (f"system declares {LENGTH_UNIT_NAMES[brief.length_units]} but geometry "
                     f"'{g.filename}' declares {LENGTH_UNIT_NAMES[g.length_units]} "
                     f"(source: {g.unit_source}); the local->SI transform would be ambiguous"),
                    "meta.length_units"))

    # D4 -- models are solvable in principle
    for m in brief.models:
        if not m["dofs"]:
            f.append(Finding("D4-model-no-dofs", "warning",
                             f"model '{m['name']}' declares no dofs; the solver has nothing to advance",
                             f"model.{m['name']}.dofs"))
        if not m["algorithms"]:
            f.append(Finding("D4-model-no-algorithms", "info",
                             f"model '{m['name']}' declares no algorithms (bound solver-side?)",
                             f"model.{m['name']}.algorithms"))
    if not brief.models:
        f.append(Finding("D4-no-models", "warning", "system declares no models; nothing to solve", "models"))

    # D5 -- variable arrays: raggedness, duplicates, finiteness.
    # Variables live on the script(s) (Script.variables), not on the System.
    for scr in sys_msg.script:
        v = scr.variables
        for kind, names, values in (
            ("double", list(v.double_names), [float(x) for x in v.double_values]),
            ("string", list(v.string_names), list(v.string_values)),
            ("bool", list(v.bool_names), list(v.bool_values)),
            ("int", list(v.int_names), [int(x) for x in v.int_values]),
        ):
            if len(names) != len(values):
                f.append(Finding("D5-ragged-variables", "error",
                                 f"variables.{kind}: {len(names)} names vs {len(values)} values (parallel arrays must align)",
                                 f"variables.{kind}"))
            dupes = sorted({n for n in names if names.count(n) > 1})
            if dupes:
                f.append(Finding("D5-duplicate-names", "error",
                                 f"variables.{kind}: duplicate names {dupes}", f"variables.{kind}"))
            for nm, val in zip(names, values):
                if kind != "double":
                    continue
                if math.isnan(val):
                    # the unfilled-slot placeholder (see populate._rewrite_variables)
                    f.append(Finding("D5-unfilled-variable", "warning",
                                     f"variables.double.{nm} is unfilled (NaN placeholder); supply a value before solving",
                                     f"variables.double.{nm}"))
                elif not math.isfinite(val):
                    f.append(Finding("D5-non-finite", "error",
                                     f"variables.double.{nm} is not finite ({val})",
                                     f"variables.double.{nm}"))

    # D6 -- conditions name a function
    for i, c in enumerate(brief.conditions):
        if not c["function"]:
            f.append(Finding("D6-condition-no-function", "warning",
                             f"condition #{i} has no function bound", f"conditions[{i}]"))

    # D7 -- couplings resolve (project context required for cross-system names)
    for i, cp in enumerate(brief.couplings):
        if not cp["dofs"]:
            f.append(Finding("D7-coupling-no-dofs", "warning",
                             f"coupling #{i} ({cp['source_system']} -> {cp['target_system']}) transfers no dofs",
                             f"couplings[{i}].dofs"))
        if project_systems is not None:
            for end, key in (("source", "source_system"), ("target", "target_system")):
                other = cp[key]
                if other and other != brief.name and other not in project_systems:
                    f.append(Finding("D7-dangling-coupling", "error",
                                     f"coupling #{i}: {end} system '{other}' is not in the project",
                                     f"couplings[{i}].{key}"))
        elif cp["source_system"] != brief.name and cp["target_system"] != brief.name:
            f.append(Finding("D7-coupling-unresolved", "info",
                             f"coupling #{i} references other systems; run with --project to resolve",
                             f"couplings[{i}]"))

    # D8 -- physical constants pass the dimensional-plausibility gate
    for pk, val in brief.physical_constants.items():
        ok, units = plausibility(pk, val)
        if not ok:
            f.append(Finding("D8-implausible-constant", "warning",
                             f"physical_constants.{pk}: {units}", f"physical_constants.{pk}"))

    # D9 -- children resolve within the project
    if project_systems is not None:
        for child in sys_msg.children:
            if child not in project_systems and child != brief.name:
                f.append(Finding("D9-dangling-child", "error",
                                 f"child system '{child}' is not in the project", "children"))

    return f


# --------------------------------------------------------------------------- #
#  LLM semantic pass                                                           #
# --------------------------------------------------------------------------- #

def _llm_review(brief: SystemBrief, det_findings: list[Finding], llm) -> tuple[list[Finding], str]:
    """Advisory semantic review; failures degrade to 'no LLM findings'."""
    if isinstance(llm, OfflineLLM):
        return [], "offline mode: LLM semantic review skipped"
    det_text = ("\n".join(f"- [{x.severity}] {x.check}: {x.message}" for x in det_findings)
                or "(none)")
    user_prompt = (f"SYSTEM BRIEF:\n{brief.to_prompt()}\n\n"
                   f"DETERMINISTIC FINDINGS (do not repeat):\n{det_text}")
    try:
        raw = llm.chat_json(SYSTEM_PROMPT_REVIEW, user_prompt,
                         prefer_keys=("findings", "summary"))
    except LLMError as exc:
        return [], f"LLM review failed: {exc}"
    out: list[Finding] = []
    for i, item in enumerate(raw.get("findings") or []):
        if not isinstance(item, dict) or not item.get("message"):
            continue
        sev = str(item.get("severity", "info")).lower()
        if sev not in SEVERITIES:
            sev = "info"
        # advisory cap: the model can warn, never fail a gate
        sev = "warning" if sev == "error" else sev
        out.append(Finding(str(item.get("check") or f"llm-{i}"), sev,
                           str(item["message"]), source="llm"))
    summary = str(raw.get("summary", "")).strip()
    if not summary:  # some models omit the key; keep the contract honest
        summary = (f"{len(out)} advisory finding(s); e.g. {out[0].message}"
                   if out else "LLM review found no additional issues")
    return out, summary


# --------------------------------------------------------------------------- #
#  public entry points                                                         #
# --------------------------------------------------------------------------- #

def review_system(sys_msg: concept_pb2.System, base_dir: str | None = None,
                  llm=None, project_systems: dict[str, SystemBrief] | None = None,
                  length_units: int | None = None) -> tuple[list[Finding], str]:
    """Review one system; returns (findings, llm_summary)."""
    llm = llm or OfflineLLM()
    brief = build_brief(sys_msg, base_dir=base_dir, length_units=length_units)
    det = _deterministic(brief, sys_msg, project_systems)
    sem, summary = _llm_review(brief, det, llm)
    return det + sem, summary


def review_project(project_dir: str, llm=None,
                   length_units: int | None = None) -> tuple[dict[str, list[Finding]], dict[str, str]]:
    """Review every *.xcs in a project directory (a digital twin is such a
    project). Couplings are resolved against the full system set."""
    llm = llm or OfflineLLM()
    paths = sorted(p for p in os.listdir(project_dir)
                   if p.lower().endswith(".xcs") and os.path.isfile(os.path.join(project_dir, p)))
    if not paths:
        raise FileNotFoundError(f"no *.xcs systems found in {project_dir}")

    # key by meta.name -- the persistent identifier couplings reference; the
    # file name is incidental (falls back to the stem when unnamed)
    msgs: dict[str, concept_pb2.System] = {}
    for p in paths:
        m = load_system(os.path.join(project_dir, p))
        msgs[m.meta.name or os.path.splitext(p)[0]] = m
    briefs = {name: build_brief(m, base_dir=project_dir, length_units=length_units)
              for name, m in msgs.items()}

    findings: dict[str, list[Finding]] = {}
    summaries: dict[str, str] = {}
    for name, m in msgs.items():
        det = _deterministic(briefs[name], m, briefs)
        sem, summary = _llm_review(briefs[name], det, llm)
        findings[name] = det + sem
        summaries[name] = summary
    return findings, summaries