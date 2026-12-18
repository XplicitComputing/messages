"""
xccopilot -- LLM-assisted setup & review of CAE systems over XC-Messages.

A terminal-utility layer (XCOMPUTE IEE taxonomy) that stands between the
mesh gate (xc-meshqa) and the solver: it builds an LLM context from each
System's *content* (meta, models, variables, conditions, couplings, physical
constants) and its *references* (the *.xcg geometries it names), then uses a
local LLM toolchain (llama.cpp llama-server; any GGUF, including unsloth
quantizations) to

  * **setup**  -- populate the fields a partial system definition is missing,
                  asking the user for materials that cannot be inferred;
  * **review** -- audit a system or a coupled project (digital twin) with
                  deterministic schema/consistency checks plus an LLM
                  semantic pass, reporting findings by severity.

Spatial-physical consistency follows the house policy: geometric local length
units stay user-defined at runtime; every derived physical quantity is carried
in SI (kg, m, s, K, Pa). The app degrades gracefully to a deterministic-only
mode when no LLM server is reachable (--offline).
"""

import os
import sys

# make the generated XC-Messages python bindings importable when running
# straight from a source checkout (bindings/python sits beside this package)
_BINDINGS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "bindings", "python")
if os.path.isdir(_BINDINGS) and _BINDINGS not in sys.path:
    sys.path.insert(0, _BINDINGS)

from .schema_doc import (  # noqa: E402
    FILLABLE_FIELDS,
    PHYSICAL_CONSTANT_TABLE,
    SI_LENGTH_UNITS,
    plausibility,
    FieldSpec,
)
from .context import (  # noqa: E402
    SystemBrief,
    GeometryCensus,
    build_brief,
    load_system,
    save_system,
    LENGTH_UNIT_FACTORS,
    length_unit_name,
)
from .llm import (  # noqa: E402
    LLMError,
    LlamaCli,
    LlamaServer,
    OfflineLLM,
    extract_json,
    spawn_server,
)
from .populate import SetupPlan, plan_setup, apply_plan  # noqa: E402
from .review import Finding, review_system, review_project  # noqa: E402
from .report import render_report, write_json, STATUS_NAMES, status_of  # noqa: E402
from .config import Config, find_config, CONFIG_ENV  # noqa: E402

__version__ = "0.1.0"
