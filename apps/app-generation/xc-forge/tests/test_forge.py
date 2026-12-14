"""Self-tests for xc-forge -- the app factory tests its own anvil.

The LLM layer is exercised against a local mock OpenAI-compatible server
(canned payloads, stalls, auth walls), so the whole suite runs deterministically
with no model, no network, and no contention for a single-slot backend. The
gates themselves run real subprocesses: generated apps are compiled, unit-
tested, installed into temporary apps-roots, and re-discovered by the mirrored
decy rules -- the conserved flow verified end to end.
"""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from xcforge import blueprint, contract, forge, gates          # noqa: E402
from xcforge.contract import AppContractError                   # noqa: E402
from xcforge.llm import (OpenAICompatLLM, extract_json, propose_slots,
                         strip_think)                           # noqa: E402
from xcforge.spec import (AppSpec, SpecError, load_spec,
                          save_spec, validate_spec)             # noqa: E402


def make_spec(**overrides) -> AppSpec:
    """A valid toy spec; tests override only what they exercise."""
    base = dict(name="xc-toy", category="testing",
                tagline="toy app for factory self-tests")
    base.update(overrides)
    return AppSpec(**base)


# ---------------------------------------------------------------------------
# mock OpenAI-compatible server: the single-slot constraint, solved locally
# ---------------------------------------------------------------------------

class _MockHandler(BaseHTTPRequestHandler):
    """Serves /v1/models and /v1/chat/completions from class-level state."""

    response_text = "{}"        # what chat returns as message content
    models_status = 200         # 401 simulates an auth wall
    stall_seconds = 0.0         # >0 simulates a busy single slot
    requests_seen: list[str] = []

    def log_message(self, *args):     # silence per-request stderr noise
        pass

    def _send(self, code: int, payload: bytes) -> None:
        try:
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            pass                        # client gave up first: the stall test

    def do_GET(self):                 # /v1/models probe surface
        if self.path.rstrip("/") == "/v1/models":
            if _MockHandler.models_status != 200:
                self._send(_MockHandler.models_status, b'{"error":"auth"}')
                return
            body = json.dumps({"data": [{"id": "mock-model"}]}).encode()
            self._send(200, body)
        else:
            self._send(404, b"{}")

    def do_POST(self):                # /v1/chat/completions
        length = int(self.headers.get("Content-Length", 0))
        self.rfile.read(length)
        _MockHandler.requests_seen.append(self.path)
        if _MockHandler.stall_seconds:
            time.sleep(_MockHandler.stall_seconds)   # slot busy: client times out
        body = json.dumps({"choices": [{"message":
                                          {"content": _MockHandler.response_text}}]}).encode()
        self._send(200, body)


class MockLLMServer:
    """Context manager running the mock on an ephemeral loopback port."""

    def __init__(self, response_text="{}", models_status=200, stall_seconds=0.0):
        _MockHandler.response_text = response_text
        _MockHandler.models_status = models_status
        _MockHandler.stall_seconds = stall_seconds
        _MockHandler.requests_seen = []
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _MockHandler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        host, port = self.httpd.server_address[:2]
        return f"http://{host}:{port}"

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()


def valid_slot_payload() -> str:
    """A well-formed slot proposal: prose + one good test + one broken-named."""
    return json.dumps({
        "tagline": "toy field toolkit, forged for the factory suite",
        "overview": "**xc-toy** reduces toy fields.",
        "extra_tests": [
            {"name": "test_toy_mean", "code":
                "def test_toy_mean(self):\n"
                "    from xctoy import field_stats\n"
                "    self.assertAlmostEqual(field_stats([1.0, 3.0])[\"mean\"], 2.0)\n"},
            {"name": "not-a-test-name", "code": "def bad(self): pass"},
        ],
    })


# ---------------------------------------------------------------------------
# contract & spec: the namespace rules (dimensional analysis of identifiers)
# ---------------------------------------------------------------------------

