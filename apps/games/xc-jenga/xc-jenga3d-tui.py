#!/usr/bin/env python3
"""xc-jenga3d-tui.py — terminal-playable Jenga on the Python core (TUI side).

SSH-friendly, no GPU. Side view: one row per layer, top first; `###` present,
`...` empty, `!` = support below 50%. Commands:
  p <layer> <slot>   pull a block (1-based from the bottom, slot 1-3)
  place <slot>       place the held block on top
  cpu                CPU pulls and places once
  n                  new game        h  help        q  quit
--demo plays a scripted session to collapse (capture material).
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jenga_core as JC  # noqa: E402

HELP = "p <layer> <slot> pull · place <slot> place held · cpu CPU turn · n new · q quit"


def render(state):
    lines = []
    for layer in range(JC.top_layer_index(state), -1, -1):
        cells = []
        for slot in range(JC.SLOTS_PER_LAYER):
            b = next((b for b in state['blocks']
                      if b['state'] == 'tower' and b['layer'] == layer and b['slot'] == slot), None)
            if b is None:
                cells.append('...')
            elif JC.support_fraction(state, b) < 0.5:
                cells.append('!##')
            else:
                cells.append('###')
        lines.append(f"{layer + 1:>3} | {' '.join(cells)}")
    held = 'held: none' if state['held'] is None else f"held: block {state['held']} (place <slot>)"
    return '\n'.join(lines) + f"\n{held} · moves: {state['moves']} · over: {state['over']}"


def do_pull(state, layer1, slot1):
    bid = next((b['id'] for b in state['blocks']
                if b['layer'] == layer1 - 1 and b['slot'] == slot1 - 1), None)
    if bid is None or JC.pull_block(state, bid) is None:
        print(f"cannot pull layer {layer1} slot {slot1}")
        return
    events = JC.settle(state)
    for ev in events:
        print(('TOPPLED' if ev['type'] in ('tip', 'floor') else 'dropped') + f": block {ev['id']}")
    if state['over']:
        print('TOWER COLLAPSED — game over.')


def do_place(state, slot1):
    b = JC.place_block(state, slot1 - 1)
    print(f"placed block {b['id']} on layer {b['layer'] + 1} slot {slot1}" if b
          else f"cannot place in slot {slot1}")


def do_cpu(state):
    bid = JC.choose_cpu_block(state)
    if bid is None:
        print('CPU has no move.'); return
    print(f"CPU pulls block {bid} (layer {JC.by_id(state, bid)['layer'] + 1})")
    JC.pull_block(state, bid)
    for ev in JC.settle(state):
        print(('TOPPLED' if ev['type'] in ('tip', 'floor') else 'dropped') + f": block {ev['id']}")
    if state['over']:
        print('TOWER COLLAPSED — game over.'); return
    slot = JC.next_placement(state)['slots'][0]['slot']
    do_place(state, slot + 1)


def handle(state, line):
    parts = line.split()
    if not parts:
        return state, False
    cmd = parts[0].lower()
    if cmd == 'q':
        return state, True
    if cmd == 'h':
        print(HELP)
    elif cmd == 'n':
        state = JC.create_tower(9)
        print('new 9-layer tower')
    elif cmd == 'p' and len(parts) == 3:
        do_pull(state, int(parts[1]), int(parts[2]))
    elif cmd == 'place' and len(parts) == 2:
        do_place(state, int(parts[1]))
    elif cmd == 'cpu':
        do_cpu(state)
    else:
        print('unknown command — h for help')
    return state, False


def demo():
    state = JC.create_tower(9)
    script = ['p 1 2', 'place 1', 'cpu', 'cpu', 'p 1 1']
    print('=== jenga3d TUI demo (9 layers) ===')
    print(render(state))
    for cmd in script:
        print(f'\n> {cmd}')
        state, _ = handle(state, cmd)
        print(render(state))
        if state['over']:
            break
    return 0


def main():
    ap = argparse.ArgumentParser(description='jenga3d TUI (terminal Jenga)')
    ap.add_argument('--demo', action='store_true', help='scripted session to collapse')
    a = ap.parse_args()
    if a.demo:
        return demo()
    state = JC.create_tower(9)
    print('jenga3d TUI — 9-layer tower. ' + HELP)
    print(render(state))
    while True:
        try:
            line = input('\njenga> ')
        except (EOFError, KeyboardInterrupt):
            print(); return 0
        state, done = handle(state, line)
        if done:
            return 0
        print(render(state))


if __name__ == '__main__':
    raise SystemExit(main())
