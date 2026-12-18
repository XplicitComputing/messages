"""
test_xcviz -- unit tests for the xc-viz visualizer package.

Run headless (Agg backend); no display required. Covers:
  * session discovery in both layouts (_system_data/# and _geometry_data/#)
  * SI spatial-physical consistency of the loaded mesh
  * statistics against analytically known values
  * render smoke tests for the 3-D scene and 2-D projection/histogram
"""

import os
import sys
import unittest

import matplotlib
matplotlib.use("Agg")

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

import numpy as np

from xcviz import (GEOMETRY_DATA_DIR, SYSTEM_DATA_DIR, ClipBox, ClipPlane,
                   ClipSet, component_values, global_range, open_session,
                   series_table, style, summarize)
from xcviz import render2d, render3d

DATA = os.path.join(_ROOT, "data")
SYSTEM_XCS = os.path.join(DATA, "demo_system", "system.xcg")
GEOMETRY_XCG = os.path.join(DATA, "demo_geometry", "ball.xcg")


def _require_demo():
    if not (os.path.isfile(SYSTEM_XCS) and os.path.isfile(GEOMETRY_XCG)):
        raise unittest.SkipTest("run make_sample_data.py first")


class SessionDiscovery(unittest.TestCase):
    def setUp(self):
        _require_demo()

    def test_system_mode_finds_iterations_and_fields(self):
        s = open_session(system_path=SYSTEM_XCS)
        self.assertEqual(s.mode, "system")
        self.assertEqual(s.iterations, list(range(1, 25)))
        self.assertEqual(sorted(s.series), ["temperature", "velocity"])
        for name in s.field_names():
            self.assertEqual(s.series[name].iterations, list(range(1, 25)))

    def test_geometry_mode(self):
        g = open_session(geometry_path=GEOMETRY_XCG)
        self.assertEqual(g.mode, "geometry")
        self.assertEqual(g.iterations, list(range(1, 25)))
        self.assertTrue(g.has_fields)

    def test_exactly_one_source_required(self):
        from xcviz import SessionError
        with self.assertRaises(SessionError):
            open_session()
        with self.assertRaises(SessionError):
            open_session(system_path=SYSTEM_XCS, geometry_path=GEOMETRY_XCG)

    def test_iteration_root_names(self):
        # the layout contract: _system_data/# beside the .xcs,
        # _geometry_data/# beside the .xcg
        self.assertTrue(os.path.isdir(os.path.join(DATA, "demo_system", SYSTEM_DATA_DIR)))
        self.assertTrue(os.path.isdir(os.path.join(DATA, "demo_geometry", GEOMETRY_DATA_DIR)))


class SpatialConsistency(unittest.TestCase):
    def setUp(self):
        _require_demo()
        self.s = open_session(system_path=SYSTEM_XCS)

    def test_units_restamped_to_meters(self):
        # ball.xcg ships meter coordinates stamped as mm; the adopted copy
        # is re-stamped to 0 (meters) so SI stays consistent end to end
        m = self.s.mesh
        self.assertEqual(m.length_units_source, "mesh_control")
        self.assertAlmostEqual(m.m_per_unit, 1.0)
        lo, hi = m.bounds_si                                # [m]
        self.assertTrue(np.allclose(hi - lo, [0.914, 0.305, 0.153], rtol=0.02))

    def test_volume_within_bounding_box(self):
        # no analytic volume for a wiggly solid; the divergence-theorem value
        # must sit strictly inside the bounding box
        v = self.s.mesh.volume_si()                         # [m^3]
        lo, hi = self.s.mesh.bounds_si
        bbox = float(np.prod(hi - lo))
        self.assertGreater(v, 0.0)
        self.assertLess(v, bbox)

    def test_explicit_face_set_is_the_display_surface(self):
        # the writer's 40.6k-triangle boundary set carries region ids and is
        # preferred over the O(cells) cancellation of the 183k TET4 volume
        surf = render3d.mesh_surface(self.s.mesh)
        self.assertEqual(len(surf.tris), 40600)
        x = self.s.mesh.nodes_si                            # [m]
        self.assertGreater(float(np.ptp(x[:, 2])), 0.1)     # the wiggle itself


