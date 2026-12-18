"""
xcseq.tui -- a keyboard-driven terminal view of an instruction graph.

Built in the house idiom (curses, standard keys only) so it runs over plain SSH with nothing but TERM
set -- no X11, no browser, no port forwarding. That is precisely why it exists alongside the CLI and the
browser panel rather than replacing either: one-shot scripting wants exit codes, a desktop wants pixels,
a remote shell wants text.

The module splits deliberately in two:

  * **rows()** -- pure data: the visible tree as plain records. No terminal involved, so it is unit-tested
    directly and cannot rot behind a curses API nobody can drive headlessly.
  * **run()** -- a thin curses renderer over those rows. All judgement lives above this line.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

# ASCII-only markers: safest across SSH clients, fonts and TERM settings
MARKER = {"E": "E", "W": "w", "I": "."}
INDENT = "  "


class TUIUnavailable(Exception):
    """The terminal view could not start (no tty); callers should suggest another front end."""


@dataclass(frozen=True)
class Row:
    """One visible line of the tree -- a command, or a folded subtree standing in for many."""
    path: str
    depth: int
    algorithm: str
    has_children: bool
    folded: bool
    hidden: int          # commands hidden beneath this row when folded
    severity: str        # worst gate severity at this node ('' = clean)


def children_map(graph) -> dict[str, list[str]]:
    """Direct containment children per node, in document order."""
    kids: dict[str, list[str]] = {}
    for n in graph.commands():
        if n.parent is not None:
            kids.setdefault(n.parent, []).append(n.ident.path)
    return kids


def rows(graph, folded: set[str] | None = None,
         severities: dict[str, str] | None = None) -> list[Row]:
    """The visible tree as plain records.

    `folded` defaults to the shared rule from layout.fold_set(), so the TUI opens on exactly the
    subtrees the SVG renderer would fold -- one definition of 'oversized', not two.
    """
    from .layout import fold_set

    folded = set(fold_set(graph)) if folded is None else set(folded)
    severities = severities or {}
    kids = children_map(graph)
    out: list[Row] = []

    def visit(path: str, depth: int):
        node = graph.nodes[path]
        child_paths = kids.get(path, [])
        is_folded = path in folded and bool(child_paths)
        hidden = len(graph.descendants(path)) if is_folded else 0
        out.append(Row(path=path, depth=depth, algorithm=node.algorithm or "<unnamed>",
                       has_children=bool(child_paths), folded=is_folded, hidden=hidden,
                       severity=severities.get(path, "")))
        if not is_folded:
            for k in child_paths:
                visit(k, depth + 1)

    roots = sorted(p for p, n in graph.nodes.items()
                   if n.command is not None and n.parent is None)
    for r in roots:
        visit(r, 0)
    return out


def format_row(row: Row) -> str:
    """Render one row as text: indent, marker, name, fold hint."""
    mark = MARKER.get(row.severity, " ")
    prefix = f"{INDENT * row.depth}{'-' if row.folded else '+' if row.has_children else ' '}"
    line = f"{prefix}[{mark}] {row.algorithm}"
    if row.folded:
        line += f"  (+{row.hidden} nested)"
    return line


# --------------------------------------------------------------------------- #
#  curses renderer -- the only part that touches a terminal                    #
# --------------------------------------------------------------------------- #

HELP = (
    "j/Down down   k/Up up   g/G top/bottom   Enter or Tab fold/unfold\n"
    "/ filter by algorithm or property key   n clear filter   ? help   q quit"
)


def run(system_path: str) -> int:
    """Open the terminal view. Returns a house Status (0 clean, 3 warnings, 1 errors)."""
    import curses

    from . import build_graph, load_system, run_gates, severities_by_path

    system = load_system(system_path)
    graph = build_graph(system)
    findings = run_gates(graph, system)
    sev = severities_by_path(findings)
    by_path: dict[str, list] = {}
    for f in findings:
        if f.path:
            by_path.setdefault(f.path, []).append(f)

    # open in overview mode: the shared fold rule decides what starts collapsed, so a user who folds
    # something in the SVG sees it folded here too (an empty set would mean 'fold nothing')
    from .layout import fold_set
    folded = set(fold_set(graph))
    cursor = 0
    offset = 0
    query = ""
    show_help = False

    def visible() -> list[Row]:
        rs = rows(graph, folded, sev)
        if not query:
            return rs
        q = query.lower()
        keep = [r for r in rs if q in r.algorithm.lower()
                or any(q in pk.lower() for pk in graph.nodes[r.path].command.function.inputs)]
        return keep or rs                      # a filter that matches nothing shows everything

    def status_text(rs: list[Row]) -> str:
        # basename only: an absolute path would push the census off-screen in a narrow SSH window,
        # which is precisely where this front end gets used
        counts = {"E": 0, "W": 0, "I": 0}
        for f in findings:
            counts[f.sev] += 1
        return (f" xc-sequencer  {os.path.basename(system_path)}   "
                f"{len(graph.commands())} instructions, {len(rs)} shown   "
                f"E:{counts['E']} W:{counts['W']} I:{counts['I']}")

    try:
        stdscr = curses.initscr()
        # cosmetic only: a dumb terminal may refuse either of these
        for cosmetic in (lambda: curses.curs_set(0), lambda: stdscr.keypad(True)):
            try:
                cosmetic()
            except Exception:
                pass
    except Exception as exc:                   # no tty (piped output, CI without a pty)
        _safe_endwin()
        raise TUIUnavailable(f"{exc}; use the CLI verbs or 'serve' instead") from None

    try:
        curses.start_color()
        curses.use_default_colors()
        colored = curses.has_colors()
        if colored:
            for pair, fg in ((1, curses.COLOR_RED), (2, curses.COLOR_YELLOW), (3, curses.COLOR_CYAN)):
                try:
                    curses.init_pair(pair, fg, -1)
                except curses.error:
                    colored = False
    except Exception:                          # pragma: no cover - exotic terminals
        colored = False

    try:
        curses.curs_set(0)
        stdscr.nodelay(False)
        stdscr.keypad(True)
        while True:
            h, w = stdscr.getmaxyx()
            rs = visible()
            tree_h = max(1, (h - 4) if h > 26 else h - 3)
            cursor = max(0, min(cursor, len(rs) - 1))
            # keep the cursor on screen: scroll only when it leaves the window
            if cursor < offset:
                offset = cursor
            elif cursor >= offset + tree_h:
                offset = cursor - tree_h + 1
            offset = max(0, min(offset, max(0, len(rs) - tree_h)))

            stdscr.erase()
            _add(stdscr, 0, 0, status_text(rs)[:max(1, w - 1)], curses.A_REVERSE)

            # Every tree line is written across its full width. Relying on erase() alone leaves ghost
            # rows in some emulators when a fold shortens the list -- stale cells that never get
            # overwritten read as real instructions still being there.
            for i in range(tree_h):
                idx = offset + i
                r = rs[idx] if idx < len(rs) else None
                if r is None:
                    _add(stdscr, 1 + i, 0, " " * max(1, w - 1), curses.A_NORMAL)
                    continue
                text = format_row(r)[:max(1, w - 1)].ljust(w - 1)
                attr = curses.A_NORMAL
                if colored and r.severity:
                    attr |= {"E": curses.color_pair(1), "W": curses.color_pair(2),
                             "I": curses.color_pair(3)}[r.severity]
                if idx == cursor:
                    attr |= curses.A_REVERSE
                _add(stdscr, 1 + i, 0, text, attr)

            # detail pane when there is room for one
            base = 1 + tree_h + 1
            if h - base >= 4 and cursor < len(rs):
                node = graph.nodes[rs[cursor].path]
                lines = detail_lines(node, by_path.get(rs[cursor].path, []))
                _add(stdscr, base, 0, "-" * min(w - 1, 78), curses.A_DIM)
                shown = lines[:h - base - 2]
                for j in range(h - base - 2):        # clear the pane, then write what fits
                    text = (shown[j] if j < len(shown) else "").ljust(w - 1)
                    _add(stdscr, base + 1 + j, 0, text[:max(1, w - 1)], curses.A_NORMAL)

            footer = (HELP if show_help else "q quit   ? help   / filter" \
                      + (f"   [filter: {query}]" if query else ""))
            _add(stdscr, h - 1, 0, footer[:max(1, w - 1)], curses.A_DIM)
            stdscr.refresh()

            key = stdscr.getch()
            if key in (ord("q"), 27) and not show_help:
                break
            elif key in (ord("?"),):
                show_help = not show_help
            elif key in (curses.KEY_DOWN, ord("j")):
                cursor += 1
            elif key in (curses.KEY_UP, ord("k")):
                cursor -= 1
            elif key == curses.KEY_HOME or key == ord("g"):
                cursor = 0
            elif key == ord("G"):
                cursor = len(rs) - 1
            elif key in (curses.KEY_NPAGE,):
                cursor += tree_h
            elif key == curses.KEY_PPAGE:
                cursor -= tree_h
            elif key in (ord("\n"), ord(" "), ord("\t"), curses.KEY_RIGHT):
                if rs and rs[cursor].has_children:
                    p = rs[cursor].path
                    folded.discard(p) if p in folded else folded.add(p)
            elif key == curses.KEY_LEFT:
                if rs and rs[cursor].folded:
                    folded.discard(rs[cursor].path)
                else:
                    cursor -= 1                  # move to parent by walking up
            elif key == ord("/"):
                query = _prompt(stdscr, w, "filter: ") or query
            elif key in (ord("n"), curses.KEY_DC):
                query = ""
    finally:
        _safe_endwin()          # cleanup must never mask the real error

    counts = {f.sev for f in findings}
    return 1 if "E" in counts else (3 if "W" in counts else 0)


def _safe_endwin():
    """Restore the terminal without letting cleanup raise over a real failure."""
    import curses
    try:
        curses.endwin()
    except Exception:
        pass


def _add(scr, y: int, x: int, text: str, attr: int):
    """Write a string, never raising on the bottom-right cell curses dislikes."""
    try:
        scr.addstr(y, x, text, attr)
    except curses.error:
        pass


def _prompt(scr, width: int, label: str) -> str:
    """Read one line of input at the bottom of the screen (no readline dependency)."""
    import curses
    curses.echo()
    try:
        h, w = scr.getmaxyx()
        _add(scr, h - 1, 0, label[:max(1, w - 1)], curses.A_REVERSE)
        scr.refresh()
        raw = scr.getstr(h - 1, len(label), max(1, w - len(label) - 1))
        return raw.decode("utf-8", "replace").strip()
    finally:
        curses.noecho()


def detail_lines(node, findings: list) -> list[str]:
    """Inspector text for one command -- shared vocabulary with the browser panel."""
    fn = node.command.function
    cmd = node.command
    out = [f"algorithm     {fn.name or '<unnamed>'}",
           f"path          {node.ident.path}",
           f"depth         {node.depth}"]
    if fn.argument_types:
        out.append(f"arg types     {', '.join(fn.argument_types)}")
    out.append(f"inputs        {', '.join(fn.inputs) or '-'}")
    out.append(f"outputs       {', '.join(fn.outputs) or '-'}")
    if fn.constants:
        out.append(f"constants     {', '.join(fn.constants)}")
    if fn.to_be_defined:
        out.append(f"to define     {', '.join(fn.to_be_defined)}")
    if cmd.region_type or cmd.region_id:
        out.append(f"region        {cmd.region_type}:{cmd.region_id}")
    data = [v.name for v in cmd.data.data]
    if data:
        out.append(f"data          {', '.join(data)}")
    device = "+".join(x for x, on in (("cpu", fn.cpu_capable), ("gpu", fn.gpu_capable)) if on)
    out.append(f"device        {device or '-'}   exec_count={cmd.exec_count} simd_size={cmd.simd_size}")
    for f in findings:
        out.append(f"  [{f.sev}] {f.code}  {f.message}")
    return out
