"""
xcseq.render_svg -- headless SVG rendering of an instruction graph.

Pure standard library: no matplotlib, no cairo. The deck's own front end is stdlib HTTP plus one
dependency-free HTML panel, and a renderer that needs nothing can run in tests, in CI, and over SSH
alike -- which is the whole reason Tkinter was dropped from scope.

Output is deterministic by construction (no timestamps, sorted iteration), so two renders of an
unchanged system are byte-identical. That makes the SVG a usable regression fixture, not just a picture.
"""
from __future__ import annotations

from xml.sax.saxutils import escape

from .layout import NODE_H, NODE_W, SLOT_W, ROW_H, Layout

# dark-panel palette, matching the hypervisor's own surface
BG = "#12141a"
PANEL = "#1b1f27"
INK = "#e6e8ee"
MUTED = "#8b93a7"

# Each edge class gets a distinct colour AND geometry, not just a dash pattern. Sequence edges used to be
# dashed exactly like dataflow read as, so switching dataflow off still left lines on screen that looked
# like the thing you had just disabled.
EDGE_NEST = "#3d4557"        # containment: solid, quiet
EDGE_SEQUENCE = "#6b7488"    # document order: dotted, slightly brighter
EDGE_DATAFLOW = "#4aa3ff"    # derived property-key flow: blue, arrowed, labelled
SEV_FILL = {"E": "#5c2230", "W": "#5a4a1e", "I": "#243044", "": PANEL}
SEV_STROKE = {"E": "#e5484d", "W": "#f0b429", "I": "#3b82f6", "": "#39414f"}

MARGIN_X, MARGIN_Y = 40, 96          # top margin carries the title block and legend
CHAR_W = 5.6                         # approximate advance width for the label font (px)


def _text(x: float, y: float, s: str, size: int = 11, fill: str = INK,
           anchor: str = "start", weight: str = "normal") -> str:
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" '
            f'text-anchor="{anchor}" font-weight="{weight}" '
            f'font-family="ui-monospace,Menlo,Consolas,monospace">{escape(s)}</text>')


def _fit(label: str, max_chars: int) -> str:
    """Truncate a label to what the box can hold; ellipsis beats overflow."""
    return label if len(label) <= max_chars else label[:max_chars - 1] + "\u2026"


