"""
xcviz.theme -- light/dark operation tokens for the viewer.

Dark mode is two-tone by design: the GUI chrome goes dark grey while the 3-D
scene goes darker still (charcoal), so field colors keep their contrast
against a near-black backdrop instead of competing with the chrome.

The palettes are the single source of truth for both front ends: the web UI
css is driven by CSS custom properties seeded from `palette()` via /api/env,
and DARK_CLEAR is the WebGL clear color (charcoal, matching DARK["scene"]).
Tokens never drift between server and browser because the browser asks.
"""

from __future__ import annotations

LIGHT = {
    "bg": "#f0f0f0",        # GUI chrome
    "panel": "#e4e4e4",
    "fg": "#1a1a1a",
    "scene": "#ffffff",     # 3-D scene backdrop (WebGL clear / page behind canvas)
    "grid": "#b0b0b0",
    "sel": "#0E445D",       # highlight / selection (both modes)
}

DARK = {
    "bg": "#383b3e",        # GUI dark grey
    "panel": "#2f3235",
    "fg": "#d6d6d6",
    "scene": "#232629",     # charcoal scene -- darker than the chrome
    "grid": "#5a5f63",
    "sel": "#0E445D",
}

# GL clear color for the WebGL renderer (charcoal, matching DARK["scene"])
DARK_CLEAR = (0.137, 0.149, 0.161, 1.0)
LIGHT_CLEAR = (1.0, 1.0, 1.0, 1.0)

# peak min/max call-out markers and histogram reference lines stay black in
# every view (the desktop renderer's style.MARKER_COLOR convention, carried
# into the theme so one token governs both chrome and scene annotations)
MARKER = "#000000"


def palette(dark: bool) -> dict:
    return DARK if dark else LIGHT


def _luminance(hex_color: str) -> float:
    r, g, b = (int(hex_color[i:i + 2], 16) / 255.0 for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def clear_color(dark: bool) -> tuple:
    """WebGL clearColor for the scene backdrop (two-tone dark scheme)."""
    return DARK_CLEAR if dark else LIGHT_CLEAR
