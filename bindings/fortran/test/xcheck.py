#!/usr/bin/env python3
"""
xcheck.py -- cross-validate the Fortran bindings against Google protobuf.

For every message type in the XC-Messages schema:
  1. build a richly populated reference instance (all fields set),
  2. serialize it with protoc-generated Python -> out/py_<type>.bin,
  3. if the Fortran harness produced out/ft_<type>.bin:
       - compare bytes exactly (canonical encoding equality),
       - parse the Fortran file and assert every field matches.

Usage: python3 test/xcheck.py [--write-only]
"""
import sys, os, struct

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "pybindings"))
OUT = os.path.join(HERE, "..", "out")

import vector_pb2 as vector
import spatial_pb2 as spatial
import meta_pb2 as meta
import concept_pb2 as concept

# --------------------------------------------------------------------------
# reference values (mirrored field-for-field in test/test_messages.f90)
# --------------------------------------------------------------------------

def build_vector_types():
    """Return {name: message} for vector.proto types."""
    out = {}

    r = vector.Revision(); r.major_rev = 4; r.minor_rev = 13
    out["Revision"] = r

    e = vector.Extrema()
    e.dims = 3
    e.min.extend([-10.5, -20.25, 0.0])
    e.max.extend([10.5, 20.25, 100.0])
    e.is_set = True
    e.coordinate_space = 2                      # m
    out["Extrema"] = e

    v32 = vector.Vector32()
    v32.name = "Velocity"
    v32.components = 3
    v32.interleaved = True
    v32.revision.major_rev = 1; v32.revision.minor_rev = 2
    v32.units = "m/s"
    v32.comment = "client-side FP32 velocity"
    v32.offset = 7
    v32.values.extend([1.5, -2.5, 0.5, 3.25])
    v32.size_hint.extend([16, 32])
    out["Vector32"] = v32

    v64 = vector.Vector64()
    v64.name = "Position"
    v64.components = 3
    v64.interleaved = True
    v64.revision.major_rev = 4; v64.revision.minor_rev = 13
    v64.units = "m"
    v64.comment = "nodal positions, interleaved xyz"
    v64.offset = 2**33                          # multi-byte uint64 varint
    v64.values.extend([1.5, -2.25, 0.0, 3.141592653589793, 1e-300, 1.7976931348623157e308])
    v64.size_hint.extend([1024, 4096, 65536])
    out["Vector64"] = v64

    sm = vector.SparseMatrix()
    sm.name = "stiffness"
    sm.size_hint.extend([100, 100])
    sm.indices.extend([0, 5, 7, 2**31 - 1])     # uint32 max
    sm.values.extend([1.0, -4.0, 8.25, 0.125])
    sm.bounds.dims = 2
    sm.bounds.min.extend([0.0, 0.0])
    sm.bounds.max.extend([1.0, 1.0])
    sm.bounds.is_set = True
    out["SparseMatrix"] = sm

    rule = vector.Rule()
    rule.pk = "temperature|cell"
    rule.op = 3                                 # comparator enum
    rule.value = -273.15
    rule.algorithms.extend(["set_uniform", "relax"])
    rule.failed_nodes.extend([3, 17, 2**32 - 1])
    rule.failed_values.extend([0.5, -0.5])
    out["Rule"] = rule

    rec = vector.Record64()
    rec.name = "physics"
    rec.owner = "solver"
    rec.revision.major_rev = 2; rec.revision.minor_rev = 0
    rec.length_units = 2                        # m
    req = rec.requirements.add(); req.pk = "pressure|face"; req.op = 1; req.value = 101325.0
    d1 = rec.data.add(); d1.name = "density"; d1.components = 1; d1.units = "kg/m^3"
    d1.values.extend([1.225, 1.225])
    m1 = rec.matrix.add(); m1.name = "coupling"; m1.indices.extend([0, 1]); m1.values.extend([2.0, -2.0])
    out["Record64"] = rec

    ui = vector.UIndices()
    ui.name = "node_map"
    ui.components = 1
    ui.interleaved = False
    ui.revision.major_rev = 9
    ui.offset = 2**32
    ui.values.extend([0, 1, 2**31 - 1, 2**32 - 1])
    out["UIndices"] = ui

    el = vector.Elements()
    el.element_indices.extend([0, 1, 2, 1000])
    el.element_types.extend([5, 5, 9, 12])      # tet4, tet4, hex8...
    el.element_ids.extend([-1, 0, 7, 2**31 - 1])# signed region ids
    el.node_indices.extend([0, 1, 2, 3, 4, 5, 6, 7])
    el.element_centers.extend([0.5, 0.5, 0.5, 1.5, 0.5, 0.5, 2.5, 0.5])
    el.element_measures.extend([0.3, 0.4, 0.5])
    out["Elements"] = el

    f = vector.File()
    f.name = "symbol.svg"
    f.payload = b"\x00\xFF\x80ABC\x7F\x01"      # binary-safe payload
    f.is_local = True
    f.is_exported = False
    f.time_created = 2**40
    f.time_modified = 2**40 + 12345
    out["File"] = f

    dn = vector.DirentNode()
    dn.dirname = "/geometry"
    dn.files.extend(["mesh.xcg", "bounds.json"])
    sub = dn.subdirs.add(); sub.dirname = "patches"
    sub.files.extend(["surface_0.xcg"])
    sub2 = sub.subdirs.add(); sub2.dirname = "deep"; sub2.files.extend(["x.bin"])
    out["DirentNode"] = dn

    return out