class TestContract(unittest.TestCase):
    def test_name_rules(self):
        self.assertTrue(contract.NAME_RE.match("xc-thermo"))
        self.assertTrue(contract.NAME_RE.match("xc-fieldlab"))
        for bad in ("thermo", "XC-Thermo", "xc-", "xc_thermo", "xc-9"):
            self.assertIsNone(contract.NAME_RE.match(bad), bad)

    def test_derive_package(self):
        self.assertEqual(contract.derive_package("xc-copilot"),
                         "xccopilot")
        ok, _ = contract.is_valid_module_name("xcthermo")
        self.assertTrue(ok)
        ok, reason = contract.is_valid_module_name("json")   # stdlib shadow
        self.assertFalse(ok)
        self.assertIn("shadows", reason)

    def test_readme_title_tagline_mirror(self):
        readme = ("# xc-thermo — thermophysical reduction\n\n"
                  "A *card* tagline for the deck.\n")
        title, tagline = contract.parse_readme_title_tagline(readme)
        self.assertEqual(title, "xc-thermo")          # em-dash split keeps name
        self.assertEqual(tagline, "A card tagline for the deck.")


# ---------------------------------------------------------------------------
# spec: validation at the door, TOML/JSON round trips
# ---------------------------------------------------------------------------

class TestSpec(unittest.TestCase):
    def test_valid_spec_passes(self):
        validate_spec(make_spec())

    def test_bad_names_rejected_with_reasons(self):
        with self.assertRaises(SpecError) as ctx:
            validate_spec(make_spec(name="Thermo", category="Analysis"))
        text = str(ctx.exception)
        self.assertIn("house pattern", text)
        self.assertIn("kebab-case", text)

    def test_stub_needs_help_builtin_does_not(self):
        validate_spec(make_spec(commands=[{"name": "info", "help": ""}]))
        with self.assertRaises(SpecError) as ctx:
            validate_spec(make_spec(
                commands=[{"name": "profile", "help": ""}]))
        self.assertIn("one-line help", str(ctx.exception))

    def test_toml_round_trip(self):
        spec = make_spec(commands=[{"name": "profile", "help": "radial stub"}])
        with tempfile.TemporaryDirectory() as d:
            path = save_spec(spec, os.path.join(d, "s.toml"))
            back = load_spec(path)
        self.assertEqual(back.name, spec.name)
        self.assertEqual(back.category, spec.category)
        self.assertEqual(back.command_names(), ["profile"])

    def test_json_round_trip_and_singular_command_key(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "s.json")
            save_spec(make_spec(), path)
            self.assertEqual(load_spec(path).name, "xc-toy")
            # TOML's [[command]] parses to the singular key: accepted too
            (Path(d) / "u.toml").write_text(
                'name = "xc-u"\ncategory = "cat"\n\n[[command]]\n'
                'name = "x"\nhelp = "y"\n', encoding="utf-8")
            try:
                spec = load_spec(Path(d) / "u.toml")
            except SpecError as exc:      # no tomllib (py<3.11): skip gracefully
                self.assertIn("tomllib", str(exc))
                return
            self.assertEqual(spec.command_names(), ["x"])


# ---------------------------------------------------------------------------
# blueprint & gates: the anvil and its verdicts
# ---------------------------------------------------------------------------

class TestBlueprintAndGates(unittest.TestCase):
    def test_render_then_structure_gate_passes(self):
        with tempfile.TemporaryDirectory() as d:
            app = Path(d) / "xc-toy"
            blueprint.render(make_spec(), app)
            results = gates.run_gates(app, name="xc-toy", package="xctoy",
                                      skip_unittests=True)
            by_name = {r.name: r for r in results}
            self.assertEqual(by_name["structure"].status, "pass",
                             by_name["structure"].details)
            self.assertTrue((app / "xc-toy.py").is_file())
            self.assertTrue((app / "xctoy" / "core.py").is_file())

    def test_coherence_gate_catches_directory_drift(self):
        with tempfile.TemporaryDirectory() as d:
            app = Path(d) / "xc-toy"
            blueprint.render(make_spec(), app)
            drifted = Path(d) / "xc-other"          # same tree, wrong name
            os.rename(app, drifted)
            result = gates.coherence_gate(drifted, name="xc-toy")
            self.assertEqual(result.status, "fail")
            self.assertTrue(any("disagrees" in x for x in result.details))

    def test_syntax_gate_catches_injected_breakage(self):
        with tempfile.TemporaryDirectory() as d:
            app = Path(d) / "xc-toy"
            blueprint.render(make_spec(), app)
            (app / "xctoy" / "broken.py").write_text("def f(:\n", encoding="utf-8")
            result = gates.syntax_gate(app)
            self.assertEqual(result.status, "fail")
            self.assertTrue(any("broken.py" in x for x in result.details))

    def test_unittests_gate_green_on_rendered_app(self):
        with tempfile.TemporaryDirectory() as d:
            app = Path(d) / "xc-toy"
            blueprint.render(make_spec(), app)
            result = gates.unittests_gate(app)
            self.assertEqual(result.status, "pass", result.details)

    def test_status_semantics(self):
        p = gates.GateResult("a", "pass")
        w = gates.GateResult("b", "warn")
        f = gates.GateResult("c", "fail")
        self.assertEqual(gates.exit_status([p, w]), gates.WARNING)   # 3 amber
        self.assertEqual(gates.exit_status([p, f]), gates.ERROR)     # red wins
        self.assertEqual(gates.exit_status([p, w]), gates.WARNING)
        self.assertEqual(gates.exit_status([]), gates.COMPLETE)


