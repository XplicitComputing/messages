#!/usr/bin/env python3
"""make_sample_data.py -- build a small aerospace-flavoured demo project.

The fixtures that ship with the repository are excellent for parsing but carry no
Rule messages, so they cannot exercise quantity-of-interest extraction. This
generator writes one system that does: acceptance criteria in physical_constants,
production rules on a model, a coupling to a child system, and a geometry
reference -- enough for `record` to find QoIs and for `verify` to show drift.

Geometry is copied from xc-fieldlab rather than synthesised: a Topology is not the
point of this demo, and reusing a real mesh keeps the fixture honest about what a
referenced file looks like in practice.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

APP = Path(__file__).resolve().parent
DATA = APP / "data"
REPO = APP.parents[2]                                     # .../messages
SOURCE_MESH = REPO/"apps/data-review/xc-fieldlab/data/cube_hex.xcg"


def build(outdir: Path | None = None) -> dict[str, Path]:
    """Write the demo project and return the paths that make it up."""
    out = Path(outdir) if outdir else DATA
    out.mkdir(parents=True, exist_ok=True)

    sys.path.insert(0, str(APP))
    from xcl import schema                                # app-local bindings
    concept = schema.module("concept")
    vector = schema.module("vector")

    system = concept.System()
    system.meta.name = "aero_bench"                       # unique within this directory
    system.meta.owner = "xc-ledger demo"
    system.meta.series = "evidence-demo"
    system.meta.length_units = 0                          # metres (enum: m=0)
    system.meta.revision.major_rev = 2                   # Revision uses major_rev/minor_rev
    system.meta.revision.minor_rev = 1

    # --- physical constants, with an acceptance criterion attached -------------
    rho = vector.Vector64(name="rho", components=1, units="kg/m^3")
    rho.values.extend([1.225])                            # ISA sea level [kg/m^-3]
    system.physical_constants.data.append(rho)

    criterion = vector.Rule(pk="rho", op=4, value=1.30)   # comparator range; encoding unpublished
    system.physical_constants.requirements.append(criterion)

    # --- a model that produces the quantity of interest ------------------------
    model = system.models.add()
    model.name = "incompressible_flow"
    model.dofs.extend(["u", "v", "p"])
    model.algorithms.extend(["advect", "project"])
    model.available_outputs.append("Cp|Value")            # pressure coefficient

    production = vector.Rule(pk="Cp|Value", op=2, value=0.0)  # comparator range; encoding unpublished
    production.algorithms.append("surface_pressure")
    model.rules.append(production)

    system.children.append("wing_panel")                  # persistent lineage is by name
    coupling = system.couplings.add()
    coupling.source_system = "aero_bench"
    coupling.target_system = "wing_panel"
    coupling.sampling_mode = 2                            # nearest neighbour
    coupling.forward, coupling.reverse = True, False

    if SOURCE_MESH.is_file():                             # real geometry, copied not faked
        shutil.copyfile(SOURCE_MESH, out/"cube_hex.xcg")
        system.referenced_files.append("cube_hex.xcg")

    path = out/"aero_bench.xcs"
    path.write_bytes(system.SerializeToString())

    cfg_text = ("# xc-ledger demo configuration -- flat key=value, no sections\n"
                f"inputs={path}\n"
                "ledger.out=demo_ledger.json\n"
                "report.format=json\n")
    (out/"xc-ledger.cfg").write_text(cfg_text, encoding="utf-8")

    return {"system": path, "cfg": out/"xc-ledger.cfg", "mesh": out/"cube_hex.xcg"}


if __name__ == "__main__":
    made = build(Path(sys.argv[1]) if len(sys.argv) > 1 else None)
    for label, p in made.items():
        print(f"{label:7s} {p}")