def build_spatial_types():
    out = {}

    sh = spatial.Shape()
    sh.opcode = 7
    sh.element_index = 42
    sh.value = -1.75
    dep = sh.dependencies.add(); dep.opcode = 2; dep.value = 0.5
    dep2 = sh.dependencies.add(); dep2.opcode = 3
    out["Shape"] = sh

    z = spatial.Zone()
    z.name = "inlet"
    z.id = -5                                   # negative int32
    z.dimensionality = 2                        # face-surface
    z.revision.major_rev = 1; z.revision.minor_rev = 0
    z.elements.extend([0, 1, 2, 2**32 - 1])
    z.element_count = 4
    z.comments = "boundary patch"
    z.info = "velocity inlet"
    z.resource_name = "res/inlet"
    z.bounds.dims = 3
    z.bounds.min.extend([0.0, 0.0, 0.0])
    z.bounds.max.extend([1.0, 2.0, 3.0])
    z.bounds.is_set = True
    z.terminal_coord.extend([0.25, 0.75, 0.5])  # repeated float (packed by proto3)
    out["Zone"] = z

    gc = spatial.GridControl()
    gc.basis = 1
    gc.size.extend([10, 20, 30])
    gc.spacing.extend([0.1, 0.2, 0.3])
    gc.grading.extend([1.0, 1.1, -1.2])
    gc.length_units = 2
    gc.target_n = 2**35
    gc.bounds.dims = 3
    gc.bounds.min.extend([-1.0, -1.0, -1.0])
    gc.bounds.is_set = True
    gc.symmetries.extend([True, False, True])
    gc.interior = True
    gc.exterior = False
    gc.shell = True
    out["GridControl"] = gc

    mc = spatial.MeshControl()
    mc.target_n = 2**34
    mc.max_iterations = 100
    mc.size_ratio = 1.2
    mc.size_decay = 0.95
    mc.size_exponent = 1.0
    mc.curv_ratio = 1.1
    mc.curv_decay = 0.9
    mc.curv_exponent = 2.0
    mc.node_radius = 0.01
    mc.bounds.dims = 3
    mc.bounds.max.extend([10.0, 10.0, 10.0])
    mc.bounds.is_set = True
    mc.length_units = 2
    mc.interior = True; mc.exterior = True; mc.shell = False
    mc.equalize = True; mc.smooth = False
    mc.include_background = True
    mc.keep_existing_points = False
    mc.auto_fit_domain = True
    mc.boundary_layer_thickness = 0.05
    mc.symmetries.extend([False, True])
    mc.background_n = 2**33
    out["MeshControl"] = mc

    tc = spatial.TreeControl()
    tc.min_depth = 1
    tc.max_depth = 8
    tc.max_size = 2**40
    tc.ref_dimensionality = 3
    tc.length_units = 2
    tc.bounds.dims = 3
    tc.bounds.is_set = True
    out["TreeControl"] = tc

    top = spatial.Topology()
    top.name = "wing"
    top.type = 1
    top.ndim = 3
    top.basis = 0
    top.filename = "wing.xcg"
    top.revision.major_rev = 3; top.revision.minor_rev = 1
    top.info = "m"
    top.nodes.element_indices.extend([0, 1, 2, 3])
    top.nodes.node_indices.extend([10, 20, 30, 40])
    top.nodes.element_centers.extend([0.0, 0.0, 0.0, 1.0, 1.0, 1.0])
    top.edges.element_indices.extend([0, 1])
    top.edges.element_types.extend([1, 1])
    top.faces.element_indices.extend([0, 1, 2])
    top.faces.element_types.extend([3, 3, 3])
    top.faces.node_indices.extend([0, 1, 2, 1, 2, 3, 2, 3, 0])
    top.cells.element_indices.extend([0])
    top.cells.element_types.extend([5])
    top.cells.node_indices.extend([0, 1, 2, 3])
    top.implicit_shape.opcode = 7
    top.implicit_shape.value = 2.5
    dep = top.implicit_shape.dependencies.add(); dep.opcode = 1; dep.value = -0.5
    top.data.name = "topo_data"
    dv = top.data.data.add(); dv.name = "curvature"; dv.values.extend([0.1, 0.2])
    smat = top.sparse_data.add(); smat.name = "adj"; smat.indices.extend([0, 1]); smat.values.extend([1.0, 2.0])
    top.grid_control.basis = 1
    top.grid_control.size.extend([5, 5, 5])
    top.mesh_control.target_n = 1000
    top.tree_control.max_depth = 4
    out["Topology"] = top

    return out


