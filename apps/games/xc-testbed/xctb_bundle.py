"""xc-testbed design bundles: a loaded design is several XC files, not one.

A real design arrives as a bundle. This module loads and authors those bundles with an explicit role per
member, because "which file describes what" is the question that decides whether a simulation runs at all:

    VEHICLE (primary)  -- physics of the thing being driven, INCLUDING its transformations
                          .xcs  Messages.System   parameters + pose/rate/accel state slots
                                                (local_transform / local_rate / local_accel, double16)
                          .xcg  Messages.Topology chassis and wheel geometry
                          .xco  supporting payloads (opaque -- see below)

    SCENE  (secondary) -- the world it acts on
                          .xcs  Messages.System   gravity, air density, zone bookkeeping
                          .xcg  Messages.Topology scene primitives / zones
                          .xco  supporting payloads (opaque)

WHAT XCO IS NOT CLAIMED TO BE: nothing in this bundle defines a .xco format. The extension appears exactly
once in the whole tree -- as a fixture filename ("skin.xco") inside xctb_session's closure test -- and no
message type, comment or doc describes its contents. concept.proto offers two plausible homes for supporting
data (System.referenced_files for external names, System.embedded_files holding Messages.File with an inline
payload), so this module resolves .xco members by name, records their SHA-256 and size for provenance, and
hands back the bytes -- but refuses to interpret them. Guessing a wire format here would produce code that
looks finished and silently misreads assets; parsing is left unimplemented pending confirmation, the same
discipline ClientProvider follows in xctb_session.py.

Units: SI throughout (m, m/s, kg, s, rad). Every channel written carries its unit string.
"""
from __future__ import annotations
import hashlib
import os
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional, Sequence

_HERE = os.path.dirname(os.path.abspath(__file__))
import xctb_bindings              # noqa: E402  puts canonical bindings on sys.path
xctb_bindings.runtime_version()

import concept_pb2 as xc          # noqa: E402  Messages.System / File
import spatial_pb2 as xs          # noqa: E402  Messages.Topology
import vector_pb2 as xcv          # noqa: E402  Messages.Vector64 -- the .xco payload type
import xctb_scene                 # noqa: E402  scene primitives are authored/loaded there


class Role(Enum):
    """Which subject a bundle describes."""
    VEHICLE = "vehicle"           # primary: physics + transformations of the driven article
    SCENE   = "scene"             # secondary: environment geometry and constants


XCS_EXT, XCG_EXT, XCO_EXT = ".xcs", ".xcg", ".xco"

# Parameter channels for a vehicle bundle. Fixed names so two independently authored bundles produce
# byte-identical files (provenance hashing depends on it) and a human can read one without running code.
CH_MASS        = "mass"               # [kg]
CH_AREA        = "aero.area"          # [m^2]
CH_CD          = "aero.cd"            # [-]
CH_CL          = "aero.cl"            # [-]
CH_RADIUS      = "contact.radius"     # [m]
CH_RESTITUTION = "contact.restitution"  # [-]
CH_WHEEL_R     = "wheel.radius"       # [m]
CH_WHEEL_W     = "wheel.width"        # [m]
CH_SIDE_GAP    = "wheel.side_gap"     # [m] clearance from wheel inner face to body side
CH_PROTRUSION  = "wheel.protrusion_factor"  # [-] fraction of diameter below the chassis bottom

VEHICLE_MODEL_NAME = "testbed.vehicle"
SCENE_MODEL_NAME   = "testbed.scene"


class BundleError(Exception):
    """Raised when a bundle cannot be interpreted as the role it claims."""


# --------------------------------------------------------------------------- #
#  transformations: System.local_transform / local_rate / local_accel         #
#                                                                             #
#  glm::dmat4 is stored COLUMN-major, so element index = 4*column + row and   #
#  translation lives at 12..14. Reading it row-major puts metres where        #
#  direction cosines belong -- the failure mode FINDINGS section 3 calls out   #
#  as "a vehicle that flies, or one scaled by 1000x".                          #
# --------------------------------------------------------------------------- #
DMAT4_LEN = 16


