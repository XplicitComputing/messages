"""Round-trip and dialect tests for xcl.cfg (the platform *.cfg convention)."""
import sys, unittest
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))
from xcl import cfg


class TestDialect(unittest.TestCase):
    def test_clean_file_round_trips_byte_stable(self):
        text = "gate.mesh.required=true\nqoi.criterion.max_coolant=1250.0\n"
        c = cfg.parse(text)
        self.assertEqual(c.findings, [])
        self.assertEqual(c.dump(), text)

    def test_space_around_separator_is_flagged_not_fatal(self):
        c = cfg.parse("key = value\n")
        codes = [f.code for f in c.findings]
        self.assertIn("C101", codes)      # space before '='
        self.assertIn("C102", codes)      # space after  '='
        self.assertEqual(c.get("key"), "value")   # still readable

    def test_duplicate_key_flagged_and_last_wins(self):
        c = cfg.parse("rho=1.0\nrho=1.225\n")
        self.assertIn("C110", [f.code for f in c.findings])
        self.assertEqual(c.get_double("rho"), 1.225)

    def test_comments_and_blanks_ignored(self):
        c = cfg.parse("# header\n; also comment\n\na=1\n")
        self.assertEqual(list(c.keys()), ["a"])

    def test_typed_accessors_with_defaults(self):
        c = cfg.parse("n=0x10\nx=2.5\nenable=yes\nmissing=\n")
        self.assertEqual(c.get_int("n"), 16)
        self.assertEqual(c.get_double("x"), 2.5)
        self.assertTrue(c.get_bool("enable"))
        self.assertEqual(c.get_int("absent", 7), 7)

    def test_bad_number_records_finding_and_default(self):
        c = cfg.parse("rho=heavy\n")
        self.assertEqual(c.get_double("rho", -1.0), -1.0)
        self.assertIn("C121", [f.code for f in c.findings])

    def test_dotted_namespace_prefix_lookup(self):
        c = cfg.parse("gate.mesh.required=true\ngate.model.strict=false\nother=1\n")
        self.assertEqual(c.prefix("gate"), {"mesh.required": "true", "model.strict": "false"})


class TestVariablesBridge(unittest.TestCase):
    """cfg <-> concept.proto Variables, the schema's own view of a cfg file."""

    def setUp(self):
        from xcl import schema                       # app-local bindings, house convention
        self.concept = schema.module("concept")

    def test_projection_is_typed_and_deterministic(self):
        c = cfg.parse("zeta=0.7\nrho=1.225\nlabel=cold-wall\nn_steps=400\n")
        v = cfg.to_variables(c)
        self.assertEqual(sorted(v.int_names), ["n_steps"])
        self.assertEqual(sorted(v.double_names), ["rho", "zeta"])
        self.assertEqual(list(v.string_names), ["label"])

    def test_round_trip_preserves_values(self):
        c = cfg.parse("a=1\nb=2.5\nc=text\n")
        back = cfg.from_variables(cfg.to_variables(c))
        self.assertEqual(back.get_int("a"), 1)
        self.assertEqual(back.get_double("b"), 2.5)
        self.assertEqual(back.get_string("c"), "text")


if __name__ == "__main__":
    unittest.main(verbosity=2)
