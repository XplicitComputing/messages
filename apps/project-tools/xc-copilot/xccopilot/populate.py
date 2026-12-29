"""
xccopilot.populate -- the setup flow: context in, completed System out.

The model proposes, the schema disposes. plan_setup() sends the system brief
plus the fillable-field catalog to the LLM and receives {fills, questions,
notes}; every proposed fill is then checked against the catalog (type, range,
dimensional plausibility). A value that fails the plausibility gate is not
applied -- it becomes a question for the user, because out-of-band values are
almost always unit slips. apply_plan() writes validated fills and user answers
into a copy of the System message and returns an audit log of every change.
Still-unfilled slots take explicit placeholders (NaN / "" / false / 0) so the
completed file stays aligned and self-describing: a NaN double reads as
'unfilled' on the next pass, which keeps setup idempotent.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import concept_pb2  # generated XC-Messages binding (see bindings/python)

from .context import SystemBrief
from .llm import LLMError, OfflineLLM
from .schema_doc import LENGTH_UNIT_NAMES, plausibility

SYSTEM_PROMPT_SETUP = """You are xc-copilot, a CAE simulation setup assistant for the XCOMPUTE platform.
You complete partial system definitions using ONLY information present in the SYSTEM BRIEF.
Rules:
1. Fill only fields from the FILLABLE FIELDS list; never invent geometry, topology, or file references.
2. All physical values in SI units (kg, m, s, K, Pa). Use standard reference-state values when the brief implies a common fluid or solid (e.g. air at sea level: rho = 1.225 kg/m^3, mu = 1.789e-5 Pa*s).
3. Values the engineer states explicitly in the USER BRIEF (e.g. "freestream velocity is 10 m/s") are determined -- fill them; never ask back for a value already given.
4. If a value cannot be determined from the brief, do NOT guess: add it to "questions" with the field path, a short question, and the expected SI units.
5. Keep "notes" to at most 3 short strings explaining non-obvious choices.
Reply with ONLY one JSON object of exactly this shape. Do not think out loud, do not emit any preamble or markdown; the first character of your reply must be "{":
{"fills": {"<field path>": <value or [values]>}, "questions": [{"field": "<path>", "question": "...", "units": "..."}], "notes": ["..."]}"""


def _user_prompt(brief: SystemBrief, user_brief: str = "") -> str:
    from .schema_doc import catalog_text  # local import: keeps prompt assembly in one place
    p = f"SYSTEM BRIEF:\n{brief.to_prompt()}\n\nFILLABLE FIELDS:\n{catalog_text()}"
    if user_brief:
        p += f"\n\nUSER BRIEF (additional context from the engineer):\n{user_brief}"
    return p


@dataclass
class SetupPlan:
    """Validated outcome of one setup pass."""
    fills: dict = field(default_factory=dict)        # path -> value (all validated)
    questions: list[dict] = field(default_factory=list)  # {field, question, units, default?}
    notes: list[str] = field(default_factory=list)
    llm_used: bool = False


def _validate_fill(path: str, value, plan: SetupPlan) -> None:
    """Route one proposed fill through the catalog; failures become questions."""
    def to_question(reason: str, units: str = "") -> None:
        plan.questions.append({"field": path, "question": f"{reason}",
                               "units": units or "SI"})

    m = re.fullmatch(r"model\.(?P<name>.+)\.(?P<what>dofs|algorithms)", path)
    if m:
        if isinstance(value, list) and value and all(isinstance(v, str) for v in value):
            plan.fills[path] = value
        else:
            to_question(f"'{path}' must be a non-empty list of names")
        return
    if path == "meta.length_units":
        try:
            iv = int(value)
        except (TypeError, ValueError):
            to_question("'meta.length_units' must be an integer enum 0-7")
            return
        if 0 <= iv <= 7:
            plan.fills[path] = iv
        else:
            to_question(f"'meta.length_units' must be 0-7, got {iv}")
        return
    m = re.fullmatch(r"variables\.(?P<kind>double|string|bool|int)\.(?P<name>.+)", path)
    if m:
        kind, name = m.group("kind"), m.group("name")
        if kind == "double":
            try:
                fv = float(value)
            except (TypeError, ValueError):
                to_question(f"'variables.double.{name}' must be a number")
                return
            ok, units = plausibility(name, fv)
            if ok:
                plan.fills[path] = fv
            else:
                to_question(units, units)  # the reason names the expected SI units
        elif kind == "string":
            if isinstance(value, str) and value.strip():
                plan.fills[path] = value.strip()
            else:
                to_question(f"'variables.string.{name}' must be a non-empty string")
        elif kind == "bool":
            if isinstance(value, bool):
                plan.fills[path] = value
            else:
                to_question(f"'variables.bool.{name}' must be true or false")
        else:  # int
            try:
                iv = int(value)
            except (TypeError, ValueError):
                to_question(f"'variables.int.{name}' must be an integer")
                return
            plan.fills[path] = iv
        return
    m = re.fullmatch(r"physical_constants\.(?P<name>.+)", path)
    if m:
        name = m.group("name")
        try:
            fv = float(value)
        except (TypeError, ValueError):
            to_question(f"'physical_constants.{name}' must be a number")
            return
        ok, units = plausibility(name, fv)
        if ok:
            plan.fills[path] = fv
        else:
            to_question(units, units)
        return
    # unknown path: never applied blindly
    plan.notes.append(f"ignored fill for unknown field path '{path}'")


def plan_setup(brief: SystemBrief, llm, user_brief: str = "") -> SetupPlan:
    """One setup pass: brief + catalog -> validated {fills, questions, notes}.

    With an OfflineLLM (or on LLM failure) the plan carries no fills; the
    missing-field list is still computed deterministically so the user knows
    exactly what to supply.
    """
    plan = SetupPlan()
    if not isinstance(llm, OfflineLLM):
        try:
            raw = llm.chat_json(SYSTEM_PROMPT_SETUP, _user_prompt(brief, user_brief),
                               prefer_keys=("fills", "questions"))
            plan.llm_used = True
            for path, value in (raw.get("fills") or {}).items():
                _validate_fill(str(path), value, plan)
            for q in raw.get("questions") or []:
                if isinstance(q, dict) and q.get("field"):
                    plan.questions.append({"field": str(q["field"]),
                                           "question": str(q.get("question", "")),
                                           "units": str(q.get("units", "SI"))})
            for n in raw.get("notes") or []:
                if isinstance(n, str):
                    plan.notes.append(n)
        except LLMError as exc:
            plan.notes.append(f"LLM pass failed ({exc}); deterministic gap list only")
        # a field that got a validated fill is no longer an open question,
        # even if the model asked about it in the same reply
        plan.questions = [q for q in plan.questions if q["field"] not in plan.fills]

    # deterministic gap list: named variables with no value, models without dofs
    # (fields the LLM already filled are closed, not gaps)
    for kind, bucket in brief.variables.items():
        for name, entry in bucket.items():
            if entry["value"] is None and f"variables.{kind}.{name}" not in plan.fills \
                    and not any(q["field"] == f"variables.{kind}.{name}" for q in plan.questions):
                plan.questions.append({"field": f"variables.{kind}.{name}",
                                       "question": entry["description"] or f"value of '{name}'",
                                       "units": "SI" if kind == "double" else "-"})
    for m in brief.models:
        if not m["dofs"] and f"model.{m['name']}.dofs" not in plan.fills \
                and not any(q["field"] == f"model.{m['name']}.dofs" for q in plan.questions):
            plan.questions.append({"field": f"model.{m['name']}.dofs",
                                   "question": f"degrees of freedom for model '{m['name']}'",
                                   "units": "-"})
    return plan


def _apply_one(sys_msg: concept_pb2.System, path: str, value) -> str:
    """Write one validated fill into the System message; returns a log line."""
    if path == "meta.length_units":
        sys_msg.meta.length_units = int(value)
        return f"meta.length_units = {int(value)} ({LENGTH_UNIT_NAMES[int(value)]})"

    m = re.fullmatch(r"model\.(?P<name>.+)\.(?P<what>dofs|algorithms)", path)
    if m:
        name, what = m.group("name"), m.group("what")
        model = next((mm for mm in sys_msg.models if mm.name == name), None)
        if model is None:  # setup may introduce a model the skeleton lacked
            model = sys_msg.models.add()
            model.name = name
        getattr(model, what).extend(str(v) for v in value)
        return f"model.{name}.{what} += {list(value)}"

    # variables.* are handled by _rewrite_variables (array realignment); this
    # branch is unreachable for validated paths and guards against drift.
    if re.fullmatch(r"variables\..+", path):
        raise ValueError(f"unreachable: {path}")

    m = re.fullmatch(r"physical_constants\.(?P<name>.+)", path)
    if m:
        name = m.group("name")
        rec = sys_msg.physical_constants
        for vec in rec.data:  # replace in place when the pk already exists
            if vec.name == name:
                vec.values[0] = float(value)
                return f"physical_constants.{name} = {float(value):g}"
        vec = rec.data.add()
        vec.name = name
        vec.values.append(float(value))
        return f"physical_constants.{name} = {float(value):g}"

    raise ValueError(f"unfillable path: {path}")


def _placeholder(kind: str):
    """The unfilled-slot marker for each Variables kind (see _rewrite_variables)."""
    return {"double": float("nan"), "string": "", "bool": False, "int": 0}[kind]


def _rewrite_variables(sys_msg: concept_pb2.System,
                       var_fills: dict[str, dict]) -> list[str]:
    """Rebuild the parallel Variables arrays from name->value maps.

    Proto3 repeated fields cannot mark an individual slot as 'missing': a
    valueless parameter is only expressible as a ragged array (more names than
    values), and filling one such slot by index would shift every later slot.
    So the arrays are rewritten as a whole: existing entries keep their order,
    new fills append, and still-unfilled slots take an explicit placeholder --
    NaN for doubles, "" for strings, false for bools, 0 for ints. The output
    is always aligned (names/values/descriptions of equal length) and
    self-describing: a NaN double reads as 'unfilled', which the brief treats
    as a gap again on the next pass (setup is idempotent).
    """
    log: list[str] = []
    kinds = ("double", "string", "bool", "int")
    v0 = sys_msg.script[0].variables if len(sys_msg.script) else None
    work = {k: bool(var_fills.get(k)) or (v0 is not None and len(getattr(v0, f"{k}_names")))
            for k in kinds}
    if not any(work.values()):
        return log  # nothing to normalize; do not fabricate an empty script
    # solver variables live on the first script (house convention: one solver
    # per system); create it when the skeleton has none
    scr = sys_msg.script[0] if len(sys_msg.script) else sys_msg.script.add()
    v = scr.variables
    for kind in kinds:
        if not work[kind]:
            continue
        fills = var_fills.get(kind, {})
        names_c = getattr(v, f"{kind}_names")      # the live repeated containers
        values_c = getattr(v, f"{kind}_values")
        descs_c = getattr(v, f"{kind}_descriptions")
        names = list(names_c)                      # read-only views for the rebuild
        values = list(values_c)
        descs = list(descs_c)
        known: dict = {nm: values[i] for i, nm in enumerate(names) if i < len(values)}
        # keep every existing name (valueless ones included); dedupe so a
        # broken input's duplicate names are not propagated into the output
        order = list(dict.fromkeys(names))
        for nm in fills:
            if nm not in order:
                order.append(nm)
        new_names, new_values, new_descs = [], [], []
        for nm in order:
            if nm in fills:
                val, tag = fills[nm], ""
            elif nm in known:
                val, tag = known[nm], ""
            else:  # valueless slot: mark it, do not drop it
                val, tag = _placeholder(kind), " (placeholder; unfilled)"
            new_names.append(nm)
            new_values.append(val)
            src = names.index(nm) if nm in names else -1
            new_descs.append(descs[src] if 0 <= src < len(descs) else "")
            if tag or nm in fills:
                log.append(f"variables.{kind}.{nm} = {val!r}{tag}")
        # write the rebuilt arrays back into the message (the local lists above
        # are copies; mutating them would not touch the protobuf containers)
        del names_c[:]; names_c.extend(new_names)
        del values_c[:]; values_c.extend(new_values)
        del descs_c[:]; descs_c.extend(new_descs)
    return log


def apply_plan(sys_msg: concept_pb2.System, plan: SetupPlan,
               answers: dict | None = None) -> tuple[concept_pb2.System, list[str]]:
    """Apply validated fills (and user answers) to a copy of the System.

    Returns (new_system, log). Answers win over LLM fills on conflict; both
    are re-validated so a mistyped interactive value cannot poison the file.
    """
    out = concept_pb2.System()
    out.CopyFrom(sys_msg)
    log: list[str] = []

    merged: dict = dict(plan.fills)
    for path, value in (answers or {}).items():
        if _is_double_path(path):
            try:
                fv = float(value)  # answers may arrive as strings; store typed
            except (TypeError, ValueError):
                log.append(f"REJECTED user answer for {path}: not a number")
                continue
            ok, units = plausibility(path.split(".")[-1], fv)
            if not ok:
                log.append(f"REJECTED user answer for {path}: {units}")
                continue
            merged[path] = fv
        elif path.startswith("variables.int."):
            try:
                merged[path] = int(value)
            except (TypeError, ValueError):
                log.append(f"REJECTED user answer for {path}: not an integer")
                continue
        else:
            merged[path] = value

    var_fills: dict[str, dict] = {}
    other: dict = {}
    for path, value in merged.items():
        m = re.fullmatch(r"variables\.(?P<kind>double|string|bool|int)\.(?P<name>.+)", path)
        if m:
            var_fills.setdefault(m.group("kind"), {})[m.group("name")] = value
        else:
            other[path] = value

    for path, value in other.items():
        try:
            log.append(_apply_one(out, path, value))
        except (ValueError, IndexError) as exc:
            log.append(f"FAILED to apply {path}: {exc}")
    log.extend(_rewrite_variables(out, var_fills))
    return out, log


def _is_double_path(path: str) -> bool:
    return path.startswith("variables.double.") or path.startswith("physical_constants.")