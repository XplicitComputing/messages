"""jenga_core.py — Python mirror of web/jenga.js (pure logic, SI units).

Same constants, same contact/COM stability model, same fall rules. The parity
gate (parity.py) drives identical op sequences through both cores and requires
bit-identical canonical state dumps. Used by the TUI launcher.
"""
import copy

BLOCK_L = 0.150          # m, long axis
BLOCK_W = 0.050          # m, short axis
BLOCK_H = 0.025          # m, layer thickness
SLOTS_PER_LAYER = 3      # blocks per layer [-]
TABLE_HALF_X = 0.30      # m
TABLE_HALF_Z = 0.20      # m
FLOOR_Y = -0.75          # m, floor plane below the table top (y = 0)
EPS = 1e-6               # m, face-coincidence tolerance


def layer_yaw(layer):
    return 0 if layer % 2 == 0 else 90          # deg


def slot_position(layer, slot):                 # centre [m]
    cross = (slot - 1) * BLOCK_W                # m
    return (0.0, cross) if layer_yaw(layer) == 0 else (cross, 0.0)


def footprint(b):                               # [m]
    return (BLOCK_W, BLOCK_L) if b['yaw'] == 90 else (BLOCK_L, BLOCK_W)


def _make_block(bid, layer, slot):
    x, z = slot_position(layer, slot)
    return {'id': bid, 'layer': layer, 'slot': slot, 'x': x, 'z': z,
            'y': (layer + 0.5) * BLOCK_H, 'yaw': layer_yaw(layer), 'state': 'tower'}


def create_tower(layers=18):
    blocks, bid = [], 0
    for layer in range(layers):
        for slot in range(SLOTS_PER_LAYER):
            blocks.append(_make_block(bid, layer, slot)); bid += 1
    return {'layers': layers, 'blocks': blocks, 'held': None,
            'over': False, 'collapse': False, 'moves': 0}


def by_id(state, bid):
    for b in state['blocks']:
        if b['id'] == bid:
            return b
    return None


def tower_blocks(state):
    return [b for b in state['blocks'] if b['state'] == 'tower']


def top_layer_index(state):
    m = -1
    for b in state['blocks']:
        if b['state'] == 'tower' and b['layer'] > m:
            m = b['layer']
    return m


# ---- contacts & centre-of-moments stability ------------------------------------
# A contact patch is the overlap rectangle between a block's footprint and a
# block whose top face coincides with its bottom face [m].
def _overlap_rect(a, b):
    adx, adz = footprint(a); bdx, bdz = footprint(b)
    x0 = max(a['x'] - adx / 2, b['x'] - bdx / 2); x1 = min(a['x'] + adx / 2, b['x'] + bdx / 2)
    z0 = max(a['z'] - adz / 2, b['z'] - bdz / 2); z1 = min(a['z'] + adz / 2, b['z'] + bdz / 2)
    return {'x0': x0, 'x1': x1, 'z0': z0, 'z1': z1} if (x1 > x0 and z1 > z0) else None


def _overlap_area(a, b):                        # horizontal overlap [m^2]
    r = _overlap_rect(a, b)
    return (r['x1'] - r['x0']) * (r['z1'] - r['z0']) if r else 0.0


def contact_patches(state, b, centre_y=None):   # below-contacts at a height [m]
    if centre_y is None:
        centre_y = b['y']
    bottom = centre_y - BLOCK_H / 2             # m
    patches = []
    for o in tower_blocks(state):
        if o is b or abs((o['y'] + BLOCK_H / 2) - bottom) >= EPS:
            continue
        r = _overlap_rect(b, o)
        if r:
            patches.append({**r, 'other': o['id'], 'area': (r['x1'] - r['x0']) * (r['z1'] - r['z0'])})
    return patches


def convex_hull(points):                        # monotone chain, CCW [[x,z],...]
    pts = sorted({(p[0], p[1]) for p in points})
    if len(pts) < 3:
        return [list(p) for p in pts]

    def cross(o, a, c):
        return (a[0] - o[0]) * (c[1] - o[1]) - (a[1] - o[1]) * (c[0] - o[0])
    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return [list(p) for p in lower[:-1] + upper[:-1]]


def point_in_convex(hull, px, pz):              # boundary counts as inside
    if len(hull) < 3:
        return False
    sign = 0
    for i in range(len(hull)):
        x0, z0 = hull[i]; x1, z1 = hull[(i + 1) % len(hull)]
        c = (x1 - x0) * (pz - z0) - (z1 - z0) * (px - x0)      # cross(edge, p-vertex) [m^2]
        if abs(c) < 1e-12:
            continue
        s = 1 if c > 0 else -1
        if sign == 0:
            sign = s
        elif s != sign:
            return False
    return True


