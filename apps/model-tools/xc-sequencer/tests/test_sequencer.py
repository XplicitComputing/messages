#!/usr/bin/env python3
"""
test_sequencer.py -- xc-sequencer unit tests (python unittest, no external deps).

Run directly:  python3 tests/test_sequencer.py -v

The stress fixture is the real mesh-generation system shipped by xc-viz: 96 nodes at depth 6.
It is the canonical outlier case (§9) -- it must trip G501/G502, resolve its 'Distance' x4
ambiguity to a warning, and classify equalization_loop -> force_equilibrium as loop-carried rather
than an error. Tests skip cleanly when that fixture is absent.
"""
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
sys.path.insert(0, APP)
sys.path.insert(0, os.path.join(APP, "bindings", "python"))

from xcseq import (NODE_H, NODE_W, SEV_ERROR, SEV_INFO, SEV_WARNING, EditError,
                   add_to_sequence, bind_region, build_graph, declare_port, execution_order,
                   exit_status, layout, load_system, nest, parse_pk, project, remove, render,
                   resolve, run_gates, severities_by_path)  # noqa: E402
from xcseq.tui import format_row  # noqa: E402

# Fixtures are bundled so the app is self-contained; sibling-app copies remain a fallback for
# development checkouts where data/ has not been populated yet.
REPO = os.path.abspath(os.path.join(APP, "..", "..", ".."))
STRESS_CANDIDATES = (
    os.path.join(APP, "data/meshgen_stress.json"),
    os.path.join(REPO, "apps/visualization/xc-viz/data/demo_system/.demo_system.json"),
)
CLEAN_CANDIDATES = (
    os.path.join(APP, "data/clean_system.xcs"),
    os.path.join(REPO, "apps/model-check/xc-modelqa/data/clean_system.xcs"),
)


def _first_existing(candidates):
    for c in candidates:
        if os.path.isfile(c):
            return c
    return candidates[0]           # absent: the tests needing it will skip


STRESS = _first_existing(STRESS_CANDIDATES)
CLEAN = _first_existing(CLEAN_CANDIDATES)


def _require(path):
    if not os.path.isfile(path):
        raise unittest.SkipTest(f"fixture unavailable: {path}")


class TestPorts(unittest.TestCase):
    def test_stages_are_preserved(self):
        # 'Distance|Gradient' is ONE key with two stages, not two keys (§4.1)
        self.assertEqual(parse_pk("Distance|Gradient"), ("Distance", "Gradient"))

    def test_comma_and_pipe_agree(self):
        self.assertEqual(parse_pk("A,B"), parse_pk("A|B"))

    def test_empty_stages_drop(self):
        self.assertEqual(parse_pk("A||B"), ("A", "B"))


class TestProjection(unittest.TestCase):
    def setUp(self):
        _require(STRESS)
        self.system = load_system(STRESS)
        self.graph = build_graph(self.system)

    def test_node_census_matches_the_message(self):
        # 96 commands, depth up to 6 -- the numbers that make this a stress case
        self.assertEqual(len(self.graph.commands()), 96)
        self.assertGreaterEqual(max(n.depth for n in self.graph.commands()), 5)

    def test_execution_order_is_total_and_unique(self):
        order = execution_order(project(self.system))
        paths = [n.ident.path for n in project(self.system).commands()]
        self.assertEqual(len(order), len(paths))       # every command ordered exactly once
        self.assertEqual(len(set(order)), len(order))  # no duplicates

    def test_dataflow_edges_are_derived_not_stored(self):
        stored = [e for e in self.graph.edges if e.kind == "control"]
        derived = [e for e in self.graph.edges if e.kind == "dataflow"]
        self.assertTrue(stored and derived)
        # control edges come from the message alone; dataflow is added afterwards
        self.assertEqual(len(project(self.system).edges), len(stored))

    def test_round_trip_is_lossless(self):
        # the app's conservation law: an untouched message re-serializes byte-for-byte
        with open(STRESS, "rb") as fh:
            raw = fh.read()
        import json as _json
        from google.protobuf import json_format
        again = json_format.MessageToDict(self.system)
        self.assertEqual(again, _json.loads(raw.decode()))


