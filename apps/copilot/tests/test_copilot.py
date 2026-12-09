# xc-copilot unit tests (hermetic: no LLM server, no network)
import json
import math
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.normpath(os.path.join(HERE, ".."))
sys.path.insert(0, APP)
sys.path.insert(0, os.path.join(APP, "bindings", "python"))

import concept_pb2   # generated XC-Messages binding (see bindings/python)
import spatial_pb2  # generated XC-Messages binding (see bindings/python)

from xccopilot import (OfflineLLM, apply_plan, build_brief, load_system,
                       plan_setup, review_project, review_system, save_system,
                       status_of)
from xccopilot.llm import LLMError, extract_json, strip_think
from xccopilot.schema_doc import plausibility
import make_sample_data as msd

N_PASS = 0


def check(name, ok, detail=""):
    global N_PASS
    assert ok, f"FAIL {name}: {detail}"
    N_PASS += 1
    print(f"[PASS] {name}")


# --------------------------------------------------------------------------- #
#  LLM output parsing                                                          #
# --------------------------------------------------------------------------- #
LT, SP = chr(60), chr(32)  # tag chars built at runtime (see strip_think docstring)
_open_sp, _close_sp = LT + SP + 'think>', LT + SP + '/think>'
_open_ns, _close_ns = LT + 'think>', LT + '/think>'
check("llm.strip_think.spaced", strip_think(_open_sp + 'rambling' + _close_sp + 'hello') == 'hello',
      repr(strip_think(_open_sp + 'rambling' + _close_sp + 'hello')))
check("llm.strip_think.unspaced", strip_think(_open_ns + 'rambling' + _close_ns + 'hello') == 'hello',
      repr(strip_think(_open_ns + 'rambling' + _close_ns + 'hello')))
check("llm.extract_plain", extract_json('{"a": 1}') == {"a": 1})
check("llm.extract_fenced", extract_json('```json\n{"a": [1, 2]}\n```') == {"a": [1, 2]})
check("llm.extract_prose", extract_json('Sure! Here is the plan: {"fills": {"x": 1}} hope that helps',
      prefer_keys=("fills",)) == {"fills": {"x": 1}})
check("llm.extract_parroted", extract_json(
      'context {"name": "m"} then answer {"fills": {"x": 2}, "questions": []}',
      prefer_keys=("fills", "questions")) == {"fills": {"x": 2}, "questions": []})
check("llm.extract_nested", extract_json('{"a": {"b": "}"}, "c": 2}') == {"a": {"b": "}"}, "c": 2})
try:
    extract_json('no json here')
    check("llm.extract_none", False, "expected LLMError")
except LLMError:
    check("llm.extract_none", True)

# --------------------------------------------------------------------------- #
#  plausibility gate (dimensional analysis made operational)                   #
# --------------------------------------------------------------------------- #
ok, units = plausibility("rho", 1.225)
check("plaus.rho_air", ok and units == "kg/m^3", f"{ok} {units}")
ok, msg = plausibility("rho", 1e9)   # g/cm^3 entered as kg/m^3
check("plaus.rho_unit_slip", not ok and "kg/m^3" in msg, msg)
ok, _ = plausibility("U_inf", 10.0)
check("plaus.U_inf_10ms", ok)
ok, msg = plausibility("U_inf", 1e9)
check("plaus.U_inf_unit_slip", not ok, msg)
ok, _ = plausibility("unknown_key_xyz", 3.7)   # unknown keys: generic band
check("plaus.unknown_key", ok)
ok, _ = plausibility("rho", float("nan"))
check("plaus.nan_rejected", not ok)

# --------------------------------------------------------------------------- #
#  fixtures (regenerated in a temp dir so the test is self-contained)         #
# --------------------------------------------------------------------------- #
TMP = tempfile.mkdtemp(prefix="copilot_test_")
msd.write_quad_grid(os.path.join(TMP, "flat_plate.xcg"), "flat_plate",
                    nx=10, ny=4, extent=(1.0, 0.4),
                    region_fn=lambda i, j: msd._plate_regions(i, j, 10, 4),
                    length_units=2)
msd.write_partial_system(os.path.join(TMP, "partial.xcs"))
msd.write_complete_system(os.path.join(TMP, "complete.xcs"))
msd.write_twin_project(os.path.join(TMP, "twin"))
msd.write_broken_project(os.path.join(TMP, "broken"))

