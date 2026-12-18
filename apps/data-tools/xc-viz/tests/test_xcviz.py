"""
test_xcviz -- unit tests for the xc-viz visualizer package.

Run headless; no display, browser or matplotlib required. Covers:
  * session discovery in both layouts (_system_data/# and _geometry_data/#)
  * SI spatial-physical consistency of the loaded mesh
  * statistics against analytically known values
  * API payload builders + binary blob layouts on synthetic sessions
    (no demo data needed -- they run everywhere)
  * the HTTP surface end to end on an ephemeral port
  * shader/style-bit/theme-token conventions carried into the web frontend
"""

import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

import numpy as np

from xcviz import (GEOMETRY_DATA_DIR, SYSTEM_DATA_DIR, ClipBox, ClipError,
                   ClipPlane, ClipSet, component_values, global_range,
                   open_session, series_table, summarize)
from xcviz import api as api_mod
from xcviz.api import ApiError, SessionRegistry, display_surface
from xcviz.server import make_handler
from make_sample_data import N_ITERS          # single source: the generator's series length

DATA = os.path.join(_ROOT, "data")
SYSTEM_XCS = os.path.join(DATA, "demo_system", "system.xcs")
GEOMETRY_XCG = os.path.join(DATA, "demo_geometry", "ball.xcg")


def _require_demo():
    if not (os.path.isfile(SYSTEM_XCS) and os.path.isfile(GEOMETRY_XCG)):
        raise unittest.SkipTest("run make_sample_data.py first")


# --------------------------------------------------------------------------- #
#  synthetic session fixtures -- small, exact, always available                 #
# --------------------------------------------------------------------------- #

def _write_topology(path, name, points, cells=(), faces=()):
    """Write a Messages::Topology: nodes + optional TET4/HEX8 cells and/or an
    explicit face set. Each cell/face entry is (type_code, element_id, conn)."""
    import spatial_pb2
    topo = spatial_pb2.Topology()
    topo.name = name
    topo.ndim = 3
    topo.nodes.element_centers.extend(np.asarray(points, dtype=np.float64).reshape(-1).tolist())
    for bucket, entries in ((topo.cells, cells), (topo.faces, faces)):
        if not entries:
            continue
        for code, _eid, conn in entries:
            bucket.element_types.extend([int(code)])
            bucket.node_indices.extend([int(i) for i in conn])
        for k, (_code, eid, _conn) in enumerate(entries):
            bucket.element_ids.extend([int(eid)])
            bucket.element_indices.extend([k])       # one index entry per element
    with open(path, "wb") as fout:
        fout.write(topo.SerializeToString())
    return path


def _write_field(path, name, units, values, components):
    """Write a Messages::Vector64 (FP64 packed, interleaved, size_hint set)."""
    import vector_pb2
    v = vector_pb2.Vector64()
    v.name = name
    v.components = int(components)
    if units:
        v.units = units
    flat = np.asarray(values, dtype=np.float64).reshape(-1)
    v.values.extend(flat.tolist())
    n = flat.size // components
    v.size_hint.extend([int(n), int(components)])
    with open(path, "wb") as fout:
        fout.write(v.SerializeToString())
    return path


class SyntheticSessionFixture(unittest.TestCase):
    """Builds two tiny sessions in a temp tree; subclasses share them.

    tet session   : one TET4 (region id 5) + scalar/vector fields x2 iterations
                    -> exercises the cell-derived boundary with owner ids and
                       the lazy cells.bin slab payload
    faces session : explicit TRI3 + QUAD4 face set (regions 1, 9)
                    -> exercises the preferred-face path and quad fan-splitting
                       with one centroid per owning element (crinkle unit)
    """

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="xcviz-test-")

        # -- tet session ------------------------------------------------------#
        tet_dir = os.path.join(cls.tmp, "tet")
        os.makedirs(tet_dir)
        pts = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)]
        _write_topology(os.path.join(tet_dir, "tet.xcg"), "synth-tet", pts,
                        cells=[(30, 5, (0, 1, 2, 3))])
        n = len(pts)
        for it in (1, 2):
            d = os.path.join(tet_dir, GEOMETRY_DATA_DIR, str(it))
            os.makedirs(d)
            _write_field(os.path.join(d, "temperature.xco"), "temperature", "K",
                         [10.0 * it + i for i in range(n)], 1)
            vel = [[float(i), float(2 * it), -0.5] for i in range(n)]
            _write_field(os.path.join(d, "velocity.xco"), "velocity", "m s^-1",
                         [c for row in vel for c in row], 3)

        # -- faces session ----------------------------------------------------#
        face_dir = os.path.join(cls.tmp, "faces")
        os.makedirs(face_dir)
        fpts = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (1.0, 1.0, 0.0)]
        _write_topology(os.path.join(face_dir, "faces.xcg"), "synth-faces", fpts,
                        faces=[(20, 1, (0, 1, 2)),          # TRI3 region 1
                               (24, 9, (0, 2, 3, 1))])      # QUAD4 region 9 -> fan
        cls.tet_path = os.path.join(tet_dir, "tet.xcg")
        cls.faces_path = os.path.join(face_dir, "faces.xcg")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)