class RealClientTolerance(unittest.TestCase):
    """Regression: xcompute-client writes a short element_ids array.

    Demo4a geometry ships 6 placeholder region ids against connectivity of
    tens of thousands of elements. Region identity is advisory, so the loader
    must degrade to a single unnamed region and say so -- not refuse the file.
    """

    def _topology_with_short_ids(self):
        import spatial_pb2
        topo = spatial_pb2.Topology()
        topo.name = "short-ids-hex"
        topo.ndim = 3
        # one HEX8 cell: 8 nodes, full connectivity, deliberately short ids
        pts = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0],
                        [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]], dtype=np.float64)
        topo.nodes.element_centers.extend(pts.reshape(-1).tolist())
        topo.cells.element_indices.extend([0])
        topo.cells.element_types.extend([45])            # HEX8
        topo.cells.element_ids.extend([-12345, 7])       # client-style placeholder
        topo.cells.node_indices.extend(list(range(8)))
        return topo

    def test_short_element_ids_degrade_with_a_note(self):
        import tempfile
        from xcviz import mesh as mesh_mod
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "short_ids.xcg")
            with open(path, "wb") as fout:
                fout.write(self._topology_with_short_ids().SerializeToString())
            m = mesh_mod.load_topology(path)             # must not raise
        self.assertEqual(m.n_nodes, 8)
        self.assertEqual(len(m.cell_conn), 1)
        self.assertTrue(any("element_ids count" in n and "region 0" in n for n in m.notes),
                        str(m.notes))

    def test_matching_element_ids_still_raise_no_note(self):
        # the tolerant path must not silence genuine, well-formed files
        import tempfile
        from xcviz import mesh as mesh_mod
        topo = self._topology_with_short_ids()
        del topo.cells.element_ids[:]
        topo.cells.element_ids.extend([3])               # one id per element
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "good_ids.xcg")
            with open(path, "wb") as fout:
                fout.write(topo.SerializeToString())
            m = mesh_mod.load_topology(path)
        self.assertEqual(list(m.cell_ids), [3])
        self.assertFalse(any("element_ids count" in n for n in m.notes), str(m.notes))


class Statistics(unittest.TestCase):
    def setUp(self):
        _require_demo()
        self.s = open_session(system_path=SYSTEM_XCS)

    def test_temperature_bounds_and_mean(self):
        # T = 300 +/- 50 by construction: |sin| <= 1 and ramp in [0.15, 1]
        # bound every sampled value inside the band exactly; the nodal mean
        # hovers at 300 K. The phase is incommensurate with the grid, so the
        # sampled extrema approach (but need not attain) the band edges --
        # as for any real CAE field on discrete nodes.
        for it in range(1, 25):
            st = summarize(component_values(self.s.frame("temperature", it), 0))
            self.assertGreaterEqual(st["min"], 250.0 - 1e-9)
            self.assertLessEqual(st["max"], 350.0 + 1e-9)
            # the dipole cos(theta) factor has vanishing angular mean, so the
            # nodal mean sits at 300 K up to grid sampling noise; band exact
            self.assertAlmostEqual(st["mean"], 300.0, delta=5.0)
        st3 = summarize(component_values(self.s.frame("temperature", 3), 0))
        # discrete nodes need not attain the analytic extrema exactly, but the
        # sampled field must still span most of the band
        self.assertGreater(st3["max"] - st3["min"], 60.0)

    def test_magnitude_guard_and_bound(self):
        with self.assertRaises(ValueError):
            component_values(self.s.frame("temperature", 1), "magnitude")
        mv = component_values(self.s.frame("velocity", 6), "magnitude")
        self.assertLessEqual(mv.max(), np.sqrt(2.0) + 1e-9)

    def test_series_table_shape_and_global_range(self):
        tab = series_table(self.s, "temperature", 0)
        self.assertEqual(tab["iterations"], list(range(1, 25)))
        self.assertEqual(len(tab["metrics"]["mean"]), 24)
        lo, hi = global_range(self.s, "temperature", 0)
        # locked scale spans (nearly) the full analytic band of the field
        self.assertGreaterEqual(lo, 250.0 - 1e-9)
        self.assertLessEqual(hi, 350.0 + 1e-9)
        self.assertGreater(hi - lo, 70.0)