# ---------------------------------------------------------------------------
# LLM layer: extraction robustness + mock-server integration (no real model)
# ---------------------------------------------------------------------------

class TestLLMLayer(unittest.TestCase):
    def test_strip_think_variants(self):
        self.assertEqual(strip_think("a< think>hidden</think>b"), "ab")
        # spacing inside the tags varies by model; both forms must vanish
        self.assertEqual(strip_think("x < think> y </think> z"), "x  z")

    def test_extract_json_prose_wrapped_and_nested(self):
        reply = ('Sure! Here is the object {"a": {"b": 1}} and also '
                 '{"tagline": "t", "extra_tests": []} done.')
        obj = extract_json(reply, prefer_keys=("tagline",))
        self.assertEqual(obj["tagline"], "t")          # last preferred wins
        self.assertEqual(extract_json('{"x": 1}')["x"], 1)
        with self.assertRaises(Exception):
            extract_json("no json here at all")

    def test_propose_slots_adopts_valid_rejects_invalid(self):
        with MockLLMServer(response_text=valid_slot_payload()) as srv:
            client = OpenAICompatLLM(srv.url)
            result = propose_slots(client, make_spec())
        self.assertEqual(result["mode"], "llm")
        slots = result["slots"]
        self.assertIn("tagline", slots)
        self.assertEqual(len(slots.get("extra_tests", [])), 1)   # bad name dropped
        self.assertTrue(any("not-a-test-name" in r for r in result["rejected"]))

    def test_busy_single_slot_degrades_bounded(self):
        """A stalled server (the one-slot constraint) fails fast, not forever."""
        with MockLLMServer(stall_seconds=5.0) as srv:
            client = OpenAICompatLLM(srv.url, timeout=1.0)
            started = time.time()
            result = propose_slots(client, make_spec())
            elapsed = time.time() - started
        self.assertEqual(result["mode"], "offline")     # graceful degradation
        self.assertTrue(any("chat failed" in r for r in result["rejected"]))
        self.assertLess(elapsed, 4.0)                   # bounded by client timeout

    def test_auth_wall_degrades_but_explicit_key_fails(self):
        saved = os.environ.pop("OPENAI_API_KEY", None)   # determinism: no ambient key
        try:
            with MockLLMServer(models_status=401) as srv:
                client, note = forge.make_llm(server_url=srv.url)
                self.assertEqual(client.__class__.__name__, "OfflineLLM")
                self.assertIn("Bearer", note)          # degraded, not fatal
                with self.assertRaises(AppContractError):
                    # an explicitly rejected key is a configuration error: fail up front
                    forge.make_llm(server_url=srv.url, api_key="sk-wrong")
        finally:
            if saved is not None:
                os.environ["OPENAI_API_KEY"] = saved

    def test_unloaded_model_pin_fails_up_front(self):
        with MockLLMServer() as srv:
            client = OpenAICompatLLM(srv.url, model="definitely-not-loaded")
            problem = client.verify()
        self.assertIsNotNone(problem)
        self.assertIn("not loaded", problem)


# ---------------------------------------------------------------------------
# the conserved flow: generate (adopt/rollback) -> install -> discover
# ---------------------------------------------------------------------------

