#!/usr/bin/env python3
"""parity.py — cross-language determinism gate: identical op sequences through
web/jenga.js (node) and jenga_core.py must produce identical canonical dumps."""
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jenga_core as JC  # noqa: E402

SCENARIOS = [
    (18, []),                                                            # fresh tower
    (18, [{'op': 'pull', 'id': 1}, {'op': 'settle'}]),                   # safe base pull
    (18, [{'op': 'pull', 'id': 1}, {'op': 'settle'},
          {'op': 'pull', 'id': 0}, {'op': 'settle'}]),                   # collapse
    (12, [{'op': 'pull', 'id': 16}, {'op': 'settle'},                    # mid pull + place
          {'op': 'place', 'slot': 1}]),
    (9, [{'op': 'cpu'}, {'op': 'settle'}, {'op': 'place', 'slot': 0},
         {'op': 'cpu'}, {'op': 'settle'}, {'op': 'place', 'slot': 2}]),   # CPU turns
    (12, [{'op': 'pull', 'id': 16}, {'op': 'settle'},                    # mid-layer double pull -> tip
          {'op': 'pull', 'id': 15}, {'op': 'settle'}]),
]


def py_dump(layers, ops):
    state = JC.create_tower(layers)
    events = []
    for op in ops:
        if op['op'] == 'pull':
            JC.pull_block(state, op['id'])
        elif op['op'] == 'place':
            JC.place_block(state, op['slot'])
        elif op['op'] == 'settle':
            events.extend(JC.settle(state))
        elif op['op'] == 'cpu':
            bid = JC.choose_cpu_block(state)
            if bid is not None:
                JC.pull_block(state, bid)
    r6 = lambda v: round(v * 1e6) / 1e6
    return {'blocks': [[b['id'], b['layer'], b['slot'], r6(b['x']), r6(b['z']),
                        r6(b['y']), b['yaw'], b['state']] for b in state['blocks']],
            'held': state['held'], 'over': state['over'],
            'collapse': state['collapse'], 'moves': state['moves'],
            'events': [[e['type'], e['id'], r6(e['fromX']), r6(e['fromZ']), r6(e['fromY']),
                        r6(e['toX']), r6(e['toZ']), r6(e['toY']),
                        None if 'dirX' not in e else r6(e['dirX']),
                        None if 'dirZ' not in e else r6(e['dirZ'])] for e in events]}


def js_dump(layers, ops):
    here = Path(__file__).resolve().parent
    out = subprocess.run(['node', str(here / 'web' / 'parity_dump.mjs')],
                         input=json.dumps({'layers': layers, 'ops': ops}),
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, f'node parity dump failed: {out.stderr}'
    return json.loads(out.stdout)


def main():
    for i, (layers, ops) in enumerate(SCENARIOS):
        py, js = py_dump(layers, ops), js_dump(layers, ops)
        assert py == js, f'scenario {i} diverged:\nPY: {json.dumps(py)}\nJS: {json.dumps(js)}'
        print(f'  scenario {i}: layers={layers} ops={len(ops)} -> identical ({len(py["blocks"])} blocks)')
    print(f'parity OK — {len(SCENARIOS)} scenarios bit-identical (Python == JS)')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
