"""Identity and digest tests, run against the repository's real XC artifacts."""
import sys, unittest
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
REPO = APP.parents[2]/"fixtures"                     # bundle: fixtures mirror repo paths
sys.path.insert(0, str(APP))
from xcl import identity, schema


class TestVolatileDerivation(unittest.TestCase):
    """The exclusion set must come from the schema's own annotations."""

    def test_annotations_are_read_from_protos(self):
        v = identity.annotated_volatile(APP/"schema")   # what this app actually ships
        self.assertIn("Meta.uid", v)                 # "valid only within a given session"
        self.assertIn("Meta.children", v)            # "only good within a given session"
        self.assertIn("Command.id", v)               # "only valid within a server session"

    def test_persistent_name_is_never_excluded(self):
        self.assertNotIn("Meta.name", identity.volatile_paths())

    def test_message_valued_fields_are_never_excluded_wholesale(self):
        # System.meta's comment says "some of which is non-persistent"; dropping the
        # field would erase every name, unit and series from a model's identity.
        self.assertNotIn("System.meta", identity.volatile_paths())

    def test_a_name_change_changes_model_identity(self):
        import copy
        msg = schema.load(REPO/"apps/model-check/xc-modelqa/data/clean_system.xcs").msg
        renamed = copy.deepcopy(msg); renamed.meta.name = "clean_system_revB"
        self.assertNotEqual(identity.semantic_digest(msg), identity.semantic_digest(renamed))


class TestSemanticDigest(unittest.TestCase):
    """Byte identity vs model identity -- the distinction drift analysis lives on."""

    def setUp(self):
        self.path = REPO/"apps/model-check/xc-modelqa/data/clean_system.xcs"
        self.msg = schema.load(self.path).msg

    def test_digest_is_stable_across_reparse(self):
        again = schema.load(self.path).msg
        self.assertEqual(identity.semantic_digest(self.msg), identity.semantic_digest(again))

    def test_session_state_does_not_change_model_identity(self):
        import copy
        mutated = copy.deepcopy(self.msg)
        mutated.meta.uid = 987654321                 # session handle
        mutated.meta.iteration = 42                  # progress counter
        mutated.meta.created = 1700000000            # wall clock
        for cmd in _all_commands(mutated):           # runtime ids and counters
            cmd.id, cmd.exec_count, cmd.progress, cmd.msg = 5, 99, 0.5, "running"
        self.assertEqual(identity.semantic_digest(self.msg), identity.semantic_digest(mutated))

    def test_physical_constant_change_does_change_identity(self):
        import copy
        mutated = copy.deepcopy(self.msg)
        mutated.physical_constants.data[0].values[0] *= 2      # rho doubled -- a real change
        self.assertNotEqual(identity.semantic_digest(self.msg), identity.semantic_digest(mutated))


def _all_commands(system, seen=None):
    """Every Command reachable through script sequences and before/after nesting."""
    seen = [] if seen is None else seen
    for script in system.script:
        stack = [script]
        while stack:
            s = stack.pop()
            seen.extend(s.sequence)
            for nxt in (s.before, s.after):
                if nxt.ListFields():
                    stack.append(nxt)
    return seen


class TestRealArtifacts(unittest.TestCase):
    def test_extension_convention_holds(self):
        sysm = schema.load(REPO/"apps/copilot/xc-copilot/data/plate_flow_complete.xcs")
        self.assertEqual((sysm.kind, sysm.module), ("System", "concept"))
        topo = schema.load(REPO/"apps/exchange/xc-xfer/test_runs/cycle/cycle.xcg")
        self.assertEqual(topo.kind, "Topology")
        vec = schema.load(REPO/"apps/data-review/xc-fieldlab/data/linear_T.xco")
        self.assertEqual(vec.kind, "Vector64")

    def test_system_identity_reads_name_uid_and_units(self):
        p = REPO/"apps/model-check/xc-modelqa/data/clean_system.xcs"
        ident = identity.system_identity(p)
        self.assertEqual(ident.name, "clean_system")
        self.assertTrue(ident.qualified_name.endswith("/clean_system"))
        self.assertIsNotNone(ident.length_units)     # 2 == mm in this fixture

    def test_artifact_key_is_deterministic(self):
        p = REPO/"apps/data-review/xc-fieldlab/data/uniform_v.xco"
        a, b = identity.key_for(p), identity.key_for(p)
        self.assertEqual(a, b)
        self.assertEqual(len(a.byte_sha256), 64)


class TestUidRegistry(unittest.TestCase):
    def test_collision_is_reported_not_hidden(self):
        reg = identity.UidRegistry()
        reg.observe(1001, "serverA/wing")
        reg.observe(1001, "serverB/fuselage")        # same handle, two names
        self.assertEqual(reg.collisions(), {1001: ("serverA/wing", "serverB/fuselage")})

    def test_latest_handle_wins_for_a_name(self):
        reg = identity.UidRegistry()
        reg.observe(7, "dir/sys"); reg.observe(8, "dir/sys")
        self.assertEqual(reg.handle_for("dir/sys"), 8)


if __name__ == "__main__":
    unittest.main(verbosity=2)