# --------------------------------------------------------------------------- #
#  brief: content + references                                                 #
# --------------------------------------------------------------------------- #
sys_msg = load_system(os.path.join(TMP, "partial.xcs"))
b = build_brief(sys_msg, base_dir=TMP)
check("brief.name", b.name == "flat_plate_2d", b.name)
check("brief.units_meta", b.length_units == 2 and b.unit_source == "meta",
      f"{b.length_units} {b.unit_source}")
g = b.geometry[0]
check("brief.geo_nodes", g.n_nodes == 55, str(g.n_nodes))          # (10+1)*(4+1)
check("brief.geo_cells", g.element_counts.get("QUAD4") == 40, str(g.element_counts))
check("brief.geo_regions", g.region_ids == [0, 1, 2, 3], str(g.region_ids))
check("brief.geo_bounds_local",
      g.bounds_local is not None and math.isclose(g.bounds_local[1][0], 1.0)
      and math.isclose(g.bounds_local[1][1], 0.4), str(g.bounds_local))
check("brief.geo_bounds_si",  # meters declared: SI bounds == local bounds
      g.bounds_si is not None and math.isclose(g.bounds_si[1][1], 0.4), str(g.bounds_si))
check("brief.geo_units", g.length_units == 2 and g.unit_source == "grid_control",
      f"{g.length_units} {g.unit_source}")
check("brief.vars_valueless", b.variables["double"]["U_inf"]["value"] is None
      and b.variables["double"]["L_plate"]["value"] is None, str(b.variables))
check("brief.model_no_dofs", b.models[0]["dofs"] == [], str(b.models))

# NaN placeholder reads back as a gap (idempotent setup)
s_nan = concept_pb2.System()
s_nan.meta.name = "nan_check"
v = s_nan.script.add().variables
v.double_names.append("U_inf")
v.double_values.append(float("nan"))
b_nan = build_brief(s_nan, base_dir=TMP)
check("brief.nan_is_gap", b_nan.variables["double"]["U_inf"]["value"] is None,
      str(b_nan.variables))

# --------------------------------------------------------------------------- #
#  setup: offline plan + placeholder policy                                    #
# --------------------------------------------------------------------------- #
plan = plan_setup(b, OfflineLLM())
qfields = {q["field"] for q in plan.questions}
check("setup.gap_list", qfields == {"variables.double.U_inf", "variables.double.L_plate",
                                    "model.incompressible_flow.dofs"}, str(qfields))
check("setup.no_fills_offline", not plan.fills and not plan.llm_used)

out, log = apply_plan(sys_msg, plan)   # no answers: placeholders only
v = out.script[0].variables
check("setup.placeholder_aligned",
      len(v.double_names) == len(v.double_values) == len(v.double_descriptions) == 2,
      f"{list(v.double_names)} {list(v.double_values)}")
check("setup.placeholder_nan",
      all(math.isnan(x) for x in v.double_values), str(list(v.double_values)))
check("setup.placeholder_descs_kept",
      list(v.double_descriptions) == ["freestream velocity, m/s", "plate length, m"],
      str(list(v.double_descriptions)))
check("setup.log_marks_placeholders",
      any("placeholder; unfilled" in line for line in log), str(log))

# answers win and land in the right slots (order preserved)
answers = {"variables.double.U_inf": "10.0", "variables.double.L_plate": "1.0",
           "model.incompressible_flow.dofs": ["u", "v", "p"]}
out2, log2 = apply_plan(sys_msg, plan, answers)
v2 = out2.script[0].variables
check("setup.answers_typed", list(v2.double_values) == [10.0, 1.0], str(list(v2.double_values)))
check("setup.answers_order", list(v2.double_names) == ["U_inf", "L_plate"], str(list(v2.double_names)))
check("setup.dofs_applied", list(out2.models[0].dofs) == ["u", "v", "p"], str(list(out2.models[0].dofs)))

# a unit slip in an answer is refused; the slot stays a placeholder
out3, log3 = apply_plan(sys_msg, plan, {"variables.double.U_inf": "1e9"})
v3 = out3.script[0].variables
check("setup.unit_slip_rejected", any("REJECTED" in line for line in log3), str(log3))
check("setup.unit_slip_stays_nan", math.isnan(v3.double_values[0]), str(list(v3.double_values)))