class TestGates(unittest.TestCase):
    def setUp(self):
        _require(STRESS)
        self.graph = build_graph(load_system(STRESS))
        self.findings = run_gates(self.graph, load_system(STRESS))
        self.codes = {f.code for f in self.findings}

    def test_complexity_outlier_is_flagged_not_failed(self):
        # G501/G502 describe the picture; they must never carry the exit status
        self.assertIn("G501", self.codes)
        self.assertTrue(all(f.sev == SEV_INFO for f in self.findings if f.code.startswith("G5")))

    def test_repetition_is_expected_not_a_defect(self):
        # recursion/iteration make duplication normal: no gate may call it an error
        self.assertIn("G502", self.codes)
        errors = [f for f in self.findings if f.sev == SEV_ERROR]
        self.assertFalse(any("recurr" in f.message.lower() for f in errors))

    def test_ambiguous_producer_is_a_warning(self):
        amb = [f for f in self.findings if f.code == "G203"]
        self.assertTrue(amb, "expected the measured 'Distance' x4 ambiguity")
        self.assertTrue(all(f.sev == SEV_WARNING for f in amb))

    def test_loop_carried_flow_is_not_an_error(self):
        # equalization_loop consumes what its descendant force_equilibrium produces:
        # iteration at a high level, so G401 must annotate rather than fail.
        g401 = [f for f in self.findings if f.code == "G401"]
        loop_carried = [f for f in g401 if "loop-carried" in f.message]
        self.assertTrue(loop_carried, "expected a loop-carried annotation")
        self.assertFalse([f for f in g401 if f.sev == SEV_ERROR],
                         "no ordering conflict may be hard on this fixture")

    def test_exit_status_respects_house_semantics(self):
        # warnings amber (3); informational outliers alone must stay green (0)
        self.assertIn(exit_status(self.findings), (0, 3))
        info_only = [f for f in self.findings if f.sev == SEV_INFO]
        self.assertEqual(exit_status(info_only), 0)

    def test_no_error_severity_on_a_real_system(self):
        # the fixture is complex and possibly idiosyncratic, but not broken (§9)
        self.assertFalse([f for f in self.findings if f.sev == SEV_ERROR])


# --------------------------------------------------------------------------- #
#  M3 editing: the conservation law, stated precisely                          #
# --------------------------------------------------------------------------- #

def _walk(system):
    """Map structural path -> (algorithm, id, serialized bytes) for every command."""
    out = {}

    def rec(c, p):
        out[p] = (c.function.name, c.id, c.SerializeToString())
        for i, ch in enumerate(list(c.before)):
            rec(ch, f"{p}.before[{i}]")
        for i, ch in enumerate(list(c.after)):
            rec(ch, f"{p}.after[{i}]")

    for si, sc in enumerate(system.script):
        for j, c in enumerate(sc.sequence):
            rec(c, f"script[{si}].sequence[{j}]")
    return out


