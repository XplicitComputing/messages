// Op codes and keyword schema for xc-shape.
//
// Codes MUST match common/element_types.h, common/sdfops.h and common/sdf.hpp
// numerically (the GPU switches on them). web/tests/schema-drift.test.mjs
// parses common/sdf_text.hpp and fails if this table drifts from it.
// Field lists describe the leading scalar parameters as consumed by sdf3d()
// (flat order); trailing stored params beyond the field list are preserved
// verbatim on write-back but not edited in the inspector.
export const OP = {
  NO_OP: 0,
  TRI3: 20, QUAD4: 24, PLANE3: 28,
  CUBOID2: 50, CUBOID_ROUNDED3: 51, CUBOID_FRAME3: 52, OCTAHEDRON2: 53, RHOMBUS5: 54,
  SPHERE2: 60, SPHERE_CUT3: 62, SPHERE_CUT_HOLLOW4: 63, DEATH_STAR4: 64,
  CAPSULE4: 65, VERTICAL_CAPSULE3: 66, SOLID_ANGLE3: 67, ELLIPSOID3: 70,
  CYLINDER3: 80, CYLINDER_INFINITE3: 81, CYLINDER_ROUNDED3: 82, VESICA_SEGMENT4: 85,
  CONE3: 90, CONE_ROUND4: 91, CONE_CAPPED4: 92,
  TORUS3: 95, TORUS_CAPPED4: 96, TORUS_LINK4: 97,
  GYROID2: 100, NEOVIUS1: 101, LIDINOID1: 102, SCHWARZ_PRIMITIVE1: 103,
  SCHWARZ_DIAMOND1: 104, FISCHER_KOCH2: 105, FISCHER2: 106, SPLIT_P2: 107,
  INVERT: 130, SHELL: 132, THICKEN: 134, THIN: 135,
  TRANSLATE: 136, ROTATE: 137, SCALE: 138, TRANSFORM: 139,
  UNION: 160, SMOOTH_UNION: 161, SUBTRACT: 162, SMOOTH_SUBTRACT: 163,
  DIFFERENCE: 164, SMOOTH_DIFFERENCE: 165, INTERSECT: 166, SMOOTH_INTERSECT: 167,
  XOR: 170, MIX: 172,
};
export const FIRST_UNARY_OP = 130;
export const FIRST_BINARY_OP = 160;
export const isTransformOp = (op) => op >= 136 && op <= 139;

const f = (name, def, min = -10, max = 10) => ({ name, def, min, max });
const xyz = (prefix, defs = [0.3, 0.3, 0.3]) => [
  f(`${prefix}_x`, defs[0]), f(`${prefix}_y`, defs[1]), f(`${prefix}_z`, defs[2])];

