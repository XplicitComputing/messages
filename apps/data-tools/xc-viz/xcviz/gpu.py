"""
xcviz.gpu -- optional OpenGL backend (moderngl) for interactive 3-D viewing.

The matplotlib path is a CPU painter's-algorithm inspector; this module is the
interactive escape hatch: one window, GPU-rasterized triangles/points at
frame rate, with xcompute-client's style bitfield and raster shaders driving
the look (see gpu_shaders.py). Clip and region predicates run on the GPU with
whole-element (crinkle) semantics via per-cell centroid/region attributes.

moderngl is an OPTIONAL dependency: importing this module without it succeeds,
and constructing GpuView raises a clear error instead. The GUI treats the GPU
view as a bonus window driven from Tk's event loop (no second mainloop).
"""

from __future__ import annotations

import numpy as np

try:
    import moderngl
    HAVE_MODERNGL = True
except ImportError:          # pragma: no cover - environment dependent
    moderngl = None
    HAVE_MODERNGL = False

from . import style_bits as sb
from .gpu_shaders import FRAGMENT_SRC, VERTEX_SRC


class GpuError(RuntimeError):
    """The GPU view cannot be started in this environment."""


# --------------------------------------------------------------------------- #
#  camera                                                                      #
# --------------------------------------------------------------------------- #

def _look_at(eye: np.ndarray, center: np.ndarray, up: np.ndarray) -> np.ndarray:
    f = center - eye
    f /= np.linalg.norm(f)
    s = np.cross(f, up)
    s /= np.linalg.norm(s)
    u = np.cross(s, f)
    m = np.eye(4)
    m[0, :3], m[1, :3], m[2, :3] = s, u, -f
    m[:3, 3] = -m[:3, :3] @ eye
    return m


def _ortho(lo: float, hi: float, aspect: float) -> np.ndarray:
    r = (hi - lo) / 2.0
    c = (hi + lo) / 2.0
    m = np.eye(4)
    m[0, 0] = 1.0 / max(r * aspect, 1e-9)
    m[1, 1] = 1.0 / max(r, 1e-9)
    m[2, 2] = -2.0 / 100.0          # z window +/-50 covers any orbit distance
    m[0, 3] = -c * m[0, 0]
    m[1, 3] = -c * m[1, 1]
    m[2, 3] = -1.0
    return m


def _perspective(fovy: float, aspect: float, near: float, far: float) -> np.ndarray:
    t = 1.0 / np.tan(fovy / 2.0)
    m = np.zeros((4, 4))
    m[0, 0] = t / aspect
    m[1, 1] = t
    m[2, 2] = (far + near) / (near - far)
    m[2, 3] = 2.0 * far * near / (near - far)
    m[3, 2] = -1.0
    return m


# --------------------------------------------------------------------------- #
#  the view                                                                    #
# --------------------------------------------------------------------------- #