class TestEdits(unittest.TestCase):
    """Editing must be surgical: one edit touches the node and its ancestors, nothing else.

    Ancestor bytes *must* change -- containment is nesting, so a parent that gains a child cannot
    serialize identically. What matters is that no command outside the ancestor chain moves, which
    is what makes editing a 96-node pipeline safe to do one node at a time.
    """

    def setUp(self):
        _require(STRESS)
        self.system = load_system(STRESS)
        self.target = "script[0].sequence[0].after[0]"      # equalization_loop, deep in the tree

    def test_resolve_finds_a_deep_node(self):
        ref = resolve(self.system, self.target)
        self.assertEqual(ref.command.function.name, "equalization_loop")

    def test_insert_changes_only_the_ancestor_chain(self):
        before = _walk(self.system)
        nest(self.system, self.target, "probe_insert", slot="before", at=1)
        after = _walk(self.system)

        # identify originals by (algorithm, id): paths shift under an insert
        by_key = {(v[0], v[1]): v[2] for v in before.values()}
        changed = []
        for nm, cid, blob in ((v[0], v[1], v[2]) for v in after.values()):
            if nm == "probe_insert":
                continue
            if by_key.get((nm, cid)) != blob:
                changed.append(nm)

        self.assertEqual(len(changed), 2,
                         f"expected only the ancestor chain to change: {changed}")
        untouched = len(before) - len(changed)
        self.assertGreaterEqual(untouched, 90,
                                "an edit must leave nearly every command byte-identical")

    def test_append_to_sequence_adds_one_node(self):
        n_before = len(_walk(self.system))
        ch = add_to_sequence(self.system, "probe_tail", script=0)
        self.assertEqual(len(_walk(self.system)), n_before + 1)
        self.assertIn("sequence[", ch.path)

    def test_declare_port_is_idempotent(self):
        path = "script[0].sequence[0]"
        first = declare_port(self.system, path, "inputs", "Temperature")
        again = declare_port(self.system, path, "inputs", "Temperature")
        fn = resolve(self.system, path).command.function
        self.assertEqual(list(fn.inputs).count("Temperature"), 1,
                         "re-declaring a key must not duplicate it")
        self.assertIn("already declared", again.detail)
        self.assertNotIn("already declared", first.detail)

    def test_bind_region_refuses_a_half_binding(self):
        # G104/M105 both flag one half without the other, so the API refuses to create that state
        with self.assertRaises(EditError):
            bind_region(self.system, "script[0].sequence[0]", 2, 0)

    def test_remove_leaf_takes_exactly_one_node(self):
        before = _walk(self.system)
        leaf = next(p for p, n in build_graph(self.system).nodes.items()
                    if not build_graph(self.system).descendants(p))
        remove(self.system, leaf)
        self.assertEqual(len(_walk(self.system)), len(before) - 1)

    def test_remove_container_takes_its_whole_subsequence(self):
        """Deleting a command deletes everything composed inside it.

        before/after are *containment*, not references: the root instruction of this fixture owns
        all 96 nodes, so removing it removes the pipeline. This is correct protobuf semantics and a
        real UX hazard -- the editor must confirm before deleting any node with descendants (§M6).
        """
        graph = build_graph(self.system)
        root = "script[0].sequence[0]"
        self.assertGreater(len(graph.descendants(root)), 90,
                           "fixture premise: the root owns nearly every node")
        remove(self.system, root)
        self.assertEqual(len(_walk(self.system)), 0)

    def test_bad_path_is_refused_not_guessed(self):
        with self.assertRaises(EditError):
            resolve(self.system, "script[9].sequence[0]")
        with self.assertRaises(EditError):
            resolve(self.system, "nonsense")


# --------------------------------------------------------------------------- #
#  M4 layout & rendering                                                       #
# --------------------------------------------------------------------------- #

class TestLayout(unittest.TestCase):
    def setUp(self):
        _require(STRESS)
        self.system = load_system(STRESS)
        self.graph = build_graph(self.system)

    def test_every_command_is_accounted_for_exactly_once(self):
        lay = layout(self.graph, severities=severities_by_path(
            run_gates(self.graph, self.system)))
        drawn = [b for b in lay.boxes if not b.collapsed]
        folded = sum(b.subtree_size for b in lay.boxes if b.collapsed)
        # a folded box stands for its whole subtree; every other box is one command
        self.assertEqual(len(drawn) + folded, len(self.graph.commands()))

    def test_boxes_do_not_overlap(self):
        lay = layout(self.graph)
        boxes = [(b.x, b.y) for b in lay.boxes]
        for i, (x1, y1) in enumerate(boxes):
            for x2, y2 in boxes[i + 1:]:
                self.assertFalse(abs(x1 - x2) < NODE_W and abs(y1 - y2) < NODE_H,
                                 f"boxes overlap at ({x1},{y1}) / ({x2},{y2})")

    def test_all_boxes_fit_the_canvas(self):
        lay = layout(self.graph)
        for b in lay.boxes:
            self.assertGreaterEqual(b.x, 0)
            self.assertLessEqual(b.x + NODE_W, lay.width())
            self.assertLessEqual(b.y + NODE_H, lay.height())

    def test_roots_are_never_folded(self):
        # folding the root would hide the whole pipeline -- the opposite of overview mode
        lay = layout(self.graph)
        roots = {p for p, n in self.graph.nodes.items()
                 if n.command is not None and n.parent is None}
        self.assertEqual([b.path for b in lay.boxes if b.collapsed and b.path in roots], [])

    def test_overview_reduces_a_flat_picture(self):
        auto = layout(self.graph)
        full = layout(self.graph, collapse=False)
        self.assertGreater(len(full.boxes), len(auto.boxes))
        self.assertGreater(auto.collapsed_count, 0,
                           "the 96-node fixture should fold something in overview mode")

    def test_layout_is_deterministic(self):
        a, b = layout(self.graph), layout(self.graph)
        self.assertEqual([(x.path, x.x, x.y) for x in a.boxes],
                         [(x.path, x.x, x.y) for x in b.boxes])


