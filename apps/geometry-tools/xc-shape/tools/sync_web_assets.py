#!/usr/bin/env python3
"""Sync runtime assets into web/: assembled shaders + .dx3 shapes.
Run after tools/assemble_shaders.py. The web app fetches both relative to
web/, so this keeps a single static directory servable as-is."""
import pathlib, shutil, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent

def main() -> int:
    dest_shapes = ROOT / "web" / "shapes"
    dest_shapes.mkdir(parents=True, exist_ok=True)
    for src in sorted((ROOT / "shapes").glob("*.dx3")):
        shutil.copyfile(src, dest_shapes / src.name)
    print(f"synced {len(list(dest_shapes.glob('*.dx3')))} .dx3 shapes -> web/shapes/")
    return 0

if __name__ == "__main__":
    sys.exit(main())
