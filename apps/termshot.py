#!/usr/bin/env python3
"""termshot -- terminal screenshot studio for the AHI app deck.

Faithful captures of an app's own console output: the command runs under a
pseudo-terminal, pyte emulates the screen (SGR colors, bold, box drawing),
and PIL lays the buffer out as a dark-panel PNG in the deck's palette. The
pixels are the app's bytes placed by a terminal -- never a re-implementation.

Each app's make_screenshots.py drives it (apps/ sits on sys.path):

    import termshot
    shot = termshot.capture(["python3", "xc-meshqa.py", "check", mesh])
    termshot.render(shot, "screenshots/00_hero_check.png", title="xc-meshqa")

Curses apps pass an exact rows/cols and a key script; CLI shots let the
screen scroll and render trims the trailing blank lines.
"""
from __future__ import annotations

import os
import pty
import select
import shlex
import time
from pathlib import Path

import pyte
from PIL import Image, ImageDraw, ImageFont

# deck palette (mirrors index.html :root) -----------------------------------
BG_BODY = "#0d1119"     # console surface
BG_PANEL = "#12161f"    # card surface
LINE = "#232b3a"        # hairline border
FG_DEFAULT = "#e8edf5"  # primary text
FG_MUTED = "#8b96a9"    # chrome / title text
ACCENT = "#4da3ff"      # prompt accent
DOTS = ("#ff5f56", "#ffbd2e", "#27c93f")  # window traffic lights

# ANSI names pyte emits for the 16 basic colors, brightened where bold ------
_ANSI = {
    "black": "#4a5568", "red": "#ff6b6b", "green": "#3ddc97",
    "yellow": "#ffb454", "blue": "#4da3ff", "magenta": "#c792ea",
    "cyan": "#5ccfe6", "white": "#e8edf5",
}
_BRIGHT = {
    "brblack": "#6b7688", "brred": "#ff8787", "brgreen": "#5eead4",
    "bryellow": "#ffd1a3", "brblue": "#79b8ff", "brmagenta": "#d7b8f5",
    "brcyan": "#9bebff", "brwhite": "#ffffff",
}

_FONTS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/truetype/ubuntu/UbuntuMono-R.ttf",
)
_FONT_BOLD = {
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf":
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
}


class Shot:
    """One captured terminal screen: the pyte buffer plus its geometry."""

    def __init__(self, screen: pyte.Screen):
        self.screen = screen
        self.cols, self.rows = screen.columns, screen.lines

    def lines(self, trim: bool = True) -> list[list]:
        """Row cell-lists; trim drops trailing blank rows (CLI transcripts)."""
        buf = self.screen.buffer
        rows = [[buf[y][x] for x in range(self.cols)] for y in range(self.rows)]
        if trim:
            last = 0
            for i, row in enumerate(rows):
                if any(c.data != " " for c in row):
                    last = i
            rows = rows[:last + 2]          # one blank line of breathing room
        return rows


def capture(command, cwd=None, cols=104, rows=36, env=None,
            keys=(), settle=0.9, timeout=120) -> Shot:
    """Run *command* under a pty; emulate its screen with pyte.

    command   : argv list or shell string (shlex-split)
    cwd       : working directory of the child (the app's own directory)
    keys      : ((bytes, pause_seconds), ...) sent after *settle*, for TUIs
    settle    : seconds to let a plain run finish before reading stops
    """
    argv = shlex.split(command) if isinstance(command, str) else list(command)
    pid, fd = pty.fork()
    if pid == 0:                                   # child: the app's terminal
        os.chdir(cwd or os.getcwd())
        child_env = dict(os.environ)
        child_env.update({"TERM": "xterm-256color",
                          "LINES": str(rows), "COLUMNS": str(cols)})
        if env:
            child_env.update(env)
        os.execvpe(argv[0], argv, child_env)
    screen = pyte.Screen(cols, rows)
    stream = pyte.Stream(screen)

    def pump(seconds: float) -> None:
        deadline = time.time() + seconds
        while time.time() < deadline:
            ready, _, _ = select.select([fd], [], [], 0.15)
            if not ready:
                continue
            try:
                chunk = os.read(fd, 65536)
            except OSError:
                return
            if not chunk:
                return
            stream.feed(chunk.decode("utf-8", "replace"))

    pump(settle)
    for payload, pause in keys:                    # TUI navigation script
        try:
            os.write(fd, payload)
        except OSError:
            break
        pump(pause)
    pump(0.4)                                      # drain the last redraws
    try:
        os.close(fd)
    except OSError:
        pass
    try:
        _, status = os.waitpid(pid, 0)
    except ChildProcessError:
        status = 0
    return Shot(screen)


