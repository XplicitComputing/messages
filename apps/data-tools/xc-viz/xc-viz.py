#!/usr/bin/env python3
"""
xc-viz -- 2D/3D visualizer for XC-Messages files (*.xcs / *.xcg / *.xco).

Usage:
    python3 xc-viz.py                          # launch the GUI
    python3 xc-viz.py --system path/system.xcs
    python3 xc-viz.py --geometry path/geom.xcg

Session layouts (see xcviz/session.py):
    system mode    <base>/system.xcs, <base>/plate.xcg,
                   <base>/_system_data/<iteration>/*.xco
    geometry mode  <base>/plate.xcg,
                   <base>/_geometry_data/<iteration>/*.xco

Demo data:  python3 make_sample_data.py   (then open demo_system/system.xcs)
"""
import os
import sys

_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _ROOT)          # package + generated bindings live here

from xcviz.app import run  # noqa: E402

if __name__ == "__main__":
    run()
