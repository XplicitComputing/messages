#!/usr/bin/env python3
"""control_plane.py — stage session.json + demo_snapshot.json from the Python core.

Mirrors minefield3d's control_plane role: Meta/CameraControl-style staging for a
host, plus a mid-game snapshot in the xcbridge envelope (xc.jenga.snapshot/1) that
the WebGL client's Import button restores. Deterministic — no wall-clock fields,
so re-running produces byte-identical artifacts.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jenga_core as JC  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))


def demo_state():
    """Scripted mid-game state: two pulls stacked on top (12 -> 13 layers)."""
    s = JC.create_tower(12)
    JC.pull_block(s, 4); JC.settle(s)                            # layer 1, middle
    JC.place_block(s, 0)                                         # new layer 12, slot 0
    bid = JC.choose_cpu_block(s)                                 # CPU-style second pull
    JC.pull_block(s, bid); JC.settle(s)
    JC.place_block(s, JC.next_placement(s)['slots'][0]['slot'])
    return s


def session_doc():
    h18 = 18 * JC.BLOCK_H                                        # [m] classic tower height
    d = h18 * 1.05 + 0.28                                        # [m] framing reach (preview_render)
    return {
        'meta': {
            'name': 'jenga_tower',
            'bounds': {'dims': 3,
                       'min': [-JC.TABLE_HALF_X, JC.FLOOR_Y, -JC.TABLE_HALF_Z],
                       'max': [JC.TABLE_HALF_X, h18, JC.TABLE_HALF_Z],
                       'isSet': True},
            'appearance': {'mode': 3, 'color': [0.79, 0.62, 0.39],   # wood [-]
                           'alpha': 1.0, 'visible': True},
            'properties': ['block.id', 'block.state'],
            'lengthUnits': 1,
            'geometricLengthUnits': 1,
        },
        'camera': {
            'subject': [0.0, h18 * 0.45, 0.0],                    # [m] tower mid-height
            'offset': [d * 0.70710678, d * 0.29, d * 0.70710678],  # [m] yaw 45 deg, pitch ~16 deg
            'angle': [0.0, 0.0, 0.0],
            'magnification': 1.0,
            'timeConstant': 0.1,
            'znear': 0.01, 'zfar': 10.0,                          # [m]
            'aov': 0.7330383,                                     # rad (42 deg)
            'perspective': True, 'smooth': True, 'orbit': True,
        },
        'game_variables': {
            'intNames': ['game.layers', 'game.slots_per_layer'],
            'intValues': [18, JC.SLOTS_PER_LAYER],
            'intDescriptions': ['tower height in layers [-]', 'blocks per layer [-]'],
            'boolNames': ['game.top_layer_pullable'],
            'boolValues': [False],
            'boolDescriptions': ['top layer is the building surface [-]'],
            'doubleNames': ['block.length_m', 'block.width_m', 'block.height_m',
                            'physics.gravity_m_s2'],
            'doubleValues': [JC.BLOCK_L, JC.BLOCK_W, JC.BLOCK_H, 9.81],
            'doubleDescriptions': ['long axis [m]', 'short axis [m]', 'layer thickness [m]',
                                   'gravitational acceleration [m/s^2]'],
        },
    }


def main():
    with open(os.path.join(HERE, 'session.json'), 'w') as f:
        json.dump(session_doc(), f, indent=2)
    state = demo_state()
    doc = {'app': 'jenga3d', 'schema': 'xc.jenga.snapshot/1',
           'generatedBy': 'control_plane.py', 'state': state}
    with open(os.path.join(HERE, 'demo_snapshot.json'), 'w') as f:
        json.dump(doc, f)
    print(f"session.json + demo_snapshot.json written "
          f"(demo: {len(state['blocks'])} blocks, top layer {JC.top_layer_index(state)})")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
