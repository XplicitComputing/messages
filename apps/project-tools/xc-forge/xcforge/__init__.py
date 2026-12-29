"""
xcforge -- the XC-Messages app factory: forge spec-driven apps that the AHI
hyperspace hypervisor can discover, launch, and trust.

The factory conserves one quantity above all others: the *app contract* (see
contract.py). Every generated app passes through the same flow,

    SPEC -> STAGE (build/<name>) -> GATES -> INSTALL (apps/<category>/<name>),

and no stage transition loses or corrupts it -- deterministic gates carry the
exit code while any LLM content is advisory ("the model proposes, the
blueprint disposes", the house philosophy shared with xc-copilot).
"""

__version__ = "1.0.0"

from .contract import (  # noqa: F401
    AppContractError,
    check_coherence,
    check_structure,
    derive_package,
    is_app_dir,
    parse_readme_title_tagline,
    resolve_entry_script,
)
from .spec import (  # noqa: F401
    BUILTIN_COMMANDS,
    AppSpec,
    SpecError,
    load_spec,
    save_spec,
    validate_spec,
)
