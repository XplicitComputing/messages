#!/usr/bin/env python3
"""xc-minefield3d-tui.py - terminal-playable minesweeper on the conventions core.

TUI side of the apps/ gui+tui pair (mirrors apps/editor's xc-editor-tui.py pattern:
SSH-friendly, no GPU). State = Element::Id int16 bands via game3d.Game3D; view = a labeled
z-slice of the id field. Prompt commands:

    r i j k    reveal cell at location (fold convention: x fastest)
    f i j k    toggle flag on a hidden cell
    s k        switch displayed slice to layer k
    h          help            q  quit   (EOF exits cleanly for scripted runs)

--demo prints a deterministic showcase session (capture material under previews/) and exits.
"""
import argparse
import sys

from game3d import Game3D, HIDDEN, FLAGGED, MINE, EXPLODED, is_revealed, count_of

GLYPH = {HIDDEN: "#", FLAGGED: "F", MINE: "*", EXPLODED: "@"}   # id -> glyph (renderer parity)
COLW = 2                                                         # column width keeps k>=10 aligned [-]

def view_lines(g, kz):
    """Labeled slice of the id field at layer kz (+y up, x left-to-right fastest)."""
    n = g.n
    lines = ["      i-> " + " ".join(f"{i:>{COLW}}" for i in range(n))]
    for j in range(n - 1, -1, -1):                               # screen rows: y descending
        cells = []
        for i in range(n):
            c = int(g.grid.unfold((i, j, kz), (n,) * 3))         # x-fastest fold [-]
            cid = int(g.ids[c])
            if is_revealed(cid):
                k = count_of(cid); glyph = "." if k == 0 else str(k)   # distance code from the id
            else:
                glyph = GLYPH.get(cid, "?")                      # unknown id -> loud failure glyph
            cells.append(f"{glyph:>{COLW}}")
        lines.append(f" j={j:>2} " + " ".join(cells))
    return lines

def phase(g):
    if g.over: return "GAME OVER (detonation)"
    if g.mines is not None and g.won(): return "YOU WIN - board cleared"
    return "playing"

def status_line(g, kz):
    left = g.m - g.flags                                         # flag gauge F <= M [-]
    return (f"layer k={kz} | mines left: {left} | flags: {g.flags}/{g.m} | "
            f"board {g.n}^3 M={g.m} | {phase(g)}")

def show(g, kz):
    print(status_line(g, kz))
    print("\n".join(view_lines(g, kz)))

def in_bounds(g, i, j, k):
    return 0 <= i < g.n and 0 <= j < g.n and 0 <= k < g.n        # [-] location check

def do_reveal(g, i, j, k):
    c = int(g.grid.unfold((i, j, k), (g.n,) * 3))                # folded index [-]
    if g.ids[c] == FLAGGED:
        print("cell is flagged - unflag first (f)"); return False
    if g.mines is not None and g.mines[c]:                       # mine hit -> detonation (classic)
        g.detonate(c); print("*** DETONATION - game over ***")
        show(g, k); return True                                   # board locks; slicing still allowed
    opened = g.reveal(c)                                          # first call places mines safely
    if g.won(): print("*** YOU WIN - board cleared ***")
    else: print(f"opened {len(opened)} cell(s)")
    show(g, k); return False

def do_flag(g, i, j, k):
    c = int(g.grid.unfold((i, j, k), (g.n,) * 3))
    try: g.toggle_flag(c)
    except AssertionError as e: print(f"flag refused: {e}"); return False
    show(g, k); return False

HELP = ("commands: r i j k (reveal) | f i j k (flag) | s k (slice layer) | h help | q quit\n"
        "glyphs: # hidden · . or digit open(count k) · F flagged · * mine · @ crater")

def interactive(g):
    kz = g.n // 2                                                 # start mid-board [-]
    print("minefield3d TUI - state as Element::Id bands on a structured grid\n" + HELP + "\n")
    show(g, kz)
    while True:
        try: raw = input(f"[k={kz}]> ").split()
        except (EOFError, KeyboardInterrupt): print("\nbye"); return 0
        if not raw: continue
        cmd = raw[0].lower()
        locked = g.over or (g.mines is not None and g.won())      # terminal states lock moves only
        try:
            if cmd == "q": print("bye"); return 0
            elif cmd in ("h", "?"): print(HELP)
            elif cmd == "s" and len(raw) >= 2:
                kz = int(raw[1])
                if not (0 <= kz < g.n): print(f"layer out of range [0,{g.n-1}]")
                else: show(g, kz)
            elif cmd in ("r", "f") and len(raw) >= 4:
                i, j, k = int(raw[1]), int(raw[2]), int(raw[3])
                if not in_bounds(g, i, j, k): print("location out of bounds"); continue
                if locked and cmd == "r": print("game over - board locked (s/h/q still work)"); continue
                if cmd == "r": do_reveal(g, i, j, k)
                else:
                    if locked: print("game over - board locked"); continue
                    do_flag(g, i, j, k)
            else: print(HELP)
        except ValueError: print("bad numbers - see h")

def demo():
    """Deterministic showcase session (seed 42): capture material for previews/."""
    g = Game3D(8, 12, seed=42)                                    # canonical parity-gated config family
    print("== DEMO SESSION == n=8 m=12 seed=42")
    first = int(g.grid.unfold((4, 3, 5), (8,) * 3))               # x-fastest fold [-]
    opened = g.reveal(first)                                      # first click places mines safely
    print(f"[move] reveal (4,3,5) -> {len(opened)} cells opened")
    show(g, 5)                                                    # layer of the first click
    flagged = []                                                  # flag two hidden cells for the picture
    for c in range(8 ** 3):
        if len(flagged) == 2: break
        if g.ids[c] == HIDDEN and not g.mines[c]:
            g.toggle_flag(c); flagged.append(int(g.grid.unfold(tuple(map(int, g.grid.cell_loc(c))), (8,) * 3)))
    print(f"[move] flags set at {flagged}")
    print("[slice] s 2"); show(g, 2)
    mine_c = next(int(c) for c in range(8 ** 3) if g.mines[c])   # showcase detonation (demo-only peek)
    i, j, k = map(int, g.grid.cell_loc(mine_c))
    print(f"[move] r {i} {j} {k}  (mine)")
    g.detonate(mine_c); print("*** DETONATION - game over ***")
    show(g, k)
    ids, counts = __import__("numpy").unique(g.ids, return_counts=True)
    regions = {int(a): int(b) for a, b in zip(ids, counts)}       # makeRegions analogue
    print("regions {id: nCells}:", regions)
    print("== DEMO SESSION COMPLETE ==")
    return 0

def main():
    ap = argparse.ArgumentParser(description="minefield3d TUI (Element::Id-band minesweeper)")
    ap.add_argument("--n", type=int, default=8, help="cells per axis [-]")
    ap.add_argument("--m", type=int, default=0, help="mines (0 = auto ~3%% density)")
    ap.add_argument("--seed", type=int, default=42, help="canonical PRNG seed")
    ap.add_argument("--demo", action="store_true", help="scripted showcase session, then exit")
    a = ap.parse_args()
    m = a.m if a.m > 0 else max(6, round(0.03 * a.n ** 3))        # auto density [-]
    g = Game3D(a.n, m, seed=a.seed)
    return demo() if a.demo else interactive(g)

if __name__ == "__main__":
    sys.exit(main())