def build_meta_types():
    out = {}

    gctl = meta.GraphicsControl()
    gctl.mode = 2
    gctl.style = 0xF | 0x3                    # bitfield
    gctl.color.extend([0.25, 0.5, 1.0])
    gctl.alpha = 0.75
    gctl.point_width = 2.0
    gctl.line_width = 1.5
    gctl.visible = True
    out["GraphicsControl"] = gctl

    rep = meta.Representation()
    rep.property_key = "pressure|cell"
    rep.color_map = 5
    rep.component = 0
    rep.auto_range = True
    rep.use_default_key = False
    rep.color_out_of_range = True
    rep.use_magnitude = False
    rep.displacement_multiplier = 1.25
    rep.range.extend([0.0, 101325.0])
    out["Representation"] = rep

    vis = meta.Visual()
    vis.region.name = "surface_0"
    vis.region.id = 0
    vis.region.dimensionality = 2
    vis.control.mode = 0
    vis.control.color.extend([1.0, 0.0, 0.0])
    vis.control.alpha = 1.0
    vis.control.visible = True
    vis.representation.property_key = "displacement"
    vis.representation.component = 2
    vis.points.extend([0, 1, 2, 3])
    vis.lines.extend([0, 1, 1, 2])
    vis.triangles.extend([0, 1, 2, 2, 3, 0])
    vis.indices_per_element.extend([3, 3])
    vis.elements_to_indices.extend([0, 3])
    vis.indices_to_elements.extend([0, 0, 1, 1])
    ex = vis.extras.add(); ex.name = "displacement"; ex.components = 3
    ex.values.extend([0.1, 0.2, 0.3])
    out["Visual"] = vis

    mt = meta.Meta()
    mt.name = "wing_system"
    mt.uid = -987654321                        # negative int64
    mt.directory = "/systems/wing"
    mt.symbol = "wing.svg"
    mt.owner = "graham"
    mt.comments = "validation case"
    mt.series = "s1"
    mt.sys_info = "linux-x64"
    mt.geom_info = "tet10"
    mt.parent = 42
    mt.created = 1700000000
    mt.saved = 1700000001
    mt.modified = 1700000002
    mt.iteration = 2**50
    mt.save_interval = 100
    mt.enabled = True
    mt.locked = False
    mt.auto_save = True
    mt.lightweight = False
    mt.revision.major_rev = 1; mt.revision.minor_rev = 0
    mt.version.major_rev = 2; mt.version.minor_rev = 5
    mt.bounds.dims = 3
    mt.bounds.min.extend([-1.0, -1.0, -1.0])
    mt.bounds.max.extend([1.0, 1.0, 1.0])
    mt.bounds.is_set = True
    mt.url = "https://xplicitcomputing.com"
    mt.appearance.mode = 2
    mt.appearance.color.extend([0.5, 0.5, 0.5])
    mt.appearance.alpha = 0.9
    mt.children.extend([101, 102, -1])         # packed int64 with negative
    mt.groups.extend([-1, 0, 3])               # packed int32 with negative
    mt.loops.extend([0, 1])
    mt.surfaces.extend([0, 1, 2])
    mt.volumes.extend([0])
    mt.global_transform.extend([float(i) * 0.5 for i in range(16)])
    mt.global_rate.extend([0.0] * 16)
    mt.global_accel.extend([9.81] + [0.0] * 15)
    mt.properties.extend(["pressure|cell", "temperature|cell"])
    med = mt.media.add()
    med.region.name = "vol_0"; med.region.id = 0; med.region.dimensionality = 3
    med.control.visible = True
    med.representation.property_key = "pressure|cell"
    med.triangles.extend([0, 1, 2])
    mt.symbol_transform.extend([1.0, 0.0, 0.0, 0.0])
    mt.length_units = 2
    mt.geometric_length_units = 2
    out["Meta"] = mt

    sc = meta.SliceControl()
    sc.name = "midspan"
    sc.center.extend([0.5, 0.5, 0.5])
    sc.normal.extend([0.0, 1.0, 0.0])
    sc.intersect = True
    sc.negative = False
    sc.positive = True
    out["SliceControl"] = sc

    cam = meta.CameraControl()
    cam.subject.extend([0.0, 0.0, 0.0])
    cam.offset.extend([1.0, 2.0, 3.0])
    cam.angle.extend([0.5, 0.25, 0.125])
    cam.scene_time = 1.5
    cam.magnification = 2.0
    cam.time_constant = 0.1
    cam.pan_sensitivity = 1.0
    cam.rotation_sensitivity = 0.5
    cam.zoom_sensitivity = 0.25
    cam.znear = 0.01
    cam.zfar = 1000.0
    cam.aov = 0.7853981633974483
    cam.resolution.extend([1920, 1080])
    cam.perspective = True
    cam.smooth = True
    cam.orbit = False
    cam.follow = True
    out["CameraControl"] = cam

    return out