def support_polygon(state, b, centre_y=None):   # convex hull of contact patches [[x,z],...]
    corners = []
    for p in contact_patches(state, b, centre_y):
        corners += [(p['x0'], p['z0']), (p['x1'], p['z0']), (p['x1'], p['z1']), (p['x0'], p['z1'])]
    return convex_hull(corners)


def _on_table(b, centre_y=None):                # bottom face on the table top [m]
    if centre_y is None:
        centre_y = b['y']
    dx, dz = footprint(b)
    return (abs(centre_y - BLOCK_H / 2) < EPS
            and abs(b['x']) + dx / 2 <= TABLE_HALF_X + EPS
            and abs(b['z']) + dz / 2 <= TABLE_HALF_Z + EPS)


def com_inside_support(state, b, centre_y=None):
    # Centre of moments: uniform block -> COM at geometric centre.
    if _on_table(b, centre_y):
        return True
    return point_in_convex(support_polygon(state, b, centre_y), b['x'], b['z'])


def support_fraction(state, b, centre_y=None):  # [-]
    if b['state'] != 'tower':
        return 0.0
    if _on_table(b, centre_y):
        return 1.0                              # resting on the table
    dx, dz = footprint(b)
    area = sum(p['area'] for p in contact_patches(state, b, centre_y))   # m^2
    return min(1.0, area / (dx * dz))


def load_centroids(state):
    # Net-moment load distribution: each block's accumulated load (own mass +
    # everything above it) flows down through below-contacts in proportion to
    # patch area, landing at patch centroids. Returns id -> {m, mx, mz}
    # first moments; effective COM of a block = (mx/m, mz/m).
    acc = {}
    for b in tower_blocks(state):
        acc[b['id']] = {'m': 1.0, 'mx': b['x'], 'mz': b['z']}   # own mass at COM
    for o in sorted(tower_blocks(state), key=lambda b: -b['y']):  # top first
        patches = contact_patches(state, o)
        if not patches:
            continue
        total = sum(p['area'] for p in patches)                  # m^2
        A = acc[o['id']]
        for p in patches:
            share = p['area'] / total
            S = acc[p['other']]
            S['m'] += A['m'] * share
            S['mx'] += A['m'] * share * (p['x0'] + p['x1']) / 2   # load lands at patch centroid [m]
            S['mz'] += A['m'] * share * (p['z0'] + p['z1']) / 2
    return acc


def effective_com(state, b, loads=None):        # resultant load centroid [m]
    A = (loads if loads is not None else load_centroids(state)).get(b['id'])
    return (A['mx'] / A['m'], A['mz'] / A['m']) if A else (b['x'], b['z'])


def is_stable(state, b, loads=None):
    # Stable <=> the net-moment resultant (own mass + load from above) projects
    # inside the support polygon. Bearing area alone never decides.
    if _on_table(b):
        return True
    hull = support_polygon(state, b)
    if len(hull) < 3:
        return False                            # no contact polygon: nothing carries it
    ex, ez = effective_com(state, b, loads)
    return point_in_convex(hull, ex, ez)


def _is_stable_at(state, b, centre_y):          # hypothetical height [m], geometric COM
    if _on_table(b, centre_y):
        return True
    return point_in_convex(support_polygon(state, b, centre_y), b['x'], b['z'])


def contacts_of(state, b):
    # All face contacts: below / above (vertical load path) and side
    # (same-height neighbours sharing an edge segment). Side contacts are
    # reported but do not carry vertical load in this model.
    out = []
    fdx, fdz = footprint(b)
    for o in tower_blocks(state):
        if o is b:
            continue
        odx, odz = footprint(o)
        if abs((o['y'] + BLOCK_H / 2) - (b['y'] - BLOCK_H / 2)) < EPS:          # o below b
            r = _overlap_rect(b, o)
            if r:
                out.append({'other': o['id'], 'kind': 'below',
                            'area': (r['x1'] - r['x0']) * (r['z1'] - r['z0'])})
        elif abs((o['y'] - BLOCK_H / 2) - (b['y'] + BLOCK_H / 2)) < EPS:        # o above b
            r = _overlap_rect(b, o)
            if r:
                out.append({'other': o['id'], 'kind': 'above',
                            'area': (r['x1'] - r['x0']) * (r['z1'] - r['z0'])})
        elif abs(o['y'] - b['y']) < EPS:                                        # same height: side touch
            z_ov = min(b['z'] + fdz / 2, o['z'] + odz / 2) - max(b['z'] - fdz / 2, o['z'] - odz / 2)
            x_ov = min(b['x'] + fdx / 2, o['x'] + odx / 2) - max(b['x'] - fdx / 2, o['x'] - odx / 2)
            if abs((b['x'] + fdx / 2) - (o['x'] - odx / 2)) < EPS or abs((o['x'] + odx / 2) - (b['x'] - fdx / 2)) < EPS:
                out.append({'other': o['id'], 'kind': 'side', 'area': max(0.0, z_ov) * BLOCK_H})
            elif abs((b['z'] + fdz / 2) - (o['z'] - odz / 2)) < EPS or abs((o['z'] + odz / 2) - (b['z'] - fdz / 2)) < EPS:
                out.append({'other': o['id'], 'kind': 'side', 'area': max(0.0, x_ov) * BLOCK_H})
    return out