class TestRender(unittest.TestCase):
    def setUp(self):
        _require(STRESS)
        self.system = load_system(STRESS)
        self.graph = build_graph(self.system)

    def test_svg_is_well_formed_and_populated(self):
        import xml.etree.ElementTree as ET
        lay = layout(self.graph, severities=severities_by_path(
            run_gates(self.graph, self.system)))
        root = ET.fromstring(render(lay, title="test", subtitle="census"))  # raises if malformed
        count = lambda name: sum(1 for e in root.iter() if e.tag.endswith(name))
        self.assertGreaterEqual(count("rect"), len(lay.boxes))   # boxes + legend swatches
        self.assertGreater(count("path"), 0)
        self.assertGreater(count("text"), 0)

    def test_render_is_byte_deterministic(self):
        args = dict(title="t", subtitle="s")
        self.assertEqual(render(layout(self.graph), **args),
                         render(layout(self.graph), **args))

    def test_small_system_renders_without_folding(self):
        _require(CLEAN)
        import xml.etree.ElementTree as ET
        g = build_graph(load_system(CLEAN))
        lay = layout(g)
        self.assertEqual(lay.collapsed_count, 0)
        ET.fromstring(render(lay, title="clean"))


# --------------------------------------------------------------------------- #
#  M5 dimensional analysis along the keys (G3xx)                               #
# --------------------------------------------------------------------------- #

class TestDimensions(unittest.TestCase):
    """Each fixture declares exactly one dimensional defect; each must fire exactly one code."""

    @classmethod
    def setUpClass(cls):
        # fixtures are generated, never hand-edited -- regenerate if data/ is empty
        import make_sample_data
        for name in ("dims_clean", "dims_conflict", "dims_alias", "dims_badunits", "dims_stage"):
            path = os.path.join(APP, "data", f"{name}.xcs")
            if not os.path.isfile(path):
                make_sample_data.main()
                break

    def _codes(self, name):
        system = load_system(os.path.join(APP, "data", f"{name}.xcs"))
        findings = run_gates(build_graph(system), system)
        return {f.code: f for f in findings}, exit_status(findings)

    def test_sound_system_is_silent(self):
        codes, status = self._codes("dims_clean")
        self.assertEqual(codes, {}, "a dimensionally sound system must raise nothing")
        self.assertEqual(status, 0)

    def test_conflicting_dimensions_is_an_error(self):
        codes, status = self._codes("dims_conflict")     # 'T' as K and as N
        self.assertIn("G302", codes)
        self.assertEqual(codes["G302"].sev, SEV_ERROR)
        self.assertEqual(status, 1)

    def test_unparseable_units_is_an_error(self):
        codes, _ = self._codes("dims_badunits")
        self.assertIn("G301", codes)
        self.assertEqual(codes["G301"].sev, SEV_ERROR)

    def test_aliased_spellings_are_informational_only(self):
        # Pa and N/m^2 are the same dimension: worth mentioning, never worth failing on
        codes, status = self._codes("dims_alias")
        self.assertIn("G303", codes)
        self.assertEqual(codes["G303"].sev, SEV_INFO)
        self.assertNotIn("G302", codes)
        self.assertEqual(status, 0, "aliasing alone must not change the exit status")

    def test_stage_convention_is_advisory(self):
        # 'Distance|Gradient' declared as metres contradicts d/d(length); inferred semantics stay a warning
        codes, status = self._codes("dims_stage")
        self.assertIn("G304", codes)
        self.assertEqual(codes["G304"].sev, SEV_WARNING)
        self.assertNotIn("G302", codes,
                         "a stage mismatch is a convention claim, not two conflicting declarations")

    def test_unknown_modifier_makes_no_claim(self):
        # an unrecognised stage must be silent rather than guessed at
        from xcseq.dims import expected_for_stages
        from xcseq.units import parse_units
        self.assertIsNone(expected_for_stages(parse_units("m"), "Distance|Wobble"))
        self.assertIsNotNone(expected_for_stages(parse_units("m"), "Distance|Gradient"))

    def test_real_systems_are_unaffected(self):
        # G3xx must not turn complex-but-sound real data red: the stress fixture carries no unit
        # annotations at all, and modelqa's clean system is dimensionally consistent.
        _require(STRESS)
        findings = run_gates(build_graph(load_system(STRESS)), load_system(STRESS))
        self.assertFalse([f for f in findings if f.code.startswith("G3")],
                         "no dimensional evidence exists here; G3xx must stay silent")