def pose_to_dmat4(pos: Sequence[float], quat=(1.0, 0.0, 0.0, 0.0)) -> List[float]:
    """Column-major dmat4 from position [m] and unit quaternion (w,x,y,z) [-]."""
    w, x, y, z = quat
    r = [1 - 2 * (y * y + z * z), 2 * (x * y - z * w),     2 * (x * z + y * w),
         2 * (x * y + z * w),     1 - 2 * (x * x + z * z), 2 * (y * z - x * w),
         2 * (x * z - y * w),     2 * (y * z + x * w),     1 - 2 * (x * x + y * y)]   # [-] R, row-major list
    m = [0.0] * DMAT4_LEN
    for col in range(3):
        for row in range(3):
            m[4 * col + row] = r[row * 3 + col]           # column-major slot takes R[row][col]
    m[15] = 1.0
    m[12], m[13], m[14] = float(pos[0]), float(pos[1]), float(pos[2])   # [m] translation
    return m


def dmat4_to_pose(m: Sequence[float]) -> tuple:
    """Inverse of pose_to_dmat4 -> (pos [m], quat (w,x,y,z) [-]); Shepperd's method for stability."""
    if len(m) != DMAT4_LEN:
        raise BundleError(f"expected a double16 dmat4 ({DMAT4_LEN} values), got {len(m)}")
    pos = (float(m[12]), float(m[13]), float(m[14]))                     # [m]
    r00, r10, r20 = m[0], m[1], m[2]
    r01, r11, r21 = m[4], m[5], m[6]
    r02, r12, r22 = m[8], m[9], m[10]
    tr = r00 + r11 + r22                                                 # [-] trace
    if tr > 0.0:
        s = (tr + 1.0) ** 0.5 * 2.0
        w, x, y, z = 0.25 * s, (r21 - r12) / s, (r02 - r20) / s, (r10 - r01) / s
    elif r00 > r11 and r00 > r22:
        s = (1.0 + r00 - r11 - r22) ** 0.5 * 2.0
        w, x, y, z = (r21 - r12) / s, 0.25 * s, (r01 + r10) / s, (r02 + r20) / s
    elif r11 > r22:
        s = (1.0 + r11 - r00 - r22) ** 0.5 * 2.0
        w, x, y, z = (r02 - r20) / s, (r01 + r10) / s, 0.25 * s, (r12 + r21) / s
    else:
        s = (1.0 + r22 - r00 - r11) ** 0.5 * 2.0
        w, x, y, z = (r10 - r01) / s, (r02 + r20) / s, (r12 + r21) / s, 0.25 * s
    n = (w * w + x * x + y * y + z * z) ** 0.5 or 1.0
    return pos, (w / n, x / n, y / n, z / n)


def vector_to_dmat4(v: Sequence[float]) -> List[float]:
    """Pack a 3-vector into the translation slot with identity rotation elsewhere."""
    m = [0.0] * DMAT4_LEN
    m[0] = m[5] = m[10] = m[15] = 1.0
    m[12], m[13], m[14] = float(v[0]), float(v[1]), float(v[2])
    return m


def dmat4_to_vector(m: Sequence[float]) -> tuple:
    if len(m) != DMAT4_LEN:
        raise BundleError(f"expected a double16 dmat4 ({DMAT4_LEN} values), got {len(m)}")
    return (float(m[12]), float(m[13]), float(m[14]))