class RenderSmoke(unittest.TestCase):
    def setUp(self):
        _require_demo()
        import matplotlib.pyplot as plt
        self.plt = plt
        self.s = open_session(system_path=SYSTEM_XCS)
        self.surf = render3d.mesh_surface(self.s.mesh)
        self.vals = component_values(self.s.frame("temperature", 3), 0)

    def test_surface_triangulation_is_clean(self):
        p = self.surf.verts[self.surf.tris]                 # (M,3,3) [m]
        areas = 0.5 * np.linalg.norm(np.cross(p[:, 1] - p[:, 0],
                                              p[:, 2] - p[:, 0]), axis=1)
        # no sliver may exceed the largest true boundary triangle (sphere
        # surface 4 pi R^2 ~ 3.1e-2 m^2 over ~1.2e3 faces -> ~1e-4 m^2 typical)
        self.assertLess(areas.max(), 5e-3)

    def test_draw_3d_and_2d(self):
        fig = self.plt.figure(figsize=(4, 4))
        ax = fig.add_subplot(111, projection="3d")
        render3d.draw_scene(ax, self.s.mesh, self.surf, self.vals, "turbo", 250, 350)
        self.plt.close(fig)

        fig = self.plt.figure(figsize=(7, 3))
        ax1 = fig.add_subplot(121)
        ax2 = fig.add_subplot(122)
        render2d.projection(ax1, self.surf, self.vals, "turbo", 250, 350, plane="XY")
        render2d.histogram(ax2, self.vals, "K")
        self.plt.close(fig)


