"""parity.py - cross-language determinism gate.

Mine placement must be bit-identical between Python (server/core) and JS (client) for the same
(n, m, seed, first-click): replay, undo-by-prefix, and server-authoritative play all depend on it.
Canonical pieces: mulberry32 PRNG (grid_core.py == web/game.js, masked-uint32 bit-exact port) and
ascending candidate list + partial Fisher-Yates selection (game3d.place_mines == Game.placeMines).

Run after `node web/parity.js` (writes web/parity_js.json):   python3 parity.py
"""
import json
import os
from game3d import Game3D, H

def main():
    g = Game3D(8, 15, 42)                                   # canonical config (matches JS side)
    first = int(g.grid.unfold((4, 3, 5), (8,) * 3))         # x-fastest fold [-]
    g.reveal(first)                                         # triggers place_mines with safety exclusion

    py = {"n": 8, "m": 15, "seed": 42, "first": first,
          "mines": [int(c) for c in range(8 ** 3) if g.mines[c]]}

    js_path = os.path.join("web", "parity_js.json")
    assert os.path.exists(js_path), "run `node web/parity.js` first"
    js = json.load(open(js_path))

    assert py["first"] == js["first"], "fold parity broken (index algebra mismatch)"
    assert len(py["mines"]) == 15, "mine budget not conserved in placement"
    diff = set(py["mines"]) ^ set(js["mines"])
    assert not diff, f"PRNG/placement parity broken: {len(diff)} differing cells, e.g. {sorted(diff)[:4]}"
    print(f"parity OK - Python and JS mine masks identical for (n=8, m=15, seed=42): "
          f"{py['mines'][:6]}...")

if __name__ == "__main__":
    main()