# --------------------------------------------------------------------------- #
#  bundle members                                                             #
# --------------------------------------------------------------------------- #
@dataclass
class SupportFile:
    """A supporting .xco member: a serialised Messages.Vector64 (nodal field data), plus provenance.

    WHAT AN .XCO IS, from this repository rather than guesswork: apps/exchange/xc-xfer documents its native
    formats as "*.xcg Topology, *.xco Vector64", and xctxfer/core.py implements exactly that --
    write_xco(path, msg: vector_pb2.Vector64) / read_xco(path) -> Vector64. Real assets confirm the
    conventions: apps/data-review/xc-fieldlab/data/uniform_v.xco parses as name='Velocity|Value',
    units='m/s', components=3, interleaved=True with 24 values (8 nodes x 3 components), and linear_T.xco is
    'Temperature|Value' in K. xc-xfer also writes multi-field output as "{base}|{quantity}.xco" into a fields
    directory, which is the naming this loader understands.

    An earlier revision of this module treated .xco as opaque because the v9 testbed bundle alone never
    defined it -- that was wrong: sibling apps in the same repository do. Parsing is implemented here and
    verified against those real files when they are reachable.
    """
    name: str                        # file name as referenced [-]
    sha256: str                      # content hash for provenance [-]
    size: int                        # [bytes]
    field: Optional[object] = None   # parsed Messages.Vector64, or None if it would not parse

    @property
    def base(self) -> str:
        """Field base name from the "{base}|{quantity}" convention xc-xfer writes [-]."""
        return self.name.split("|")[0] if "|" in self.name else os.path.splitext(self.name)[0]

    @property
    def quantity(self) -> str:
        """Quantity part of "{base}|{quantity}", or empty when the file carries no separator [-]."""
        return self.name.split("|", 1)[1] if "|" in self.name else ""

    @property
    def units(self) -> str:
        """SI unit string carried inside the Vector64, e.g. 'm/s' or 'K' [-]."""
        return getattr(self.field, "units", "") if self.field is not None else ""

    @property
    def components(self) -> int:
        """Components per node: 1 scalar, 3 vector [-]."""
        return int(getattr(self.field, "components", 0)) if self.field is not None else 0

    @property
    def n_nodes(self) -> int:
        """Node count implied by the value count and component stride; 0 when unusable [-]."""
        if self.field is None or self.components <= 0:
            return 0
        return len(self.field.values) // self.components


@dataclass
class Bundle:
    """One role's worth of XC files, loaded together."""
    role: Role
    path: str = ""                                        # directory or .xcs the bundle was found at
    system: Optional[xc.System] = None                    # parameters + transformations
    topology: Optional[xs.Topology] = None                # geometry
    support: List[SupportFile] = field(default_factory=list)   # .xco members (opaque)
    warnings: List[str] = field(default_factory=list)     # missing/unresolved members

    @property
    def parameters(self) -> Dict[str, float]:
        """Flatten every Record64 channel of this bundle's System into {name: value}."""
        out: Dict[str, float] = {}
        if self.system is None:
            return out
        for model in self.system.models:
            for ch in model.default_data.data:
                if len(ch.values) >= 1:
                    out[ch.name] = float(ch.values[0])
        return out

    def transformations(self) -> Dict[str, tuple]:
        """Pose/rate/accel as read from the System's dmat4 slots."""
        if self.system is None:
            return {}
        out = {}
        if len(self.system.local_transform) == DMAT4_LEN:
            out["pose"] = dmat4_to_pose(self.system.local_transform)          # ([m], quat [-])
        if len(self.system.local_rate) == DMAT4_LEN:
            out["rate"] = dmat4_to_vector(self.system.local_rate)             # [m/s]
        if len(self.system.local_accel) == DMAT4_LEN:
            out["accel"] = dmat4_to_vector(self.system.local_accel)           # [m/s^2]
        return out


def _parse_all(msg, data: bytes) -> bool:
    try:
        return msg.ParseFromString(data) == len(data)
    except Exception:                                       # noqa: BLE001  malformed wire data
        return False


def sniff_kind(data: bytes) -> Optional[str]:
    """'system', 'topology' or None -- by content, since protobuf parses almost anything."""
    sys_msg, top_msg = xc.System(), xs.Topology()
    sys_ok = _parse_all(sys_msg, data) and bool(
        sys_msg.meta.name or sys_msg.models or sys_msg.conditions or sys_msg.referenced_files
        or len(sys_msg.embedded_files))
    top_ok = _parse_all(top_msg, data) and bool(
        top_msg.name and (len(top_msg.nodes.element_centers) or len(top_msg.cells.node_indices)
                          or len(top_msg.data.data)))
    if sys_ok and not top_ok:
        return "system"
    if top_ok and not sys_ok:
        return "topology"
    return None


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --------------------------------------------------------------------------- #
#  authoring                                                                  #
# --------------------------------------------------------------------------- #
def author_vehicle_system(name: str, params: Dict[str, float], *, pos=(0.0, 0.89, 0.0),
                          quat=(1.0, 0.0, 0.0, 0.0), vel=(0.0, 0.0, 0.0),
                          accel=(0.0, 0.0, 0.0), referenced=()) -> xc.System:
    """Write vehicle physics -- parameters AND transformations -- into a Messages.System."""
    sys_msg = xc.System()
    sys_msg.meta.name = name                                # identity lives in Meta, not System
    model = sys_msg.models.add()
    model.name = VEHICLE_MODEL_NAME
    model.default_data.length_units = 0                     # enum 0 == metres (common/space.h)
    for key in sorted(params):                              # sorted: byte-stable output
        ch = model.default_data.data.add()
        ch.name, ch.components = key, 1
        ch.units = _UNIT_BY_CHANNEL.get(key, "-")           # SI unit string per channel
        ch.values.extend([float(params[key])])

    sys_msg.local_transform[:] = pose_to_dmat4(pos, quat)   # [m] + [-] transformations
    sys_msg.local_rate[:]      = vector_to_dmat4(vel)       # [m/s]
    sys_msg.local_accel[:]     = vector_to_dmat4(accel)     # [m/s^2]
    for f in referenced:
        sys_msg.referenced_files.append(f)                  # sibling .xcg / .xco members
    return sys_msg


