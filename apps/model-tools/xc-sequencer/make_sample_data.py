#!/usr/bin/env python3
"""
make_sample_data.py -- deterministic fixtures for xc-sequencer.

Writes the systems the gates and tests need, including dimensional cases no shipped fixture covers:
a key produced at two different dimensions (G302), equivalent unit spellings aliased across one key
(G303), an unparseable unit string (G301), and a derived key whose stages disagree with its base
quantity under the modifier convention (G304). Everything is generated, never hand-edited, so a test
failure means the code moved -- not that someone touched a data file.
"""
import os
import sys

APP = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, APP)
sys.path.insert(0, os.path.join(APP, "bindings", "python"))

import concept_pb2  # noqa: E402  System / Command (concept.proto)
import vector_pb2   # noqa: E402  Vector64 lives in vector.proto, not concept.proto

OUT = os.path.join(APP, "data")


def _vector(name: str, units: str, values=(1.0,), components: int = 1):
    v = vector_pb2.Vector64()
    v.name, v.units, v.components = name, units, components
    v.values.extend(values)
    return v


def _command(algorithm: str, inputs=(), outputs=(), constants=(), data=()):
    c = concept_pb2.Command()
    fn = c.function
    fn.name = algorithm
    fn.inputs.extend(inputs)
    fn.outputs.extend(outputs)
    fn.constants.extend(constants)
    for v in data:
        c.data.data.append(v)
    return c


def _system(name: str, commands) -> concept_pb2.System:
    s = concept_pb2.System()
    s.meta.name = name
    sc = s.script.add()
    sc.name = "solver"
    for c in commands:
        sc.sequence.append(c)
    return s


def write_clean(path: str) -> None:
    """Dimensionally sound: one quantity, one spelling, derived key consistent."""
    s = _system("dims_clean", [
        _command("read_temperature", outputs=["T"], data=[_vector("T", "K")]),
        _command("diffuse_heat",
                 inputs=["T"], constants=["alpha"],
                 data=[_vector("alpha", "m^2/s")]),
    ])
    with open(path, "wb") as fh:
        fh.write(s.SerializeToString())


def write_conflicting_dims(path: str) -> None:
    """G302: the same property key carries two different dimensions."""
    s = _system("dims_conflict", [
        _command("read_temperature", outputs=["T"], data=[_vector("T", "K")]),
        # 'T' reappears as a force -- dimensionally impossible for one quantity
        _command("apply_load", inputs=["T"], data=[_vector("T", "N")]),
    ])
    with open(path, "wb") as fh:
        fh.write(s.SerializeToString())


def write_aliased_spellings(path: str) -> None:
    """G303: equivalent units written two ways for one key (Pa vs N/m^2)."""
    s = _system("dims_alias", [
        _command("set_pressure", outputs=["p"], data=[_vector("p", "Pa")]),
        _command("advect_momentum",
                 inputs=["p"], constants=["rho"],
                 data=[_vector("rho", "kg/m^3")]),
    ])
    # same key, different spelling: caught by comparing dimensions, not strings
    s.script[0].sequence[1].data.data.append(_vector("p", "N/m^2"))
    with open(path, "wb") as fh:
        fh.write(s.SerializeToString())


def write_unparseable_units(path: str) -> None:
    """G301: a unit string the parser cannot read."""
    s = _system("dims_badunits", [
        _command("read_field", outputs=["q"], data=[_vector("q", "kg m s^2 xyz")]),
    ])
    with open(path, "wb") as fh:
        fh.write(s.SerializeToString())


def write_stage_mismatch(path: str) -> None:
    """G304: a derived key whose modifier disagrees with its base quantity.

    'Distance|Gradient' is a spatial derivative of a length, so it must be dimensionless; declaring it
    as metres contradicts the stage convention. Advisory only -- modifier semantics are inferred.
    """
    s = _system("dims_stage", [
        _command("sdf_solve", outputs=["Distance"], data=[_vector("Distance", "m")]),
        _command("grid_gradient",
                 inputs=["Distance|Gradient"],
                 data=[_vector("Distance|Gradient", "m")]),   # should be dimensionless
    ])
    with open(path, "wb") as fh:
        fh.write(s.SerializeToString())


BUILDERS = (
    ("dims_clean.xcs", write_clean),
    ("dims_conflict.xcs", write_conflicting_dims),
    ("dims_alias.xcs", write_aliased_spellings),
    ("dims_badunits.xcs", write_unparseable_units),
    ("dims_stage.xcs", write_stage_mismatch),
)


def main() -> int:
    os.makedirs(OUT, exist_ok=True)
    for name, fn in BUILDERS:
        path = os.path.join(OUT, name)
        fn(path)
        print(f"  wrote {name} ({os.path.getsize(path)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