class TestForgeFlow(unittest.TestCase):
    def test_generate_offline_is_green_and_ledgered(self):
        with tempfile.TemporaryDirectory() as d:
            app = Path(d) / "xc-toy"
            summary = forge.generate_app(make_spec(), app, no_llm=True)
            self.assertEqual(summary["exit_code"], gates.COMPLETE,
                             gates.format_results(summary["results"]))
            manifest = gates.read_manifest(app)
            self.assertIsNotNone(manifest)
            self.assertEqual(manifest["llm"]["mode"], "offline")
            self.assertFalse((app / "tests" / "test_proposals.py").exists())

    def test_generate_adopts_llm_tests_when_suite_stays_green(self):
        payload = json.dumps({
            "tagline": "toy with a proposed test",
            "extra_tests": [{"name": "test_toy_mean", "code":
                "def test_toy_mean(self):\n"
                "    from xctoy import field_stats\n"
                "    self.assertAlmostEqual(field_stats([2.0, 4.0])[\"mean\"], 3.0)\n"}],
        })
        with MockLLMServer(response_text=payload) as srv:
            with tempfile.TemporaryDirectory() as d:
                app = Path(d) / "xc-toy"
                summary = forge.generate_app(make_spec(), app, server_url=srv.url)
                # assertions live INSIDE the temp scope: the tree must still exist
                self.assertEqual(summary["exit_code"], gates.COMPLETE,
                                 gates.format_results(summary["results"]))
                proposals = app / "tests" / "test_proposals.py"
                self.assertTrue(proposals.is_file())  # adopted: suite stayed green
                manifest = gates.read_manifest(app)
        self.assertIsNotNone(manifest)
        self.assertEqual(manifest["llm"]["mode"], "llm")
        self.assertIn("extra_tests", manifest["slots"]["adopted"])

    def test_failing_llm_test_is_rolled_back_not_fatal(self):
        """Compiles but fails at runtime -> gate red -> rollback -> warning only."""
        payload = json.dumps({
            "extra_tests": [{"name": "test_lie", "code":
                "def test_lie(self):\n"
                "    self.assertEqual(1, 2)   # compiles; the suite catches it\n"}],
        })
        with MockLLMServer(response_text=payload) as srv:
            with tempfile.TemporaryDirectory() as d:
                app = Path(d) / "xc-toy"
                summary = forge.generate_app(make_spec(), app, server_url=srv.url)
                # assertions live INSIDE the temp scope (see test above)
                self.assertFalse((app / "tests" / "test_proposals.py").exists())
                manifest = gates.read_manifest(app)
        self.assertIsNotNone(manifest)
        self.assertTrue(any("rolled back" in r for r in manifest["slots"]["rejected"]))
        ut = next(r for r in summary["results"] if r.name == "unittests")
        self.assertEqual(ut.status, "pass", ut.details)   # suite green after rollback

    def test_install_requires_ticket_and_gates(self):
        with tempfile.TemporaryDirectory() as d:
            app = Path(d) / "xc-toy"
            blueprint.render(make_spec(), app)          # staged WITHOUT manifest
            root = Path(d) / "apps-root"
            (root / "analysis").mkdir(parents=True)
            with self.assertRaises(AppContractError) as ctx:
                forge.install_app(app, apps_root=root)
            self.assertIn("forge_manifest.json", str(ctx.exception))

    def test_install_promotes_and_rediscovers(self):
        with tempfile.TemporaryDirectory() as d:
            app = Path(d) / "xc-toy"
            summary = forge.generate_app(make_spec(), app, no_llm=True)
            self.assertEqual(summary["exit_code"], gates.COMPLETE)
            root = Path(d) / "apps-root"
            installed = forge.install_app(app, apps_root=root)
            target = installed["target"]
            self.assertEqual(target, root / "testing" / "xc-toy")   # category folder
            self.assertTrue((target / "forge_manifest.json").is_file())
            manifest = gates.read_manifest(target)
            self.assertIsNotNone(manifest["installed"])  # ledger stamped at landing
            # the deck's own rules would find it: is_app + entry + card title
            self.assertTrue(contract.is_app_dir(target))
            self.assertEqual(contract.resolve_entry_script(target), "xc-toy.py")
            title, _ = contract.parse_readme_title_tagline(
                (target / "README.md").read_text(encoding="utf-8"))
            self.assertEqual(title, "xc-toy")
            # a second install refuses without --replace, and honors it with
            with self.assertRaises(AppContractError):
                forge.install_app(app, apps_root=root)
            again = forge.install_app(app, apps_root=root, replace=True)
            self.assertTrue(again["target"].is_dir())

    def test_resolve_apps_root_finds_the_deck(self):
        """Auto-detection walks up to the repo's apps/xc-hypervisor.py."""
        root = forge.resolve_apps_root()
        if root is None:      # running outside a checkout: guidance, not failure
            return
        self.assertTrue((root / "xc-hypervisor.py").is_file())


if __name__ == "__main__":
    unittest.main()