class GpuView:
    """One interactive OpenGL window over a display surface.

    surface   : render3d.Surface (SI meters)
    colors    : (M, 4) per-triangle RGBA (VARYING_COLOR path)
    normals   : (M, 3) per-triangle global-space normals (zero = degenerate)
    centroids : (M, 3) owning-cell centroids [m] for GPU crinkle clip
    regions   : (M,) owning element region ids (-1 where unknown)
    """

    def __init__(self, surface, colors, normals, centroids, regions,
                 title: str = "xc-viz GPU", dark: bool = True,
                 width: int = 1024, height: int = 768):
        if not HAVE_MODERNGL:
            raise GpuError("moderngl is required for the GPU view "
                           "(pip install moderngl)")
        self.surface = surface
        self.n_tris = len(surface.tris)
        self.win = moderngl.Window(resolution=(width, height), title=title)
        ctx = self.win.context
        self.prog = ctx.program(vertex_shader=VERTEX_SRC,
                                fragment_shader=FRAGMENT_SRC)

        # inert 1x1 white texture so the TEXTURE_RGBA branch stays harmless
        self.tex = ctx.texture((1, 1), 4, bytes([255, 255, 255, 255]))
        self.prog["tex"] = 0

        zeros3 = np.zeros((self.n_tris, 3), dtype=np.float32)
        self.vao = ctx.vertex_array(self.prog, [
            (surface.verts[surface.tris].astype(np.float32).reshape(-1), "3f", "positions"),
            (np.asarray(colors, dtype=np.float32).reshape(-1), "4f", "colors"),
            (np.asarray(normals, dtype=np.float32).reshape(-1), "3f", "normals"),
            (zeros3.reshape(-1), "3f", "tcoords"),
            (zeros3.reshape(-1), "3f", "displacements"),
            (np.asarray(centroids, dtype=np.float32).reshape(-1), "3f", "centroids"),
            (np.asarray(regions, dtype=np.float32).reshape(-1), "1f", "regions"),
        ])

        # camera + style state
        self.yaw, self.pitch = -60.0, 30.0
        self.dist = 3.0
        lo, hi = surface.verts.min(axis=0), surface.verts.max(axis=0)
        self.center = 0.5 * (lo + hi)
        self.half = float(np.max(hi - lo)) / 2.0 or 1.0
        self.style = sb.default_surface_style()
        self.clip_origin = np.zeros(3)
        self.clip_normal = np.array([0.0, 0.0, 1.0])
        self.clip_active = False
        self.region_sel = -1
        self.region_active = False
        self.fillcolor = (0.75, 0.78, 0.82, 1.0)
        self.saturation = 1.0
        self.shading = 0.6
        self.specular = 0.15
        self.alpha = 1.0
        self.clear = (0.137, 0.149, 0.161, 1.0)   # charcoal scene (theme.DARK)
        self._drag = None

    # -- state setters ------------------------------------------------------ #

    def set_style(self, style: int):
        self.style = int(style)

    def set_clip(self, origin, normal, active: bool):
        self.clip_origin = np.asarray(origin, dtype=np.float64)
        self.clip_normal = np.asarray(normal, dtype=np.float64)
        self.clip_active = bool(active)

    def set_region(self, region_id: int, active: bool):
        self.region_sel = int(region_id)
        self.region_active = bool(active)

    # -- input --------------------------------------------------------------- #

    def poll_input(self):
        """Orbit (drag), zoom (wheel), ESC to close; call once per frame."""
        win = self.win
        if win.closed or win.pressed == 27:      # ESC
            return False
        pos = win.mouse_position
        if win.mouse_pressed(1):
            self._drag = pos
        elif self._drag is not None and pos != self._drag:
            dx, dy = pos[0] - self._drag[0], pos[1] - self._drag[1]
            self.yaw += dx * 0.4
            self.pitch = max(-89.0, min(89.0, self.pitch + dy * 0.4))
            self._drag = pos
        elif not win.mouse_pressed(1):
            self._drag = None
        wheel = win.wheel
        if wheel:
            self.dist *= (1.0 - 0.1 * wheel)
            self.dist = max(self.half * 0.5, min(self.dist, self.half * 20))
        return True

    # -- frame --------------------------------------------------------------- #

    def render_frame(self, time_s: float):
        win = self.win
        w, h = win.viewport[2], win.viewport[3]
        e = np.radians(self.pitch)
        a = np.radians(self.yaw)
        eye = self.center + self.dist * np.array(
            [np.cos(e) * np.cos(a), np.cos(e) * np.sin(a), np.sin(e)])
        view = _look_at(eye, self.center, np.array([0.0, 0.0, 1.0]))
        if sb.has_style(self.style, sb.PERSPECTIVE):
            proj = _perspective(np.radians(45.0), w / h,
                                self.half * 0.01, self.half * 20.0)
        else:
            proj = _ortho(-self.half * 1.2, self.half * 1.2, w / h)
        vp = proj @ view

        p = self.prog
        p["style"].value = self.style
        p["M"].write(np.eye(4, dtype=np.float32).T.tobytes())
        p["VP"].write(vp.astype(np.float32).T.tobytes())
        p["width"] = 4.0
        p["time"] = time_s
        p["scale"] = self.half
        p["resolution"] = (w, h)
        p["fillcolor"] = self.fillcolor
        p["alpha"] = self.alpha
        p["saturation"] = self.saturation
        p["shading"] = self.shading
        p["specular"] = self.specular
        p["u_clip_origin"] = tuple(self.clip_origin)
        p["u_clip_normal"] = tuple(self.clip_normal)
        p["u_clip_active"] = 1.0 if self.clip_active else 0.0
        p["u_region_sel"] = float(self.region_sel)
        p["u_region_active"] = 1.0 if self.region_active else 0.0

        win.clear(*self.clear)
        mode = (moderngl.POINTS if sb.has_style(self.style, sb.POINTS)
                else moderngl.TRIANGLES)
        self.vao.render(mode=mode)
        win.do_update()          # swap buffers + process events (moderngl API)
