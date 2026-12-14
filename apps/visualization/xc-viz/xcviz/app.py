"""
xcviz.app -- Tkinter GUI for the XC-Messages visualizer.

Layout (one window):

    [ toolbar: open system / open geometry / statistics-vs-iteration ]
    [ left panel: field list | component | view mode | color | stats  ]
    [ canvas: 3-D shaded surface  OR  2-D projection + histogram      ]
    [ iteration bar: < prev | slider | next > | play | speed          ]

Design notes:
  * The figure is rebuilt per redraw; mesh surface geometry (SI meters) is
    cached on the session so seeking iterations only recomputes colors.
  * Color range is locked across iterations by default -- differences between
    iterations stay visually honest; unlock for per-iteration auto-range.
  * All drawing goes through xcviz.render3d / render2d, which are plain
    matplotlib routines (testable headless with the Agg backend).
"""

from __future__ import annotations

import os
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import numpy as np

from .session import Session, SessionError, open_session
from .stats import METRICS, component_values, global_range, series_table, summarize
from .clip import AXES, ClipBox, ClipPlane, ClipSet
from . import charts, render2d, render3d, style, theme
from .gpu import GpuError, GpuView, HAVE_MODERNGL

try:
    from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
    import matplotlib.pyplot as plt
except Exception as exc:  # pragma: no cover - GUI dependency check
    raise SystemExit(f"matplotlib is required for the xc-viz GUI: {exc}")

CMAPS = ["viridis", "turbo", "plasma", "inferno", "coolwarm", "jet", "gray"]
PLAY_SPEEDS_MS = (500, 250, 100, 50)   # slider choices for the animation timer