def _color(value: str, fallback: str) -> str:
    """pyte color token -> hex; names map to the deck's ANSI palette."""
    if value == "default":
        return fallback
    if len(value) == 6:
        return "#" + value
    return _ANSI.get(value, _BRIGHT.get(value, fallback))


def render(shot: Shot, path, title=None, command=None, trim=True,
           scale=2, pad=16) -> Path:
    """Draw *shot* as a dark terminal panel PNG; returns the written path."""
    size = 13 * scale
    regular = _load_font(_pick(_FONTS), size)
    bold = _load_font(_bold_of(regular.path) or regular.path, size)
    cw = max(1, int(round(regular.getlength("M"))))
    ascent, descent = regular.getmetrics()
    ch = ascent + descent + 2 * scale

    rows = shot.lines(trim=trim)
    bar_h = 9 * scale                       # title bar height
    width = pad * 2 + cw * shot.cols
    height = pad * 2 + bar_h + ch * len(rows)

    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    _rounded(draw, 0, 0, width, height, 7 * scale, BG_PANEL, LINE)
    # title bar: traffic lights + app name
    draw.rounded_rectangle((1, 1, width - 2, bar_h + pad), radius=7 * scale,
                           fill=BG_PANEL)
    for i, dot in enumerate(DOTS):
        cx = pad - 4 * scale + i * 6 * scale
        cy = (bar_h + pad) // 2
        r = 2.4 * scale
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=dot)
    if title:
        draw.text((pad + 20 * scale, (bar_h + pad) // 2), title,
                  font=regular, fill=FG_MUTED, anchor="lm")
    # console surface
    top = bar_h + pad
    _rounded(draw, pad - 6 * scale, top, width - pad + 6 * scale,
             height - pad + 6 * scale, 5 * scale, BG_BODY, BG_BODY)

    y = top + 4 * scale
    if command:                              # echo the line that produced it
        draw.text((pad, y), "$ " + command, font=bold, fill=ACCENT)
        y += ch
    for row in rows:                          # same-color runs keep it cheap
        run_fg = run_bg = None
        run_start = 0
        for i, cell in enumerate(row):
            fg = _color(cell.fg, FG_DEFAULT)
            bg = _color(cell.bg, BG_BODY)
            if (fg, bg) != (run_fg, run_bg):
                if run_fg is not None:
                    _cell_run(draw, row[run_start:i], pad + run_start * cw,
                              y, cw, ch, run_fg, run_bg, regular, bold)
                run_fg, run_bg, run_start = fg, bg, i
        if run_fg is not None:
            _cell_run(draw, row[run_start:], pad + run_start * cw,
                      y, cw, ch, run_fg, run_bg, regular, bold)
        y += ch

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)
    return path


def _cell_run(draw, cells, x, y, cw, ch, fg, bg, regular, bold):
    """One same-color run of cells: background slab then glyphs."""
    if bg != BG_BODY:
        draw.rectangle((x, y, x + cw * len(cells), y + ch), fill=bg)
    for i, cell in enumerate(cells):
        if cell.data == " ":
            continue
        font = bold if cell.bold else regular
        asc, desc = font.getmetrics()
        draw.text((x + i * cw, y + (ch - asc - desc) // 2),
                  cell.data, font=font, fill=fg)


def _pick(candidates) -> str:
    for path in candidates:
        if Path(path).is_file():
            return path
    return ""


def _bold_of(regular_path: str):
    return _FONT_BOLD.get(regular_path)


def _load_font(path, size):
    try:
        return ImageFont.truetype(path, size) if path else ImageFont.load_default()
    except OSError:
        return ImageFont.load_default()


def _rounded(draw, x0, y0, x1, y1, radius, fill, outline):
    draw.rounded_rectangle((x0, y0, x1, y1), radius=radius, fill=fill,
                           outline=outline, width=1)