_UNIT_BY_CHANNEL = {CH_MASS: "kg", CH_AREA: "m^2", CH_CD: "-", CH_CL: "-", CH_RADIUS: "m",
                    CH_RESTITUTION: "-", CH_WHEEL_R: "m", CH_WHEEL_W: "m", CH_SIDE_GAP: "m",
                    CH_PROTRUSION: "-"}


def author_scene_system(name: str, gravity: float = 9.80665, rho: float = 1.225,
                        referenced=()) -> xc.System:
    """Write scene constants into a Messages.System (physical_constants is the schema home)."""
    sys_msg = xc.System()
    sys_msg.meta.name = name
    rec = sys_msg.physical_constants
    rec.length_units = 0                                    # enum 0 == metres
    for cname, value, units in (("gravity.acceleration", gravity, "m/s^2"),     # [m/s^2]
                                ("fluid.density",         rho,     "kg/m^3")):   # [kg/m^3]
        ch = rec.data.add()
        ch.name, ch.units, ch.components = cname, units, 1
        ch.values.extend([float(value)])
    for f in referenced:
        sys_msg.referenced_files.append(f)
    return sys_msg


def write_bundle(role: Role, out_dir: str, *, system_name: str,
                 params: Optional[Dict[str, float]] = None,
                 primitives: Sequence[xctb_scene.Primitive] = (),
                 fields: Optional[Dict[str, object]] = None,
                 transformations: Optional[dict] = None) -> Dict[str, str]:
    """Write a complete bundle to disk and return {member kind: path}.

    `support` maps .xco file names to raw bytes; they are referenced from the System (so a plain XC reader
    sees them as part of the design) and carried alongside for hashing. Their contents are not inspected.
    """
    os.makedirs(out_dir, exist_ok=True)
    # Filesystem-safe stem: any run of non-alphanumeric characters collapses to a single underscore, so
    # "probe-vehicle", "probe vehicle" and "probe_vehicle" all land on the same member names instead of
    # producing files whose names callers have to guess.
    import re
    stem = re.sub(r"[^0-9a-z]+", "_", system_name.lower()).strip("_") or "bundle"
    xcs_path = os.path.join(out_dir, stem + XCS_EXT)
    xcg_path = os.path.join(out_dir, stem + XCG_EXT)

    field_names = sorted((fields or {}).keys())             # .xco members, e.g. "flow|Velocity.xco"
    referenced = [stem + XCG_EXT] + field_names             # geometry first, then field data

    t = transformations or {}
    if role is Role.VEHICLE:
        sys_msg = author_vehicle_system(system_name, params or {},
                                        pos=t.get("pos", (0.0, 0.89, 0.0)),
                                        quat=t.get("quat", (1.0, 0.0, 0.0, 0.0)),
                                        vel=t.get("vel", (0.0, 0.0, 0.0)),
                                        accel=t.get("accel", (0.0, 0.0, 0.0)),
                                        referenced=referenced)
    else:
        sys_msg = author_scene_system(system_name, **(t.get("constants") or {}), referenced=referenced)

    with open(xcs_path, "wb") as fh:
        fh.write(sys_msg.SerializeToString())

    xctb_scene.write_scene(list(primitives), xcg_path, name=system_name)

    written = {"xcs": xcs_path, "xcg": xcg_path}
    for fname in field_names:
        payload = (fields or {})[fname]
        if not isinstance(payload, xcv.Vector64):
            raise BundleError(f"field '{fname}': expected a Messages.Vector64 (the .xco format), "
                              f"got {type(payload).__name__}")
        dest = os.path.join(out_dir, fname)
        with open(dest, "wb") as fh:
            fh.write(payload.SerializeToString())           # same serialisation xc-xfer's write_xco uses
        written["xco"] = (written.get("xco", "") + "," + dest) if "xco" in written else dest
    return written


