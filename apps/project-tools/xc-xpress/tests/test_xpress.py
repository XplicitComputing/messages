"""Hermetic tests for xc-xpress: no server, no network, synthetic fixtures only."""
import contextlib
import io
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "bindings" / "python"))

from xpress.check import check_bundle  # noqa: E402
from xpress.cli import build_bundle, main  # noqa: E402
from xpress.diff import diff_bundles  # noqa: E402
from xpress.inventory import inventory  # noqa: E402
from xpress.sample import build_clean_tree, build_sample_tree  # noqa: E402
from xpress.spec import load_spec, resolve_formats  # noqa: E402
from xpress.units import UnitsError, parse_units  # noqa: E402
import concept_pb2  # noqa: E402


def _quiet(func, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return func(*args, **kwargs)


class TestUnits(unittest.TestCase):
    def test_bracket_and_bare_agree(self):
        self.assertEqual(parse_units("[m]"), parse_units("m"))
        self.assertEqual(parse_units("[ ]"), {})
        self.assertEqual(parse_units("kg/(m s^3 K)"),
                         {"kg": 1, "m": -1, "s": -3, "K": -1})
        self.assertEqual(parse_units("m s^-1"), {"m": 1, "s": -1})

    def test_malformed_raises(self):
        with self.assertRaises(UnitsError):
            parse_units("m ^")


class TestInventory(unittest.TestCase):
    def test_sample_tree_census(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            tree = build_sample_tree(Path(tmp) / "Demo")
            model = inventory(tree)
            self.assertEqual([n.structural_path for n in model.nodes],
                             ["Demo", "Demo/SubA", "Demo/SubB"])
            sub_a = model.nodes[1]
            self.assertEqual(sub_a.geometry[0].counts["nodes"]["count"], 4)
            self.assertEqual(sub_a.geometry[0].counts["cells"]["count"], 1)
            # Tetra: 4 records match both node and face counts -> honestly ambiguous.
            self.assertTrue(all(f.association == "unclassified" for f in sub_a.fields))
            self.assertIn("X404", {f.code for f in model.findings})

    def test_clean_tree_classifies_node_indexed(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            tree = build_clean_tree(Path(tmp) / "Clean")
            model = inventory(tree)
            self.assertEqual(model.nodes[0].fields[0].association, "node-indexed")
            self.assertEqual(model.findings, [])


class TestBuild(unittest.TestCase):
    def test_format_flag_selects_html_only(self):
        import tempfile
        from xpress.spec import ReportSpec
        with tempfile.TemporaryDirectory() as tmp:
            tree = build_clean_tree(Path(tmp) / "Clean")
            out = Path(tmp) / "_reports" / "h"
            self.assertEqual(_quiet(build_bundle, tree, ReportSpec(), out,
                                    cli_formats=["html"]), 0)
            self.assertTrue((out / "report.html").exists())
            self.assertFalse((out / "report.md").exists())
            self.assertFalse((out / "report.txt").exists())
            self.assertTrue((out / "systems" / "Clean.html").exists())

    def test_all_formats_parity_and_links(self):
        import tempfile
        from xpress.spec import ReportSpec
        with tempfile.TemporaryDirectory() as tmp:
            tree = build_sample_tree(Path(tmp) / "Demo")
            out = Path(tmp) / "_reports" / "all"
            _quiet(build_bundle, tree, ReportSpec(), out)
            for name in ("report.txt", "report.md", "report.html"):
                text = (out / name).read_text(encoding="utf-8")
                self.assertIn("Demo/SubA", text)
                self.assertIn("Distance", text)
            self.assertTrue(all(b < 128 for b in (out / "report.txt").read_bytes()))
            for slug in ("Demo", "Demo_SubA", "Demo_SubB"):
                for ext in (".txt", ".md", ".html"):
                    self.assertTrue((out / "systems" / f"{slug}{ext}").exists(), slug + ext)
            # Markdown links to system pages and source assets; HTML too.
            md = (out / "report.md").read_text(encoding="utf-8")
            self.assertIn("(systems/Demo_SubA.md)", md)
            html = (out / "report.html").read_text(encoding="utf-8")
            self.assertIn('href="systems/Demo_SubA.html"', html)
            self.assertEqual([f for f in check_bundle(out) if f.code == "X505"], [])

    def test_determinism(self):
        import tempfile
        from xpress.spec import ReportSpec
        with tempfile.TemporaryDirectory() as tmp:
            tree = build_sample_tree(Path(tmp) / "Demo")
            outs = []
            for tag in ("a", "b"):
                out = Path(tmp) / tag / "_reports" / "r"
                _quiet(build_bundle, tree, ReportSpec(), out)
                outs.append(out)
            def snapshot(d):
                return {str(p.relative_to(d)): p.read_bytes()
                        for p in sorted(d.rglob("*")) if p.is_file()}
            self.assertEqual(snapshot(outs[0]), snapshot(outs[1]))

    def test_check_detects_tamper(self):
        import tempfile
        from xpress.spec import ReportSpec
        with tempfile.TemporaryDirectory() as tmp:
            tree = build_clean_tree(Path(tmp) / "Clean")
            out = Path(tmp) / "_reports" / "r"
            _quiet(build_bundle, tree, ReportSpec(), out)
            self.assertEqual(check_bundle(out), [])
            xcs = tree / "Clean.xcs"
            data = bytearray(xcs.read_bytes()); data[-1] ^= 0xFF
            xcs.write_bytes(bytes(data))
            self.assertIn("X504", {f.code for f in check_bundle(out)})

    def test_cfg_formats_and_unknown_key(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "report.cfg"
            cfg.write_text("format.html=false\nbogus.key=1\n", encoding="utf-8")
            spec, findings = load_spec(cfg)
            self.assertNotIn("html", resolve_formats(None, spec))
            self.assertIn("X501", {f.code for f in findings})

    def test_diff_detects_constant_change(self):
        import tempfile
        from xpress.spec import ReportSpec
        with tempfile.TemporaryDirectory() as tmp:
            tree = build_sample_tree(Path(tmp) / "Demo")
            a, b = Path(tmp) / "a", Path(tmp) / "b"
            _quiet(build_bundle, tree, ReportSpec(), a)
            self.assertEqual(diff_bundles(a, a), [])
            xcs = tree / "SubA" / "SubA.xcs"
            msg = concept_pb2.System(); msg.ParseFromString(xcs.read_bytes())
            for ch in msg.physical_constants.data:
                if ch.name == "Temperature|Reference":
                    del ch.values[:]; ch.values.append(999.0)
            xcs.write_bytes(msg.SerializeToString())
            _quiet(build_bundle, tree, ReportSpec(), b)
            self.assertTrue(any("Temperature|Reference" in line
                                for line in diff_bundles(a, b)))

    def test_unparseable_root_exits_1(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "Bad.xcs"
            bad.write_bytes(b"\xff\xfe not a protobuf stream")
            self.assertEqual(_quiet(main, ["info", str(bad)]), 1)

    def test_cli_build_with_spec(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            tree = build_clean_tree(Path(tmp) / "Clean")
            cfg = Path(tmp) / "report.cfg"
            cfg.write_text("format.html=false\n", encoding="utf-8")
            out = Path(tmp) / "_reports" / "cli"
            self.assertEqual(_quiet(main, ["build", str(tree), "--spec", str(cfg),
                                           "--out", str(out)]), 0)
            self.assertTrue((out / "report.md").exists())
            self.assertFalse((out / "report.html").exists())


if __name__ == "__main__":
    unittest.main()
