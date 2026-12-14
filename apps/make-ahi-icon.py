#!/usr/bin/env python3
"""AHI-Hyperspace icon generator — signal-trace glyph (vector art).

Single source of truth for two artifacts:
  * ahi-hyperspace.svg          standalone asset (favicon, docs, README)
  * index.html brand slot       inline copy between the `ahi-icon` markers

Design contract (viewBox 0 0 34 34; central axes at cx = cy):
  frame      rounded rect, xcBlue #4da3ff, stroke 1.7   [lightened from v1's 2.4]
  trace      accent-2 mint #7ee0c3, stroke 1.2, round caps/joins — one open
             carrier y = cy + A(u)*sin(2*pi*N*(u-U_A)/W), N = 7 visible cycles;
             quarter-period-aligned sampling puts every zero & extremum on-grid.
  rhythm     per-half-cycle amplitude table H (even k = trough, odd k = peak):
             quiet lead-in -> swelling ripples -> dominant pair (tallest spike +
             deepest trough straddling cx) -> decay cluster -> secondary burst
             near the right edge -> tail dash.  PCHIP through half-cycle centers
             keeps the envelope C1 with no overshoot.
  dead stubs amplitude forced to 0 outside [U_A, U_B] => flat lead-in dash and,
             after the burst, a small explicit flatline run-out on cy.
  ends       sin zeros at both stubs => trace born and dies exactly ON cy.

Usage:  python3 make-ahi-icon.py [--svg-only]   (run from apps/)
"""
import re
import sys
from pathlib import Path

import numpy as np
from scipy.interpolate import PchipInterpolator

# ---- canvas [icon units, dimensionless viewBox space] --------------------
CX = CY = 17.0                 # central axes intersection
X0, X1 = 4.3, 29.7             # trace span ends: lead-in dash .. tail dash
L = X1 - X0                    # span length [icon units]

N_VIS = 7                      # visible cycles across the active span
U_A, U_B = 0.045, 0.94         # dead stubs outside => flat axis dashes;
                               # the U_B stub is the small flatline run-out
W = U_B - U_A                  # active width [fraction of L]

# half-cycle amplitude table (even k = trough, odd k = peak) [icon units]:
#   quiet -> swelling ripples -> dominant pair on cx -> decay cluster -> burst
H = np.array([1.3, 2.2, 3.0, 4.2, 5.6, 7.2, 4.6, 10.8,
              9.8, 4.0, 1.5, 2.2, 1.2, 8.8])
UC = U_A + (np.arange(2*N_VIS) + 0.5)*W/(2*N_VIS)      # half-cycle centers
A_env = PchipInterpolator(np.concatenate([[0.0], UC, [1.0]]),
                          np.concatenate([[0.0], H, [0.0]]))

BLUE, TEAL = "#4da3ff", "#7ee0c3"       # xcBlue family / accent-2 (index.html)
FRAME_SW, TRACE_SW = 1.7, 1.2

MARK_START = "<!-- ahi-icon:start -->"
MARK_END   = "<!-- ahi-icon:end -->"


def sample(M: int = 8):
    """Quarter-period-aligned grid => every zero & extremum sampled exactly."""
    u_act = np.linspace(U_A, U_B, N_VIS*4*M + 1)
    u = np.concatenate([[0.0], u_act, [U_B], np.linspace(U_B, 1.0, 5)[1:]])
    x = X0 + u*L                                    # [icon units]
    return x, CY + A_env(np.clip(u, 0.0, 1.0))*np.sin(2*np.pi*N_VIS*(u - U_A)/W)


def poly(x, y):
    """Polyline path data; consecutive duplicate points collapsed."""
    pts = [(round(xi, 2), round(yi, 2)) for xi, yi in zip(x, y)]
    out = [pts[0]] + [q for p, q in zip(pts, pts[1:]) if p != q]
    return "M" + " L".join(f"{a:.2f} {b:.2f}" for a, b in out)


def glyph():
    """The signal path as (role, path-data, style)."""
    x, y = sample()
    return [("signal trace", poly(x, y), {"stroke": TEAL, "sw": TRACE_SW})]


def _trace_tag(fill_none: bool) -> str:
    """Markup for the single signal path (shared by both emitters)."""
    _, d, st = glyph()[0]
    return (f'<path d="{d}" stroke="{st["stroke"]}" stroke-width="{st["sw"]}"'
            + (' fill="none"' if fill_none else '')
            + ' stroke-linecap="round" stroke-linejoin="round"/>')


def build_svg():
    """Standalone asset: explicit fills, a11y title."""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 34 34" fill="none">'
            f'<title>AHI Hyperspace — signal trace</title>'
            f'<rect x="2" y="2" width="30" height="30" rx="9" stroke="{BLUE}" '
            f'stroke-width="{FRAME_SW}" fill="none"/>{_trace_tag(True)}</svg>')


def inline_block():
    """Compact markup for the index.html brand slot (root carries fill=none)."""
    return (f'{MARK_START}\n'
            f'    <svg viewBox="0 0 34 34" fill="none">'
            f'\n      <rect x="2" y="2" width="30" height="30" rx="9" '
            f'stroke="{BLUE}" stroke-width="{FRAME_SW}"/>'
            f'\n      {_trace_tag(False)}\n    </svg>\n'
            f'{MARK_END}')


def sync_html(html_path: Path) -> bool:
    """Rewrite the marker-delimited brand glyph; warn (no edit) if absent."""
    src = html_path.read_text()
    pat = re.compile(re.escape(MARK_START) + r".*?" + re.escape(MARK_END), re.S)
    if not pat.search(src):
        print(f"warning: {MARK_START} markers not found in {html_path}; skipped")
        return False
    html_path.write_text(pat.sub(inline_block(), src, count=1))
    return True


if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    svg = build_svg()
    (here / "ahi-hyperspace.svg").write_text(svg)
    x, yw = sample()
    print(f"wrote ahi-hyperspace.svg ({len(svg)/1024:.1f} KB)")
    print(f"excursions {yw.max()-CY:+.2f}/{yw.min()-CY:+.2f} [icon units], "
          f"ends on axis: {yw[0]-CY:+.1e}, {yw[-1]-CY:+.1e}")
    if "--svg-only" not in sys.argv:
        ok = sync_html(here / "index.html")
        print("synced index.html brand glyph" if ok else "index.html left untouched")
