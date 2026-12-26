#!/usr/bin/env python3
"""
smoke_test -- end-to-end verification for xc-editor-gui (no browser needed).

Runs three layers in one process tree:
  1. editor_core   document model: navigation, coercion, repeated ops, bytes,
                   references, dependency scan, bulk summaries, determinism.
  2. HTTP API      the real server on an ephemeral port: envelopes, error
                   codes, static routing, a full user journey over the wire.
  3. entry point   xc-editor-gui.py as a subprocess: URL printing through a
                   pipe (launcher compatibility) and exit-code semantics
                   (0 Complete / 3 Warning).

Run from anywhere:  python3 smoke_test.py
"""
import json, re, signal, subprocess, sys, tempfile, threading, time
import urllib.error, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from editor_core import (MessageDocument, build_type_registry, guess_format,
                         inspect_file_reference, reference_status,
                         scan_file_dependencies)
from editor_server import EditorController, serve
import vector_pb2, concept_pb2

TMP = Path(tempfile.mkdtemp(prefix="xcedit_smoke_"))
REGISTRY = build_type_registry()
FAILURES = []


def check(label):
    print(f"  PASS {label}")


def expect(condition, label):
    """Assert-or-record: one failing check never hides the others."""
    if condition:
        check(label)
    else:
        FAILURES.append(label)
        print(f"  FAIL {label}")


# ---------------------------------------------------------------------------
# Sample documents shared by every layer.
# ---------------------------------------------------------------------------

def build_samples():
    vec_path = TMP / "field.xco"
    v = vector_pb2.Vector64()
    v.name = "Position"; v.components = 3
    v.values.extend([1.0, 2.5, -3.75]); v.revision.major_rev = 2
    vec_path.write_bytes(v.SerializeToString())

    child_dir = TMP / "kids" / "sub"; child_dir.mkdir(parents=True)
    (child_dir / "leaf.xcs").write_bytes(concept_pb2.System().SerializeToString())

    sys_path = TMP / "main.xcs"
    s = concept_pb2.System()
    s.meta.name = "demo system"; s.meta.directory = str(child_dir)
    s.children.extend(["leaf", "ghost"])            # ghost: unresolvable on purpose
    s.referenced_files.extend([str(vec_path), "missing_thing.xcg", "https://example.com/a.b"])
    emb = s.embedded_files.add(); emb.name = "blob.bin"; emb.payload = b"\x01\x02\xff"; emb.is_local = True
    sc = s.script.add(); sc.name = "run"; sc.source_code = "print('hi')"
    sys_path.write_bytes(s.SerializeToString())

    return vec_path, child_dir, sys_path


VEC_PATH, CHILD_DIR, SYS_PATH = build_samples()


# ---------------------------------------------------------------------------
# Layer 1: the document model.
# ---------------------------------------------------------------------------