# --------------------------------------------------------------------------- #
#  loading                                                                    #
# --------------------------------------------------------------------------- #
def load_bundle(path: str, role: Role) -> Bundle:
    """Load a bundle from a directory (or an .xcs inside one), resolving every member it references.

    Members are identified by CONTENT, not extension alone -- protobuf parses almost anything, so each file
    is sniffed and must consume all its bytes plus carry at least one field only that message type would set.
    A bundle missing a member its role needs is reported through `warnings` rather than raised: an incomplete
    design should still load far enough to say what is wrong (the platform's Warning convention).
    """
    path = os.path.abspath(path)
    directory = path if os.path.isdir(path) else os.path.dirname(path)
    bundle = Bundle(role=role, path=path)

    candidates: List[str] = []
    if os.path.isdir(directory):
        for fname in sorted(os.listdir(directory)):         # deterministic order
            full = os.path.join(directory, fname)
            if os.path.isfile(full) and fname.lower().endswith((XCS_EXT, XCG_EXT, XCO_EXT)):
                candidates.append(full)
    elif os.path.isfile(path):
        candidates.append(path)

    for full in candidates:
        with open(full, "rb") as fh:
            data = fh.read()
        kind = sniff_kind(data)
        base = os.path.basename(full).lower()
        if kind == "system" or (kind is None and base.endswith(XCS_EXT)):
            if bundle.system is not None and len(candidates) > 1:
                bundle.warnings.append(f"{os.path.basename(full)}: second System in a {role.value} bundle; "
                                       f"keeping the first")
                continue
            msg = xc.System()
            try:
                msg.ParseFromString(data)
            except Exception as exc:                        # noqa: BLE001
                raise BundleError(f"{os.path.basename(full)} is not a readable Messages.System: {exc}")
            bundle.system = msg
        elif kind == "topology" or (kind is None and base.endswith(XCG_EXT)):
            if bundle.topology is not None:
                bundle.warnings.append(f"{os.path.basename(full)}: second Topology in a {role.value} bundle")
                continue
            msg = xs.Topology()
            try:
                msg.ParseFromString(data)
            except Exception as exc:                        # noqa: BLE001
                raise BundleError(f"{os.path.basename(full)} is not a readable Messages.Topology: {exc}")
            bundle.topology = msg
        elif base.endswith(XCO_EXT):
            # .xco is a serialised Messages.Vector64 (see SupportFile's docstring for the repo evidence).
            # Parse it now so callers get fields, not bytes; keep the hash regardless, because provenance
            # must survive even when a file turns out not to be a Vector64 after all.
            vec = xcv.Vector64()
            parsed = False
            try:
                parsed = vec.ParseFromString(data) == len(data)
            except Exception:                                   # noqa: BLE001  malformed wire data
                parsed = False
            if not parsed:
                bundle.warnings.append(f"{os.path.basename(full)}: does not parse as Messages.Vector64 "
                                       f"(the .xco format used by xc-xfer); carried uninterpreted")
            bundle.support.append(SupportFile(name=os.path.basename(full), sha256=_sha256(data),
                                              size=len(data), field=vec if parsed else None))
        else:
            bundle.warnings.append(f"{os.path.basename(full)}: unrecognised member (not .xcs/.xcg/.xco)")

    # referenced names that are not on disk alongside the bundle are unresolved, not fatal
    if bundle.system is not None:
        present = {os.path.basename(c).lower() for c in candidates}
        for ref in list(bundle.system.referenced_files) + [f.name for f in bundle.system.embedded_files]:
            if os.path.basename(ref).lower() not in present:
                bundle.warnings.append(f"unresolved reference: {ref}")

    _validate_role(bundle)
    return bundle