def build_concept_types():
    out = {}

    var = concept.Variables()
    var.int_names.extend(["mesh_dim", "max_iter"])
    var.int_values.extend([3, -7])             # negative int32 packed
    var.int_descriptions.extend(["dimensionality", "iterations"])
    var.bool_names.extend(["turbulence"])
    var.bool_values.extend([True, False])
    var.bool_descriptions.extend(["enable turbulence model"])
    var.double_names.extend(["reynolds"])
    var.double_values.extend([1.0e6, -2.5])
    var.double_descriptions.extend(["Re", "negative check"])
    var.string_names.extend(["fluid"])
    var.string_values.extend(["air"])
    var.string_descriptions.extend(["working fluid"])
    out["Variables"] = var

    fn = concept.Function()
    fn.name = "advection"
    fn.argument_types.extend(["scalar", "vector"])
    fn.argument_descriptions.extend(["field", "velocity"])
    fn.inputs.extend(["u|cell", "v|cell"])
    fn.outputs.extend(["w|cell"])
    fn.constants.extend(["rho"])
    fn.to_be_defined.extend(["cfl"])
    d = fn.data.add(); d.name = "coeff"; d.values.extend([0.5, -0.5])
    fn.cpu_capable = True
    fn.gpu_capable = True
    fn.include_as_preprocessor = False
    fn.omit_from_main_loop = True
    fn.include_as_postprocessor = False
    fn.mutually_exclusive = True
    fn.only_once = False
    fn.push_front = True
    fn.dont_flatten = False
    fn.optional_types.extend(["tensor"])
    fn.optional_descriptions.extend(["stress tensor"])
    out["Function"] = fn

    cmd = concept.Command()
    cmd.function.name = "solve"
    cmd.function.cpu_capable = True
    cmd.args_are_set = True
    cmd.is_ready = False
    cmd.exec_count = 2**36
    cmd.simd_size = 8
    cmd.version = 3
    cmd.id = -555                              # negative int64
    cmd.n_kernel = 2**32
    cmd.progress = 0.42
    cmd.msg = "running"
    cmd.data.name = "cmd_data"
    cd = cmd.data.data.add(); cd.values.extend([1.0])
    b = cmd.before.add(); b.function.name = "init"; b.is_ready = True
    a = cmd.after.add(); a.function.name = "finalize"
    cmd.region_type = 2
    cmd.region_id = -9                         # negative int32
    out["Command"] = cmd

    scr = concept.Script()
    scr.name = "solver"
    scr.msg = "main solver script"
    scr.source_code = "# generated\nsolve()\n"
    scr.uid = -777
    scr.device = 1
    scr.status = 2
    scr.order = 0
    scr.progress = 0.5
    scr.variables.int_names.extend(["dt"])
    scr.variables.double_values.extend([0.001])
    seq = scr.sequence.add(); seq.function.name = "step"; seq.exec_count = 10
    scr.before.name = "pre"                    # recursive singular pointer field
    scr.after.name = "post"
    out["Script"] = scr

    mod = concept.Model()
    mod.name = "incompressible"
    mod.dofs.extend(["u", "v", "w", "p"])
    mod.algorithms.extend(["advection", "diffusion"])
    mod.available_outputs.extend(["pressure|cell"])
    mod.extra_properties.extend(["mach"])
    mod.compatible_conditions.extend(["inlet", "outlet"])
    sub = mod.sub_models.add(); sub.name = "turulence"; sub.dofs.extend(["k", "epsilon"])
    dd = mod.default_data; dd.name = "defaults"
    dv = dd.data.add(); dv.values.extend([1.0, 2.0])
    rl = mod.rules.add(); rl.pk = "pressure|cell"; rl.op = 1; rl.value = 0.0
    rl.algorithms.extend(["solve_p"])
    mx = mod.mutex_stack.add(); mx.pk = "turb"; mx.op = 2
    mk = mod.markov_matrix; mk.name = "markov"; mk.indices.extend([0, 1]); mk.values.extend([0.5, -0.5])
    out["Model"] = mod

    cp = concept.Coupling()
    cp.source_system = "fluid"
    cp.target_system = "structure"
    cp.source_uid = -111
    cp.target_uid = 222
    cp.source_region.name = "fsi_surface"
    cp.source_region.id = -3
    cp.source_region.dimensionality = 2
    cp.target_region.name = "struct_surface"
    cp.target_region.id = 4
    cp.sampling_mode = 5
    cp.name = "fsi_link"
    cp.dofs.extend(["displacement", "force"])
    cp.representation.property_key = "displacement"
    cp.representation.component = 0
    cp.enabled = True
    cp.forward = True
    cp.reverse = False
    out["Coupling"] = cp

    syst = concept.System()
    syst.meta.name = "full_system"
    syst.meta.uid = 2**40
    syst.meta.owner = "protoai"
    syst.meta.enabled = True
    s1 = syst.script.add(); s1.name = "main"; s1.progress = 1.0
    s2 = syst.script.add(); s2.name = "post"; s2.status = 3
    syst.local_transform.extend([float(i) for i in range(16)])
    syst.local_rate.extend([0.1] * 16)
    syst.local_accel.extend([0.0] * 16)
    syst.children.extend(["child_a", "child_b"])
    syst.referenced_files.extend(["geom.xcg"])
    ef = syst.embedded_files.add(); ef.name = "doc.txt"; ef.payload = b"hello"
    syst.notes.extend(["note one", "note two"])
    c1 = syst.couplings.add(); c1.name = "link1"; c1.enabled = True
    m1 = syst.models.add(); m1.name = "model1"; m1.dofs.extend(["p"])
    pc = syst.physical_constants; pc.name = "constants"
    pcv = pc.data.add(); pcv.values.extend([9.81, 273.15])
    cond = syst.conditions.add(); cond.function.name = "constraint"; cond.region_id = -1
    out["System"] = syst

    return out


