#!/usr/bin/env python3
"""test_core.py — Python-core assertions mirroring web/test_jenga.mjs."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jenga_core as JC  # noqa: E402

failures = []
def ok(cond, name):
    if not cond:
        failures.append(name)
        print('FAIL:', name)

s = JC.create_tower(18)
ok(len(s['blocks']) == 54, 'default tower has 54 blocks')
ok(JC.top_layer_index(s) == 17, 'top layer index 17')
ok(abs(JC.support_fraction(s, JC.by_id(s, 3)) - 1.0) < 1e-9, 'fresh block fully supported')
ok(not JC.is_pullable(s, JC.by_id(s, 53)), 'top layer not pullable')

s = JC.create_tower(18)
JC.pull_block(s, 1)
ok(JC.settle(s) == [] and not s['over'], 'single base pull is safe')
ok(JC.com_inside_support(s, JC.by_id(s, 3)), 'two patches: COM inside support polygon')
JC.pull_block(s, 0)
ok(not JC.is_stable(s, JC.by_id(s, 3)), 'one patch: COM outside -> unstable')
ev = JC.settle(s)
ok(len(ev) == 1 and ev[0]['type'] == 'tip' and s['collapse'], 'second base pull tips and collapses')

s = JC.create_tower(18)
JC.pull_block(s, 0); JC.settle(s)
JC.pull_block(s, 2)
ok(JC.settle(s) == [] and not s['over'], 'end+end: middle patch is moment-balanced')

s = JC.create_tower(18)
JC.pull_block(s, 0); JC.settle(s)
ok(abs(JC.effective_com(s, JC.by_id(s, 3))[1]) < 1e-9, 'symmetric load above: resultant centred')
JC.pull_block(s, 8); JC.settle(s)                          # remove layer-2 slot 2
ok(JC.effective_com(s, JC.by_id(s, 3))[1] < -0.005 and JC.is_stable(s, JC.by_id(s, 3)),
   'resultant shifts -z with asymmetric load, still balanced')

s = JC.create_tower(18)
c = JC.contacts_of(s, JC.by_id(s, 3))
ok(sum(1 for x in c if x['kind'] == 'below') == 3, 'layer-1 block has 3 below contacts')

t = JC.create_tower(5)
for bid in (6, 7, 8):
    JC.by_id(t, bid)['state'] = 'down'                          # synthetic: layer 2 gone
ev = JC.settle(t)
ok(len(ev) == 6 and all(e['type'] == 'drop' for e in ev) and not t['over'],
   'clear-path drops onto layer below, no collapse')

s = JC.create_tower(18)
JC.pull_block(s, 16); JC.settle(s)
b = JC.place_block(s, 1)
ok(b is not None and b['layer'] == 18 and b['yaw'] == 0, 'placement starts new layer')

s = JC.create_tower(6)
JC.pull_block(s, 0); JC.settle(s)
ok(JC.place_block(s, 2) is not None, 'block id 0 can be placed (falsy-id guard)')

ok(JC.choose_cpu_block(JC.create_tower(18)) == JC.choose_cpu_block(JC.create_tower(18)),
   'CPU choice deterministic')

print(f"test_core: {'FAILED: ' + str(failures) if failures else 'all passed'}")
sys.exit(1 if failures else 0)
