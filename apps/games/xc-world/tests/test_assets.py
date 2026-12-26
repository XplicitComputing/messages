"""Asset-layer discipline: determinism, size_hint, units tolerance, loud failures.

Mirrors the HANDOFF house rules that bit real packages before:
  * Issue B -- no silent dtype/shape reinterpretation; size_hint always written and checked.
  * Issue A -- unit notation: brackets are a dimension wrapper ([m] == m, [ ] == "").
  * determinism -- identical inputs produce byte-identical artifacts.
"""
import sys, os, shutil, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np
from xcw_gen import generate_world
import xcw_sdf as S
import xcw_assets as A
from xcw_bindings import Vector64

FAILS = []
ROOT = tempfile.mkdtemp(prefix="xcw-assets-")


def check(name, cond, detail=""):
    if cond:
        print(f"  pass  {name}")
    else:
        print(f"  FAIL  {name}  {detail}")
        FAILS.append(name)


print("== units parser (Issue A convention) ==")
check("[m] -> m", A.parse_units("[m]") == "m")
check("bare m stays m", A.parse_units("m") == "m")
check("bracketed compound equals bare", A.parse_units("[m s^-2]") == A.parse_units("m s^-2"))
check("[ ] and '' are dimensionless",
      A.parse_units("[ ]") is None and A.parse_units("") is None)
try:
    A.parse_units("kg/mol; see notes")
    check("garbage units raise", False)
except ValueError:
    check("garbage units raise", True)

print("== determinism: same seed -> byte-identical package ==")
d1 = os.path.join(ROOT, "w1"); d2 = os.path.join(ROOT, "w2")
topo_a, meta_a = generate_world("asset-seed")
A.write_package(d1, "world_asset", topo_a, meta_a, n_dirs=2048)
topo_b, meta_b = generate_world("asset-seed")
A.write_package(d2, "world_asset", topo_b, meta_b, n_dirs=2048)


def sha(p):
    import hashlib
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


pairs = [("_geometry_data/0/world_asset.xcg",), ("_geometry_data/0/SurfaceRadius.xco",),
         ("_geometry_data/0/Biome.xco",)]
for (rel,) in pairs:
    check(f"byte-identical {os.path.basename(rel)}",
          sha(os.path.join(d1, rel)) == sha(os.path.join(d2, rel)))
check("xcs byte-identical", sha(os.path.join(d1, "world_asset.xcs"))
      == sha(os.path.join(d2, "world_asset.xcs")))
topo_c, meta_c = generate_world("other-seed")
d3 = os.path.join(ROOT, "w3")
A.write_package(d3, "world_other", topo_c, meta_c, n_dirs=2048)
check("different seed -> different geometry",
      sha(os.path.join(d1, pairs[0][0])) != sha(os.path.join(d3, "_geometry_data/0/world_other.xcg")))

print("== validate gate ==")
errors, warnings = A.validate_package(d1)
check("generated package validates clean", not errors and not warnings,
      f"errors={errors} warnings={warnings}")

print("== size_hint discipline (Issue B) ==")
vec = Vector64(name="NoHint", components=2, units="m")
vec.values.extend([1.0, 2.0, 3.0, 4.0])
bad_path = os.path.join(ROOT, "nohint.xco")
try:
    A.write_xco(bad_path, vec)
    check("writer refuses size_hint-less Vector64", False)
except ValueError:
    check("writer refuses size_hint-less Vector64", True)
vec.size_hint.extend([2, 3])   # wrong on purpose
try:
    A.write_xco(bad_path, vec)
    A.read_xco(bad_path)
    check("reader rejects size_hint mismatch", False)
except ValueError as e:
    check("reader rejects size_hint mismatch", True, str(e))
vec.size_hint.clear(); vec.size_hint.extend([2, 2])
A.write_xco(bad_path, vec)
v = A.read_xco(bad_path)
check("round-trip values intact",
      list(v.values) == [1.0, 2.0, 3.0, 4.0] and v.components == 2)

print("== field sampling sanity ==")
vec_r = A.read_xco(os.path.join(d1, "_geometry_data/0/SurfaceRadius.xco"))
check("SurfaceRadius size_hint matches values",
      list(vec_r.size_hint) == [len(vec_r.values), vec_r.components])
R = meta_a["radius_m"]
elev = np.asarray(vec_r.values) - R
relief = meta_a["relief_m"]
check("elevations within relief budget", elev.min() > -0.6 * relief and elev.max() < 2.5 * relief,
      f"min={elev.min():.0f} max={elev.max():.0f} relief={relief:.0f}")
vec_b = A.read_xco(os.path.join(d1, "_geometry_data/0/Biome.xco"))
bm = np.asarray(vec_b.values).reshape(-1, 3)
check("biome rows sum to 1", bool(np.allclose(bm.sum(axis=1), 1.0, atol=1e-9)))
check("biome weights non-negative", bool((bm >= -1e-12).all()))

print("== xcs System JSON ==")
sysmsg = A.read_xcs(os.path.join(d1, "world_asset.xcs"))
check("appearance mode is implicit ray (3)", sysmsg.meta.appearance.mode == 3)
check("references the geometry file", len(sysmsg.referenced_files) == 1
      and os.path.exists(os.path.join(d1, sysmsg.referenced_files[0])))
names = [v.name for v in sysmsg.physical_constants.data]
check("physical constants carry Gravity + SeaLevelRadius",
      "Gravity" in names and "SeaLevelRadius" in names)
g = [v for v in sysmsg.physical_constants.data if v.name == "Gravity"][0]
check("gravity is SI standard", abs(g.values[0] - 9.80665) < 1e-12
      and A.parse_units(g.units) == "m s^-2")

shutil.rmtree(ROOT, ignore_errors=True)
print()
if FAILS:
    print(f"test_assets: {len(FAILS)} FAILURE(S): {FAILS}")
    sys.exit(1)
print("test_assets: all checks passed")