def is_pullable(state, b):
    return bool(b) and b['state'] == 'tower' and not state['over'] \
        and b['layer'] < top_layer_index(state)


def next_placement(state):
    top = top_layer_index(state)
    if top < 0:
        return {'layer': 0, 'yaw': 0,
                'slots': [{'slot': s, 'x': slot_position(0, s)[0],
                           'z': slot_position(0, s)[1], 'y': 0.5 * BLOCK_H}
                          for s in range(SLOTS_PER_LAYER)]}
    occupied = {b['slot'] for b in tower_blocks(state) if b['layer'] == top}
    if len(occupied) < SLOTS_PER_LAYER:
        return {'layer': top, 'yaw': layer_yaw(top),
                'slots': [{'slot': s, 'x': slot_position(top, s)[0],
                           'z': slot_position(top, s)[1], 'y': (top + 0.5) * BLOCK_H}
                          for s in range(SLOTS_PER_LAYER) if s not in occupied]}
    layer = top + 1
    return {'layer': layer, 'yaw': layer_yaw(layer),
            'slots': [{'slot': s, 'x': slot_position(layer, s)[0],
                       'z': slot_position(layer, s)[1], 'y': (layer + 0.5) * BLOCK_H}
                      for s in range(SLOTS_PER_LAYER)]}


def pull_block(state, bid):
    b = by_id(state, bid)
    if not is_pullable(state, b):
        return None
    b['state'] = 'held'; state['held'] = bid; state['moves'] += 1
    return b


def _path_clear(state, b, top, bottom):
    # Swept-volume clearance: no tower block may intersect the vertical path
    # from `bottom` down to `top` over b's footprint — else a drop would tunnel.
    for o in tower_blocks(state):
        if o is b:
            continue
        o_top = o['y'] + BLOCK_H / 2; o_bottom = o['y'] - BLOCK_H / 2   # m
        if o_bottom < bottom - EPS and o_top > top + EPS and _overlap_area(b, o) > 0:
            return False
    return True


def _find_landing(state, b):
    # Highest surface strictly below that is adequate (bearing + moment at the
    # landing height) with a clear fall column [m], or None if none qualifies.
    bottom = b['y'] - BLOCK_H / 2               # m
    tops = {o['y'] + BLOCK_H / 2 for o in tower_blocks(state)
            if o is not b and o['y'] + BLOCK_H / 2 < bottom - EPS and _overlap_area(b, o) > 0}
    for top in sorted(tops, reverse=True):      # highest first
        if _is_stable_at(state, b, top + BLOCK_H / 2) and _path_clear(state, b, top, bottom):
            return top
    return None


def _fall_direction(state, b):
    # Tip direction: unit [dx, dz] from the support centroid toward the COM —
    # i.e. toward the unsupported side. No contact at all -> away from centre.
    patches = contact_patches(state, b)
    if patches:
        area = sum(p['area'] for p in patches)  # m^2
        cx = sum((p['x0'] + p['x1']) / 2 * p['area'] for p in patches) / area   # [m]
        cz = sum((p['z0'] + p['z1']) / 2 * p['area'] for p in patches) / area
        d = (b['x'] - cx, b['z'] - cz)
    else:
        d = (b['x'], b['z'])
    import math
    length = math.hypot(*d)
    return (1.0, 0.0) if length < 1e-9 else (d[0] / length, d[1] / length)      # [-]