def test_core():
    print("core:")

    expect(guess_format(VEC_PATH) == "binary", "guess_format maps .xco to binary")
    probe = TMP / "mystery.xcdata"; probe.write_bytes(b'  {"a":1}')
    expect(guess_format(probe) == "json", "unknown extension sniffs JSON by leading brace")

    doc = MessageDocument(REGISTRY["System"]); doc.open(SYS_PATH, registry=REGISTRY)
    expect(doc.input_format == "binary" and not doc.dirty and doc.base_dir == TMP,
           "open records provenance (path, format, base dir)")

    doc.descend("script", 0)
    expect(doc.breadcrumb_labels() == ["System", "script[0]"], "descend builds breadcrumb labels")
    doc.jump_to(1); expect(len(doc.path) == 1, "jump_to keeps steps through the clicked chip")
    doc.jump_to(0); expect(not doc.path, "jump_to(0) returns to the root message")

    doc.descend("meta"); doc.set_field("name", "renamed system")
    expect(doc.root_msg.meta.name == "renamed system" and doc.dirty,
           "nested set_field edits through the cursor and marks dirty")
    doc.jump_to(0)

    doc.descend("embedded_files", 0)
    payload_path = TMP / "payload.bin"; payload_path.write_bytes(b"HELLO-BYTES")
    doc.load_bytes_from_file("payload", payload_path)
    out_bin = TMP / "out" / "saved.bin"; doc.save_bytes_to_file("payload", out_bin)
    doc.clear_field("payload")
    expect(out_bin.read_bytes() == b"HELLO-BYTES" and len(doc.current_message().payload) == 0,
           "bytes load/save/clear through an embedded File message")
    doc.jump_to(0)

    vdoc = MessageDocument(REGISTRY["Vector64"]); vdoc.open(VEC_PATH, registry=REGISTRY)
    vmsg = vdoc.current_message()
    vdoc.set_field("components", "0x10")
    hex_ok = vmsg.components == 16
    try:
        vdoc.set_field("components", "-4"); uint_ok = False     # components is uint32
    except ValueError:
        uint_ok = True
    expect(hex_ok and uint_ok, "coercion accepts hex literals and guards unsigned fields")

    vdoc.repeated_add("values"); vdoc.repeated_set("values", 3, "9.5")
    vdoc.repeated_move("values", 0, 1); vdoc.repeated_remove("values", 0)
    expect(list(vmsg.values) == [1.0, -3.75, 9.5], "repeated add/set/move/remove behave")

    csv_path = TMP / "import.csv"; csv_path.write_text("1.5, 2.5\n3.5,4.5\n")
    count = vdoc.repeated_import("values", csv_path)
    exp_path = TMP / "export.txt"; vdoc.repeated_export("values", exp_path)
    expect(count == 4 and list(vmsg.values) == [1.5, 2.5, 3.5, 4.5]
           and exp_path.read_text().split() == ["1.5", "2.5", "3.5", "4.5"],
           "CSV import + one-value-per-line export")

    bin_out = TMP / "round.xco"; vdoc.save(bin_out, "binary")
    again = vector_pb2.Vector64(); again.ParseFromString(bin_out.read_bytes())
    expect(again.SerializeToString() == bin_out.read_bytes(), "binary save is byte-deterministic")
    json_out = TMP / "round.json"; vdoc.save(json_out, "json")
    jdoc = MessageDocument(REGISTRY["Vector64"]); jdoc.open(json_out, registry=REGISTRY)
    expect(jdoc.input_format == "json", "JSON save round-trips through the .json extension")

    expect("Exists: yes" in inspect_file_reference(str(VEC_PATH), "x", "", TMP)
           and reference_status(str(VEC_PATH), TMP) == "OK"
           and reference_status("nope.xcg", TMP) == "MISSING"
           and reference_status("https://example.com/a", TMP).startswith("URL"),
           "reference inspection resolves locally and reports URLs opaquely")

    doc.open(SYS_PATH, registry=REGISTRY)
    try:
        doc.open_reference("children", 1); child_ok = False       # ghost is unresolvable
    except ValueError as exc:
        child_ok = "Could not find child system" in str(exc)
    doc.repeated_set("children", 1, "leaf")
    path, _ = doc.open_reference("children", 1)                   # now resolves via meta.directory
    expect(child_ok and path.name == "leaf.xcs",
           "child systems resolve through meta.directory (.xcs/.json search)")

    doc.open(SYS_PATH, registry=REGISTRY)                         # reload: the ghost child is back
    sections = scan_file_dependencies(doc)
    titles = [s.title for s in sections]
    tags = {l.tag for s in sections for l in s.lines}
    texts = "\n".join(l.text for s in sections for l in s.lines)
    expect(titles == ["File references", "System children", "Required / recommended fields"]
           and {"ok", "missing"} <= tags
           and "WARNING System 'demo system' has no models" in texts,
           "dependency scan: three tagged sections incl. schema-aware warnings")

    big = vector_pb2.Vector64(); big.name = "Big"; big.components = 1
    big.values.extend(float(i) for i in range(6001))
    big_path = TMP / "big.xco"; big_path.write_bytes(big.SerializeToString())
    bdoc = MessageDocument(REGISTRY["Vector64"]); bdoc.open(big_path, registry=REGISTRY)
    ctrl = EditorController(bdoc, registry=REGISTRY); ctrl.selected_field = "values"
    payload = ctrl._editor_payload()
    expect(payload.get("large") is True and "length: 6001" in payload.get("summary", "")
           and "max(sample): 6000.0" in payload.get("summary", ""),
           "repeated fields above REPEATED_UI_LIMIT switch to bulk summary")


# ---------------------------------------------------------------------------
# Layer 2: the HTTP API (real server, ephemeral port).
# ---------------------------------------------------------------------------