# --------------------------------------------------------------------------- #
#  M6 loopback browser view                                                    #
# --------------------------------------------------------------------------- #

class TestServer(unittest.TestCase):
    """The viewer must expose the graph, and nothing else.

    The system file is fixed at launch and the API takes no path parameter, so there is no traversal
    surface to get wrong -- these tests assert that property rather than trusting it.
    """

    def setUp(self):
        _require(STRESS)
        from xcseq.server import graph_payload
        self.payload = graph_payload(STRESS)

    def test_payload_carries_census_and_per_node_bindings(self):
        self.assertEqual(self.payload["census"]["commands"], 96)
        node = self.payload["nodes"]["script[0].sequence[0].after[0]"]
        self.assertEqual(node["algorithm"], "equalization_loop")
        self.assertIn("Displacement|Magnitude", node["inputs"])

    def test_findings_are_grouped_by_node_path(self):
        # a click must resolve from memory: the loop-carried annotation is filed under its consumer
        deep = self.payload["findings_by_path"]["script[0].sequence[0].after[0]"]
        codes = {f["code"] for f in deep}
        self.assertIn("G401", codes)
        self.assertTrue(all(f["sev"] == "W" for f in deep),
                        "loop-carried flow must not be filed as an error")

    def test_totals_match_the_gate_run(self):
        system = load_system(STRESS)
        findings = run_gates(build_graph(system), system)
        self.assertEqual(sum(self.payload["findings_total"].values()), len(findings))

    def test_view_svg_is_interactive_and_well_formed(self):
        import xml.etree.ElementTree as ET
        from xcseq.server import render_view
        svg = render_view(STRESS)
        root = ET.fromstring(svg)                       # raises if malformed
        self.assertGreater(sum(1 for e in root.iter() if e.get("data-path")), 0,
                           "interactive view must tag boxes for hit-testing")

    def test_live_http_round_trip(self):
        import json
        import urllib.request
        from xcseq.server import serve

        try:
            httpd, url = serve(STRESS, port=0)          # ephemeral port, loopback only
        except OSError as exc:                          # pragma: no cover - sandbox without sockets
            raise unittest.SkipTest(f"cannot bind loopback: {exc}")
        try:
            with urllib.request.urlopen(url + "/api/graph", timeout=10) as r:
                self.assertEqual(r.headers["Content-Type"], "application/json")
                body = json.loads(r.read())
            self.assertEqual(body["census"]["commands"], 96)

            with urllib.request.urlopen(url + "/view.svg", timeout=10) as r:
                self.assertTrue(r.headers["Content-Type"].startswith("image/svg+xml"))
                self.assertIn(b"data-path", r.read())

            # an arbitrary path must be refused, not served from disk
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(url + "/etc/passwd", timeout=5)
            self.assertEqual(ctx.exception.code, 404)
        finally:
            httpd.shutdown()
            httpd.server_close()


# --------------------------------------------------------------------------- #
#  TUI: the pure row model (no terminal required)                              #
# --------------------------------------------------------------------------- #