class ClippingAndCap(unittest.TestCase):
    def setUp(self):
        _require_demo()
        self.s = open_session(system_path=SYSTEM_XCS)
        self.full = render3d.mesh_surface(self.s.mesh)      # 800 triangles

    def test_plane_crinkle_keeps_half_space(self):
        mid = 0.457                                         # [m] sheet midpoint
        plane = ClipPlane(origin=[mid, 0.0, 0.0], normal=[1.0, 0.0, 0.0])
        surf = render3d.mesh_surface(self.s.mesh, clip=ClipSet([plane]))
        self.assertGreater(len(surf.tris), 0)
        self.assertLess(len(surf.tris), len(self.full.tris))
        cx = surf.verts[surf.tris].mean(axis=1)[:, 0]       # [m]
        self.assertTrue(np.all(cx >= mid - 1e-9))           # kept side only

    def test_z_clip_keeps_lower_slab(self):
        z_mid = -0.076                                    # [m] mid-height
        plane = ClipPlane(origin=[0, 0, z_mid], normal=[0, 0, -1])
        surf = render3d.mesh_surface(self.s.mesh, clip=ClipSet([plane]))
        cz = surf.verts[surf.tris].mean(axis=1)[:, 2]    # [m]
        self.assertTrue(np.all(cz <= z_mid + 1e-9))      # kept side only
        self.assertLess(len(surf.tris), len(self.full.tris))

    def test_cell_slab_surface(self):
        # whole TET4 centroids in a thin Z band: 4 faces per kept cell
        surf, n = render3d.cell_slab_surface(self.s.mesh, axis=2,
                                             lo=-0.079, hi=-0.073)
        self.assertGreater(n, 0)
        self.assertLess(n, self.s.mesh.n_cells)
        self.assertEqual(len(surf.tris), 4 * n)

    def test_box_crinkle_keeps_interior_elements_only(self):
        box = ClipBox(lo=[0.2, 0.05, -0.12], hi=[0.6, 0.25, -0.03])
        surf = render3d.mesh_surface(self.s.mesh, clip=ClipSet([box]))
        self.assertGreater(len(surf.tris), 0)
        self.assertLess(len(surf.tris), len(self.full.tris))
        c = surf.verts[surf.tris].mean(axis=1)              # (M,3) [m]
        self.assertTrue(np.all(c >= box.lo - 1e-12))
        self.assertTrue(np.all(c <= box.hi + 1e-12))

    def test_cap_drops_deepest_in_screen_space(self):
        toward = np.array([0.0, 0.0, 1.0])                  # viewer above (+z)
        limit = len(self.full.tris) // 2
        surf, culled = render3d.cap_triangles(self.full, limit, toward)
        self.assertEqual(len(surf.tris), limit)
        self.assertEqual(culled, len(self.full.tris) - limit)
        # the kept set must be exactly the `limit` nearest-to-viewer triangles
        depth_full = self.full.verts[self.full.tris].mean(axis=1) @ toward
        expected = np.sort(np.argsort(-depth_full)[:limit])
        self.assertTrue(np.array_equal(surf.tris, self.full.tris[expected]))

    def test_cap_is_noop_under_limit(self):
        surf, culled = render3d.cap_triangles(self.full, len(self.full.tris) + 1,
                                              [0.0, 0.0, 1.0])
        self.assertEqual(culled, 0)
        self.assertTrue(np.array_equal(surf.tris, self.full.tris))

    def test_extrema_callouts_smoke(self):
        import matplotlib.pyplot as plt
        vals = component_values(self.s.frame("temperature", 3), 0)
        fig = plt.figure(figsize=(4, 4))
        ax = fig.add_subplot(111, projection="3d")
        render3d.draw_scene(ax, self.s.mesh, self.full, vals, "turbo", 250, 350)
        n_before = len(ax.collections)
        render3d.annotate_extrema(ax, self.full, vals, "K")
        # every marker added by the call-out must be black (style.MARKER_COLOR)
        new_collections = ax.collections[n_before:]
        self.assertTrue(len(new_collections) >= 1)
        for coll in new_collections:
            rgba = np.asarray(coll.get_facecolor()).reshape(-1, 4)
            self.assertTrue(np.all(rgba[:, :3] == 0.0))
        plt.close(fig)

    def test_2d_callouts_and_histogram_peaks_are_black(self):
        import matplotlib.pyplot as plt
        vals = component_values(self.s.frame("temperature", 3), 0)
        fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(7, 3))
        render2d.projection(ax1, self.full, vals, "turbo", 250, 350, plane="XY")
        n_before = len(ax1.collections)
        render2d.annotate_extrema_2d(ax1, self.full, vals, "K", "XY")
        for coll in ax1.collections[n_before:]:
            rgba = np.asarray(coll.get_facecolor()).reshape(-1, 4)
            self.assertTrue(np.all(rgba[:, :3] == 0.0))
        render2d.histogram(ax2, vals, "K")
        # min/max reference lines present and black (get_color may return the
        # literal string 'black', so normalize through to_rgb)
        from matplotlib.colors import to_rgb
        blacks = [ln for ln in ax2.lines
                  if np.allclose(to_rgb(ln.get_color()), (0.0, 0.0, 0.0))]
        self.assertEqual(len(blacks), 2)
        plt.close(fig)

    def test_style_halves_fonts(self):
        import matplotlib.pyplot as plt
        style.apply()
        self.assertAlmostEqual(plt.rcParams["font.size"], 10.0 * style.FONT_SCALE, places=6)
        self.assertAlmostEqual(plt.rcParams["axes.titlesize"], 12.0 * style.FONT_SCALE, places=6)

    def test_render_entry_points_apply_style(self):
        # no chart may escape the typography scale: even a bare draw call
        # (no explicit style.apply) must leave rcParams scaled
        import matplotlib.pyplot as plt
        plt.rcParams["font.size"] = 10.0          # pretend someone reset it
        render3d.draw_scene(plt.figure().add_subplot(111, projection="3d"),
                            self.s.mesh, None, None, "turbo", 0.0, 1.0)
        self.assertAlmostEqual(plt.rcParams["font.size"], 10.0 * style.FONT_SCALE, places=6)


