#!/usr/bin/env python3
"""XC-Messages round-trip test for xc-shape.

Builds a Messages::Shape tree from a .dx3 document (via the Node dump helper),
serializes it, deserializes it, flattens it back post-order with DAG dedup,
and asserts the result is identical to the JS flatten() output. Proves the
additive spatial.proto Shape extension carries the full authoring tree.
"""
import json, struct, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "xcmessages" / "gen"))
import spatial_pb2  # noqa: E402

def f32(v):
    return struct.unpack("<f", struct.pack("<f", v))[0]

def document_to_shape(doc):
    by_id = {n["id"]: n for n in doc["nodes"]}
    def build(node_id):
        n = by_id[node_id]
        s = spatial_pb2.Shape(opcode=n["code"], name=n["name"], value=n["k"])
        params = list(n["params"]) + [0.0] * (12 - len(n["params"]))
        s.params.extend(params[:12])
        for child in n["children"]:
            s.dependencies.append(build(child))
        return s
    return build(doc["rootId"])

def shape_to_flat(shape):
    # Materialize into plain dicts first: protobuf repeated-field accessors
    # return fresh wrapper objects per access, so id() dedup on them is unsafe.
    def to_dict(s):
        return {"op": s.opcode, "value": s.value, "params": list(s.params),
                "children": [to_dict(d) for d in s.dependencies]}
    nodes, params = [], []
    emitted = {}
    def emit(d):
        if id(d) in emitted: return emitted[id(d)]  # identity dedup, as flatten()
        left = emit(d["children"][0]) if len(d["children"]) > 0 else 0
        right = emit(d["children"][1]) if len(d["children"]) > 1 else 0
        idx = len(nodes)
        emitted[id(d)] = idx
        nodes.append({"op": d["op"], "left": left, "right": right, "k": f32(d["value"])})
        params.extend(f32(v) for v in list(d["params"])[:12])
        return idx
    emit(to_dict(shape))
    return {"nodes": nodes, "params": params}

def main():
    failures = 0
    for dx3 in sorted((ROOT / "shapes").glob("*.dx3")):
        dump = subprocess.run(
            ["node", str(ROOT / "web" / "tools" / "dump_document.mjs"), str(dx3)],
            capture_output=True, text=True, check=True).stdout
        data = json.loads(dump)
        shape = document_to_shape(data["document"])
        blob = shape.SerializeToString()
        restored = spatial_pb2.Shape.FromString(blob)  # wire round-trip
        back = shape_to_flat(restored)
        expected = {
            "nodes": [{**n, "k": f32(n["k"])} for n in data["flat"]["nodes"]],
            "params": [f32(v) for v in data["flat"]["params"]]}
        ok = back == expected
        print(f"{'ok:  ' if ok else 'FAIL'} {dx3.name}: Shape round-trip ({len(blob)} bytes, {len(back['nodes'])} nodes)")
        failures += 0 if ok else 1
    print("\nALL PASS" if not failures else f"{failures} FAILURE(S)")
    return 1 if failures else 0

if __name__ == "__main__":
    sys.exit(main())