class ViewerApp:
    """The main application window."""

    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("xc-viz -- XC-Messages visualizer")
        self.root.geometry("1280x800")

        style.apply()          # -30% on every chart font size, once at start

        self.session: Session | None = None
        self._gpu = None            # optional GpuView window
        self.iter_index: int = 0
        # camera state: persisted across redraws so rotation/zoom survive
        self._elev, self._azim = 30.0, -60.0
        self._zoom = 1.0
        self._mid_drag = None
        self._right_drag = None
        self._pan = np.zeros(3)
        self.playing: bool = False
        self._after_id: str | None = None

        # pack order matters: the bottom strip is claimed BEFORE the canvas so
        # it spans the full width, and the canvas (packed last, expand=True)
        # absorbs every leftover pixel -- no dead column at the right edge
        self._build_toolbar()
        self._build_iteration_bar()
        self._build_left_panel()
        self._build_canvas()

        # apply the startup scheme once: _toggle_dark owns theme application,
        # so reuse it instead of duplicating palette logic here
        if self.dark_mode.get():
            self._toggle_dark()

    # ------------------------------------------------------------------ #
    #  widget construction                                                #
    # ------------------------------------------------------------------ #

    def _build_toolbar(self):
        bar = ttk.Frame(self.root, padding=(6, 4))
        bar.pack(side=tk.TOP, fill=tk.X)
        ttk.Button(bar, text="Open system (*.xcs)...", command=self.open_system).pack(side=tk.LEFT, padx=2)
        ttk.Button(bar, text="Open geometry (*.xcg)...", command=self.open_geometry).pack(side=tk.LEFT, padx=2)
        ttk.Separator(bar, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=6)
        ttk.Button(bar, text="Statistics vs iteration...", command=self.open_series_window).pack(side=tk.LEFT, padx=2)
        ttk.Button(bar, text="System info...", command=self.open_system_info).pack(side=tk.LEFT, padx=2)
        ttk.Separator(bar, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=6)
        self.dark_mode = tk.BooleanVar(value=True)   # dark by default
        ttk.Checkbutton(bar, text="dark mode", variable=self.dark_mode,
                        command=self._toggle_dark).pack(side=tk.LEFT, padx=2)
        ttk.Button(bar, text="GPU view...", command=self.open_gpu_view).pack(side=tk.LEFT, padx=2)

    def _build_left_panel(self):
        panel = self.controls_frame = ttk.Frame(self.root, padding=(6, 2))
        panel.pack(side=tk.LEFT, fill=tk.Y)

        # -- field selection
        ttk.Label(panel, text="Field (*.xco)").pack(anchor=tk.W)
        self.field_list = tk.Listbox(panel, height=10, exportselection=False)
        self.field_list.pack(fill=tk.X, pady=(2, 6))
        self.field_list.bind("<<ListboxSelect>>", lambda e: self._on_field_selected())

        ttk.Label(panel, text="Component").pack(anchor=tk.W)
        self.component_box = ttk.Combobox(panel, state="readonly", values=["magnitude"])
        self.component_box.pack(fill=tk.X, pady=(2, 8))
        self.component_box.bind("<<ComboboxSelected>>", lambda e: self._redraw())

        # -- view options
        ttk.Label(panel, text="View").pack(anchor=tk.W)
        self.view_mode = tk.StringVar(value="3D")
        row = ttk.Frame(panel); row.pack(fill=tk.X, pady=(2, 8))
        ttk.Radiobutton(row, text="3-D surface", variable=self.view_mode,
                        value="3D", command=self._redraw).pack(side=tk.LEFT)
        ttk.Radiobutton(row, text="2-D", variable=self.view_mode,
                        value="2D", command=self._redraw).pack(side=tk.LEFT)

        self.cell_slice_on = tk.BooleanVar(value=False)
        self.cell_slice_check = ttk.Checkbutton(
            panel, text="show cells (Z slab)", variable=self.cell_slice_on,
            command=self._redraw)
        self.cell_slice_check.pack(anchor=tk.W, pady=(0, 8))

        self.region_color_on = tk.BooleanVar(value=False)
        self.region_color_check = ttk.Checkbutton(
            panel, text="color by region (index hash)",
            variable=self.region_color_on, command=self._redraw)
        self.region_color_check.pack(anchor=tk.W, pady=(0, 8))

        # -- region filter (spatial.proto element region ids / Zones)
        ttk.Label(panel, text="Region (element ids)").pack(anchor=tk.W)
        self.region_box = ttk.Combobox(panel, state="readonly", values=["All"])
        self.region_box.set("All")
        self.region_box.pack(fill=tk.X, pady=(2, 8))
        self.region_box.bind("<<ComboboxSelected>>", lambda e: self._redraw())

        ttk.Label(panel, text="Projection plane (2-D)").pack(anchor=tk.W)
        self.plane_box = ttk.Combobox(panel, state="readonly",
                                      values=list(render2d.PLANES))
        self.plane_box.set("XY")
        self.plane_box.pack(fill=tk.X, pady=(2, 8))
        self.plane_box.bind("<<ComboboxSelected>>", lambda e: self._redraw())

        ttk.Label(panel, text="Color map").pack(anchor=tk.W)
        self.cmap_box = ttk.Combobox(panel, state="readonly", values=CMAPS)
        self.cmap_box.set("jet")
        self.cmap_box.pack(fill=tk.X, pady=(2, 8))
        self.cmap_box.bind("<<ComboboxSelected>>", lambda e: self._redraw())

        self.lock_range = tk.BooleanVar(value=True)
        ttk.Checkbutton(panel, text="Lock color range across iterations",
                        variable=self.lock_range, command=self._redraw).pack(anchor=tk.W, pady=(0, 8))

        # -- clipping (crinkle cut: whole elements kept or dropped by centroid)
        ttk.Label(panel, text="Clipping (crinkle)").pack(anchor=tk.W)
        clip_row = ttk.Frame(panel); clip_row.pack(fill=tk.X, pady=(2, 0))
        self.clip_plane_on = tk.BooleanVar(value=False)
        ttk.Checkbutton(clip_row, text="plane", variable=self.clip_plane_on,
                        command=self._redraw).pack(side=tk.LEFT)
        self.clip_normal = ttk.Combobox(clip_row, state="readonly", width=4,
                                        values=list(AXES))
        self.clip_normal.set("+Z")
        self.clip_normal.pack(side=tk.LEFT, padx=(4, 0))
        self.clip_normal.bind("<<ComboboxSelected>>", lambda e: self._redraw())
        # label first: some Tcl/Tk builds fire the Scale command on a
        # programmatic .set(), and the handler reads this label
        self.clip_pos_label = ttk.Label(panel, text="plane offset: --")
        self.clip_pos_label.pack(anchor=tk.W)
        self.clip_pos = ttk.Scale(panel, from_=0.0, to=1.0, orient=tk.HORIZONTAL,
                                  command=lambda _e: self._on_clip_pos())
        self.clip_pos.set(0.5)
        self.clip_pos.pack(fill=tk.X, pady=(2, 0))

        self.clip_box_on = tk.BooleanVar(value=False)
        ttk.Checkbutton(panel, text="box", variable=self.clip_box_on,
                        command=self._redraw).pack(anchor=tk.W, pady=(4, 0))
        box_grid = ttk.Frame(panel); box_grid.pack(fill=tk.X, pady=(2, 0))
        self.box_vars: list[tk.StringVar] = []
        self.box_widgets: list[tk.Spinbox] = []
        for r, axis in enumerate("xyz"):
            ttk.Label(box_grid, text=axis).grid(row=r, column=0, sticky=tk.W)
            lo_var, hi_var = tk.StringVar(), tk.StringVar()
            self.box_vars += [lo_var, hi_var]
            # no -format: some Tcl/Tk builds reject "%g" spinbox specifiers;
            # display tidiness is handled in _on_box_change instead
            lo_box = tk.Spinbox(box_grid, from_=0.0, to=1.0, width=8,
                                textvariable=lo_var,
                                command=lambda v=lo_var: self._on_box_change(v))
            hi_box = tk.Spinbox(box_grid, from_=0.0, to=1.0, width=8,
                                textvariable=hi_var,
                                command=lambda v=hi_var: self._on_box_change(v))
            lo_box.grid(row=r, column=1)
            hi_box.grid(row=r, column=2)
            self.box_widgets += [lo_box, hi_box]
        ttk.Button(panel, text="reset box to bounds", command=self._reset_clip_box).pack(anchor=tk.W, pady=(2, 8))

        # -- render limits (triangle cap, screen-space depth culling)
        ttk.Label(panel, text="Render limits").pack(anchor=tk.W)
        cap_row = ttk.Frame(panel); cap_row.pack(fill=tk.X, pady=(2, 0))
        self.cap_on = tk.BooleanVar(value=True)
        ttk.Checkbutton(cap_row, text="cap triangles", variable=self.cap_on,
                        command=self._redraw).pack(side=tk.LEFT)
        self.cap_limit = tk.Spinbox(cap_row, from_=1000, to=5_000_000,
                                    increment=10_000, width=9)  # no -format: see box spinboxes
        self.cap_limit.delete(0, tk.END)
        self.cap_limit.insert(0, "100000")
        self.cap_limit.pack(side=tk.LEFT, padx=(4, 0))
        self.cap_limit.bind("<Return>", lambda e: self._redraw())
        self.cap_limit.bind("<FocusOut>", lambda e: self._redraw())
        self.tris_label = ttk.Label(panel, text="tris: --")
        self.tris_label.pack(anchor=tk.W, pady=(2, 8))

        # -- statistics readout for the current frame
        ttk.Label(panel, text="Statistics (current iteration)").pack(anchor=tk.W)
        self.stats_text = tk.Text(panel, width=30, height=14, state=tk.DISABLED,
                                  font=("TkFixedFont", 9))
        self.stats_text.pack(fill=tk.BOTH, expand=True, pady=(2, 0))

    def _build_canvas(self):
        frame = self.canvas_frame = ttk.Frame(self.root)
        frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.figure = plt.Figure(figsize=(7.5, 6.5), dpi=100)
        self.canvas = FigureCanvasTkAgg(self.figure, master=frame)
        cw = self.canvas.get_tk_widget()
        cw.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        # middle button (hold) rotates; wheel zooms; right button pans
        cw.bind("<ButtonPress-2>", self._on_mid_press)
        cw.bind("<B2-Motion>", self._on_mid_motion)
        cw.bind("<ButtonRelease-2>", self._on_mid_release)
        cw.bind("<ButtonPress-3>", self._on_right_press)
        cw.bind("<B3-Motion>", self._on_right_motion)
        cw.bind("<ButtonRelease-3>", self._on_right_release)
        self.canvas.mpl_connect("scroll_event", self._on_scroll)

        # themed view-control strip: the matplotlib toolbar's PNG icons were
        # unreadable in dark mode; text buttons carry their own colors
        bar = ttk.Frame(frame)
        bar.pack(side=tk.BOTTOM, fill=tk.X)
        ttk.Button(bar, text="reset view", width=10,
                   command=self._reset_view).pack(side=tk.LEFT, padx=2)
        ttk.Button(bar, text="save png", width=9,
                   command=self._save_png).pack(side=tk.LEFT, padx=2)
        ttk.Label(bar, text="wheel zoom · middle-drag rotate · right-drag pan",
                  padding=(8, 2)).pack(side=tk.LEFT)

    def _build_iteration_bar(self):
        """Bottom-middle strip: seek controls | helper/status | view tools.

        Consolidated here (was split across a bottom bar and a separate
        statusbar) so the side pane stays free for the scene.
        """
        bar = ttk.Frame(self.root, padding=(6, 4))
        bar.pack(side=tk.BOTTOM, fill=tk.X)

        # one flat row: seek controls | helper/status (expands) | view tools.
        # No nested frames: nesting starved the slider of width (truncation).
        self.prev_btn = ttk.Button(bar, text="<", width=3, command=self.prev_iteration)
        self.prev_btn.pack(side=tk.LEFT)
        self.iter_label = ttk.Label(bar, text="iteration: --", width=16)
        self.iter_label.pack(side=tk.LEFT, padx=(4, 2))
        self.iter_slider = ttk.Scale(bar, from_=0, to=1, orient=tk.HORIZONTAL,
                                     command=self._on_slider)
        self.iter_slider.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=2)
        self.next_btn = ttk.Button(bar, text=">", width=3, command=self.next_iteration)
        self.next_btn.pack(side=tk.LEFT)
        self.play_btn = ttk.Button(bar, text="Play", width=6, command=self.toggle_play)
        self.play_btn.pack(side=tk.LEFT, padx=4)
        ttk.Label(bar, text="speed").pack(side=tk.LEFT)
        self.speed_box = ttk.Combobox(bar, state="readonly", width=6,
                                      values=[f"{s} ms" for s in PLAY_SPEEDS_MS])
        self.speed_box.set("250 ms")
        self.speed_box.pack(side=tk.LEFT, padx=(2, 8))

        # right edge first: view tools (were nowhere in particular)
        self.controls_on = tk.BooleanVar(value=True)
        ttk.Checkbutton(bar, text="controls", variable=self.controls_on,
                        command=self._toggle_controls).pack(side=tk.RIGHT, padx=2)

        # center: the helper/status text (was a separate statusbar)
        self.status = tk.StringVar(
            value="Open a system (*.xcs) or geometry (*.xcg) file to begin.")
        ttk.Label(bar, textvariable=self.status, anchor=tk.W,
                  padding=(6, 2)).pack(side=tk.LEFT, fill=tk.X, expand=True)

    # ------------------------------------------------------------------ #
    #  opening files                                                      #
    # ------------------------------------------------------------------ #

    def open_system(self):
        path = filedialog.askopenfilename(
            title="Open system setup file",
            filetypes=[("XCOMPUTE system", "*.xcs"), ("All files", "*")])
        if path:
            self._load(system_path=path)

    def open_geometry(self):
        path = filedialog.askopenfilename(
            title="Open geometry file",
            filetypes=[("XCOMPUTE geometry", "*.xcg"), ("All files", "*")])
        if path:
            self._load(geometry_path=path)

    def _load(self, **kwargs):
        try:
            session = open_session(**kwargs)
        except (SessionError, OSError) as exc:
            messagebox.showerror("xc-viz", f"Could not open session:\n{exc}")
            return

        self.session = session
        self._init_clip_widgets()
        self.iter_index = 0
        self._stop_play()

        # populate the field list
        self.field_list.delete(0, tk.END)
        for name in session.field_names():
            self.field_list.insert(tk.END, name)
        if session.field_names():
            self.field_list.selection_set(0)
            self._on_field_selected()

        # region filter choices from the mesh's element ids
        mesh = session.mesh
        ids = set(int(i) for i in mesh.cell_ids) if mesh.n_cells else set()
        if mesh.face_ids is not None and len(mesh.face_ids):
            ids |= set(int(i) for i in mesh.face_ids)
        self.region_box.configure(values=["All"] + sorted(ids))
        self.region_box.set("All")

        n = len(session.iterations)
        self.iter_slider.configure(from_=0, to=max(n - 1, 1), state=tk.NORMAL if n else tk.DISABLED)
        self.iter_slider.set(0)
        self._update_iter_label()

        info = (f"{os.path.basename(session.source_path)} | mode={session.mode} | "
                f"mesh '{mesh.name}': {mesh.n_nodes} nodes, {mesh.n_cells} cells, "
                f"{mesh.n_faces_explicit} faces | length units: {mesh.length_units_source} | "
                f"iterations: {n}")
        self.status.set(info)
        for note in session.notes:
            if note.level == "warn":
                self.status.set(self.status.get() + f"  |  warn: {note.text}")
        self._redraw()

    # ------------------------------------------------------------------ #
    #  selection state                                                    #
    # ------------------------------------------------------------------ #

    def _selected_field(self) -> str | None:
        sel = self.field_list.curselection()
        if not sel or self.session is None:
            return None
        return self.field_list.get(sel[0])

    def _selected_component(self):
        """Component selection as int index, or the string 'magnitude'."""
        text = self.component_box.get()
        return "magnitude" if text == "magnitude" else int(text)

    def _current_iteration(self) -> int | None:
        if self.session is None or not self.session.iterations:
            return None
        return self.session.iterations[min(self.iter_index, len(self.session.iterations) - 1)]

    def _on_field_selected(self):
        name = self._selected_field()
        if name is None or self.session is None:
            return
        s = self.session.series[name]
        frame = next(iter(s.frames.values()), None)
        n_comp = frame.components if frame else s.components
        choices = (["magnitude"] if n_comp > 1 else []) + [str(i) for i in range(n_comp)]
        self.component_box.configure(values=choices)
        self.component_box.set(choices[0])
        self._redraw()

    # ------------------------------------------------------------------ #
    #  iteration seeking                                                  #
    # ------------------------------------------------------------------ #

    def prev_iteration(self):
        if self.session and self.iter_index > 0:
            self.iter_index -= 1
            self.iter_slider.set(self.iter_index)
            self._update_iter_label()
            self._redraw()

    def next_iteration(self):
        if self.session and self.iter_index < len(self.session.iterations) - 1:
            self.iter_index += 1
            self.iter_slider.set(self.iter_index)
            self._update_iter_label()
            self._redraw()

    def _on_slider(self, _pos):
        if self.session is None:
            return
        idx = int(round(float(self.iter_slider.get())))
        idx = max(0, min(idx, len(self.session.iterations) - 1))
        if idx != self.iter_index:
            self.iter_index = idx
            self._update_iter_label()
            self._redraw()

    def _update_iter_label(self):
        it = self._current_iteration()
        self.iter_label.config(text=f"iteration: {it}" if it is not None else "iteration: --")

    def toggle_play(self):
        if self.playing:
            self._stop_play()
        elif self.session and len(self.session.iterations) > 1:
            self.playing = True
            self.play_btn.config(text="Pause")
            self._play_tick()

    def _play_tick(self):
        if not self.playing:
            return
        n = len(self.session.iterations)
        self.iter_index = (self.iter_index + 1) % n     # loop the series
        self.iter_slider.set(self.iter_index)
        self._update_iter_label()
        self._redraw()
        speed = PLAY_SPEEDS_MS[int(self.speed_box.current())]
        self._after_id = self.root.after(speed, self._play_tick)

    def _stop_play(self):
        self.playing = False
        self.play_btn.config(text="Play")
        if self._after_id is not None:
            self.root.after_cancel(self._after_id)
            self._after_id = None

    # ------------------------------------------------------------------ #
    #  data for the current view                                          #
    # ------------------------------------------------------------------ #

    def _current_values(self):
        """Nodal values (1-D, field units) for the current selection."""
        name = self._selected_field()
        it = self._current_iteration()
        if name is None or it is None:
            return None
        frame = self.session.frame(name, it)
        if frame is None:
            return None
        try:
            return component_values(frame, self._selected_component())
        except ValueError:
            return None

    def _current_range(self, values) -> tuple[float, float]:
        """Color range: locked across iterations, or auto for this frame."""
        name = self._selected_field()
        if name is None:
            return 0.0, 1.0
        if self.lock_range.get():
            return global_range(self.session, name, self._selected_component())
        v = np.asarray(values, dtype=np.float64)
        v = v[np.isfinite(v)]
        if v.size == 0:
            return 0.0, 1.0
        lo, hi = float(v.min()), float(v.max())
        if lo == hi:
            lo, hi = lo - 0.5, hi + 0.5
        return lo, hi

    # ------------------------------------------------------------------ #
    #  drawing                                                            #
    # ------------------------------------------------------------------ #

    # ------------------------------------------------------------------ #
    #  clipping and render limits                                         #
    # ------------------------------------------------------------------ #

    def _init_clip_widgets(self):
        """Seed the clip-box spinboxes from the mesh bounds (SI meters)."""
        if self.session is None or self.session.mesh is None:
            return
        lo, hi = self.session.mesh.bounds_si               # [m]
        span = np.maximum(hi - lo, 1e-12)
        for r in range(3):
            inc = float(span[r]) / 100.0                   # [m] per increment
            self.box_vars[2 * r].set(f"{lo[r]:.6g}")
            self.box_vars[2 * r + 1].set(f"{hi[r]:.6g}")
            for widget in self.box_widgets[2 * r:2 * r + 2]:
                widget.configure(from_=lo[r], to=hi[r], increment=inc)
        self.clip_pos.set(0.5)
        self._on_clip_pos()

    def _on_box_change(self, var):
        """Spinbox increment handler: keep the display tidy on any Tcl/Tk."""
        try:
            var.set(f"{float(var.get()):.4g}")
        except ValueError:
            pass
        self._redraw()

    def _reset_clip_box(self):
        self._init_clip_widgets()
        self._redraw()

    def _active_clip(self):
        """The ClipSet for the current GUI state, or None when unclipped."""
        if self.session is None or self.session.mesh is None:
            return None
        lo, hi = self.session.mesh.bounds_si               # [m]
        clips = []
        if self.clip_plane_on.get():
            axis, sign = AXES[self.clip_normal.get()]
            origin = np.zeros(3)
            origin[axis] = lo[axis] + float(self.clip_pos.get()) * (hi[axis] - lo[axis])
            normal = np.zeros(3)
            normal[axis] = sign
            clips.append(ClipPlane(origin, normal))
        if self.clip_box_on.get():
            try:
                vals = [float(v.get()) for v in self.box_vars]
                clips.append(ClipBox(vals[0::2], vals[1::2]))
            except ValueError:
                pass  # malformed box entry: ignore this clip rather than crash
        return ClipSet(clips) if clips else None

    def _on_clip_pos(self, _event=None):
        self._update_clip_pos_label()
        self._redraw()

    def _update_clip_pos_label(self):
        if self.session is None or self.session.mesh is None:
            self.clip_pos_label.config(text="plane offset: --")
            return
        lo, hi = self.session.mesh.bounds_si               # [m]
        axis, _sign = AXES[self.clip_normal.get()]
        o = lo[axis] + float(self.clip_pos.get()) * (hi[axis] - lo[axis])   # [m]
        self.clip_pos_label.config(
            text=f"plane offset: {'xyz'[axis]} = {o:.4g} m")

    def _cap_limit_value(self) -> int:
        try:
            return max(1, int(float(self.cap_limit.get())))
        except ValueError:
            return 100_000

    def _display_surface(self):
        """Clipped + capped display surface for the current view mode.

        Returns (surface, culled_by_cap, clip_active). The cap ranks triangle
        centroids by screen-space depth (toward-viewer direction) and drops
        the deepest until the count fits the configured limit.
        """
        if self.session is None or self.session.mesh is None:
            return None, 0, False
        # NOTE: the cell slab is NOT substituted for the skin here; _redraw
        # composes slab-over-skin so cells AND remaining clipped faces show
        # together (the old substitution hid one or the other).
        clip = self._active_clip()
        region = None if self.region_box.get() == "All" else int(self.region_box.get())
        surf, ids = render3d.mesh_surface(self.session.mesh, clip=clip,
                                          region_id=region, with_ids=True)
        culled = 0
        if surf is not None and len(surf.tris) and self.cap_on.get():
            toward = (render3d.viewer_direction(30.0, -60.0)
                      if self.view_mode.get() == "3D"
                      else render2d.VIEWER_DIRS[self.plane_box.get()])
            surf, culled = render3d.cap_triangles(surf, self._cap_limit_value(), toward)
        return surf, culled, bool(clip and clip.active), ids

    def _chart_title(self, suffix: str = "") -> str:
        """Object + data label: mesh name · field [units] · iteration."""
        parts = []
        if self.session is not None and self.session.mesh is not None:
            parts.append(self.session.mesh.name)
        name = self._selected_field()
        if name:
            units = self._units_label()
            parts.append(f"{name} [{units}]" if units else name)
        else:
            parts.append("geometry only")
        it = self._current_iteration()
        if it is not None:
            parts.append(f"iteration {it}")
        title = " · ".join(parts)
        return f"{title} — {suffix}" if suffix else title

    # ------------------------------------------------------------------ #
    #  drawing                                                            #
    # ------------------------------------------------------------------ #

    def _redraw(self):
        if not hasattr(self, "figure"):
            return   # some Tcl/Tk builds fire widget commands mid-construction
        self._sync_mode_widgets()
        self.figure.clear()
        if self.session is None:
            self.canvas.draw_idle()
            return

        values = self._current_values()
        cmap_name = self.cmap_box.get()
        surf, culled, clipped, ids = self._display_surface()
        n_tris = len(surf.tris) if surf is not None else 0

        if self.view_mode.get() == "3D":
            ax = self.figure.add_subplot(111, projection="3d")
            if self.dark_mode.get():
                theme.style_axes3d(ax, True)
            vmin, vmax = self._current_range(values) if values is not None else (0.0, 1.0)
            if surf is not None and n_tris:
                colors = (render3d.index_color(ids)
                          if self.region_color_on.get() and ids is not None
                          else None)
                sm = render3d.draw_scene(ax, self.session.mesh, surf,
                                         values, cmap_name, vmin, vmax,
                                         edges=False, colors=colors)
                ax.set_title(self._chart_title(
                    suffix="region index hash" if colors is not None else ""))
                if values is not None and colors is None:
                    render3d.annotate_extrema(ax, surf, values, self._units_label())
                    self._add_colorbar(sm, ax)
                if self.cell_slice_on.get():
                    # compose: whole-TET4 band at mid-height over the skin,
                    # edges on -- cells AND remaining clipped faces together
                    lo, hi = self.session.mesh.bounds_si       # [m]
                    z_mid = 0.5 * (lo[2] + hi[2])
                    slab, _n = render3d.cell_slab_surface(
                        self.session.mesh, axis=2,
                        lo=z_mid - 0.003, hi=z_mid + 0.003)
                    if slab is not None and len(slab.tris):
                        sv = values if values is not None else np.zeros(len(slab.tris))
                        fc = render3d.face_colors(
                            slab, sv, plt.get_cmap(cmap_name), vmin, vmax)
                        ax.add_collection3d(Poly3DCollection(
                            slab.verts[slab.tris], facecolors=fc,
                            edgecolors="k", linewidths=0.15))
            elif surf is None:
                # node-cloud topology (dimensionality-0 Elements): points only
                pts_vals = values if values is not None else np.zeros(self.session.mesh.n_nodes)
                pc = render3d.draw_points(ax, self.session.mesh, pts_vals,
                                          cmap_name, vmin, vmax)
                ax.set_title(self._chart_title())
                if values is not None:
                    self.figure.colorbar(pc, ax=ax, shrink=0.6,
                                         pad=0.02).set_label(self._units_label() or "value")
            else:
                ax.text2D(0.5, 0.5, "no geometry to display (all clipped away?)",
                          ha="center", va="center", transform=ax.transAxes)
        else:
            grid = self.figure.add_gridspec(1, 2, width_ratios=(3, 2))
            ax_proj = self.figure.add_subplot(grid[0, 0])
            ax_hist = self.figure.add_subplot(grid[0, 1])
            plane = self.plane_box.get()
            if values is not None and surf is not None and n_tris:
                vmin, vmax = self._current_range(values)
                tcf = render2d.projection(ax_proj, surf, values,
                                          cmap_name, vmin, vmax, plane=plane)
                ax_proj.set_title(self._chart_title())
                render2d.annotate_extrema_2d(ax_proj, surf, values,
                                             self._units_label(), plane)
                self.figure.colorbar(tcf, ax=ax_proj, shrink=0.85,
                                     label=self._units_label())
            else:
                ax_proj.text(0.5, 0.5, "no field data for this iteration",
                             ha="center", va="center", transform=ax_proj.transAxes)
            if values is not None:
                render2d.histogram(ax_hist, values, self._units_label())
                ax_hist.set_title(self._chart_title("distribution"))
            else:
                ax_hist.text(0.5, 0.5, "-- no data --", ha="center", va="center",
                             transform=ax_hist.transAxes)

        if self.view_mode.get() == "3D":
            # persisted camera + zoom-aware limits (grid/ticks follow)
            ax.view_init(self._elev, self._azim)
            self._apply_view(ax)

        self._update_tris_label(n_tris, culled, clipped)
        self.figure.tight_layout()
        self.canvas.draw_idle()
        self._update_stats_text(values)

    def _update_tris_label(self, n_tris: int, culled: int, clipped: bool):
        text = f"tris {n_tris:,}"
        if culled:
            text += f", culled {culled:,} by cap"
        if clipped:
            text += " · clip active"
        self.tris_label.config(text=text)

    def _units_label(self) -> str:
        name = self._selected_field()
        if name and self.session and name in self.session.series:
            return self.session.series[name].units
        return ""

    def _add_colorbar(self, sm, ax):
        cbar = self.figure.colorbar(sm, ax=ax, shrink=0.6, pad=0.02)
        cbar.set_label(self._units_label() or "value")   # font follows style.apply()

    def _update_stats_text(self, values):
        self.stats_text.configure(state=tk.NORMAL)
        self.stats_text.delete("1.0", tk.END)
        name = self._selected_field()
        it = self._current_iteration()
        if name is None or values is None:
            self.stats_text.insert(tk.END, "no data selected")
        else:
            st = summarize(values)
            lines = [f"field : {name}",
                     f"units : {self._units_label() or '(dimensionless)'}",
                     f"iter  : {it}",
                     f"comp  : {self.component_box.get()}",
                     f"n     : {st['n']}", ""]
            lines += [f"{m:>6} : {st[m]:.6g}" for m in METRICS]
            self.stats_text.insert(tk.END, "\n".join(lines))
        self.stats_text.configure(state=tk.DISABLED)

    # ------------------------------------------------------------------ #
    #  camera: wheel zoom, middle-drag rotate, reset                      #
    # ------------------------------------------------------------------ #

    def _on_scroll(self, event):
        """Wheel zooms; limits rescale so grid/ticks track the camera."""
        if self.view_mode.get() != "3D":
            return
        factor = 1.15 if getattr(event, "button", None) == "up" else 1.0 / 1.15
        self._zoom = max(0.25, min(self._zoom * factor, 16.0))
        self._redraw()

    def _on_mid_press(self, event):
        self._mid_drag = (event.x_root, event.y_root)

    def _on_mid_motion(self, event):
        if self._mid_drag is None or self.view_mode.get() != "3D":
            return
        dx = event.x_root - self._mid_drag[0]
        dy = event.y_root - self._mid_drag[1]
        self._mid_drag = (event.x_root, event.y_root)
        self._azim -= dx * 0.4
        self._elev = max(-89.0, min(89.0, self._elev + dy * 0.4))
        self._redraw()

    def _on_mid_release(self, event):
        self._mid_drag = None

    def _on_right_press(self, event):
        self._right_drag = (event.x_root, event.y_root)

    def _on_right_motion(self, event):
        """Right-drag pans: shift the view center in camera right/up axes."""
        if self._right_drag is None or self.view_mode.get() != "3D":
            return
        dx = event.x_root - self._right_drag[0]
        dy = event.y_root - self._right_drag[1]
        self._right_drag = (event.x_root, event.y_root)
        lo, hi = self.session.mesh.bounds_si               # [m]
        half = float(np.max(hi - lo)) / 2.0 / max(self._zoom, 1e-6)
        h_px = max(self.canvas.get_tk_widget().winfo_height(), 1)
        scale = 2.0 * half / h_px                          # [m per pixel]
        a, e = np.radians(self._azim), np.radians(self._elev)
        eye = np.array([np.cos(e) * np.cos(a), np.cos(e) * np.sin(a),
                        np.sin(e)])
        right = np.cross(eye, [0.0, 0.0, 1.0])
        right /= np.linalg.norm(right)
        up = np.cross(right, eye)
        self._pan += (-dx * scale) * right + (dy * scale) * up
        self._redraw()

    def _on_right_release(self, event):
        self._right_drag = None

    def _save_png(self):
        from tkinter import filedialog
        path = filedialog.asksaveasfilename(
            defaultextension=".png", initialfile="xc-viz-view.png",
            filetypes=[("PNG", "*.png")])
        if path:
            self.figure.savefig(path, dpi=150)

    def _reset_view(self):
        self._zoom, self._elev, self._azim = 1.0, 30.0, -60.0
        self._pan = np.zeros(3)
        self._redraw()

    def _apply_view(self, ax):
        """Zoom/pan-aware axis limits: grid and tick scale follow the camera."""
        lo, hi = self.session.mesh.bounds_si               # [m]
        center = 0.5 * (lo + hi) + self._pan
        half = float(np.max(hi - lo)) / 2.0 / max(self._zoom, 1e-6) or 1.0
        ax.set_xlim(center[0] - half, center[0] + half)
        ax.set_ylim(center[1] - half, center[1] + half)
        ax.set_zlim(center[2] - half, center[2] + half)
        ax.set_box_aspect((1, 1, 1))

    def _toggle_controls(self):
        """Show/hide the side control pane so the scene can claim its width."""
        if self.controls_on.get():
            self.controls_frame.pack(side=tk.LEFT, fill=tk.Y, before=self.canvas_frame)
        else:
            self.controls_frame.pack_forget()
        self._redraw()

    def _sync_mode_widgets(self):
        """Disable widgets that are meaningless in the current view mode."""
        two_d = self.view_mode.get() == "2D"
        self.plane_box.configure(state=tk.DISABLED if not two_d else "readonly")
        state_3d = "disabled" if two_d else "normal"
        self.cell_slice_check.configure(state=state_3d)
        self.region_color_check.configure(state=state_3d)

    # ------------------------------------------------------------------ #
    #  dark mode + GPU backend                                            #
    # ------------------------------------------------------------------ #

    def _toggle_dark(self):
        dark = self.dark_mode.get()
        theme.apply_tk(self.root, dark)
        theme.mpl_dark(dark)
        pal = theme.palette(dark)
        self.figure.set_facecolor(pal["scene"])
        self.canvas.get_tk_widget().configure(bg=pal["scene"])
        if self._gpu is not None:
            self._gpu.clear = (theme.DARK_CLEAR if dark
                               else (1.0, 1.0, 1.0, 1.0))
        self._redraw()

    def open_gpu_view(self):
        """Open the optional moderngl window over the current display surface."""
        if not HAVE_MODERNGL:
            messagebox.showinfo(
                "xc-viz", "moderngl is not installed; the GPU view needs it:\n"
                          "pip install moderngl")
            return
        surf, _culled, _clipped, ids = self._display_surface()
        values = self._current_values()
        if surf is None or len(surf.tris) == 0:
            messagebox.showinfo("xc-viz", "No display surface to hand to the GPU.")
            return
        vmin, vmax = self._current_range(values) if values is not None else (0.0, 1.0)
        colors = render3d.face_colors(surf, values if values is not None
                                      else np.zeros(len(surf.tris)),
                                      plt.get_cmap(self.cmap_box.get()), vmin, vmax)
        p = surf.verts[surf.tris]                              # (M, 3, 3) [m]
        nrm = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
        lengths = np.linalg.norm(nrm, axis=1)
        nrm[lengths > 0] /= lengths[lengths > 0][:, None]     # zero stays zero
        centroids = p.mean(axis=1)                             # [m]
        regions = ids if ids is not None else np.full(len(surf.tris), -1.0)
        try:
            self._gpu = GpuView(surf, colors, nrm, centroids, regions,
                                title="xc-viz GPU",
                                dark=self.dark_mode.get())
        except GpuError as exc:
            messagebox.showerror("xc-viz", str(exc))
            return
        clip = self._active_clip()
        if clip and clip.clips:
            c0 = clip.clips[0]
            if hasattr(c0, "normal"):
                self._gpu.set_clip(c0.origin, c0.normal, True)
        region = self.region_box.get()
        if region != "All":
            self._gpu.set_region(int(region), True)
        self._gpu_tick(0.0)

    def _gpu_tick(self, t_ms):
        """Drive the GPU window from Tk's event loop (no second mainloop)."""
        if self._gpu is None:
            return
        import time as _time
        try:
            alive = self._gpu.poll_input()
            if alive:
                self._gpu.render_frame(_time.time())
        except Exception:
            self._gpu = None
            return
        if alive:
            self.root.after(16, self._gpu_tick)
        else:
            self._gpu = None

    # ------------------------------------------------------------------ #
    #  system info window                                                 #
    # ------------------------------------------------------------------ #

    def open_system_info(self):
        """Show parsed Messages::System metadata (same code as the docs shot)."""
        win = tk.Toplevel(self.root)
        win.title("System info -- Messages::System")
        summary = self.session.system_summary() if self.session else None
        fig = plt.Figure(figsize=(7, 6), dpi=100)
        canvas = FigureCanvasTkAgg(fig, master=win)
        canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)
        charts.draw_system_info(fig.add_subplot(111), summary)
        fig.tight_layout()
        canvas.draw()
        if self.dark_mode.get():
            theme.apply_tk(win, True)   # late windows inherit the scheme

    # ------------------------------------------------------------------ #
    #  statistics-vs-iteration window                                     #
    # ------------------------------------------------------------------ #

    def open_series_window(self):
        name = self._selected_field()
        if self.session is None or name is None:
            messagebox.showinfo("xc-viz", "Open a session with field data first.")
            return
        table = series_table(self.session, name, self._selected_component())
        if not table["iterations"]:
            messagebox.showinfo("xc-viz", f"Field '{name}' has no iteration frames.")
            return

        win = tk.Toplevel(self.root)
        win.title(f"Statistics vs iteration -- {name}")
        fig = plt.Figure(figsize=(8, 5), dpi=100)
        canvas = FigureCanvasTkAgg(fig, master=win)
        canvas.get_tk_widget().pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        canvas.draw()

        ax = fig.add_subplot(111)
        ylabel = self._units_label()
        charts.draw_series_chart(ax, table,
                                 title=f"{name}  (component: {self.component_box.get()})",
                                 ylabel=f"statistic [{ylabel}]" if ylabel else "statistic")
        fig.tight_layout()

        # numeric table alongside the chart
        txt = tk.Text(win, width=52, height=12, font=("TkFixedFont", 9))
        txt.pack(side=tk.RIGHT, fill=tk.Y)
        header = "iter  " + "  ".join(f"{m:>9}" for m in METRICS)
        txt.insert(tk.END, header + "\n" + "-" * len(header) + "\n")
        for i, it in enumerate(iters):
            row = f"{it:<5}" + "  ".join(f"{table['metrics'][m][i]:9.3g}" for m in METRICS)
            txt.insert(tk.END, row + "\n")
        txt.configure(state=tk.DISABLED)
        if self.dark_mode.get():
            theme.apply_tk(win, True)   # late windows inherit the scheme


def run(argv=None):
    """Launch the GUI; optionally open a file given on the command line."""
    import argparse

    parser = argparse.ArgumentParser(description="xc-viz: 2D/3D visualizer for XC-Messages files.")
    parser.add_argument("--system", help="open this *.xcs system setup file")
    parser.add_argument("--geometry", help="open this *.xcg geometry file")
    args = parser.parse_args(argv)

    root = tk.Tk()
    app = ViewerApp(root)
    if args.system:
        app._load(system_path=args.system)
    elif args.geometry:
        app._load(geometry_path=args.geometry)
    root.mainloop()
