"""
xcforge.contract -- the app contract: what every generated app must satisfy.

First principle: a directory is an "app" to the AHI hyperspace hypervisor when
it meets exactly two properties -- *discoverability* (a README.md or *.py at
top level, placed under apps/<category>/) and *runnability* (an entry script
the hypervisor can launch). Everything else about an app is gauge: purpose,
model backend, creative content. The contract conserves what must not change
across the factory's SPEC -> STAGE -> GATES -> INSTALL flow.

The namespace rules are this domain's dimensional analysis: the app name, its
directory, its entry script, its package identifier, and the README title must
all agree -- a mismatch is as much an error as adding grams to kilograms.

The hypervisor-mirror helpers below re-implement (a small, stable subset of)
apps/xc-hypervisor.py's discovery so the factory stays self-contained; if the
deck's conventions ever change, mirror them here and in gates.hypervisor_echo.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

# house naming: xc-<lowercase>, optionally dash-separated (xc-xfer, xc-fieldlab).
# The hypervisor itself accepts any name; the factory enforces the house style
# so generated apps sit naturally beside their siblings in the deck.
NAME_RE = re.compile(r"^xc-[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")
CATEGORY_RE = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")
COMMAND_NAME_RE = re.compile(r"^[a-z][a-z0-9-]*$")

# the four canonical XC-Messages protos every app vendors (schema/ + bindings)
CANONICAL_PROTOS = ("vector.proto", "spatial.proto", "concept.proto", "meta.proto")
CANONICAL_PB2 = tuple(p[: -len(".proto")] + "_pb2.py" for p in CANONICAL_PROTOS)


class AppContractError(ValueError):
    """A contract violation: the app would not be discoverable or runnable."""


def derive_package(name: str) -> str:
    """Default package identifier from an app name: xc-copilot -> xccopilot.

    The house default (xc-fieldlab overrides to `xclab`); callers may pin an
    explicit package in the spec, which validate_spec checks for legality.
    """
    return name.replace("-", "").replace("_", "")


def is_valid_module_name(candidate: str) -> tuple[bool, str]:
    """(ok, reason): a legal, non-shadowing Python module identifier."""
    if not candidate.isidentifier():
        return False, f"{candidate!r} is not a valid Python identifier"
    if candidate in sys.stdlib_module_names:
        return False, f"{candidate!r} shadows a standard-library module"
    return True, ""


# ---------------------------------------------------------------------------
# structure: the required layout of a contract-conforming app
# ---------------------------------------------------------------------------

def required_paths(name: str, package: str) -> list[str]:
    """Relative paths every generated app must carry (non-empty)."""
    return [
        "README.md",
        f"{name}.py",                                  # hypervisor entry point
        f"{package}/__init__.py",
        "schema/LICENSE",
        *(f"schema/{p}" for p in CANONICAL_PROTOS),
        "bindings/build.py",
        *(f"bindings/python/{p}" for p in CANONICAL_PB2),
    ]


def check_structure(app_dir: Path) -> list[str]:
    """Violations of the required layout; empty means conforming.

    The app name/package are read back from the tree itself (entry script and
    package directory), so this gate works on any candidate -- staged or
    already installed -- without needing the spec at hand.
    """
    problems: list[str] = []
    app_dir = Path(app_dir)

    entries = sorted(p.name for p in app_dir.glob("xc-*.py")
                     if not p.name.startswith(("make_", "demo", "test")))
    if not entries:
        problems.append("no xc-*.py entry script at top level (hypervisor needs one to launch)")
    name = entries[0][:-3] if entries else None

    pkgs = [p.name for p in app_dir.iterdir()
            if p.is_dir() and not p.name.startswith((".", "schema", "bindings",
                                                     "tests", "data", "test_runs", "build"))
            and (p / "__init__.py").is_file()] if app_dir.is_dir() else []
    if len(pkgs) != 1:
        problems.append(f"expected exactly one package directory, found {pkgs or 'none'}")
        package = None
    else:
        package = pkgs[0]

    if name and package:
        for rel in required_paths(name, package):
            f = app_dir / rel
            if not f.is_file() or (f.stat().st_size == 0 and rel != "README.md"):
                problems.append(f"missing or empty: {rel}")
    tests = sorted((app_dir / "tests").glob("test_*.py")) if (app_dir / "tests").is_dir() else []
    if not tests:
        problems.append("tests/ holds no test_*.py (acceptance needs a test gate)")
    return problems


# ---------------------------------------------------------------------------
# coherence: the namespace must agree with itself (dimensional analysis,
# applied to identifiers rather than units)
# ---------------------------------------------------------------------------

def check_coherence(app_dir: Path, name: str | None = None,
                    package: str | None = None) -> list[str]:
    """Violations of namespace agreement; empty means coherent.

    Checks: directory basename == app name (when given), the entry script is
    <name>.py, the package directory matches (when given), and the README's
    first heading opens with the app name -- the hypervisor renders that
    heading as the deck card title, so a mismatch shows users the wrong app.
    """
    problems: list[str] = []
    app_dir = Path(app_dir)
    dirname = app_dir.resolve().name

    if name is not None:
        if dirname != name:
            problems.append(f"directory {dirname!r} disagrees with spec name {name!r}")
        entry = app_dir / f"{name}.py"
        if not entry.is_file():
            problems.append(f"entry script {name}.py is missing (hypervisor resolves xc-*.py)")

    if package is not None:
        pkg_dir = app_dir / package
        ok, reason = is_valid_module_name(package)
        if not ok:
            problems.append(reason)
        elif not pkg_dir.is_dir():
            problems.append(f"package directory {package}/ is missing")

    readme = app_dir / "README.md"
    title, _tagline = parse_readme_title_tagline(
        readme.read_text(encoding="utf-8", errors="replace") if readme.is_file() else "")
    target = name or dirname
    if not title:
        problems.append("README.md has no '# ' heading (hypervisor card needs a title)")
    elif not title.lower().startswith(target.lower()):
        problems.append(f"README title {title!r} does not open with app name {target!r}")
    return problems


# ---------------------------------------------------------------------------
# hypervisor mirrors: discovery semantics of apps/xc-hypervisor.py, re-
# implemented here so the factory never imports across app boundaries
# ---------------------------------------------------------------------------

def _strip_markdown(text: str) -> str:
    """Reduce markdown to plain prose (mirrors xc-hypervisor._strip_markdown)."""
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)        # images
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)      # links -> label
    text = re.sub(r"[`*_>]", "", text)                        # emphasis marks
    return " ".join(text.split())


def parse_readme_title_tagline(readme: str) -> tuple[str, str]:
    """(title, tagline) exactly as the hypervisor's card parser would read it.

    Title: first '# ' heading outside code fences, split at an em-dash so only
    the app name remains. Tagline: first prose line after the title that is not
    a heading/table/quote/media block.
    """
    title, tagline = "", ""
    in_code = False
    for line in readme.splitlines():
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code = not in_code
            continue
        if in_code or not stripped:
            continue
        if not title and stripped.startswith("# "):
            title = _strip_markdown(stripped[2:])
            title = re.split(r"\s+(?:\u2014|\u2013|--|-)\s+", title)[0].strip()
            continue
        if title and not stripped.startswith(("#", "|", ">", "!", "<div", "<p")):
            tagline = _strip_markdown(stripped)
            break
    return title, tagline[:240]


def resolve_entry_script(app_dir: Path) -> str | None:
    """The entry script the hypervisor would launch (mirrors _entry_script)."""
    scripts = sorted(p.name for p in Path(app_dir).glob("*.py"))
    if not scripts:
        return None
    named = [s for s in scripts
             if s.startswith("xc-") and not s.startswith(("make_", "demo", "test"))]
    return (named or scripts)[0]


def is_app_dir(d: Path) -> bool:
    """Hypervisor's _is_app: a directory carrying a README.md or any *.py."""
    d = Path(d)
    return d.is_dir() and not d.name.startswith(".") and (
        (d / "README.md").is_file() or any(d.glob("*.py")))
