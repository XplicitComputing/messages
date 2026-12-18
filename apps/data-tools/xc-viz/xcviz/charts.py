"""
xcviz.charts -- reusable chart builders shared by the GUI and the docs.

Keeping these here (rather than inside app.py) means the Tkinter windows and
the headless screenshot generator draw through exactly the same code paths:
a screenshot is never a re-implementation, it is the app's own output.
"""

from __future__ import annotations

import numpy as np

from . import style


def draw_series_chart(ax, table: dict, title: str, ylabel: str) -> None:
    """Chart per-iteration statistics (max/mean/min/std/rms) versus iteration.

    table : xcviz.stats.series_table output
    The min/max curves stay black in every view, like the call-out markers.
    """
    style.apply()
    ax.clear()
    iters = table["iterations"]
    # min-max envelope first, so the band reads before the individual curves
    ax.fill_between(iters, table["metrics"]["min"], table["metrics"]["max"],
                    color="0.82", alpha=0.6, linewidth=0, label="min–max")
    for metric in ("max", "mean", "min", "std", "rms"):
        color = style.MARKER_COLOR if metric in ("min", "max") else None
        ax.plot(iters, table["metrics"][metric], marker="o", linewidth=1.2,
                label=metric, color=color)
    ax.set_xlabel("iteration")
    ax.set_ylabel(ylabel or "statistic")
    ax.set_title(title)
    ax.grid(True, alpha=0.3)
    ax.legend()


def draw_system_info(ax, summary: dict | None) -> None:
    """Render parsed Messages::System metadata as a text figure.

    summary : xcviz.session.Session.system_summary() output (None -> notice).
    Shown in the GUI's System info window and captured for the docs by the
    same call, so what is documented is what the app displays.
    """
    style.apply()
    ax.clear()
    ax.axis("off")
    if not summary:
        ax.text(0.5, 0.5, "no system metadata (geometry-only session)",
                ha="center", va="center", transform=ax.transAxes)
        return

    lines = ["SYSTEM SETUP  (Messages::System from *.xcs)", ""]
    for key in ("name", "owner", "comments"):
        if summary.get(key):
            lines.append(f"{key:>10} : {summary[key]}")
    refs = summary.get("referenced_files") or []
    if refs:
        lines.append(f"{'geometry':>10} : {', '.join(refs)}")

    models = summary.get("models") or []
    if models:
        lines += ["", "MODELS"]
        for mo in models:
            lines.append(f"  {mo['name']}")
            if mo["dofs"]:
                lines.append(f"      dofs       : {', '.join(mo['dofs'])}")
            if mo["algorithms"]:
                lines.append(f"      algorithms : {', '.join(mo['algorithms'])}")

    consts = summary.get("physical_constants") or []
    if consts:
        lines += ["", "PHYSICAL CONSTANTS  (Record64)"]
        for c in consts:
            vals = ", ".join(f"{v:g}" for v in c["values"])
            unit = f" [{c['units']}]" if c["units"] else ""
            lines.append(f"  {c['name']:<10} : {vals}{unit}")

    notes = summary.get("notes") or []
    if notes:
        lines += ["", "NOTES"]
        lines += [f"  {n}" for n in notes]

    ax.text(0.01, 0.99, "\n".join(lines), va="top", ha="left",
            family="monospace", fontsize=plt_fontsize(), transform=ax.transAxes)


def plt_fontsize() -> float:
    """Current scaled base font size (call after style.apply())."""
    import matplotlib.pyplot as plt
    return plt.rcParams["font.size"]