def render(layout: Layout, *, title: str = "", subtitle: str = "",
           show_dataflow: bool = True, interactive: bool = False) -> str:
    """Draw a Layout as an SVG document string (horizontal or vertical orientation)."""
    w = int(MARGIN_X * 2 + layout.width())
    h = int(MARGIN_Y + layout.height() + 40)
    vertical = getattr(layout, "orientation", "horizontal") == "vertical"

    pos = {b.path: b for b in layout.boxes}
    out: list[str] = []
    out.append(f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
               f'viewBox="0 0 {w} {h}" role="img">')
    out.append(f'<rect width="{w}" height="{h}" fill="{BG}"/>')

    # -- title block ------------------------------------------------------- #
    if title:
        out.append(_text(MARGIN_X, 34, _fit(title, int((w - 2 * MARGIN_X) / (CHAR_W * 1.6))),
                         size=17, weight="bold"))
    if subtitle:
        out.append(_text(MARGIN_X, 54, _fit(subtitle, int((w - 2 * MARGIN_X) / (CHAR_W * 0.95))),
                         size=10, fill=MUTED))

    # -- edges first, so boxes paint over their ends ------------------------ #
    out.append('<defs><marker id="arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="6" '
               'markerHeight="6" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="'
               + EDGE_DATAFLOW + '"/></marker></defs>')
    for e in layout.edges:
        a, b = pos.get(e.src), pos.get(e.dst)
        if a is None or b is None:
            continue
        # dataflow is opt-in: when disabled these paths are not emitted at all
        if e.kind == "dataflow" and not show_dataflow:
            continue

        if vertical:
            # tree edges run top-to-bottom between rows; derived flow crosses columns on the side so it
            # never tangles with containment lines
            if e.kind == "dataflow":
                x1, y1 = MARGIN_X + a.x + a.w, MARGIN_Y + a.y + a.h / 2
                x2, y2 = MARGIN_X + b.x, MARGIN_Y + b.y + b.h / 2
            else:
                x1, y1 = MARGIN_X + a.x + a.w / 2, MARGIN_Y + a.y + a.h
                x2, y2 = MARGIN_X + b.x + b.w / 2, MARGIN_Y + b.y
        else:
            if e.kind == "dataflow":
                x1, y1 = MARGIN_X + a.x + a.w / 2, MARGIN_Y + a.y + a.h
                x2, y2 = MARGIN_X + b.x + b.w / 2, MARGIN_Y + b.y
            else:
                x1, y1 = MARGIN_X + a.x + a.w / 2, MARGIN_Y + a.y + a.h
                x2, y2 = MARGIN_X + b.x + b.w / 2, MARGIN_Y + b.y

        if e.kind == "dataflow":
            colour, width, dash, marker = EDGE_DATAFLOW, 1.5, "", ' marker-end="url(#arrow)"'
        elif e.kind == "sequence":
            colour, width, dash, marker = EDGE_SEQUENCE, 1.0, "1 3", ""
        else:
            colour, width, dash, marker = EDGE_NEST, 1.0, "", ""

        if vertical and e.kind != "dataflow":
            # elbow connector: down from the parent, across to the child's column -- reads as an outline
            midy = (y1 + y2) / 2
            d = f"M{x1:.1f},{y1:.1f} L{x1:.1f},{midy:.1f} L{x2:.1f},{midy:.1f} L{x2:.1f},{y2:.1f}"
        else:
            mid = (y1 + y2) / 2
            d = (f"M{x1:.1f},{y1:.1f} C{x1:.1f},{mid:.1f} {x2:.1f},{mid:.1f} {x2:.1f},{y2:.1f}")
        dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
        out.append(f'<path d="{d}" fill="none" stroke="{colour}" '
                   f'stroke-width="{width}"{dash_attr}{marker} />')
        if e.kind == "dataflow" and e.label:
            out.append(_text((x1 + x2) / 2, (y1 + y2) / 2 - 3, _fit(e.label, 22), size=8,
                             fill=EDGE_DATAFLOW, anchor="middle"))

    # -- boxes -------------------------------------------------------------- #
    # Labels truncate to the box width, but XCOMPUTE algorithm names run long
    # ('make_element_quality_histogram'), so every box carries an SVG <title>: hovering reveals the
    # full name and its structural path. Free in a browser, and it keeps geometry stable.
    #
    # `interactive` adds data-* attributes so the web view can hit-test without re-implementing any
    # geometry: one renderer draws both the headless screenshot and the live panel.
    for b in layout.boxes:
        x = MARGIN_X + b.x
        y = MARGIN_Y + b.y
        sev = b.severity if b.severity in SEV_FILL else ""
        tooltip = escape(f"{b.algorithm or '<unnamed>'}\n{b.path}"
                         + (f"\n{b.subtree_size - 1} nested instruction(s) folded" if b.collapsed
                            else ""))
        attrs = (f' data-path="{escape(b.path, {chr(34): "&quot;"})}"'
                 f' data-algo="{escape(b.algorithm, {chr(34): "&quot;"})}"'
                 + (' data-collapsed="1"' if b.collapsed else "")) if interactive else ""
        out.append(f'<g{attrs}><title>{tooltip}</title>')
        out.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{b.w}" height="{b.h}" rx="5" '
                   f'fill="{SEV_FILL[sev]}" stroke="{SEV_STROKE[sev]}" stroke-width="1.2"/>')
        # box size varies by orientation, so labels are fitted to the box actually drawn
        max_chars = max(6, int(b.w / CHAR_W))
        lines = b.label.split("\n")
        anchor = "start" if vertical else "middle"
        tx = x + (8 if vertical else b.w / 2)
        ty = y + b.h / 2 + 3.5 if len(lines) == 1 else y + b.h / 2 - 3
        out.append(_text(tx, ty, _fit(lines[0], max_chars), size=9.5,
                         fill=INK, anchor=anchor, weight="bold" if b.collapsed else "normal"))
        for i, extra in enumerate(lines[1:], start=1):
            out.append(_text(tx, ty + 10 * i, _fit(extra, max_chars), size=8.5,
                             fill=MUTED, anchor=anchor))
        out.append('</g>')

    # -- legend ------------------------------------------------------------- #
    lx = MARGIN_X
    ly = h - 18
    for colour, text in ((EDGE_NEST, "containment (stored)"),
                         (EDGE_SEQUENCE, "sequence order (stored, dotted)"),
                         (EDGE_DATAFLOW, "property-key flow (derived, arrowed)")):
        out.append(f'<line x1="{lx}" y1="{ly - 4}" x2="{lx + 22}" y2="{ly - 4}" stroke="{colour}" '
                   f'stroke-width="1.6"/>')
        out.append(_text(lx + 28, ly, text, size=9, fill=MUTED))
        lx += 34 + int(len(text) * CHAR_W * 0.95)
    for sev, word in (("E", "error"), ("W", "warning")):
        out.append(f'<rect x="{lx}" y="{ly - 12}" width="12" height="12" rx="3" '
                   f'fill="{SEV_FILL[sev]}" stroke="{SEV_STROKE[sev]}"/>')
        out.append(_text(lx + 17, ly - 2, word, size=9, fill=MUTED))
        lx += 30 + int(len(word) * CHAR_W * 0.95)

    out.append('</svg>')
    return "\n".join(out)