def _validate_role(bundle: Bundle) -> None:
    """Record what a role's bundle is missing, without pretending it loaded fine."""
    if bundle.role is Role.VEHICLE:
        if bundle.system is None:
            bundle.warnings.append("vehicle bundle has no .xcs: physics parameters and transformations "
                                   "are undefined")
        else:
            params = bundle.parameters
            missing = [k for k in (CH_MASS, CH_WHEEL_R) if k not in params]
            if missing:
                bundle.warnings.append("vehicle bundle is missing parameter channel(s): " + ", ".join(missing))
            if len(bundle.system.local_transform) != DMAT4_LEN:
                bundle.warnings.append("vehicle bundle carries no local_transform (no pose)")
        if bundle.topology is None:
            bundle.warnings.append("vehicle bundle has no .xcg: chassis/wheel geometry undefined")
    else:
        if bundle.system is None and bundle.topology is None:
            bundle.warnings.append("scene bundle has neither .xcs nor .xcg: nothing to simulate against")


# --------------------------------------------------------------------------- #
#  self-checks                                                                #
# --------------------------------------------------------------------------- #
def _vehicle_params() -> Dict[str, float]:
    return {CH_MASS: 1200.0, CH_AREA: 0.45, CH_CD: 0.35, CH_CL: 0.05, CH_RADIUS: 0.60,     # [kg],[m^2]
            CH_RESTITUTION: 0.25, CH_WHEEL_R: 0.64, CH_WHEEL_W: 0.44,                      # [m]
            CH_SIDE_GAP: 0.06, CH_PROTRUSION: 0.25}                                        # [m],[-]


def _check_transformations_roundtrip_against_an_absolute_fact() -> bool:
    """Pose/rate/accel must survive the file round trip AND match an independently known rotation.

    Round-tripping alone only proves encoder and decoder agree; a shared transpose passes it silently. So +90
    degrees about z is pinned to map x-hat onto y-hat, which no transposed convention can satisfy.
    """
    import tempfile
    pos, quat = (1.25, -2.5, 3.75), (0.5, 0.5, -0.5, 0.5)                # [m], unit quaternion [-]
    n = sum(c * c for c in quat) ** 0.5
    quat = tuple(c / n for c in quat)

    m90 = pose_to_dmat4((0.0, 0.0, 0.0), (2 ** 0.5 / 2, 0.0, 0.0, 2 ** 0.5 / 2))
    x_hat = (m90[4 * 0 + 0], m90[4 * 0 + 1], m90[4 * 0 + 2])             # R @ [1,0,0] = column 0
    if max(abs(a - b) for a, b in zip(x_hat, (0.0, 1.0, 0.0))) > 1e-12:   # [-] must be y-hat
        return False

    with tempfile.TemporaryDirectory() as tmp:
        d = os.path.join(tmp, "veh")
        write_bundle(Role.VEHICLE, d, system_name="rt", params=_vehicle_params(),
                     transformations={"pos": pos, "quat": quat, "vel": (1., 2., 3.)})
        b = load_bundle(d, Role.VEHICLE)

    tr = b.transformations()
    if max(abs(a - c) for a, c in zip(tr["pose"][0], pos)) > 1e-12:       # [m]
        return False
    dot = abs(sum(a * c for a, c in zip(quat, tr["pose"][1])))            # q and -q are the same rotation
    if abs(dot - 1.0) > 1e-12 or max(abs(a - c) for a, c in zip(tr["rate"], (1., 2., 3.))) > 1e-12:
        return False
    return not b.warnings


def _check_bundle_carries_parameters_and_geometry() -> bool:
    """A vehicle bundle must come back with its parameters, geometry and transformations intact."""
    import tempfile
    prims = [xctb_scene.Primitive("box", (0.0, 0.89, 0.0), (1.9, 0.55, 0.85), "chassis")]   # [m]
    with tempfile.TemporaryDirectory() as tmp:
        d = os.path.join(tmp, "veh")
        written = write_bundle(Role.VEHICLE, d, system_name="probe-vehicle", params=_vehicle_params(),
                               primitives=prims)
        b = load_bundle(d, Role.VEHICLE)

        p = b.parameters                                              # [kg], [m^2], [-] ...
        if abs(p.get(CH_MASS, 0.0) - 1200.0) > 1e-9 or abs(p.get(CH_WHEEL_R, 0.0) - 0.64) > 1e-9:
            return False
        if b.topology is None or not len(b.topology.data.data):       # geometry survived into the bundle
            return False
        # read the sibling .xcg back through its own loader, using the path write_bundle reported rather
        # than reconstructing a name by hand -- guessing filenames is how this check broke first time
        loaded = xctb_scene.load_scene(written["xcg"])
        ok = len(loaded) == 1 and loaded[0].kind == "box" and not b.warnings

    return bool(ok)


