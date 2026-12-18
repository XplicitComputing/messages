#!/usr/bin/env python3
"""
make_screenshots.py -- regenerate screenshots/ through the app's own renderer.

House convention: previews are drawn by the code that ships, never re-implemented here. Because the
renderer is pure-stdlib SVG there is no display, no Xvfb and no Pillow -- `python3 make_screenshots.py`
works identically on a laptop and in CI, which is precisely what Tkinter could not offer.
"""
import os
import sys

APP = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, APP)
sys.path.insert(0, os.path.join(APP, "bindings", "python"))

from xcseq import (build_graph, layout, layout_vertical, load_system, render,
                   run_gates, severities_by_path)  # noqa: E402

OUT = os.path.join(APP, "screenshots")
STRESS = os.path.join(APP, "data/meshgen_stress.json")
CLEAN = os.path.join(APP, "data/clean_system.xcs")

# (filename, fixture, title, layout kwargs) -- hero first by name order, per the deck's convention.
#
# Vertical is the default view now: as a tidy tree this pipeline runs ~4600px wide against ~750px tall,
# which fit-to-window turns into an unreadable smear where six nesting levels are invisible. The hero shot
# therefore shows depth; the horizontal one stays for anyone who wants the DAG shape.
SHOTS = [
    ("00_hero_vertical.svg", STRESS, "xc-sequencer: mesh generation pipeline (vertical flow)",
     {"orientation": "vertical", "collapse": False}),
    ("01_overview_folded.svg", STRESS, "mesh generation -- overview mode (oversized subtrees folded)",
     {"orientation": "vertical", "collapse": True}),
    ("02_horizontal_dag.svg", STRESS, "mesh generation -- horizontal tidy tree (overview)",
     {"orientation": "horizontal", "collapse": True}),
    ("03_small_system.svg", CLEAN, "xc-sequencer: a small solver script",
     {"orientation": "vertical", "collapse": None}),
]


def main() -> int:
    os.makedirs(OUT, exist_ok=True)
    for name, fixture, title, kwargs in SHOTS:
        if not os.path.isfile(fixture):
            print(f"skip {name}: missing {os.path.basename(fixture)}")
            continue
        system = load_system(fixture)
        graph = build_graph(system)
        sev = severities_by_path(run_gates(graph, system))
        place = layout_vertical if kwargs.get("orientation") == "vertical" else layout
        opts = {k: v for k, v in kwargs.items() if k != "orientation" and v is not None}
        lay = place(graph, severities=sev, **opts)
        note = (f"{len(graph.commands())} instructions | depth "
                f"{max((n.depth for n in graph.commands()), default=0)}")
        if lay.collapsed_count:
            note += (f" | overview: {lay.collapsed_count} subtree folded, "
                     f"{lay.hidden_nodes} hidden (G501)")
        svg = render(lay, title=title, subtitle=note)
        path = os.path.join(OUT, name)
        with open(path, "w") as fh:
            fh.write(svg)
        print(f"  {name}: {len(lay.boxes)} boxes, {len(lay.edges)} edges"
              + (f", {lay.collapsed_count} folded" if lay.collapsed_count else "")
              + f" -> {os.path.getsize(path)} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
