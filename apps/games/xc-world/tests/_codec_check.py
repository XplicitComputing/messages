"""Semantic comparison of two .xcg files parsed by google.protobuf (python side).

Byte equality is not the contract across encoders; tree/field equality is. Used by
tests/run_tests.sh after codec_roundtrip.mjs re-emits a python-written package.
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from google.protobuf import json_format
from xcw_assets import read_xcg

if len(sys.argv) != 3:
    print("usage: _codec_check.py <a.xcg> <b.xcg>")
    sys.exit(2)

ta = read_xcg(sys.argv[1])
tb = read_xcg(sys.argv[2])
da = json_format.MessageToDict(ta, preserving_proto_field_name=True)
db = json_format.MessageToDict(tb, preserving_proto_field_name=True)

if da == db:
    print("codec_check: parses semantically identical")
    sys.exit(0)

# locate the first divergence for a useful failure message
import itertools
for key in sorted(set(da) | set(db)):
    if da.get(key) != db.get(key):
        sa = json_format.MessageToDict(ta, preserving_proto_field_name=True).get(key)
        print(f"codec_check: DIVERGENCE at field {key!r}")
        print("  python:", str(sa)[:400])
        sb = db.get(key)
        print("  js    :", str(sb)[:400])
        sys.exit(1)
print("codec_check: DIVERGENCE (unlocalized)")
sys.exit(1)