class SchemaShowcase(unittest.TestCase):
    """The six demo aspects: system metadata, regions, magnitude, planes,
    series charts, point clouds (+ the Vector32 client-side fallback)."""

    def setUp(self):
        _require_demo()
        self.s = open_session(system_path=SYSTEM_XCS)
        self.p = open_session(
            geometry_path=os.path.join(DATA, "demo_points", "ball_nodes.xcg"))

    def test_system_summary_parses_metadata(self):
        info = self.s.system_summary()
        self.assertEqual(info["name"], "demo-ball-system")
        algos = [a for mo in info["models"] for a in mo["algorithms"]]
        self.assertIn("advect", algos)
        consts = {c["name"]: c for c in info["physical_constants"]}
        self.assertEqual(consts["density"]["values"], [7850.0])
        self.assertTrue(consts["cp"]["units"].startswith("J"))

    def test_index_color_hash(self):
        # the XCOMPUTE color(UIndex) hash: bounded, deterministic, semi-unique
        from xcviz.render3d import index_color
        c = index_color(np.arange(1, 14))
        self.assertEqual(c.shape, (13, 4))
        self.assertTrue(np.all((c >= 0.0) & (c <= 1.0)))
        d = np.diff(c[:, :3], axis=0)
        self.assertTrue(np.all(np.linalg.norm(d, axis=1) > 1e-6))

    def test_region_ids_align_with_triangles(self):
        surf, ids = render3d.mesh_surface(self.s.mesh, with_ids=True)
        self.assertEqual(len(ids), len(surf.tris))
        self.assertTrue(set(np.unique(ids).tolist()) <= set(range(1, 14)))

    def test_region_filter_reduces_surface(self):
        full = render3d.mesh_surface(self.s.mesh)
        reg = render3d.mesh_surface(self.s.mesh, region_id=4)   # top sheet
        self.assertGreater(len(reg.tris), 0)
        self.assertLess(len(reg.tris), len(full.tris))

    def test_point_cloud_session_and_fallback_render(self):
        self.assertEqual(self.p.mesh.n_cells, 0)          # no connectivity
        self.assertIsNone(render3d.mesh_surface(self.p.mesh))
        import matplotlib.pyplot as plt
        vals = component_values(self.p.frame("temperature", 2), 0)
        fig = plt.figure(figsize=(4, 4))
        render3d.draw_points(fig.add_subplot(111, projection="3d"),
                             self.p.mesh, vals, "turbo", 250, 350)
        plt.close(fig)

    def test_vector32_fallback(self):
        import tempfile
        import vector_pb2
        from xcviz.session import _load_xco
        v = vector_pb2.Vector32()
        v.name = "fp32_probe"
        v.components = 1
        v.units = "K"
        v.size_hint.extend([3, 1])
        v.values.extend([1.5, 2.5, 3.5])
        fd, path = tempfile.mkstemp(suffix=".xco")
        with os.fdopen(fd, "wb") as fout:
            fout.write(v.SerializeToString())
        try:
            f = _load_xco(path, mesh=None)
            self.assertIsNotNone(f)
            self.assertEqual(f.name, "fp32_probe")
            self.assertTrue(np.allclose(f.values.ravel(), [1.5, 2.5, 3.5]))
        finally:
            os.unlink(path)

    def test_vector64_still_preferred(self):
        # the demo fields are FP64 with size_hint: sniff must not misfire
        from xcviz.session import _load_xco
        f = _load_xco(os.path.join(DATA, "demo_system", "_system_data",
                                   "1", "temperature.xco"), mesh=None)
        self.assertEqual(f.name, "temperature")
        v = f.values.ravel()
        self.assertTrue(np.all(np.isfinite(v)))
        self.assertGreaterEqual(v.min(), 250.0 - 1e-9)
        self.assertLessEqual(v.max(), 350.0 + 1e-9)