# idempotency: a second pass over the completed file asks only what is still open
b2 = build_brief(out2, base_dir=TMP)
plan2 = plan_setup(b2, OfflineLLM())
check("setup.idempotent", not any(q["field"].startswith("variables.double.")
                                  for q in plan2.questions), str(plan2.questions))

# --------------------------------------------------------------------------- #
#  review: deterministic gates                                                 #
# --------------------------------------------------------------------------- #
sys_c = load_system(os.path.join(TMP, "complete.xcs"))
f, _ = review_system(sys_c, base_dir=TMP)
check("review.complete_clean", status_of(f) == 0,
      str([(x.check, x.severity) for x in f]))

f, _ = review_system(out2, base_dir=TMP)   # LLM-completed partial: clean
check("review.completed_partial_clean", status_of(f) == 0,
      str([(x.check, x.severity) for x in f]))

# NaN placeholder -> warning (unfilled), not an error
f_nan, _ = review_system(s_nan, base_dir=TMP)
codes = {x.check for x in f_nan}
check("review.nan_unfilled_warning", "D5-unfilled-variable" in codes and status_of(f_nan) == 3,
      str([(x.check, x.severity) for x in f_nan]))

findings, _ = review_project(os.path.join(TMP, "twin"))
check("review.twin_resolves", all(status_of(v) == 0 for v in findings.values()),
      str({k: [(x.check, x.severity) for x in v] for k, v in findings.items()}))

findings_b, _ = review_project(os.path.join(TMP, "broken"))
codes_b = {x.check for v in findings_b.values() for x in v}
for expected in ("D2-missing-reference", "D3-unit-mismatch", "D5-duplicate-names",
                 "D5-non-finite", "D7-dangling-coupling"):
    check(f"review.broken.{expected}", expected in codes_b, str(sorted(codes_b)))
check("review.broken_exit1", all(status_of(v) == 1 for v in findings_b.values()))

# ragged arrays (hand-corrupted file) are an error
s_rag = concept_pb2.System()
s_rag.meta.name = "ragged"
v = s_rag.script.add().variables
v.double_names.extend(["a", "b"])
v.double_values.append(1.0)
f_rag, _ = review_system(s_rag, base_dir=TMP)
check("review.ragged_error", any(x.check == "D5-ragged-variables" for x in f_rag),
      str([x.check for x in f_rag]))


# weaker models omit optional JSON keys: the semantic pass must still return
# a non-empty, honest summary line (and keep the advisory cap)
class _StubLLM:
    def __init__(self, payload):
        self.payload = payload

    def chat_json(self, system, user, prefer_keys=None):
        return self.payload


f_s, sum_s = review_system(sys_c, base_dir=TMP,
                           llm=_StubLLM({"findings": [
                               {"severity": "error", "check": "llm-x",
                                "message": "regime looks laminar"}]}))
check("review.llm_summary_derived", bool(sum_s) and "advisory finding" in sum_s,
      repr(sum_s))
check("review.llm_advisory_cap", all(x.severity != "error" for x in f_s if x.source == "llm"),
      str([(x.check, x.severity) for x in f_s]))

_, sum_e = review_system(sys_c, base_dir=TMP, llm=_StubLLM({"findings": []}))
check("review.llm_summary_empty_findings", bool(sum_e), repr(sum_e))

_, sum_p = review_system(sys_c, base_dir=TMP,
                         llm=_StubLLM({"findings": [], "summary": "looks good"}))
check("review.llm_summary_passthrough", sum_p == "looks good", repr(sum_p))

# --------------------------------------------------------------------------- #
#  LlamaServer compatibility (fake OpenAI-compatible endpoints, loopback only) #
# --------------------------------------------------------------------------- #
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from xccopilot.llm import LlamaServer