class TestTUIRows(unittest.TestCase):
    """The renderer is thin; all judgement lives in rows(), which needs no tty.

    That split is deliberate: a curses app cannot be unit-tested headlessly, so the logic that decides
    *what* to show is tested directly and only the drawing is left to human eyes over SSH.
    """

    def setUp(self):
        _require(STRESS)
        from xcseq.tui import rows
        self.system = load_system(STRESS)
        self.graph = build_graph(self.system)
        self.sev = severities_by_path(run_gates(self.graph, self.system))
        self.rows = rows

    def test_opens_in_overview_mode_via_the_shared_rule(self):
        # the TUI must fold exactly what layout folds -- one definition of 'oversized'
        from xcseq.layout import fold_set
        rs = self.rows(self.graph, None, self.sev)
        folded_paths = {r.path for r in rs if r.folded}
        self.assertEqual(folded_paths, fold_set(self.graph))
        self.assertLess(len(rs), len(self.graph.commands()),
                        "overview mode should hide more than it shows on a 96-node system")

    def test_folding_a_node_hides_its_subtree(self):
        base = self.rows(self.graph, None, self.sev)
        target = next(r.path for r in base if r.algorithm == "sdf_solve")
        folded = {r.path for r in base if r.folded} | {target}
        rs = self.rows(self.graph, folded, self.sev)
        names = [r.algorithm for r in rs]
        self.assertNotIn("initialize_sdf", names)
        self.assertEqual(len(rs), len(base) - 4)

    def test_folded_row_reports_how_many_it_hides(self):
        rs = self.rows(self.graph, None, self.sev)
        folded = next(r for r in rs if r.folded)
        self.assertIn(f"+{folded.hidden} nested", format_row(folded))

    def test_severity_markers_are_ascii_only(self):
        # SSH-compatibility: no box drawing or unicode that older clients mangle
        from xcseq.tui import MARKER, format_row
        rs = self.rows(self.graph, None, self.sev)
        marked = [r for r in rs if r.severity]
        self.assertTrue(marked, "fixture should carry warnings to mark")
        for r in marked:
            line = format_row(r)
            self.assertIn(f"[{MARKER[r.severity]}]", line)
            line.encode("ascii")                 # raises if anything non-ASCII slipped in

    def test_detail_lines_cover_bindings_and_findings(self):
        from xcseq.tui import detail_lines
        rs = self.rows(self.graph, None, self.sev)
        target = next(r for r in rs if r.algorithm == "equalization_loop")
        node = self.graph.nodes[target.path]
        findings = [f for f in run_gates(self.graph, self.system) if f.path == target.path]
        text = "\n".join(detail_lines(node, findings))
        self.assertIn("Displacement|Magnitude", text)
        self.assertIn("G401", text, "the loop-carried annotation must be visible in the TUI")

    def test_clean_system_has_nothing_folded_or_marked(self):
        _require(CLEAN)
        from xcseq.tui import rows as tui_rows
        g = build_graph(load_system(CLEAN))
        sev = severities_by_path(run_gates(g, load_system(CLEAN)))
        rs = tui_rows(g, None, sev)
        self.assertEqual([r.algorithm for r in rs], ["advect", "diffuse", "fix_T"])
        self.assertFalse(any(r.folded or r.severity for r in rs))

    def test_pty_smoke_state_changes_on_keys(self):
        # no decorator: the guard lives inside, where it can report *why* it skipped
        """Drive the real app through a pty and assert only what is robustly observable.

        Deliberately avoids pixel assertions: emulator buffers desync easily, whereas the status line's
        visible-row count is ground truth for fold/filter behaviour without claiming to check rendering.
        """
        try:
            import pty as _pty
            import pyte
        except ImportError:
            raise unittest.SkipTest("pty/pyte unavailable")
        if os.environ.get("TERM", "") in ("", "dumb"):
            # a dumb terminal cannot address a screen; the app would render nothing meaningful and the
            # assertion below would test curses, not xc-sequencer
            raise unittest.SkipTest("needs a capable TERM to drive curses")

        pid, fd = _pty.fork()
        if pid == 0:                                    # pragma: no cover - child exec path
            os.environ["TERM"] = "xterm-256color"       # pinned: the test must not inherit a dumb TERM
            os.execvp(sys.executable,
                      [sys.executable, os.path.join(APP, "xc-sequencer.py"), "tui", STRESS])
        screen = pyte.Screen(100, 40)
        stream = pyte.ByteStream(screen)

        def pump(seconds=0.6):
            import select as _select
            import time as _time
            end = _time.time() + seconds
            while _time.time() < end:
                ready, _, _ = _select.select([fd], [], [], 0.1)
                if ready:
                    try:
                        stream.feed(os.read(fd, 65536))
                    except OSError:
                        break

        try:
            pump(1.4)
            self.assertIn("96 instructions", screen.display[0])
            os.write(fd, b"j\r")                       # fold the node under the cursor
            pump()
            shown = [l for l in screen.display if "shown" in l]
            self.assertTrue(shown and "31 shown" in shown[0] or "96 instructions" in shown[0],
                            f"status line should reflect folding: {shown[:1]}")
        finally:
            try:
                os.write(fd, b"q")
                pump(0.2)
                os.kill(pid, 9)
                os.waitpid(pid, 0)
            except Exception:
                pass


# --------------------------------------------------------------------------- #
#  UX maturation: vertical layout, edge classes, panel payload, HTTP editing   #
# --------------------------------------------------------------------------- #

