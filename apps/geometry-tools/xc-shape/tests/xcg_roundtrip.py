#!/usr/bin/env python3
"""Verify web/src/xcg.js output decodes as a real Messages::Topology.
Encodes every shapes/*.dx3 with the Node encoder, parses the bytes with
protoc-generated spatial_pb2 bindings, and checks the implicit_shape tree
against the JS flatten() output."""
import json, struct, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "xcmessages" / "gen"))
import spatial_pb2  # noqa: E402

def f32(v):
    return struct.unpack("<f", struct.pack("<f", v))[0]

def shape_to_flat(shape):
    def to_dict(s):
        return {"op": s.opcode, "value": s.value, "params": list(s.params),
                "children": [to_dict(d) for d in s.dependencies]}
    nodes, params = [], []
    emitted = {}
    def emit(d):
        if id(d) in emitted: return emitted[id(d)]
        left = emit(d["children"][0]) if len(d["children"]) > 0 else 0
        right = emit(d["children"][1]) if len(d["children"]) > 1 else 0
        idx = len(nodes); emitted[id(d)] = idx
        nodes.append({"op": d["op"], "left": left, "right": right, "k": f32(d["value"])})
        params.extend(f32(v) for v in list(d["params"])[:12])
        return idx
    emit(to_dict(shape))
    return {"nodes": nodes, "params": params}

def main():
    failures = 0
    with tempfile.TemporaryDirectory() as tmp:
        for dx3 in sorted((ROOT / "shapes").glob("*.dx3")):
            out = Path(tmp) / (dx3.stem + ".xcg")
            subprocess.run(["node", str(ROOT / "web" / "tools" / "encode_xcg.mjs"), str(dx3), str(out)],
                           check=True, capture_output=True)
            topo = spatial_pb2.Topology.FromString(out.read_bytes())
            dump = subprocess.run(["node", str(ROOT / "web" / "tools" / "dump_document.mjs"), str(dx3)],
                                  capture_output=True, text=True, check=True).stdout
            expected = {"nodes": [{**n, "k": f32(n["k"])} for n in json.loads(dump)["flat"]["nodes"]],
                        "params": [f32(v) for v in json.loads(dump)["flat"]["params"]]}
            ok = topo.ndim == 3 and shape_to_flat(topo.implicit_shape) == expected
            print(f"{'ok:  ' if ok else 'FAIL'} {dx3.name} -> .xcg ({out.stat().st_size} bytes)")
            failures += 0 if ok else 1
    print("\nALL PASS" if not failures else f"{failures} FAILURE(S)")
    return 1 if failures else 0

if __name__ == "__main__":
    sys.exit(main())