def settle(state):
    """Resolve the lowest unstable block until stable or collapsed.
    Events: {'type': 'drop', ...} clear vertical fall;
            {'type': 'tip', ..., 'dirX', 'dirZ'} topples toward unsupported side."""
    events = []
    if state['over']:
        return events
    guard = len(state['blocks']) * 4 + 8        # termination bound [-]
    while guard > 0:
        guard -= 1
        loads = load_centroids(state)           # net moments for this configuration
        unstable = sorted((b for b in tower_blocks(state) if not is_stable(state, b, loads)),
                          key=lambda b: b['y'])
        if not unstable:
            break
        b = unstable[0]
        from_x, from_z, from_y = b['x'], b['z'], b['y']   # m
        land_top = _find_landing(state, b)                # highest adequate, clear surface [m]
        if land_top is not None:
            b['y'] = land_top + BLOCK_H / 2
            b['layer'] = round(b['y'] / BLOCK_H - 0.5)
            events.append({'type': 'drop', 'id': b['id'], 'fromX': from_x, 'fromZ': from_z,
                           'fromY': from_y, 'toX': b['x'], 'toZ': b['z'], 'toY': b['y']})
        else:
            # No adequate landing with a clear path: tip off toward the unsupported side.
            dx, dz = _fall_direction(state, b)            # [-]
            fdx, fdz = footprint(b)
            reach = abs(dx) * fdx / 2 + abs(dz) * fdz / 2 + 0.01   # m past the edge
            b['x'] += dx * reach; b['z'] += dz * reach
            b['y'] = FLOOR_Y + BLOCK_H / 2
            b['state'] = 'down'
            state['collapse'] = True; state['over'] = True
            events.append({'type': 'tip', 'id': b['id'], 'fromX': from_x, 'fromZ': from_z,
                           'fromY': from_y, 'toX': b['x'], 'toZ': b['z'], 'toY': b['y'],
                           'dirX': dx, 'dirZ': dz})
            break                                         # first topple ends the game
    return events


def place_block(state, slot):
    if state['held'] is None or state['over']:  # id 0 is a real block
        return None
    p = next_placement(state)
    spec = next((s for s in p['slots'] if s['slot'] == slot), None)
    if spec is None:
        return None
    b = by_id(state, state['held'])
    b.update({'layer': p['layer'], 'slot': spec['slot'], 'x': spec['x'],
              'z': spec['z'], 'y': spec['y'], 'yaw': p['yaw'], 'state': 'tower'})
    state['held'] = None
    return b


def _moment_margin(state, b):
    # Distance [m] from the COM projection to the nearest support-polygon edge.
    if _on_table(b):
        return float('inf')                     # fully supported by the table
    hull = support_polygon(state, b)
    if len(hull) < 3:
        return -1.0                             # no polygon: already unstable [-]
    import math
    m = float('inf')
    for i in range(len(hull)):
        x0, z0 = hull[i]; x1, z1 = hull[(i + 1) % len(hull)]
        dx, dz = x1 - x0, z1 - z0
        t = max(0.0, min(1.0, ((b['x'] - x0) * dx + (b['z'] - z0) * dz) / (dx * dx + dz * dz)))
        m = min(m, math.hypot(b['x'] - (x0 + t * dx), b['z'] - (z0 + t * dz)))   # [m]
    return m


def _weakest_margin(state):                     # tower's worst moment margin [m]
    m = min((_moment_margin(state, b) for b in tower_blocks(state)), default=1.0)
    return 1.0 if m == float('inf') else m      # all on table: arbitrary cap [-]


def choose_cpu_block(state):
    """Deterministic: simulate every pullable block on a clone; pick the
    safest — no collapse, fewest events, largest weakest moment margin (keeps
    support balanced), then lowest layer, end slots before middle."""
    best = None
    for b in tower_blocks(state):
        if not is_pullable(state, b):
            continue
        sim = copy.deepcopy(state)
        pull_block(sim, b['id'])
        events = settle(sim)
        cand = {'id': b['id'], 'layer': b['layer'], 'slot': b['slot'],
                'drops': len(events), 'collapse': sim['collapse'],
                'margin': _weakest_margin(sim)}
        if best is None or (cand['collapse'] != best['collapse'] and not cand['collapse']) \
                or (cand['collapse'] == best['collapse'] and cand['drops'] != best['drops']
                    and cand['drops'] < best['drops']) \
                or (cand['collapse'] == best['collapse'] and cand['drops'] == best['drops']
                    and cand['margin'] != best['margin'] and cand['margin'] > best['margin']) \
                or (cand['collapse'] == best['collapse'] and cand['drops'] == best['drops']
                    and cand['margin'] == best['margin']
                    and cand['layer'] != best['layer'] and cand['layer'] < best['layer']) \
                or (cand['collapse'] == best['collapse'] and cand['drops'] == best['drops']
                    and cand['margin'] == best['margin'] and cand['layer'] == best['layer']
                    and (cand['slot'] == 1) != (best['slot'] == 1) and cand['slot'] != 1) \
                or (cand['collapse'] == best['collapse'] and cand['drops'] == best['drops']
                    and cand['margin'] == best['margin'] and cand['layer'] == best['layer']
                    and (cand['slot'] == 1) == (best['slot'] == 1) and cand['id'] < best['id']):
            best = cand
    return best['id'] if best else None
