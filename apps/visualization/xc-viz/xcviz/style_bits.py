"""
xcviz.style_bits -- Python port of xcompute-client's style.h bitfield.

The same uint encodes color mode, interaction, raster primitive, vertex,
geometry and fragment control across CPU and GPU compilations (see the
schema-adjacent style.h in xcompute-client). Ported verbatim so the xc-viz
GPU backend packs styles identically to the native client; XC_STYLE_VERSION
guards drift.

Bit layout (style.h):
    0-5   color mode          6-10  interaction control
    11-13 raster primitive    14-17 vertex control
    18-25 geometry control    26-30 fragment control      31 future use
"""

from __future__ import annotations

XC_STYLE_VERSION = 1

# color mode (bits 0-5)
VARYING_COLOR = 1 << 0
UNIFORM_COLOR = 1 << 1
NORMAL_COLOR = 1 << 2
TEXTURE_RGBA = 1 << 3
RED_MASK = 1 << 4
ALPHA_MASK = 1 << 5

# interaction control (bits 6-10)
ALT_PRESS = 1 << 6
CTRL_PRESS = 1 << 7
SHIFT_PRESS = 1 << 8
SELECTED = 1 << 9
HOVER_OVER = 1 << 10

# raster primitive control (bits 11-13)
POINTS = 1 << 11
LINES = 1 << 12
FILL = 1 << 13

# vertex control (bits 14-17)
PERSPECTIVE = 1 << 14
VECTORFIELD = 1 << 15
DISPLACEMENTS = 1 << 16
ANIMATE = 1 << 17

# geometry control (bits 18-25)
BOX = 1 << 18
LABEL = 1 << 19
AXES = 1 << 20
PLANES = 1 << 21
VIEW_PROJECTION = 1 << 25

# fragment control (bits 26-30)
TRANSPARENT = 1 << 26
PULSING = 1 << 27
BLINKING = 1 << 28
SHADED = 1 << 29
ROUNDED = 1 << 30

# future use (bit 31)
RENDER_EXTENSION = 1 << 31

_ALL = [v for k, v in sorted(globals().items())
        if not k.startswith("_") and isinstance(v, int)]


def has_style(style: int, bit: int) -> bool:
    """GLSL HasStyle(uint s): bool(style & s)."""
    return bool(style & bit)


def pack(*bits: int) -> int:
    """Compose a style uint from named bits (rejects overlaps/dupes)."""
    out = 0
    for b in bits:
        if out & b:
            raise ValueError(f"style bit {b} already set")
        out |= b
    return out


def default_surface_style() -> int:
    """Field-colored, filled, shaded surface under view projection."""
    return pack(VARYING_COLOR, FILL, SHADED, VIEW_PROJECTION)


def default_point_style() -> int:
    """Field-colored point cloud (node-only topologies)."""
    return pack(VARYING_COLOR, POINTS, VIEW_PROJECTION)