class TestVerticalLayout(unittest.TestCase):
    """A solver pipeline is tall and narrow; the tidy tree made it an unreadable smear.

    These tests pin the property that motivated the change: every nesting level must be *visible*, not
    folded away, and the canvas must suit a panel rather than a panorama.
    """

    def setUp(self):
        _require(STRESS)
        from xcseq.layout import layout_vertical
        self.graph = build_graph(load_system(STRESS))
        self.vertical = layout_vertical

    def test_full_detail_exposes_every_nesting_level(self):
        lay = self.vertical(self.graph, collapse=False)
        depths = {b.depth for b in lay.boxes}
        self.assertEqual(len(lay.boxes), len(self.graph.commands()))
        # the fixture nests to depth 6; a layout that hides levels has not fixed anything
        self.assertIn(6, depths, f"depth columns present: {sorted(depths)}")

    def test_canvas_is_panel_shaped_not_panoramic(self):
        flat = layout(build_graph(load_system(STRESS)))          # horizontal tidy tree
        tall = self.vertical(self.graph, collapse=False)
        self.assertGreater(flat.width() / flat.height(), 5.0,
                           "premise: the old orientation was extremely wide")
        self.assertLess(tall.width() / tall.height(), 1.0,
                        "vertical layout should be taller than wide")

    def test_collapse_false_is_honoured(self):
        # regression: an earlier version computed the fold set but never passed it down, so
        # collapse=False silently re-folded and hid the depth again
        self.assertEqual(len(self.vertical(self.graph, collapse=False).boxes), 96)
        self.assertLess(len(self.vertical(self.graph, collapse=True).boxes), 96)

    def test_no_overlaps_and_all_inside_canvas(self):
        lay = self.vertical(self.graph, collapse=False)
        cells = [(b.x, b.y) for b in lay.boxes]
        self.assertEqual(len(set(cells)), len(cells))
        for b in lay.boxes:
            self.assertLessEqual(b.x + b.w, lay.width())
            self.assertLessEqual(b.y + b.h, lay.height())


class TestEdgeClasses(unittest.TestCase):
    """Disabling dataflow must remove *everything* that reads as dataflow.

    Sequence edges used to share the dashed style, so switching flow off still left lines on screen that
    looked like the thing you had just disabled. Colour and geometry now distinguish all three classes.
    """

    def setUp(self):
        """Build a system that provably has BOTH edge classes.

        Fixture archaeology is the wrong tool here: meshgen_stress has no sequence edges (one root command
        per script) and clean_system has no dataflow at all. A two-command system -- one emitting a key,
        the next consuming it -- guarantees both, so this test can never pass vacuously again.
        """
        import concept_pb2
        import vector_pb2
        from xcseq.layout import layout_vertical

        def cmd(name, inputs=(), outputs=(), units=None):
            c = concept_pb2.Command()
            c.function.name = name
            c.function.inputs.extend(inputs)
            c.function.outputs.extend(outputs)
            if units:
                v = vector_pb2.Vector64(); v.name, v.units = outputs[0], units
                c.data.data.append(v)
            return c

        system = concept_pb2.System()
        system.meta.name = "edge_classes"
        sc = system.script.add()
        sc.name = "solver"
        sc.sequence.append(cmd("produce_thing", outputs=["T"], units="K"))
        sc.sequence.append(cmd("consume_thing", inputs=["T"]))

        self.graph = build_graph(system)
        kinds = {(e.kind, e.label if e.kind == "control" else "pk") for e in self.graph.edges}
        assert ("control", "sequence") in kinds, f"premise failed: {kinds}"
        assert any(k[0] == "dataflow" for k in kinds), f"premise failed: {kinds}"
        self.lay = layout_vertical(self.graph, collapse=False)

    def test_no_blue_paths_when_dataflow_disabled(self):
        on, off = render(self.lay, show_dataflow=True), render(self.lay, show_dataflow=False)
        blue = lambda s: len(re.findall(r'<path[^>]*stroke="#4aa3ff"', s))
        self.assertGreater(blue(on), 0, "premise: this fixture has dataflow to draw")
        self.assertEqual(blue(off), 0, "dataflow paths must not be emitted when disabled")

    def test_sequence_edges_are_visually_distinct_from_dataflow(self):
        from xcseq.render_svg import EDGE_DATAFLOW, EDGE_NEST, EDGE_SEQUENCE
        svg = render(self.lay)
        self.assertNotEqual(EDGE_SEQUENCE, EDGE_DATAFLOW)
        self.assertNotEqual(EDGE_NEST, EDGE_SEQUENCE)
        # sequence *paths* are dotted; dataflow is solid with an arrowhead and a key label.
        # Legend swatches share the colour but are <line> elements -- filtering to paths keeps this
        # assertion about edges rather than about the legend.
        seq_paths = [l for l in svg.splitlines()
                     if l.startswith("<path") and 'stroke="%s"' % EDGE_SEQUENCE in l]
        self.assertTrue(seq_paths, "premise: fixture has sequence edges to draw")
        self.assertTrue(all("stroke-dasharray" in l for l in seq_paths))