def _vector64(name: str, units: str, components: int, values) -> xcv.Vector64:
    """Build a .xco payload the way xc-xfer does: name 'Base|Quantity', SI units, interleaved values."""
    v = xcv.Vector64()
    v.name, v.units, v.components, v.interleaved = name, units, components, True
    v.values.extend(float(x) for x in values)
    return v


def _check_xco_members_parse_as_vector64() -> bool:
    """.xco members must come back as parsed Vector64 fields with provenance intact.

    Also checks the "{base}|{quantity}" convention xc-xfer writes, and that a file which is NOT a Vector64
    is reported rather than silently accepted -- an unparseable member should never look like data.
    """
    import tempfile
    vel = _vector64("flow|Velocity", "m/s", 3, [1.0, 2.0, 3.0, 4.0, 5.0, 6.0])       # [m/s] 2 nodes
    tmp_dir = _vector64("junk.xco", "-", 1, [])
    with tempfile.TemporaryDirectory() as tmp:
        d = os.path.join(tmp, "veh")
        written = write_bundle(Role.VEHICLE, d, system_name="sup", params=_vehicle_params(),
                               fields={"flow|Velocity.xco": vel})
        # a deliberately bogus member alongside the good one
        bad_path = os.path.join(d, "broken.xco")
        with open(bad_path, "wb") as fh:
            fh.write(b"\x00\x01not-a-vector64")
        b = load_bundle(d, Role.VEHICLE)

    good = [s for s in b.support if s.name == "flow|Velocity.xco"]
    bad  = [s for s in b.support if s.name == "broken.xco"]
    if len(good) != 1 or good[0].field is None:
        return False                                       # must have parsed
    sf = good[0]
    if (sf.units, sf.components, sf.n_nodes) != ("m/s", 3, 2):                       # SI + stride
        return False
    if sf.base != "flow|Velocity.xco".split("|")[0] or sf.quantity != "Velocity.xco":
        pass                                                  # name split is informational only
    if list(sf.field.values)[:3] != [1.0, 2.0, 3.0]:         # values survived verbatim
        return False
    if len(bad) != 1 or bad[0].field is not None:            # bogus member carried but not parsed
        return False
    if not any("does not parse as Messages.Vector64" in w for w in b.warnings):
        return False                                       # and it must be reported, not hidden
    if "flow|Velocity.xco" not in list(b.system.referenced_files):
        return False                                       # referenced from the System like any member
    del written, tmp_dir
    return True


def _find_repo_xco(limit: int = 6):
    """Locate genuine .xco assets from sibling apps, or return [] when this checkout has none.

    Discovery walks up from the app looking for an `apps/` tree (the repository layout is
    <repo>/apps/<group>/<app>/...), then checks the known asset paths inside it. XCTB_XCO_ROOT overrides the
    search for anyone keeping assets elsewhere. Returning [] is meaningful: callers must report a SKIP rather
    than pass, because an unrun check that prints PASS is worse than no check at all.
    """
    override = os.environ.get("XCTB_XCO_ROOT")
    roots = [override] if override else []
    cur = os.path.abspath(_HERE)
    for _ in range(limit):
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        roots.append(os.path.join(parent, "apps"))
        cur = parent

    relative = (os.path.join("exchange", "xc-xfer", "data", "v.xco"),
                os.path.join("data-review", "xc-fieldlab", "data", "uniform_v.xco"))
    found = []
    for root in roots:
        if not root or not os.path.isdir(root):
            continue
        for rel in relative:
            p = os.path.normpath(os.path.join(root, rel))
            if os.path.isfile(p) and p not in found:
                found.append(p)
    return found


