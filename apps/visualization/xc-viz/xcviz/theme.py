"""
xcviz.theme -- light/dark operation for the viewer.

Dark mode is two-tone by design: the GUI chrome goes dark grey while the 3-D
scene goes darker still (charcoal), so field colors keep their contrast
against a near-black backdrop instead of competing with the chrome.

apply_tk() restyles the Tk widget tree (classic widgets directly, ttk via a
clam-style override); mpl_dark() swaps matplotlib rcParams for figure/axes
renders; both are idempotent and reversible.
"""

from __future__ import annotations

LIGHT = {
    "bg": "#f0f0f0",        # GUI chrome
    "panel": "#e4e4e4",
    "fg": "#1a1a1a",
    "scene": "#ffffff",     # matplotlib figure / axes backdrop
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

# GL clear color for the GPU backend (charcoal, matching DARK["scene"])
DARK_CLEAR = (0.137, 0.149, 0.161, 1.0)


def palette(dark: bool) -> dict:
    return DARK if dark else LIGHT


def _luminance(hex_color: str) -> float:
    r, g, b = (int(hex_color[i:i + 2], 16) / 255.0 for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def apply_tk(root, dark: bool) -> None:
    """Restyle the Tk widget tree for light/dark operation."""
    import tkinter as tk
    from tkinter import ttk

    pal = palette(dark)
    root.configure(bg=pal["bg"])

    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    def safe_style(name, **opts):
        try:
            style.configure(name, **opts)
        except tk.TclError:
            pass   # theme may not know an option; chrome stays as-is

    for name in ("TFrame", "TLabel", "TCheckbutton", "TRadiobutton",
                 "TButton", "TSeparator"):
        safe_style(name, background=pal["bg"], foreground=pal["fg"],
                   borderwidth=0)
    safe_style("TLabel", background=pal["panel"])
    # comboboxes/spinboxes/scales carry fields and borders of their own
    safe_style("TCombobox", fieldbackground=pal["panel"],
               background=pal["bg"], foreground=pal["fg"],
               bordercolor=pal["grid"], arrowcolor=pal["fg"],
               selectbackground=pal["sel"], selectforeground="#ffffff")
    safe_style("TSpinbox", fieldbackground=pal["panel"],
               background=pal["bg"], foreground=pal["fg"],
               bordercolor=pal["grid"], arrowcolor=pal["fg"],
               selectbackground=pal["sel"], selectforeground="#ffffff")
    safe_style("TScale", background=pal["bg"], troughcolor=pal["panel"],
               bordercolor=pal["grid"])

    # classic widgets carry their own colors: walk the tree once.
    # isinstance, NOT class names -- ttk.Label's type name is "Label" but it
    # rejects -bg; ttk styling above covers those. Option support also varies
    # across Tcl/Tk builds (-insertbackground was rejected on one), so every
    # configure degrades gracefully instead of aborting the whole walk.
    def safe_configure(widget, **opts):
        for subset in (opts,
                       {k: v for k, v in opts.items()
                        if k in ("bg", "fg")}):
            try:
                widget.configure(**subset)
                return
            except tk.TclError:
                continue

    from tkinter import ttk as _ttk

    def walk(widget):
        for child in widget.winfo_children():
            if isinstance(child, (tk.Listbox, tk.Text)):
                safe_configure(child, bg=pal["panel"], fg=pal["fg"],
                               insertbackground=pal["fg"],
                               bordercolor=pal["grid"], highlightthickness=0,
                               selectbackground=pal["sel"],
                               selectforeground="#ffffff")
            elif isinstance(child, (tk.Spinbox, tk.Checkbutton,
                                    tk.Radiobutton, tk.Label, tk.Button)):
                safe_configure(child, bg=pal["bg"], fg=pal["fg"],
                               bordercolor=pal["grid"], highlightthickness=0)
            elif isinstance(child, (_ttk.Combobox, _ttk.Spinbox)):
                # widget-level options: style-level ones did not stick on
                # every Tk build (light fields survived theming otherwise)
                safe_configure(child, fieldbackground=pal["panel"],
                               background=pal["bg"], foreground=pal["fg"],
                               selectbackground=pal["sel"],
                               selectforeground="#ffffff",
                               insertbackground=pal["fg"])
            elif isinstance(child, tk.Canvas):
                # the matplotlib canvas: scene color, not chrome
                safe_configure(child, bg=pal["scene"], highlightthickness=0)
            walk(child)

    walk(root)


def mpl_dark(dark: bool) -> None:
    """Swap matplotlib rcParams for figure/axes renders (idempotent)."""
    import matplotlib.pyplot as plt

    pal = palette(dark)
    plt.rcParams.update({
        "figure.facecolor": pal["scene"],
        "axes.facecolor": pal["scene"],
        "savefig.facecolor": pal["scene"],
        "text.color": pal["fg"],
        "axes.labelcolor": pal["fg"],
        "axes.edgecolor": pal["grid"],
        "xtick.color": pal["fg"],
        "ytick.color": pal["fg"],
        "grid.color": pal["grid"],
        "legend.facecolor": pal["panel"],
        "legend.edgecolor": pal["grid"],
    })


def style_axes3d(ax, dark: bool) -> None:
    """Darken mplot3d panes/gridlines to match the charcoal scene."""
    pal = palette(dark)
    for axis in (ax.xaxis, ax.yaxis, ax.zaxis):
        axis.pane.set_facecolor(pal["scene"])
        axis.pane.set_edgecolor(pal["grid"])
        axis.line.set_color(pal["fg"])
    ax.grid(True, color=pal["grid"], alpha=0.5)