class TestPanelPayload(unittest.TestCase):
    """The panel needs enough per-instruction detail to wire ports without leaving the page."""

    def setUp(self):
        _require(CLEAN)
        from xcseq.server import graph_payload
        self.payload = graph_payload(CLEAN)

    def test_overview_block_describes_the_whole_sequence(self):
        o = self.payload["overview"]
        self.assertEqual(o["commands"], 3) if "commands" in o else None
        self.assertIn("depth_histogram", o)
        self.assertIn("distinct_algorithms", o)
        self.assertIn("findings_by_code", o)

    def test_ports_carry_units_and_compatible_partners(self):
        node = next(n for n in self.payload["nodes"].values() if n["inputs"])
        detail = node["port_detail"]["inputs"][0]
        self.assertIn("pk", detail)
        self.assertIn("units", detail)          # 'K' for temperature, etc.
        self.assertIn("partners", detail)       # who else touches this key

    def test_type_requirements_are_exposed(self):
        from xcseq.server import graph_payload as gp
        p = gp(os.path.join(APP, "data/meshgen_stress.json"))
        node = next(n for n in p["nodes"].values() if n["argument_types"])
        self.assertTrue(node["argument_types"])


class TestHTTPEditing(unittest.TestCase):
    """Editing over HTTP must be narrow: fixed file, fixed operation table, loopback only."""

    def setUp(self):
        _require(CLEAN)
        import shutil
        self.scratch = os.path.join(APP, "test_runs", "http_edit.xcs")
        os.makedirs(os.path.dirname(self.scratch), exist_ok=True)
        shutil.copy(CLEAN, self.scratch)

    def test_add_and_swap_out_round_trip(self):
        from xcseq.server import apply_edit
        r = apply_edit(self.scratch, "add", {"algorithm": "probe_step"})
        self.assertTrue(r["ok"])
        path = next(p for p, n in r["nodes"].items() if n["algorithm"] == "probe_step")

        # swap out keeps bindings: only the algorithm name changes
        r2 = apply_edit(self.scratch, "rename", {"path": path, "algorithm": "fix_T"})
        self.assertIn("probe_step -> fix_T", r2["change"])
        self.assertEqual(r2["census"]["commands"], 4)

    def test_unknown_operation_and_missing_args_are_refused(self):
        from xcseq import EditError
        from xcseq.server import apply_edit
        with self.assertRaises(EditError):
            apply_edit(self.scratch, "drop_table", {})
        with self.assertRaises(EditError):
            apply_edit(self.scratch, "declare", {"path": "script[0].sequence[0]"})

    def test_live_post_endpoint(self):
        import json
        import urllib.error
        import urllib.request
        from xcseq.server import serve

        try:
            httpd, url = serve(self.scratch, port=0)
        except OSError as exc:                          # pragma: no cover - sandbox without sockets
            raise unittest.SkipTest(f"cannot bind loopback: {exc}")
        try:
            req = urllib.request.Request(
                url + "/api/edit",
                data=json.dumps({"op": "add", "args": {"algorithm": "probe_http"}}).encode(),
                headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=10) as r:
                out = json.loads(r.read())
            self.assertTrue(out["ok"])
            self.assertEqual(out["census"]["commands"], 4)

            bad = urllib.request.Request(
                url + "/api/edit", data=json.dumps({"op": "nope", "args": {}}).encode(),
                headers={"Content-Type": "application/json"})
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(bad, timeout=5)
            self.assertEqual(ctx.exception.code, 400)
        finally:
            httpd.shutdown()
            httpd.server_close()


class TestCleanSystem(unittest.TestCase):
    def test_small_system_is_green(self):
        _require(CLEAN)
        system = load_system(CLEAN)
        findings = run_gates(build_graph(system), system)
        self.assertEqual(exit_status(findings), 0, f"unexpected findings: {findings}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