# --------------------------------------------------------------------------- #
#  API payload builders (synthetic sessions -- always run)                      #
# --------------------------------------------------------------------------- #

class ApiPayloads(SyntheticSessionFixture):
    def setUp(self):
        self.reg = SessionRegistry()

    def _open(self, path):
        sid, session = self.reg.open(geometry_path=path)
        return sid, session, self.reg.cached_summary(sid, session)

    def test_geometry_mode_and_field_metadata(self):
        _sid, s, summ = self._open(self.tet_path)
        self.assertEqual(s.mode, "geometry")
        self.assertEqual(summ["iterations"], [1, 2])
        self.assertEqual(sorted(summ["fields"]), ["temperature", "velocity"])
        self.assertEqual(summ["fields"]["velocity"]["components"], 3)
        self.assertEqual(summ["fields"]["temperature"]["units"], "K")
        self.assertEqual(summ["region_ids"], [5])          # cell-derived owner ids
        self.assertIsNone(summ["system"])

    def test_geometry_blob_layout_surface(self):
        sid, s, summ = self._open(self.tet_path)
        surf = display_surface(s.mesh)
        blob = api_mod.geometry_bytes(surf)
        n_nodes, n_tris = summ["geometry"]["n_nodes"], summ["geometry"]["n_tris"]
        self.assertEqual(summ["geometry"]["mode"], "surface")
        # layout contract (xcviz.api docstring): nodes f32[3N] | tris u32[3T]
        # | centroids f32[3T] | regions i32[T]
        self.assertEqual(len(blob), 12 * n_nodes + 12 * n_tris + 12 * n_tris + 4 * n_tris)
        nodes = np.frombuffer(blob, dtype="<f4", count=3 * n_nodes,
                              offset=0).reshape(n_nodes, 3)          # [m]
        tris = np.frombuffer(blob, dtype="<u4", count=3 * n_tris,
                             offset=12 * n_nodes).reshape(n_tris, 3)
        cents = np.frombuffer(blob, dtype="<f4", count=3 * n_tris,
                              offset=12 * n_nodes + 12 * n_tris).reshape(n_tris, 3)
        regs = np.frombuffer(blob, dtype="<i4", count=n_tris,
                             offset=12 * n_nodes + 24 * n_tris)
        x = s.mesh.nodes_si                                          # [m]
        self.assertTrue(np.allclose(nodes, x.astype(np.float32), atol=1e-6))
        self.assertEqual(n_tris, 4)                                  # TET4 boundary
        for t in range(n_tris):
            expect_c = x[tris[t]].mean(axis=0).astype(np.float32)
            self.assertTrue(np.allclose(cents[t], expect_c, atol=1e-6))
            self.assertEqual(int(regs[t]), 5)                        # owner region

    def test_quad_fan_split_keeps_one_element_centroid(self):
        # crinkle unit convention: both fan triangles of a QUAD4 carry the SAME
        # element centroid and region id, so whole elements keep/drop together
        _sid, s, summ = self._open(self.faces_path)
        surf = display_surface(s.mesh)
        x = s.mesh.nodes_si                                          # [m]
        tris, cents, regs = surf["tris"], surf["centroids"], surf["regions"]
        self.assertEqual(len(tris) // 3, 3)                          # TRI3 + quad fan
        quad_c = x[[0, 2, 3, 1]].mean(axis=0).astype(np.float32)     # [m]
        for t in (1, 2):
            self.assertTrue(np.allclose(cents[3 * t:3 * t + 3],
                                        quad_c, atol=1e-6))          # one centroid
        self.assertEqual(int(regs[1]), int(regs[2]))                 # fan shares owner
        self.assertEqual(sorted(set(int(r) for r in regs)), [1, 9])

    def test_frame_bytes_are_fp32_interleaved(self):
        sid, s, summ = self._open(self.tet_path)
        field = s.frame("velocity", 2)
        blob = api_mod.frame_bytes(field)
        self.assertEqual(len(blob), 4 * field.values.size)           # FP32 wire
        back = np.frombuffer(blob, dtype="<f4").reshape(-1, field.components)
        self.assertTrue(np.allclose(back, field.values.astype(np.float32)))

    def test_stats_payload_matches_summarize(self):
        sid, s, _summ = self._open(self.tet_path)
        payload = api_mod.stats_payload(s, "temperature", 1, 0)
        expect = summarize(component_values(s.frame("temperature", 1), 0))
        for m in api_mod.METRICS:
            self.assertAlmostEqual(payload["stats"][m], expect[m], places=9)
        self.assertEqual(payload["units"], "K")

    def test_magnitude_guard_surfaces_as_api_error(self):
        sid, s, _summ = self._open(self.tet_path)
        with self.assertRaises(ApiError):
            api_mod.stats_payload(s, "temperature", 1, "magnitude")   # scalar field
        payload = api_mod.stats_payload(s, "velocity", 2, "magnitude")
        mv = component_values(s.frame("velocity", 2), "magnitude")
        self.assertAlmostEqual(payload["stats"]["max"], float(mv.max()), places=9)

    def test_ranges_and_series_payloads(self):
        reg2 = SessionRegistry()
        sid2, s2 = reg2.open(geometry_path=self.tet_path)
        got = reg2.global_range_cached(sid2, s2, "temperature", 0)
        expect = global_range(s2, "temperature", 0)
        self.assertEqual(got, expect)                                # cache == source
        table = api_mod.series_payload(s2, "velocity", "magnitude")
        self.assertEqual(table["iterations"], [1, 2])
        self.assertEqual(len(table["metrics"]["mean"]), 2)
        ref = series_table(s2, "velocity", "magnitude")
        for m in api_mod.METRICS:
            self.assertAlmostEqual(table["metrics"][m][0], ref["metrics"][m][0])

    def test_cells_blob_tet4_subset(self):
        sid, s, summ = self._open(self.tet_path)
        conn, cents = api_mod.cells_blob(s.mesh)
        self.assertEqual(summ["cells"]["n_tet4"], 1)
        self.assertEqual(list(conn), [0, 1, 2, 3])
        expect_c = s.mesh.nodes_si[[0, 1, 2, 3]].mean(axis=0)        # [m]
        self.assertTrue(np.allclose(cents[0], expect_c.astype(np.float32), atol=1e-6))

    def test_point_cloud_mode(self):
        pts = [(float(i % 4), float((i // 4) % 4), float(i % 3)) for i in range(12)]
        path = _write_topology(os.path.join(self.tmp, "cloud.xcg"), "synth-cloud", pts)
        sid, s, summ = self._open(path)
        self.assertEqual(summ["geometry"]["mode"], "points")
        surf = display_surface(s.mesh)
        blob = api_mod.geometry_bytes(surf)
        self.assertEqual(len(blob), 12 * len(pts))                   # nodes only

    def test_json_safe_maps_nan_to_none(self):
        out = api_mod._json_safe({"a": float("nan"), "b": [1.0, float("inf")],
                                  "c": np.float64(2.5)})
        self.assertIsNone(out["a"])
        self.assertEqual(out["b"], [1.0, None])
        self.assertEqual(out["c"], 2.5)

    def test_parse_component(self):
        self.assertEqual(api_mod.parse_component("magnitude"), "magnitude")
        self.assertEqual(api_mod.parse_component(None), "magnitude")
        self.assertEqual(api_mod.parse_component(3), 3)
        with self.assertRaises(ApiError):
            api_mod.parse_component("nope")

    def test_demos_payload_finds_committed_files(self):
        demos = api_mod.demos_payload(os.path.join(_ROOT, "data"))
        labels = [d["label"] for d in demos]
        self.assertIn(os.path.join("demo_geometry", "ball.xcg"), labels)


# --------------------------------------------------------------------------- #
#  HTTP surface (ephemeral port, stdlib client)                                 #
# --------------------------------------------------------------------------- #

class ServerSmoke(SyntheticSessionFixture):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        registry = SessionRegistry()
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(registry))
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _get(self, path):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}")
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def _post(self, path, obj):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=json.dumps(obj).encode(), headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def test_env_serves_shaders_bits_and_tokens(self):
        st, body = self._get("/api/env")
        env = json.loads(body)
        self.assertEqual(st, 200)
        self.assertTrue(env["shaders"]["vertex"].startswith("#version 300 es"))
        self.assertIn("HasStyle", env["shaders"]["fragment"])
        from xcviz import style_bits as sb
        self.assertEqual(env["style_bits"]["SHADED"], sb.SHADED)
        self.assertEqual(env["theme"]["dark"]["sel"], "#0E445D")
        self.assertEqual(env["attribute_locations"]["centroids"], 5)

    def test_open_validation_and_errors(self):
        st, body = self._post("/api/open", {})
        self.assertEqual(st, 400)
        st, _ = self._post("/api/open", {"system": "a.xcs", "geometry": "b.xcg"})
        self.assertEqual(st, 400)
        st, body = self._post("/api/open", {"geometry": os.path.join(self.tmp, "nope.xcg")})
        self.assertEqual(st, 400)                                    # wrapped schema error
        self.assertIn("error", body)

    def test_full_round_trip(self):
        st, summ = self._post("/api/open", {"geometry": self.tet_path})
        self.assertEqual(st, 200)
        sid = summ["id"]
        st, gbin = self._get(f"/api/session/{sid}/geometry.bin")
        n_nodes, n_tris = summ["geometry"]["n_nodes"], summ["geometry"]["n_tris"]
        self.assertEqual(len(gbin), 12 * (n_nodes + 2 * n_tris) + 4 * n_tris)
        st, fbin = self._get(f"/api/session/{sid}/frame?field=temperature&iteration=2")
        self.assertEqual(st, 200)
        self.assertEqual(len(fbin), 4 * n_nodes)
        st, body = self._get(f"/api/session/{sid}/stats?field=velocity&iteration=1&component=magnitude")
        stats = json.loads(body)
        self.assertEqual(st, 200)
        self.assertGreater(stats["stats"]["max"], 0.0)
        st, body = self._get(f"/api/session/{sid}/ranges?field=temperature&component=0")
        rng = json.loads(body)
        self.assertEqual(st, 200)
        self.assertLess(rng["lo"], rng["hi"])
        st, body = self._get(f"/api/session/{sid}/series?field=temperature&component=0")
        series = json.loads(body)
        self.assertEqual(st, 200)
        self.assertEqual(series["iterations"], [1, 2])
        st, cbin = self._get(f"/api/session/{sid}/cells.bin")
        self.assertEqual(len(cbin), summ["cells"]["n_tet4"] * 28)

    def test_unknown_session_and_route_404(self):
        st, _ = self._get("/api/session/000000000000")
        self.assertEqual(st, 404)
        st, _ = self._get("/api/nope")
        self.assertEqual(st, 404)

    def test_static_serving_and_traversal_guard(self):
        st, body = self._get("/")
        self.assertEqual(st, 200)
        self.assertIn(b"xc-viz", body)
        st, _ = self._get("/js/main.js")
        self.assertEqual(st, 200)
        for evil in ("/../xcviz/api.py", "/..%2Fxcviz%2Fapi.py"):
            st, _ = self._get(evil)
            self.assertIn(st, (403, 404))                            # never leaks


# --------------------------------------------------------------------------- #
#  vendored loader regressions (always run)                                     #
# --------------------------------------------------------------------------- #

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

    def test_boundary_faces_owner_ids(self):
        # the web renderer's region filter needs per-face owner ids on both
        # extraction paths (cell-derived cancellation and explicit face sets)
        from xcviz import mesh as mesh_mod
        topo = self._topology_with_short_ids()
        del topo.cells.element_ids[:]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "hex.xcg")
            with open(path, "wb") as fout:
                fout.write(topo.SerializeToString())
            m = mesh_mod.load_topology(path)
        faces, areas, owners = m.boundary_faces(with_owner=True)
        self.assertEqual(len(faces), 6)                  # closed cube skin
        self.assertTrue(all(o == 0 for o in owners))     # degraded region 0
        f2, a2 = m.boundary_faces()                      # legacy 2-tuple intact
        self.assertEqual(len(f2), len(faces))


# --------------------------------------------------------------------------- #
#  shader / style-bit / theme conventions (single sources served to the web)    #
# --------------------------------------------------------------------------- #

class ShadersStyleAndTheme(unittest.TestCase):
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
        values = list(expected.values())
        self.assertEqual(len(set(values)), len(values))       # bits are unique

    def test_has_style_and_pack(self):
        from xcviz import style_bits as sb
        s = sb.default_surface_style()
        self.assertTrue(sb.has_style(s, sb.SHADED))
        self.assertTrue(sb.has_style(s, sb.VIEW_PROJECTION))
        self.assertFalse(sb.has_style(s, sb.POINTS))
        with self.assertRaises(ValueError):
            sb.pack(sb.FILL, sb.FILL)

    def test_shaders_carry_client_semantics_in_es300(self):
        from xcviz import gpu_shaders as gs
        for marker in ("HasStyle", "illumination", "shine", "Enhance",
                       "highlight_color", "VIEW_PROJECTION"):
            self.assertIn(marker, gs.FRAGMENT_SRC)
        for marker in ("HasStyle", "DISPLACEMENTS", "gl_PointSize",
                       "centroids", "regions", "u_clip_box_lo"):
            self.assertIn(marker, gs.VERTEX_SRC)
        # WebGL2 target: ES 3.00 prelude, no desktop-only constructs
        for src in (gs.VERTEX_SRC, gs.FRAGMENT_SRC):
            self.assertTrue(src.startswith("#version 300 es"))
            self.assertIn("precision highp float;", src)
            self.assertNotIn("out VS_OUT", src)               # blocks flattened
            self.assertNotIn("layout(", src)                  # locations bound at link
        locs = gs.ATTRIBUTE_LOCATIONS
        self.assertEqual(locs["positions"], 0)
        self.assertEqual(locs["centroids"], 5)
        self.assertEqual(locs["regions"], 6)

    def test_shaders_compile_under_reference_essl300(self):
        """Optional: compile both GLSL sources with glslangValidator (ESSL 3.00).

        The retargeted client shaders must be strict-ES clean -- desktop GLSL's
        implicit int<->float conversions are errors in ESSL, and ANGLE enforces
        that on real drivers too. Skipped when the tool is absent ($GLSLANG_
        VALIDATOR or glslangValidator on PATH), mirroring the optional-dep
        convention used elsewhere in this repository.
        """
        import shutil
        import subprocess
        import tempfile
        validator = os.environ.get("GLSLANG_VALIDATOR") or shutil.which("glslangValidator")
        if not validator:
            raise unittest.SkipTest("glslangValidator not found (set $GLSLANG_VALIDATOR)")
        from xcviz import gpu_shaders as gs
        with tempfile.TemporaryDirectory() as tmp:
            for name, src in (("raster.vert", gs.VERTEX_SRC),
                              ("raster.frag", gs.FRAGMENT_SRC)):
                path = os.path.join(tmp, name)
                with open(path, "w") as fout:
                    fout.write(src)
                proc = subprocess.run([validator, path], capture_output=True,
                                      text=True, timeout=60)
                self.assertEqual(proc.returncode, 0,
                                 f"{name} failed ESSL 3.00 compilation:\n"
                                 f"{proc.stdout}{proc.stderr}")

    def test_style_bits_dict_serializes(self):
        from xcviz import gpu_shaders as gs, style_bits as sb
        d = gs.style_bits_dict()
        self.assertEqual(d["XC_STYLE_VERSION"], sb.XC_STYLE_VERSION)
        for name in ("SHADED", "VIEW_PROJECTION", "PERSPECTIVE"):
            self.assertEqual(d[name], getattr(sb, name))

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

    def test_clear_colors_match_scene_tokens(self):
        from xcviz import theme
        # the WebGL clear color IS the charcoal scene token (two-tone dark)
        r, g, b, _a = theme.DARK_CLEAR
        hexscene = theme.DARK["scene"]
        self.assertAlmostEqual(r, int(hexscene[1:3], 16) / 255.0, places=3)
        self.assertAlmostEqual(g, int(hexscene[3:5], 16) / 255.0, places=3)
        self.assertAlmostEqual(b, int(hexscene[5:7], 16) / 255.0, places=3)

    def test_env_payload_is_json_safe_and_complete(self):
        env = api_mod.env_payload()
        json.dumps(env)                                      # must serialize as-is
        for key in ("version", "theme", "style_bits", "attribute_locations",
                    "shaders", "cmaps", "default_cmap", "play_speeds_ms",
                    "planes", "viewer_dirs", "clip_axes", "histogram_bins",
                    "contour_levels", "slab_half_thickness_m", "default_cap",
                    "metrics"):
            self.assertIn(key, env)
        from xcviz.api import CMAPS
        self.assertEqual(env["cmaps"], CMAPS)
        self.assertEqual(env["default_cmap"], "jet")


# --------------------------------------------------------------------------- #
#  demo-data tests (skip gracefully when the uncommitted generator is absent)   #
# --------------------------------------------------------------------------- #


class CrinklePredicates(unittest.TestCase):
    """clip.py semantics, exercised directly (no session needed).

    The web frontend mirrors these predicates in JS for readouts and cap
    ranking; the GPU is the rendering authority. Both must agree with this.
    """

    def test_plane_keeps_the_normal_side_inclusively(self):
        plane = ClipPlane(origin=[0.5, 0.0, 0.0], normal=[1.0, 0.0, 0.0])
        self.assertTrue(plane.keeps([0.5, -9.0, 3.0]))     # exactly on the plane
        self.assertTrue(plane.keeps([2.0, 0.0, 0.0]))
        self.assertFalse(plane.keeps([0.4999, 0.0, 0.0]))

    def test_plane_normal_is_normalized_and_nonzero_required(self):
        p = ClipPlane(origin=[0, 0, 0], normal=[2.0, 0.0, 0.0])
        self.assertAlmostEqual(float(np.linalg.norm(p.normal)), 1.0)
        with self.assertRaises(ClipError):
            ClipPlane(origin=[0, 0, 0], normal=[0.0, 0.0, 0.0])

    def test_box_is_inclusive_and_ordered(self):
        box = ClipBox(lo=[-1.0, -1.0, -1.0], hi=[1.0, 1.0, 1.0])
        self.assertTrue(box.keeps([1.0, 1.0, 1.0]))         # corner counts as inside
        self.assertFalse(box.keeps([1.0001, 0.0, 0.0]))
        with self.assertRaises(ClipError):
            ClipBox(lo=[2.0, 0, 0], hi=[1.0, 0, 0])

    def test_clipset_is_a_conjunction_and_empty_keeps_all(self):
        empty = ClipSet()
        self.assertFalse(empty.active)
        self.assertTrue(empty.keeps([-1e9, 0.0, 1e9]))
        both = ClipSet([ClipPlane(origin=[0, 0, 0], normal=[1, 0, 0]),
                        ClipBox(lo=[-1, -1, -1], hi=[1, 1, 1])])
        self.assertTrue(both.active)
        self.assertTrue(both.keeps([0.5, 0.0, 0.0]))         # inside both
        self.assertFalse(both.keeps([-0.5, 0.0, 0.0]))       # plane rejects
        self.assertFalse(both.keeps([0.5, 5.0, 0.0]))        # box rejects

    def test_axis_presets_are_unit_signed(self):
        from xcviz import AXES
        self.assertEqual(sorted(AXES), ["+X", "+Y", "+Z", "-X", "-Y", "-Z"])
        for name, (axis, sign) in AXES.items():
            self.assertIn(axis, (0, 1, 2))
            self.assertAlmostEqual(abs(sign), 1.0)


class SessionDiscovery(unittest.TestCase):
    def setUp(self):
        _require_demo()

    def test_system_mode_finds_iterations_and_fields(self):
        s = open_session(system_path=SYSTEM_XCS)
        self.assertEqual(s.mode, "system")
        self.assertEqual(s.iterations, list(range(1, N_ITERS + 1)))
        self.assertEqual(sorted(s.series), ["temperature", "velocity"])
        for name in s.field_names():
            self.assertEqual(s.series[name].iterations, list(range(1, N_ITERS + 1)))

    def test_geometry_mode(self):
        g = open_session(geometry_path=GEOMETRY_XCG)
        self.assertEqual(g.mode, "geometry")
        self.assertEqual(g.iterations, list(range(1, N_ITERS + 1)))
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

    def test_length_units_resolve_to_si(self):
        # the committed quarter-ball cutaway ships local coordinates ~±50
        # stamped as mm (enum 2): a physically consistent ~10 cm ball whose SI
        # conversion is what every derived/displayed quantity uses -- global
        # physical quantities stay SI regardless of the file's local units
        m = self.s.mesh
        self.assertEqual(m.length_units_source, "mesh_control")
        self.assertAlmostEqual(m.m_per_unit, 0.001)         # [m per mm]
        lo, hi = m.bounds_si                                # [m]
        # the intentional compact demo solid: a ~R=0.05 m faceted ball in a
        # ~0.1 m bounding cube (measured extents ~[0.0994, 0.0999, 0.0996])
        self.assertTrue(np.all((hi - lo) > 0.08))           # [m]
        self.assertTrue(np.all((hi - lo) < 0.12))           # [m]

    def test_volume_within_bounding_box(self):
        # a watertight faceted sphere inscribed in its bounding cube carries
        # pi/6 ~ 0.52 of the box volume; the divergence-theorem value must sit
        # strictly inside the bbox and near that analytic ratio
        v = self.s.mesh.volume_si()                         # [m^3]
        lo, hi = self.s.mesh.bounds_si
        bbox = float(np.prod(hi - lo))
        self.assertGreater(v, 0.0)
        self.assertLess(v, bbox)
        ratio = v / bbox
        self.assertGreater(ratio, 0.45)
        self.assertLess(ratio, 0.60)                        # ~pi/6 for the ball-in-cube

    def test_cell_derived_boundary_is_the_display_surface(self):
        # this solid ships no explicit face set: the display surface is the
        # cell-derived boundary (interior faces cancel in pairs; TET4 faces are
        # already triangles, so fan-splitting is the identity)
        surf = display_surface(self.s.mesh)
        self.assertEqual(surf["mode"], "surface")
        self.assertEqual(self.s.mesh.n_faces_explicit, 0)
        faces, _areas = self.s.mesh.boundary_faces()
        self.assertEqual(len(surf["tris"]) // 3, len(faces))
        x = self.s.mesh.nodes_si                            # [m]
        self.assertGreater(float(np.ptp(x[:, 2])), 0.08)    # the ball spans z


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
        for it in range(1, N_ITERS + 1):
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
        self.assertEqual(tab["iterations"], list(range(1, N_ITERS + 1)))
        self.assertEqual(len(tab["metrics"]["mean"]), N_ITERS)
        lo, hi = global_range(self.s, "temperature", 0)
        # locked scale spans (nearly) the full analytic band of the field
        self.assertGreaterEqual(lo, 250.0 - 1e-9)
        self.assertLessEqual(hi, 350.0 + 1e-9)
        self.assertGreater(hi - lo, 70.0)


class SchemaShowcase(unittest.TestCase):
    """The demo aspects that survive the conversion: system metadata, region
    ids on the display surface, point clouds, and the Vector32 fallback."""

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

    def test_region_ids_align_with_triangles(self):
        surf = display_surface(self.s.mesh)
        regions = surf["regions"]
        self.assertEqual(len(regions), len(surf["tris"]) // 3)
        # the intentional solid splits its skin across x=0 into two hemisphere
        # region ids (-x half = 0, +x half = 1)
        self.assertTrue(set(int(r) for r in np.unique(regions)) <= {0, 1})

    def test_region_filter_reduces_surface(self):
        # the vendored extraction filters by owning element id; the GPU filter
        # (region uniform) and the JS mirror must agree with this predicate
        full = self.s.mesh.boundary_faces()
        reg = self.s.mesh.boundary_faces(region_id=1)       # +x hemisphere
        self.assertGreater(len(reg[0]), 0)
        self.assertLess(len(reg[0]), len(full[0]))

    def test_point_cloud_session_and_surface_mode(self):
        self.assertEqual(self.p.mesh.n_cells, 0)            # no connectivity
        surf = display_surface(self.p.mesh)
        self.assertEqual(surf["mode"], "points")
        vals = component_values(self.p.frame("temperature", 2), 0)
        self.assertEqual(vals.size, self.p.mesh.n_nodes)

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


if __name__ == "__main__":
    unittest.main(verbosity=2)
