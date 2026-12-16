#!/usr/bin/env python3
"""
bindings/link_apps.py -- keep app schema bindings linked to the source of truth.

The repository root holds the canonical *.proto files and bindings/python the
canonical *_pb2.py modules. Apps used to vendor private copies, which drifted:
three divergent variants of meta/spatial/vector.proto accumulated across apps/
while every generated binding stayed byte-identical. Copies are now links.

    python bindings/link_apps.py            # create/repair the links
    python bindings/link_apps.py --check    # verify only; nonzero on drift
    python bindings/link_apps.py --copy     # fall back to real copies where
                                            # symlinks are unavailable (Windows)

Links are relative, so a relocated or re-cloned checkout keeps working. A
degraded checkout (core.symlinks=false, or an archive that flattened the links)
leaves a link's target path as file content -- which fails loudly at import,
not silently at runtime; --check catches it before anyone runs an app.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
APPS_ROOT = REPO_ROOT / "apps"
CANONICAL_PROTOS = ("vector.proto", "spatial.proto", "meta.proto", "concept.proto")
PB_SUFFIX = "_pb2.py"

SOURCE_OF_TRUTH = {p: REPO_ROOT / p for p in CANONICAL_PROTOS}
SOURCE_OF_TRUTH.update(
    {p[: -len(".proto")]: REPO_ROOT / "bindings" / "python" / (p[: -len(".proto")] + PB_SUFFIX)
     for p in CANONICAL_PROTOS})


def binding_dirs() -> list[Path]:
    """Directories that hold app-side Python bindings.

    Two layouts occur: the usual <app>/bindings/python and the flat arrangement
    beside a file editor's entry point. A directory qualifies by holding any
    canonical module, so a partially deleted set is still recognised and restored
    rather than silently shrinking the contract.
    """
    stems = {p[: -len(".proto")] for p in CANONICAL_PROTOS}
    found: dict[Path, None] = {}
    for path in sorted(APPS_ROOT.glob("**/*" + PB_SUFFIX)):
        if "__pycache__" in path.parts:            # build artefacts, not bindings
            continue
        if path.name[: -len(PB_SUFFIX)] in stems:
            found.setdefault(path.parent, None)
    for candidate in sorted(APPS_ROOT.glob("*/bindings/python")) + \
                     sorted(APPS_ROOT.glob("*/*/bindings/python")):
        found.setdefault(candidate, None)          # even when emptied
    return list(found)


def expected_links() -> tuple[list[tuple[Path, Path]], list[str]]:
    """Every app-side path that must resolve to a canonical file.

    Returns the (link, target) pairs plus any unexpected *_pb2.py names found --
    reported rather than assumed, so a stray module never crashes discovery.
    """
    links: list[tuple[Path, Path]] = []
    for schema_dir in sorted(APPS_ROOT.glob("*/schema")) + sorted(APPS_ROOT.glob("*/*/schema")):
        links += [(schema_dir / p, SOURCE_OF_TRUTH[p]) for p in CANONICAL_PROTOS]

    stems = {p[: -len(".proto")] for p in CANONICAL_PROTOS}
    unexpected: list[str] = []
    for directory in binding_dirs():
        links += [(directory / (stem + PB_SUFFIX), SOURCE_OF_TRUTH[stem]) for stem in sorted(stems)]
        for stray in sorted(directory.glob("*" + PB_SUFFIX)):
            if "__pycache__" not in stray.parts and \
                    stray.name[: -len(PB_SUFFIX)] not in stems:
                unexpected.append(str(stray.relative_to(REPO_ROOT)))
    return links, unexpected


def digest(path: Path) -> str:
    """Content hash of the file a link resolves to (links followed)."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def repair(links, copy_fallback: bool = False) -> tuple[int, int]:
    """Point every app-side path at its canonical file. Returns (made, kept)."""
    made = kept = 0
    for link, target in links:
        if not target.is_file():
            raise SystemExit(f"error: source of truth missing: {target}")
        if link.is_symlink() and link.resolve() == target.resolve():
            kept += 1
            continue
        relative = os.path.relpath(target, link.parent)
        if link.exists() or link.is_symlink():
            link.unlink()
        try:
            link.symlink_to(relative)              # the normal case: one file, many names
        except OSError:
            if not copy_fallback:
                raise SystemExit(
                    f"error: cannot link {link} (symlinks unsupported?); "
                    f"re-run with --copy to materialise real files")
            link.write_bytes(target.read_bytes())   # degraded platform: copies drift
        made += 1
    return made, kept


def verify(links) -> list[str]:
    """Report every path that is not a healthy link onto the canonical file."""
    faults: list[str] = []
    for link, target in links:
        if not link.exists():
            faults.append(f"missing      {link.relative_to(REPO_ROOT)}")
        elif not link.is_symlink():
            faults.append(f"not a link   {link.relative_to(REPO_ROOT)}"
                          + ("  [degraded checkout?]" if _looks_like_target(link) else ""))
        elif digest(link) != digest(target):
            faults.append(f"drifted      {link.relative_to(REPO_ROOT)}"
                          "  [resolves to different bytes]")
    return faults


def _looks_like_target(path: Path) -> bool:
    """True when a plain file holds only a relative path -- an unmade symlink."""
    try:
        text = path.read_text(errors="replace").strip()
    except OSError:
        return False
    return text.endswith((".proto", PB_SUFFIX)) and "\n" not in text


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("--check", action="store_true",
                        help="verify links without changing anything")
    parser.add_argument("--copy", action="store_true",
                        help="materialise real copies where symlinks fail")
    args = parser.parse_args(argv)

    links, unexpected = expected_links()
    for stray in unexpected:
        print(f"unexpected   {stray}  [not a canonical binding; left alone]")

    if args.check:
        faults = verify(links)
        for fault in faults:
            print(fault)
        state = "OK" if not faults else f"{len(faults)} FAULT(S)"
        print(f"schema bindings: {len(links)} checked -- {state}")
        return 0 if not faults else 1

    made, kept = repair(links, copy_fallback=args.copy)
    print(f"schema bindings: {made} linked, {kept} already correct "
          f"(source of truth: repo root + bindings/python)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
