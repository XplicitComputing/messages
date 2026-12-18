"""
xcviz.style -- chart typography for the viewer.

All chart font sizes are halved from the matplotlib defaults so the plots
carry more data per pixel (the schema's dense nodal fields reward it). The
scale is applied by the render entry points themselves (idempotently), so no
chart -- GUI or headless -- can escape it.
"""

from __future__ import annotations

FONT_SCALE = 0.75         # in-scene text: 1.5x the previous half-scale
MARKER_COLOR = "black"    # peak min/max call-out markers, in every view

# matplotlib default base sizes, scaled explicitly for determinism: the
# relative keys ('small'/'medium'/'large') would follow font.size anyway,
# but pinning the numbers keeps headless and GUI renders identical.
_DEFAULTS = {
    "font.size": 10.0,
    "axes.titlesize": 12.0,
    "axes.labelsize": 10.0,
    "xtick.labelsize": 10.0,
    "ytick.labelsize": 10.0,
    "legend.fontsize": 10.0,
}


def apply(scale: float = FONT_SCALE) -> None:
    """Set every chart font size to `scale` x the matplotlib default.

    Idempotent (absolute values, not multiplicative on current state), so
    render entry points may call it freely before drawing.
    """
    import matplotlib.pyplot as plt

    scaled = {k: round(v * scale, 2) for k, v in _DEFAULTS.items()}
    plt.rcParams.update(scaled)