class GpuBackendAndTheme(unittest.TestCase):
    """Style-bit port, shader sanity, theme ordering, GPU import guard."""

    def test_style_bits_match_style_h(self):
        from xcviz import style_bits as sb
        expected = {
            "VARYING_COLOR": 1 << 0, "UNIFORM_COLOR": 1 << 1,
            "NORMAL_COLOR": 1 << 2, "TEXTURE_RGBA": 1 << 3,
            "RED_MASK": 1 << 4, "ALPHA_MASK": 1 << 5,
            "ALT_PRESS": 1 << 6, "CTRL_PRESS": 1 << 7, "SHIFT_PRESS": 1 << 8,
            "SELECTED": 1 << 9, "HOVER_OVER": 1 << 10,
            "POINTS": 1 << 11, "LINES": 1 << 12, "FILL": 1 << 13,
            "PERSPECTIVE": 1 << 14, "VECTORFIELD": 1 << 15,
            "DISPLACEMENTS": 1 << 16, "ANIMATE": 1 << 17,
            "BOX": 1 << 18, "LABEL": 1 << 19, "AXES": 1 << 20,
            "PLANES": 1 << 21, "VIEW_PROJECTION": 1 << 25,
            "TRANSPARENT": 1 << 26, "PULSING": 1 << 27,
            "BLINKING": 1 << 28, "SHADED": 1 << 29, "ROUNDED": 1 << 30,
            "RENDER_EXTENSION": 1 << 31,
        }
        for name, value in expected.items():
            self.assertEqual(getattr(sb, name), value, name)
        self.assertEqual(sb.XC_STYLE_VERSION, 1)
        # bits are unique
        values = [v for v in expected.values()]
        self.assertEqual(len(set(values)), len(values))

    def test_has_style_and_pack(self):
        from xcviz import style_bits as sb
        s = sb.default_surface_style()
        self.assertTrue(sb.has_style(s, sb.SHADED))
        self.assertTrue(sb.has_style(s, sb.VIEW_PROJECTION))
        self.assertFalse(sb.has_style(s, sb.POINTS))
        with self.assertRaises(ValueError):
            sb.pack(sb.FILL, sb.FILL)

    def test_shaders_carry_client_semantics(self):
        from xcviz import gpu_shaders as gs
        for marker in ("HasStyle", "illumination", "shine", "Enhance",
                       "highlight_color", "VIEW_PROJECTION"):
            self.assertIn(marker, gs.FRAGMENT_SRC)
        for marker in ("HasStyle", "DISPLACEMENTS", "gl_PointSize",
                       "centroids", "regions"):
            self.assertIn(marker, gs.VERTEX_SRC)

    def test_gpu_guard_without_moderngl(self):
        from xcviz import gpu
        if gpu.HAVE_MODERNGL:      # pragma: no cover - env dependent
            self.skipTest("moderngl present; guard not exercised")
        with self.assertRaises(gpu.GpuError):
            gpu.GpuView(None, None, None, None, None)

    def test_dark_scene_darker_than_chrome(self):
        from xcviz import theme
        d = theme.DARK
        self.assertLess(theme._luminance(d["scene"]),
                        theme._luminance(d["bg"]))
        self.assertLess(theme._luminance(d["bg"]),
                        theme._luminance(theme.LIGHT["bg"]))

    def test_selection_color_is_0e445d(self):
        from xcviz import theme
        for pal in (theme.LIGHT, theme.DARK):
            self.assertEqual(pal["sel"], "#0E445D")


if __name__ == "__main__":
    unittest.main(verbosity=2)
