"""
xcforge.spec -- the app specification: user intent as a validated object.

A spec is the conserved input of the factory flow; everything downstream
(staging, gates, install) derives from it and must agree with it. Specs are
plain TOML (human-friendly, comments allowed) or JSON; reading TOML needs
tomllib (Python 3.11+), writing needs nothing -- the emitter below handles
exactly this flat shape.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .contract import (CATEGORY_RE, COMMAND_NAME_RE, NAME_RE,
                       derive_package, is_valid_module_name)

# commands the blueprint implements for real; anything else becomes an honest
# stub (compiles, runs, prints a TODO) so scaffolds stay launchable while the
# engineer fills in the physics. Tuple order is deliberate: generated CLIs and
# README tables must be deterministic across runs (hash randomization off).
BUILTIN_COMMANDS = ("info", "stats", "demo")

TAGLINE_LIMIT = 240      # hypervisor truncates card taglines at 240 chars
OVERVIEW_LIMIT = 4000    # generous; keeps prompts and READMEs bounded
MAX_COMMANDS = 12        # a CLI with more subcommands is a suite, not an app


class SpecError(ValueError):
    """The spec violates the contract's namespace or shape rules."""


@dataclass
class AppSpec:
    """One app to be forged: identity (name/category/package), voice (tagline/
    overview), and behavior (commands)."""

    name: str
    category: str
    package: str = ""                       # optional override; derived when empty
    tagline: str = ""                       # one line, drives the hypervisor card
    overview: str = ""                      # markdown paragraph(s) for the README
    commands: list[dict] = field(default_factory=list)   # [{name, help}, ...]

    def resolved_package(self) -> str:
        return self.package or derive_package(self.name)

    def command_names(self) -> list[str]:
        return [c["name"] for c in self.commands] or list(BUILTIN_COMMANDS)


# ---------------------------------------------------------------------------
# validation: every rule the gates will later re-check, enforced at the door
# ---------------------------------------------------------------------------

def validate_spec(spec: AppSpec) -> None:
    """Raise SpecError listing every violation (all of them, not just the first)."""
    problems: list[str] = []

    if not NAME_RE.match(spec.name):
        problems.append(
            f"name {spec.name!r} must match the house pattern xc-<lowercase> "
            f"(e.g. xc-thermo, xc-fieldlab); got a name that would sit oddly "
            f"in the hypervisor deck")
    if not CATEGORY_RE.match(spec.category):
        problems.append(
            f"category {spec.category!r} must be lowercase kebab-case "
            f"(it becomes the folder under apps/ and the deck's category chip)")

    pkg = spec.resolved_package()
    ok, reason = is_valid_module_name(pkg)
    if not ok:
        problems.append(f"package {reason}")

    if len(spec.tagline) > TAGLINE_LIMIT:
        problems.append(f"tagline exceeds {TAGLINE_LIMIT} chars (hypervisor truncates)")
    if "\n" in spec.tagline:
        problems.append("tagline must be a single line")
    if len(spec.overview) > OVERVIEW_LIMIT:
        problems.append(f"overview exceeds {OVERVIEW_LIMIT} chars")

    names = [c.get("name", "?") for c in spec.commands]
    if len(names) > MAX_COMMANDS:
        problems.append(f"too many commands ({len(names)} > {MAX_COMMANDS})")
    seen: set[str] = set()
    for c in spec.commands:
        n = c.get("name", "")
        if not COMMAND_NAME_RE.match(n):
            problems.append(
                f"command name {n!r} must be lowercase kebab-case (a-z 0-9 -)")
        elif n in seen:
            problems.append(f"duplicate command name {n!r}")
        elif n not in BUILTIN_COMMANDS and not str(c.get("help", "")).strip():
            # built-ins carry house default help; stubs must say what they'll do
            problems.append(f"command {n!r} needs a one-line help string")
        seen.add(n)

    if problems:
        raise SpecError("invalid spec:\n  - " + "\n  - ".join(problems))


# ---------------------------------------------------------------------------
# loading: TOML (tomllib, 3.11+) or JSON -- by extension, with kind guidance
# ---------------------------------------------------------------------------

def _spec_from_mapping(data: dict, origin: str) -> AppSpec:
    # both spellings accepted: "commands" (JSON/house voice) and TOML's
    # [[command]] array-of-tables convention, which parses to singular keys
    unknown = set(data) - {"name", "category", "package", "tagline",
                           "overview", "commands", "command"}
    if unknown:
        raise SpecError(f"{origin}: unknown field(s) {sorted(unknown)}")
    commands = []
    for i, c in enumerate(data.get("commands") or data.get("command") or []):
        if not isinstance(c, dict) or "name" not in c:
            raise SpecError(f"{origin}: commands[{i}] must be a table with a 'name'")
        commands.append({"name": str(c["name"]), "help": str(c.get("help", ""))})
    return AppSpec(
        name=str(data.get("name", "")),
        category=str(data.get("category", "")),
        package=str(data.get("package", "") or ""),
        tagline=str(data.get("tagline", "") or ""),
        overview=str(data.get("overview", "") or ""),
        commands=commands,
    )


def load_spec(path: str | Path) -> AppSpec:
    """Read and validate a spec file (.toml via tomllib, .json always)."""
    path = Path(path)
    if not path.is_file():
        raise SpecError(f"spec file not found: {path}")
    text = path.read_text(encoding="utf-8")
    try:
        if path.suffix == ".json":
            data = json.loads(text)
        else:
            try:
                import tomllib
            except ModuleNotFoundError as exc:   # Python < 3.11
                raise SpecError(
                    f"reading TOML specs needs Python 3.11+ (tomllib); "
                    f"use a .json spec or upgrade -- {path}") from exc
            data = tomllib.loads(text)
    except json.JSONDecodeError as exc:
        raise SpecError(f"{path}: invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise SpecError(f"{path}: expected a table/object at top level")
    spec = _spec_from_mapping(data, str(path))
    validate_spec(spec)
    return spec


# ---------------------------------------------------------------------------
# writing: a tiny emitter for exactly this shape (no dependencies); strings
# go through json.dumps, which is valid TOML basic-string syntax
# ---------------------------------------------------------------------------

def _toml_string(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


def save_spec(spec: AppSpec, path: str | Path) -> Path:
    """Write the spec as TOML (default) or JSON (.json suffix). Returns the path."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    if path.suffix == ".json":
        payload = {"name": spec.name, "category": spec.category}
        for k in ("package", "tagline", "overview"):
            if getattr(spec, k):
                payload[k] = getattr(spec, k)
        if spec.commands:
            payload["commands"] = spec.commands
        path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        return path

    lines = [
        f"# xc-forge app spec -- {spec.name} ({spec.category})",
        f"name = {_toml_string(spec.name)}",
        f"category = {_toml_string(spec.category)}",
    ]
    if spec.package:
        lines.append(f"package = {_toml_string(spec.package)}   # optional override")
    if spec.tagline:
        lines.append(f"tagline = {_toml_string(spec.tagline)}")
    if spec.overview:
        # triple-quoted literal when safe (no embedded quotes/backslashes);
        # otherwise a JSON-escaped single line keeps the file parseable
        if '"""' not in spec.overview and "\\" not in spec.overview:
            lines.append('overview = """')
            lines.extend(spec.overview.splitlines() or [""])
            lines.append('"""')
        else:
            lines.append(f"overview = {_toml_string(spec.overview)}")
    for c in spec.commands:
        lines += ["", "[[command]]",
                  f"name = {_toml_string(c['name'])}",
                  f"help = {_toml_string(c.get('help', ''))}"]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