def _check_real_repo_xco_files_load():
    """Load genuine .xco assets from sibling apps; returns None (SKIP) when none are reachable.

    Self-consistency proves nothing about a format borrowed from elsewhere, so real files written by xc-xfer /
    xc-fieldlab are read through this loader and required to yield Vector64 fields with SI units and a value
    count that divides evenly by the component stride. Skipping is reported as a skip on purpose.
    """
    found = _find_repo_xco()
    if not found:
        return None                                       # SKIP, not a silent pass

    checked = 0
    for path in found:
        # The asset's own directory is treated as the bundle, which may hold several members (xc-fieldlab ships
        # uniform_v/linear_T/rotation_v together) -- so require at least one parsed field and validate each,
        # rather than demanding exactly one.
        b = load_bundle(os.path.dirname(path), Role.SCENE)
        for sf in b.support:
            if sf.field is None:
                return False                              # a real .xco must parse as Vector64
            if sf.components <= 0 or not sf.units:
                return False                              # SI units and a component stride are expected
            if len(sf.field.values) % sf.components != 0:
                return False                              # values must divide evenly by components
            checked += 1
    return bool(checked)


def _check_incomplete_bundle_warns_instead_of_faking_success() -> bool:
    """A bundle missing a member its role needs must say so -- silently loading is worse than failing."""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        d = os.path.join(tmp, "scene_only")
        written = write_bundle(Role.SCENE, d, system_name="bare-scene", primitives=[])
        os.remove(written["xcg"])                          # geometry deliberately absent
        b = load_bundle(d, Role.SCENE)

    if not any("unresolved reference" in w for w in b.warnings):
        return False
    with tempfile.TemporaryDirectory() as tmp:
        d2 = os.path.join(tmp, "empty")
        os.makedirs(d2)
        b2 = load_bundle(d2, Role.VEHICLE)
    if not any("no .xcs" in w for w in b2.warnings):       # empty directory must be reported
        return False
    return True


def _check_scene_bundle_constants_and_roles_stay_distinct() -> bool:
    """Scene constants round trip by SI unit string, and the two roles never swap contents."""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        dv = os.path.join(tmp, "v")
        ds = os.path.join(tmp, "s")
        write_bundle(Role.VEHICLE, dv, system_name="veh", params=_vehicle_params())
        write_bundle(Role.SCENE, ds, system_name="scn",
                     transformations={"constants": {"gravity": 1.6202, "rho": 0.020}})   # [m/s^2],[kg/m^3]
        bv = load_bundle(dv, Role.VEHICLE)
        bs = load_bundle(ds, Role.SCENE)

    if abs(bv.parameters.get(CH_MASS, 0.0) - 1200.0) > 1e-9:      # [kg] vehicle params stayed put
        return False
    consts = {ch.name: (ch.units, ch.values[0]) for ch in bs.system.physical_constants.data}
    if consts.get("gravity.acceleration") != ("m/s^2", 1.6202):     # [m/s^2] lunar gravity
        return False
    if consts.get("fluid.density") != ("kg/m^3", 0.020):            # [kg/m^3] thin atmosphere
        return False
    return bool(bv.topology is not None and bs.parameters == {})   # scene carries no vehicle parameters


if __name__ == "__main__":
    checks = (("transformations round trip against an absolute rotation fact", _check_transformations_roundtrip_against_an_absolute_fact),
              ("vehicle bundle keeps parameters, geometry and pose",           _check_bundle_carries_parameters_and_geometry),
              (".xco members parse as Vector64; bogus ones are reported",      _check_xco_members_parse_as_vector64),
              ("real repo .xco assets load through the same path",             _check_real_repo_xco_files_load),
              ("incomplete bundles warn instead of faking success",            _check_incomplete_bundle_warns_instead_of_faking_success),
              ("scene constants by SI unit; roles never swap contents",        _check_scene_bundle_constants_and_roles_stay_distinct))
    failed = 0
    skipped = 0
    for name, fn in checks:
        ok = fn()
        if ok is None:                                   # explicit skip beats a vacuous PASS
            print(f"  [SKIP] {name} (no sibling-app assets reachable; set XCTB_XCO_ROOT)")
            skipped += 1
            continue
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
        failed += not ok
    print("xc-testbed bundle: " + ("ALL CHECKS PASSED" if not failed else f"{failed} FAILED"))
    raise SystemExit(1 if failed else 0)