ALL_BUILDERS = {
    "vector": build_vector_types,
    "spatial": build_spatial_types,
    "meta": build_meta_types,
    "concept": build_concept_types,
}

# expected field assertions for the Fortran->Python direction (parsed back)
def assert_fields(type_name, msg):
    """Spot-check a parsed message against reference values by re-serializing
    both and comparing canonical bytes -- strongest possible check."""
    ref = None
    for builder in ALL_BUILDERS.values():
        d = builder()
        if type_name in d:
            ref = d[type_name]
            break
    assert ref is not None, f"no reference for {type_name}"
    # canonical re-serialization equality implies field equality
    assert msg.SerializeToString() == ref.SerializeToString(), \
        f"{type_name}: parsed-from-fortran bytes differ from python reference"


def main():
    write_only = "--write-only" in sys.argv
    os.makedirs(OUT, exist_ok=True)
    n_written = 0
    n_checked = 0

    for group, builder in ALL_BUILDERS.items():
        data = builder()
        for type_name, msg in data.items():
            py_bytes = msg.SerializeToString()
            with open(os.path.join(OUT, f"py_{type_name}.bin"), "wb") as fh:
                fh.write(py_bytes)
            n_written += 1

            ft_path = os.path.join(OUT, f"ft_{type_name}.bin")
            if write_only or not os.path.exists(ft_path):
                continue
            with open(ft_path, "rb") as fh:
                ft_bytes = fh.read()
            if ft_bytes != py_bytes:
                print(f"BYTES DIFFER: {type_name}: py={len(py_bytes)} ft={len(ft_bytes)}")
                # locate first differing byte for diagnosis
                for i in range(min(len(py_bytes), len(ft_bytes))):
                    if py_bytes[i] != ft_bytes[i]:
                        print(f"  first diff at byte {i}: py={py_bytes[i]:02x} ft={ft_bytes[i]:02x}")
                        break
                sys.exit(1)
            # parse the Fortran file with protoc and compare canonical bytes
            parsed = type(msg)()
            parsed.ParseFromString(ft_bytes)
            assert_fields(type_name, parsed)
            n_checked += 1
            print(f"OK {type_name}: {len(py_bytes)} bytes byte-identical + fields match")

    print(f"\nxcheck done: wrote {n_written} python reference files, cross-checked {n_checked}")
    if n_checked == 0 and not write_only:
        print("(no ft_*.bin found -- run the Fortran harness first)")


if __name__ == "__main__":
    main()