class _FakeHandler(BaseHTTPRequestHandler):
    """Stand-in for llama-server and unsloth-studio-style servers."""
    state = {}          # {"auth": str|None, "models": [..], "ready": bool}
    seen_auth = None    # last Authorization header on POST /v1/chat/completions

    def log_message(self, *a):
        pass

    def _send(self, code, body=b"", ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.end_headers()
        self.wfile.write(body)

    def _auth_ok(self) -> bool:
        want = _FakeHandler.state.get("auth")
        return not want or self.headers.get("Authorization") == f"Bearer {want}"

    def do_GET(self):
        if self.path == "/v1/models":
            if not self._auth_ok():
                self._send(401, b'{"error":{"message":"Not authenticated"}}')
                return
            data = {"data": [{"id": m} for m in _FakeHandler.state.get("models", [])]}
            self._send(200, json.dumps(data).encode())
        elif self.path == "/health":
            if _FakeHandler.state.get("ready"):
                self._send(200, b"ok", "text/plain")
            else:
                self._send(503, b"loading model", "text/plain")
        else:   # e.g. unsloth studio: no /health route at all
            self._send(404, b'{"detail":"API endpoint not found"}')

    def do_POST(self):
        _FakeHandler.seen_auth = self.headers.get("Authorization")
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        try:   # record the answer budget per attempt (retry-halving check)
            _FakeHandler.state.setdefault("max_tokens_seen", []).append(
                json.loads(body).get("max_tokens"))
        except json.JSONDecodeError:
            pass
        if not self._auth_ok():
            self._send(401, b'{"error":{"message":"Not authenticated"}}')
            return
        # scripted replies (consumed in order) let tests model flaky models;
        # default: one well-formed empty plan
        scripted = _FakeHandler.state.get("replies")
        content = scripted.pop(0) if scripted else '{"fills": {}}'
        reply = {"choices": [{"message": {"content": content}}]}
        self._send(200, json.dumps(reply).encode())


def _start_fake(state: dict) -> tuple[HTTPServer, str]:
    _FakeHandler.state = state
    srv = HTTPServer(("127.0.0.1", 0), _FakeHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


# scheme normalization: bare host:port is accepted, explicit schemes kept
check("server.scheme_bare", LlamaServer("127.0.0.1:9").base_url == "http://127.0.0.1:9")
check("server.scheme_https", LlamaServer("https://h:1/").base_url == "https://h:1")

# unsloth-studio style: Bearer auth required, no /health route
srv, url = _start_fake({"auth": "sekret", "models": ["unsloth-model"], "ready": True})
check("server.health_unsloth_nokey", LlamaServer(url).health() is True,
      "401 from the API surface must count as alive")
llm = LlamaServer(url, model="unsloth-model", api_key="sekret")
check("server.health_model_pinned", llm.health() is True)
# liveness does not validate the model id -- verify() does (up front)
check("server.health_wrong_model_alive",
      LlamaServer(url, model="nope", api_key="sekret").health() is True)
check("server.chat_ok", llm.chat("s", "u") == '{"fills": {}}')
check("server.auth_header_sent", _FakeHandler.seen_auth == "Bearer sekret",
      str(_FakeHandler.seen_auth))
try:
    LlamaServer(url).chat("s", "u")
    check("server.chat_401_raises", False, "expected LLMError")
except LLMError as e:
    check("server.chat_401_raises", "--api-key" in str(e), str(e))
srv.shutdown()

# flaky models answer empty completions: the client retries, then either
# recovers or fails with an actionable message (context size / max_tokens)
srv2, url2 = _start_fake({"models": ["m"], "ready": True,
                          "replies": ["", "", '{"fills": {"variables.double.U_inf": 10.0}}']})
llm2 = LlamaServer(url2, model="m")
check("server.empty_reply_retried",
      llm2.chat_json("s", "u", prefer_keys=("fills",)) ==
      {"fills": {"variables.double.U_inf": 10.0}})
check("server.empty_reply_budget_halved",
      _FakeHandler.state["max_tokens_seen"] == [3000, 1500, 750],
      str(_FakeHandler.state.get("max_tokens_seen")))
srv2.shutdown()

srv3, url3 = _start_fake({"models": ["m"], "ready": True, "replies": ["", "", ""]})
try:
    LlamaServer(url3, model="m").chat("s", "u")
    check("server.empty_reply_exhausted", False, "expected LLMError")
except LLMError as e:
    check("server.empty_reply_exhausted", "empty content" in str(e) and "n_ctx" in str(e),
          str(e))
srv3.shutdown()

# llama-server style: /health + /v1/models; loading vs ready
srv, url = _start_fake({"auth": None, "models": [], "ready": False})
check("server.llama_loading_nopin", LlamaServer(url).health() is False,
      "503 on /health must not read as 'no route'")
check("server.llama_loading_pinned", LlamaServer(url, model="m").health() is False)
_FakeHandler.state.update(models=["m"], ready=True)
check("server.llama_ready_nopin", LlamaServer(url).health() is True)
check("server.llama_ready_pinned", LlamaServer(url, model="m").health() is True)
srv.shutdown()

# nothing listening: connection refused -> False, never an exception
check("server.health_dead_port", LlamaServer("http://127.0.0.1:1").health() is False)

# --------------------------------------------------------------------------- #
#  CLI smoke (subprocess, offline)                                             #
# --------------------------------------------------------------------------- #
CLI = os.path.join(APP, "xc-copilot.py")

r = subprocess.run([sys.executable, CLI, "brief", os.path.join(TMP, "partial.xcs"), "--json"],
                   capture_output=True, text=True)
bj = json.loads(r.stdout)
check("cli.brief_json", r.returncode == 0 and bj["name"] == "flat_plate_2d",
      f"rc={r.returncode} {r.stderr[:200]}")

out_xcs = os.path.join(TMP, "cli_completed.xcs")
r = subprocess.run([sys.executable, CLI, "setup", os.path.join(TMP, "partial.xcs"),
                    "--offline", "--out", out_xcs], capture_output=True, text=True)
check("cli.setup_offline_exit3", r.returncode == 3, f"rc={r.returncode} {r.stderr[:200]}")
check("cli.setup_wrote_file", os.path.isfile(out_xcs))

r = subprocess.run([sys.executable, CLI, "review", os.path.join(TMP, "complete.xcs"), "--offline"],
                   capture_output=True, text=True)
check("cli.review_complete_exit0", r.returncode == 0, f"rc={r.returncode} {r.stderr[:200]}")

r = subprocess.run([sys.executable, CLI, "review", os.path.join(TMP, "broken"), "--offline",
                    "--json", os.path.join(TMP, "broken.json")], capture_output=True, text=True)
payload = json.load(open(os.path.join(TMP, "broken.json")))
check("cli.review_broken_exit1_json", r.returncode == 1 and payload["status"] == 1
      and len(payload["findings"]) >= 5, f"rc={r.returncode}")

# --------------------------------------------------------------------------- #
#  units policy: systems default to meters; geometry local units -> SI        #
# --------------------------------------------------------------------------- #
from xccopilot.schema_doc import SI_LENGTH_UNITS

s_nounits = concept_pb2.System()
s_nounits.meta.name = "no_units"
b_nu = build_brief(s_nounits, base_dir=TMP)
check("units.system_default_m", b_nu.length_units == SI_LENGTH_UNITS == 2
      and b_nu.unit_source == "default_SI",
      f"{b_nu.length_units} {b_nu.unit_source}")
f_nu, _ = review_system(s_nounits, base_dir=TMP)
check("units.no_d1_undeclared", not any(x.check == "D1-units-undeclared" for x in f_nu),
      str([x.check for x in f_nu]))

# geometry with no control block: SI default + a note nudging --length-units
msd.write_quad_grid(os.path.join(TMP, "cavity.xcg"), "cavity", nx=8, ny=8)
import xccopilot.context as _ctx
c_undecl = _ctx.census_geometry(os.path.join(TMP, "cavity.xcg"))
check("units.geo_default_m", c_undecl.length_units == SI_LENGTH_UNITS
      and c_undecl.unit_source == "default_SI",
      f"{c_undecl.length_units} {c_undecl.unit_source}")
check("units.geo_default_note", any("not declared" in n for n in c_undecl.notes),
      str(c_undecl.notes))
check("units.geo_default_bounds_si",
      c_undecl.bounds_si is not None and math.isclose(c_undecl.bounds_si[1][0], 1.0),
      str(c_undecl.bounds_si))

# geometry declaring centimeters: local bounds scaled to SI meters (x 1e-2)
msd.write_quad_grid(os.path.join(TMP, "plate_cm.xcg"), "plate_cm",
                    nx=10, ny=4, extent=(100.0, 40.0), length_units=1)   # cm
c_cm = _ctx.census_geometry(os.path.join(TMP, "plate_cm.xcg"))
check("units.geo_cm_converted", c_cm.length_units == 1 and c_cm.unit_source == "grid_control"
      and math.isclose(c_cm.bounds_si[1][0], 1.0) and math.isclose(c_cm.bounds_si[1][1], 0.4),
      f"{c_cm.length_units} {c_cm.bounds_local} -> {c_cm.bounds_si}")

# the runtime argument outranks the file's declaration (user-specified units)
c_arg = _ctx.census_geometry(os.path.join(TMP, "plate_cm.xcg"), length_units=2)   # m
check("units.geo_argument_wins", c_arg.length_units == 2 and c_arg.unit_source == "argument"
      and math.isclose(c_arg.bounds_si[1][0], 100.0),
      f"{c_arg.length_units} {c_arg.bounds_si}")

# D3: explicit system vs default geometry is NOT a conflict (the transform
# handles it); only declaration-vs-declaration conflicts are errors
s_exp = concept_pb2.System()
s_exp.meta.name = "explicit_m"
s_exp.meta.length_units = 2
s_exp.referenced_files.append("cavity.xcg")     # undeclared -> default m
f_exp, _ = review_system(s_exp, base_dir=TMP)
check("units.d3_default_geo_ok", not any(x.check == "D3-unit-mismatch" for x in f_exp),
      str([x.check for x in f_exp]))
s_def = concept_pb2.System()
s_def.meta.name = "default_sys"
s_def.referenced_files.append("plate_cm.xcg")   # explicit cm, system undeclared
f_def, _ = review_system(s_def, base_dir=TMP)
check("units.d3_default_sys_ok", not any(x.check == "D3-unit-mismatch" for x in f_def),
      str([x.check for x in f_def]))

# --------------------------------------------------------------------------- #
#  setup record: JSON saved alongside the *.xcs                               #
# --------------------------------------------------------------------------- #
out_x2 = os.path.join(TMP, "cli_completed2.xcs")
r = subprocess.run([sys.executable, CLI, "setup", os.path.join(TMP, "partial.xcs"),
                    "--offline", "--out", out_x2], capture_output=True, text=True)
json_alongside = os.path.splitext(out_x2)[0] + ".json"
check("cli.setup_json_alongside", r.returncode == 3 and os.path.isfile(json_alongside),
      f"rc={r.returncode} {r.stderr[:200]}")
pay = json.load(open(json_alongside))
check("cli.setup_json_payload",
      pay["system_file"] == out_x2 and pay["system"] == "flat_plate_2d"
      and set(pay) >= {"fills", "questions", "answers", "todos", "log", "notes"},
      str(sorted(pay)))

out_x3 = os.path.join(TMP, "cli_completed3.xcs")
custom_json = os.path.join(TMP, "custom_record.json")
r = subprocess.run([sys.executable, CLI, "setup", os.path.join(TMP, "partial.xcs"),
                    "--offline", "--out", out_x3,
                    "--json-out", custom_json], capture_output=True, text=True)
check("cli.setup_json_out_override",
      r.returncode == 3 and os.path.isfile(custom_json)
      and not os.path.isfile(os.path.splitext(out_x3)[0] + ".json"),
      f"rc={r.returncode} {r.stderr[:200]}")

# --------------------------------------------------------------------------- #
#  config file (copilot.toml)                                                  #
# --------------------------------------------------------------------------- #
from xccopilot import find_config
from xccopilot.llm import DEFAULT_SERVER_URL

check("cfg.default_url_8888", DEFAULT_SERVER_URL == "http://127.0.0.1:8888",
      DEFAULT_SERVER_URL)

CFG_TEXT = """# test config
[server]
url = "http://127.0.0.1:{port}"
model = "cfg-model"
api_key = "cfgkey"

[llama]
threads = 7
"""
cfg_path = os.path.join(TMP, "copilot.toml")
open(cfg_path, "w").write(CFG_TEXT.format(port=0))   # port fixed below per fake server

# parse: values land in the Config; empty api_key reads as None
p2 = os.path.join(TMP, "cfg_empty.toml")
open(p2, "w").write('[server]\nurl = "http://127.0.0.1:9"\napi_key = ""\n')
cfg_e = find_config(p2)
check("cfg.parse", cfg_e.server_url == "http://127.0.0.1:9" and cfg_e.api_key is None
      and cfg_e.model is None and cfg_e.llama_threads == 4,
      str(cfg_e))
system_exit_seen = False
try:
    find_config(os.path.join(TMP, "nope.toml"))
except SystemExit:
    system_exit_seen = True
check("cfg.explicit_missing", system_exit_seen)

# search order: CWD file found when running from TMP
_cwd0 = os.getcwd()
os.chdir(TMP)
try:
    cfg_cwd = find_config(None)
finally:
    os.chdir(_cwd0)
check("cfg.search_cwd", cfg_cwd.path == os.path.abspath(cfg_path), str(cfg_cwd.path))

# env var names a file and outranks the CWD one
p3 = os.path.join(TMP, "cfg_env.toml")
open(p3, "w").write('[server]\nurl = "http://127.0.0.1:11"\n')
os.environ["XCOPILOT_CONFIG"] = p3
_cwd0 = os.getcwd()
os.chdir(TMP)
try:
    cfg_env = find_config(None)
finally:
    os.chdir(_cwd0)
    del os.environ["XCOPILOT_CONFIG"]
check("cfg.search_env", cfg_env.path == os.path.abspath(p3), str(cfg_env.path))

# end-to-end: config drives server+model+key for a live (fake) review;
# the CLI flag still outranks the file (a wrong --api-key fails up front)
srv, url = _start_fake({"auth": "cfgkey", "models": ["cfg-model"], "ready": True})
open(cfg_path, "w").write(CFG_TEXT.format(port=url.rsplit(":", 1)[-1]))
env_clean = {k: v for k, v in os.environ.items() if k != "OPENAI_API_KEY"}
r = subprocess.run([sys.executable, CLI, "review", os.path.join(TMP, "complete.xcs")],
                   capture_output=True, text=True, cwd=TMP, env=env_clean)
check("cli.cfg_used_end_to_end", r.returncode == 0 and "offline mode" not in r.stdout,
      f"rc={r.returncode} {r.stderr[:200]}\n{r.stdout[-300:]}")
r = subprocess.run([sys.executable, CLI, "review", os.path.join(TMP, "complete.xcs"),
                    "--api-key", "wrongkey"],
                   capture_output=True, text=True, cwd=TMP, env=env_clean)
check("cli.cfg_cli_override_upfront",
      r.returncode == 1 and "rejected the API key" in r.stderr,
      f"rc={r.returncode} {r.stderr[:200]}")
r = subprocess.run([sys.executable, CLI, "review", os.path.join(TMP, "complete.xcs"),
                    "--server-url", url],   # no key anywhere: up-front auth error
                   capture_output=True, text=True, cwd=_cwd0, env=env_clean)
check("cli.upfront_no_key", r.returncode == 1 and "requires a Bearer token" in r.stderr
      and "--api-key" in r.stderr, f"rc={r.returncode} {r.stderr[:200]}")
srv.shutdown()

# up-front model check: pinned id not among the loaded models
srv, url = _start_fake({"auth": None, "models": ["m1"], "ready": True})
r = subprocess.run([sys.executable, CLI, "review", os.path.join(TMP, "complete.xcs"),
                    "--server-url", url, "--model", "nope"],
                   capture_output=True, text=True, cwd=_cwd0, env=env_clean)
check("cli.upfront_bad_model", r.returncode == 1 and "not loaded" in r.stderr
      and "m1" in r.stderr, f"rc={r.returncode} {r.stderr[:200]}")
srv.shutdown()

# unit-level verify(): dead endpoint passes (liveness is wait_until_ready's job)
check("verify.dead_passes", LlamaServer("http://127.0.0.1:1").verify() is None)
srv, url = _start_fake({"auth": "sekret", "models": ["unsloth-model"], "ready": True})
v = LlamaServer(url).verify()
check("verify.no_key", v is not None and "requires a Bearer token" in v, str(v))
v = LlamaServer(url, api_key="bad").verify()
check("verify.bad_key", v is not None and "rejected the API key" in v, str(v))
v = LlamaServer(url, model="unsloth-model", api_key="sekret").verify()
check("verify.ok", v is None, str(v))
v = LlamaServer(url, model="nope", api_key="sekret").verify()
check("verify.bad_model", v is not None and "not loaded" in v and "unsloth-model" in v,
      str(v))
srv.shutdown()

print(f"\n{N_PASS} checks passed")