def test_http():
    print("http:")

    doc = MessageDocument(REGISTRY["System"])
    ctrl = EditorController(doc, registry=REGISTRY)
    httpd = serve(ctrl, "127.0.0.1", 0)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"

    def get(path):
        try:
            with urllib.request.urlopen(base + path) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def cmd(op, **params):
        req = urllib.request.Request(base + "/api/command",
                                     data=json.dumps({"op": op, **params}).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            return json.loads(e.read())

    status, j = get("/api/state")
    expect(status == 200 and j["ok"] and len(j["state"]["registry"]) >= 30
           and j["editor"] is None, "GET /api/state returns the full snapshot envelope")

    status, _ = get("/nope")
    expect(status == 404, "unknown routes answer 404")

    j = cmd("open", path=str(SYS_PATH))
    kinds = {f["name"]: f["kind"] for f in j["state"]["message"]["fields"]}
    file_like = {f["name"] for f in j["state"]["message"]["fields"] if f["file_like"]}
    expect(j["ok"] and kinds.get("children") == "repeated_scalar"
           and kinds.get("meta") == "message"
           and kinds.get("embedded_files") == "repeated_message"
           and "referenced_files" in file_like,
           "snapshot carries field kinds and file-like flags")

    j = cmd("select", name="meta")
    selected_ok = j["ok"] and j["editor"]["kind"] == "message" and j["editor"]["populated"] is True
    j = cmd("descend", name="meta")
    navigated_ok = j["state"]["breadcrumb"] == ["System", "meta"] and j["editor"] is None
    expect(selected_ok and navigated_ok, "select builds the editor payload; navigation clears it")

    codes = {
        "index_out_of_range": cmd("repeated_remove", name="children", index=99),
        "bad_value": cmd("set_field", name="nope"),
        "not_found": cmd("open", path=str(TMP / "missing.xcs")),
        "unknown_op": cmd("bogus_op"),
    }
    expect(all(not j["ok"] and j.get("code") == code for code, j in codes.items()),
           "error envelopes carry stable codes (index/value/not_found/unknown)")

    req = urllib.request.Request(base + "/api/command", data=b"{invalid json",
                                 headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req); bad_request_ok = False
    except urllib.error.HTTPError as e:
        body = json.loads(e.read()); bad_request_ok = e.code == 400 and body["code"] == "bad_request"
    expect(bad_request_ok, "malformed JSON bodies answer HTTP 400")

    j = cmd("new", type="Vector64")
    need_path = cmd("save")
    suggestion_ok = (not need_path["ok"] and need_path["code"] == "need_path"
                     and need_path["suggestion"]["name"].startswith("new_vector64"))
    out = TMP / "saved.xco"; saved = cmd("save", path=str(out))
    expect(j["ok"] and suggestion_ok and saved["ok"] and out.exists(),
           "Save without a file asks for a path and offers a type-appropriate suggestion")

    cmd("open", path=str(SYS_PATH))
    inspected = cmd("inspect_reference", name="referenced_files", index=0)
    ghost = cmd("open_reference", name="children", index=1)
    cmd("repeated_set", name="children", index=1, value="leaf")
    opened = cmd("open_reference", name="children", index=0)
    expect("Exists: yes" in inspected.get("info", "")
           and not ghost["ok"] and "Could not find child system" in ghost["error"]
           and opened["ok"] and opened["opened"].endswith("leaf.xcs"),
           "reference inspection and child-system opening over the wire")

    cmd("open", path=str(SYS_PATH))                               # restore base dir for listing/scan
    listing = cmd("list_dir")
    names = [e["name"] for e in listing.get("entries", [])]
    dirs_first = names.index("kids") < names.index("main.xcs") if {"kids", "main.xcs"} <= set(names) else False
    expect(listing["ok"] and listing["dir"]["path"] == str(TMP.resolve()) and dirs_first,
           "list_dir defaults to the base directory and sorts directories first")

    scan = cmd("scan")
    expect(len(scan.get("sections", [])) == 3, "scan returns three structured sections")

    ctrl.shutdown_hook = httpd.shutdown
    stopping = cmd("shutdown")
    time.sleep(0.3)
    try:
        urllib.request.urlopen(base + "/api/state", timeout=1); down_ok = False
    except Exception:
        down_ok = True
    httpd.server_close()
    expect(stopping["ok"] and stopping.get("stopping") is True and down_ok,
           "the shutdown command stops the server gracefully")


# ---------------------------------------------------------------------------
# Layer 2b: the view contract. The browser cannot be driven here, so instead
# every editor payload is checked against the keys web/app.js actually reads,
# for one field of every kind the schema offers.
# ---------------------------------------------------------------------------

REQUIRED_EDITOR_KEYS = {
    "message": {"populated", "fields_set"},
    "bool": {"value"},
    "bytes": {"bytes_text"},
    "string": {"value", "clear_value"},
    "scalar": {"value", "clear_value"},
    "repeated_message": {"count", "items"},
    "repeated_scalar": {"count", "large"},
}


def test_view_contract():
    print("view contract:")

    doc = MessageDocument(REGISTRY["System"])
    ctrl = EditorController(doc, registry=REGISTRY)

    def payload_for(path_steps, field_name):
        for name, index in path_steps:
            ctrl.command("descend", {"name": name, "index": index})
        envelope = ctrl.command("select", {"name": field_name})
        return envelope.get("editor")

    # (steps into the tree, field) covering every kind at least once.
    probes = [
        ([], "meta"),                        # singular message
        ([], "script"),                      # repeated message
        ([], "referenced_files"),            # repeated scalar string (file-like)
        ([("embedded_files", 0)], "name"),   # string, file-like -> carries file_info
        ([("embedded_files", 0)], "payload"),# bytes
        ([("embedded_files", 0)], "is_local"),  # bool
        ([("embedded_files", 0)], "time_created"),  # scalar uint64
    ]
    vdoc = MessageDocument(REGISTRY["Vector64"])
    vctrl = EditorController(vdoc, registry=REGISTRY)
    vdoc.open(VEC_PATH, registry=REGISTRY)
    vector_probes = [("name", "string"), ("components", "scalar"),
                     ("interleaved", "bool"), ("revision", "message"),
                     ("values", "repeated_scalar")]

    seen_kinds = set()
    missing = []
    for steps, field_name in probes:
        ctrl.command("new", {"type": "System"})          # reset between probes
        doc.root_msg.embedded_files.add()                 # items to descend into, when needed
        ed = payload_for(steps, field_name)
        if ed is None:
            missing.append(f"{field_name}: no editor payload")
            continue
        seen_kinds.add(ed["kind"])
        need = REQUIRED_EDITOR_KEYS.get(ed["kind"], set()) | {"field", "kind", "type_text", "file_like"}
        absent = need - set(ed)
        if absent:
            missing.append(f"{ed['kind']}:{field_name} lacks {sorted(absent)}")
        if ed["kind"] == "repeated_scalar" and not ("values_preview" in ed or "summary" in ed):
            missing.append(f"repeated_scalar:{field_name} has neither list nor summary")
        if ed["kind"] == "string" and ed["file_like"] and "file_info" not in ed:
            missing.append(f"file-like string {field_name} lacks file_info")

    for field_name, expected_kind in vector_probes:
        ed = vctrl.command("select", {"name": field_name}).get("editor")
        if ed is None or ed["kind"] != expected_kind:
            missing.append(f"Vector64.{field_name}: kind mismatch")
            continue
        seen_kinds.add(ed["kind"])
        need = REQUIRED_EDITOR_KEYS.get(ed["kind"], set()) | {"field", "kind", "type_text", "file_like"}
        absent = need - set(ed)
        if absent:
            missing.append(f"Vector64.{ed['kind']}:{field_name} lacks {sorted(absent)}")

    expect(not missing and seen_kinds == set(REQUIRED_EDITOR_KEYS),
           "every field kind's payload carries the keys app.js reads"
           + (f" -- problems: {missing}" if missing else f" (kinds covered: {len(seen_kinds)})"))


# ---------------------------------------------------------------------------
# Layer 3: the entry point as a launcher would run it (piped stdout).
# ---------------------------------------------------------------------------

def spawn(args):
    proc = subprocess.Popen([sys.executable, str(HERE / "xc-editor-gui.py"), *args],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            cwd=str(HERE))
    deadline = time.time() + 10
    while time.time() < deadline:
        line = proc.stdout.readline()
        if not line:
            raise RuntimeError(f"server died early (exit {proc.poll()})")
        match = re.search(r"http://\S+?:(\d+)/", line)
        if match:
            return proc, int(match.group(1))
    raise RuntimeError("entry point never printed its URL")


def test_entry_point():
    print("entry point:")

    proc, port = spawn(["--no-browser", str(SYS_PATH)])
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/state") as r:
            j = json.loads(r.read())
        served_ok = (j["state"]["doc"]["path"] == str(SYS_PATH)
                     and j["state"]["doc"]["format"] == "binary")
    finally:
        proc.send_signal(signal.SIGINT)
        code = proc.wait(timeout=5)
    expect(served_ok and code == 0, "CLI file loads into the session; clean stop exits 0 (Complete)")

    garbage = TMP / "broken.xcg"; garbage.write_bytes(b"\x9a\xff\x01")   # corrupt wire format
    proc, port = spawn(["--no-browser", str(garbage)])
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/state") as r:
            j = json.loads(r.read())
        blank_ok = j["state"]["doc"]["path"] is None
    finally:
        proc.send_signal(signal.SIGINT)
        code = proc.wait(timeout=5)
    expect(blank_ok and code == 3, "unopenable file warns, serves blank, exits 3 (Warning)")


if __name__ == "__main__":
    test_core()
    test_http()
    test_view_contract()
    test_entry_point()
    print()
    if FAILURES:
        print(f"{len(FAILURES)} CHECK(S) FAILED:")
        for label in FAILURES:
            print(f"  - {label}")
        sys.exit(1)
    print("ALL SMOKE TESTS PASSED")