// kind: 'primitive' | 'unary' | 'binary'; nFixedParams >= 0 marks transforms.
export const KEYWORDS = {
  tri:               { code: OP.TRI3, kind: 'primitive', arity: 0, fields: [...xyz('a'), ...xyz('b'), ...xyz('c')] },
  quad:              { code: OP.QUAD4, kind: 'primitive', arity: 0, fields: [...xyz('a'), ...xyz('b'), ...xyz('c'), ...xyz('d')] },
  plane:             { code: OP.PLANE3, kind: 'primitive', arity: 0, fields: [...xyz('normal', [0, 1, 0]), f('h', 0)] },
  cuboid:            { code: OP.CUBOID2, kind: 'primitive', arity: 0, fields: xyz('half_extents') },
  cuboid_rounded:    { code: OP.CUBOID_ROUNDED3, kind: 'primitive', arity: 0, fields: [...xyz('half_extents'), f('radius', 0.05)] },
  cuboid_frame:      { code: OP.CUBOID_FRAME3, kind: 'primitive', arity: 0, fields: [...xyz('half_extents'), f('thickness', 0.05)] },
  octahedron:        { code: OP.OCTAHEDRON2, kind: 'primitive', arity: 0, fields: [f('size', 0.4)] },
  rhombus:           { code: OP.RHOMBUS5, kind: 'primitive', arity: 0, fields: [...xyz('la_lb_h'), f('ra', 0.1)] },
  sphere:            { code: OP.SPHERE2, kind: 'primitive', arity: 0, fields: [f('radius', 0.4, 0.001, 10)] },
  sphere_cut:        { code: OP.SPHERE_CUT3, kind: 'primitive', arity: 0, fields: [f('radius', 0.4), f('h', 0)] },
  sphere_cut_hollow: { code: OP.SPHERE_CUT_HOLLOW4, kind: 'primitive', arity: 0, fields: [f('radius', 0.4), f('h', -0.05), f('thickness', 0.02)] },
  death_star:        { code: OP.DEATH_STAR4, kind: 'primitive', arity: 0, fields: [f('ra', 0.4), f('rb', 0.1), f('d', 0.2)] },
  capsule:           { code: OP.CAPSULE4, kind: 'primitive', arity: 0, fields: [...xyz('a', [0, -0.2, 0]), ...xyz('b', [0, 0.2, 0]), f('radius', 0.1)] },
  vertical_capsule:  { code: OP.VERTICAL_CAPSULE3, kind: 'primitive', arity: 0, fields: [f('height', 0.4), f('radius', 0.1)] },
  solid_angle:       { code: OP.SOLID_ANGLE3, kind: 'primitive', arity: 0, fields: [f('ra', 0.4), f('c_x', 0.5), f('c_y', 0.866)] },
  ellipsoid:         { code: OP.ELLIPSOID3, kind: 'primitive', arity: 0, fields: xyz('radii') },
  cylinder:          { code: OP.CYLINDER3, kind: 'primitive', arity: 0, fields: [...xyz('a'), ...xyz('b'), f('radius', 0.1)] },
  cylinder_infinite: { code: OP.CYLINDER_INFINITE3, kind: 'primitive', arity: 0, fields: [f('cx', 0), f('cy', 0), f('radius', 0.2)] },
  cylinder_rounded:  { code: OP.CYLINDER_ROUNDED3, kind: 'primitive', arity: 0, fields: [f('ra', 0.25), f('rb', 0.2), f('h', 0.01)] },
  vesica_segment:    { code: OP.VESICA_SEGMENT4, kind: 'primitive', arity: 0, fields: [...xyz('a'), ...xyz('b'), f('w', 0.1)] },
  cone:              { code: OP.CONE3, kind: 'primitive', arity: 0, fields: [f('q_x', 0.3), f('q_y', -0.2)] },
  cone_round:        { code: OP.CONE_ROUND4, kind: 'primitive', arity: 0, fields: [f('_pad', 0), f('r1', 0.3), f('r2', 0.1), f('h', 0.4)] },
  cone_capped:       { code: OP.CONE_CAPPED4, kind: 'primitive', arity: 0, fields: [f('_pad', 0), f('r2', 0.1), f('r1', 0.3), f('h', 0.4)] },
  torus:             { code: OP.TORUS3, kind: 'primitive', arity: 0, fields: [f('R', 0.4), f('r', 0.05)] },
  torus_capped:      { code: OP.TORUS_CAPPED4, kind: 'primitive', arity: 0, fields: [f('sc_x', 1), f('sc_y', 0), f('ra', 0.3), f('rb', 0.05)] },
  torus_link:        { code: OP.TORUS_LINK4, kind: 'primitive', arity: 0, fields: [f('le', 0.2), f('r1', 0.2), f('r2', 0.05)] },
  gyroid:            { code: OP.GYROID2, kind: 'primitive', arity: 0, fields: [f('a', 0.02, 0.001, 10)] },
  neovius:           { code: OP.NEOVIUS1, kind: 'primitive', arity: 0, fields: [f('a', 0.02, 0.001, 10)] },
  lidinoid:          { code: OP.LIDINOID1, kind: 'primitive', arity: 0, fields: [f('a', 0.02, 0.001, 10)] },
  schwarz_primitive: { code: OP.SCHWARZ_PRIMITIVE1, kind: 'primitive', arity: 0, fields: [f('a', 0.02, 0.001, 10)] },
  schwarz_diamond:   { code: OP.SCHWARZ_DIAMOND1, kind: 'primitive', arity: 0, fields: [f('a', 0.02, 0.001, 10)] },
  fischer_koch:      { code: OP.FISCHER_KOCH2, kind: 'primitive', arity: 0, fields: [f('a', 0.02, 0.001, 10)] },
  fischer:           { code: OP.FISCHER2, kind: 'primitive', arity: 0, fields: [f('a', 0.02), f('tau', 1)] },
  split_p:           { code: OP.SPLIT_P2, kind: 'primitive', arity: 0, fields: [f('a', 0.02), f('mu', 1)] },
  // scalar unary operators: optional k
  invert:            { code: OP.INVERT, kind: 'unary', arity: 1, kLabel: '—' },
  shell:             { code: OP.SHELL, kind: 'unary', arity: 1, kLabel: 'thickness' },
  thicken:           { code: OP.THICKEN, kind: 'unary', arity: 1, kLabel: 'thickness' },
  thin:              { code: OP.THIN, kind: 'unary', arity: 1, kLabel: 'thickness' },
  // transform operators: fixed vector parameters (see common/sdfops.h)
  translate:         { code: OP.TRANSLATE, kind: 'unary', arity: 1, nFixedParams: 3, fields: xyz('t', [0.3, 0, 0]) },
  rotate:            { code: OP.ROTATE, kind: 'unary', arity: 1, nFixedParams: 7, fields: [...xyz('axis', [0, 0, 1]), f('angle_rad', 0.785398), ...xyz('pivot')] },
  scale:             { code: OP.SCALE, kind: 'unary', arity: 1, nFixedParams: 3, fields: xyz('s', [1, 1, 1]) },
  transform:         { code: OP.TRANSFORM, kind: 'unary', arity: 1, nFixedParams: 10, fields: [...xyz('t'), f('quat_x', 0), f('quat_y', 0), f('quat_z', 0), f('quat_w', 1), ...xyz('s', [1, 1, 1])] },
  // binary operators: optional k
  union:             { code: OP.UNION, kind: 'binary', arity: 2 },
  smooth_union:      { code: OP.SMOOTH_UNION, kind: 'binary', arity: 2, kLabel: 'radius' },
  subtract:          { code: OP.SUBTRACT, kind: 'binary', arity: 2 },
  smooth_subtract:   { code: OP.SMOOTH_SUBTRACT, kind: 'binary', arity: 2, kLabel: 'radius' },
  difference:        { code: OP.DIFFERENCE, kind: 'binary', arity: 2 },
  smooth_difference: { code: OP.SMOOTH_DIFFERENCE, kind: 'binary', arity: 2, kLabel: 'radius' },
  intersect:         { code: OP.INTERSECT, kind: 'binary', arity: 2 },
  smooth_intersect:  { code: OP.SMOOTH_INTERSECT, kind: 'binary', arity: 2, kLabel: 'radius' },
  xor:               { code: OP.XOR, kind: 'binary', arity: 2 },
  mix:               { code: OP.MIX, kind: 'binary', arity: 2, kLabel: 'h (0..1)' },
};
export const keywordByCode = new Map(Object.entries(KEYWORDS).map(([name, kw]) => [kw.code, { name, ...kw }]));
