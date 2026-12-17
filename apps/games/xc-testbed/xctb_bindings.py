"""Single source of truth for locating the canonical XC-Messages python bindings.

The repo keeps one copy of each *_pb2.py at bindings/python and symlinks it into every app
(see bindings/link_apps.py). Importing this module makes those importable regardless of
whether the app-local copies were materialised as links or real files.
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
CANDIDATES = (
    os.path.join(_HERE, "bindings", "python"),                        # app-local
    os.path.normpath(os.path.join(_HERE, "..", "..", "..", "bindings", "python")),  # repo canonical
)


def ensure_on_path() -> str:
    """Put the first existing bindings directory on sys.path.

    Returns the directory that was selected, so callers can report provenance.
    """
    for cand in CANDIDATES:
        if os.path.isdir(cand):
            if cand not in sys.path:
                sys.path.insert(0, cand)
            return cand
    raise ImportError("no XC-Messages python bindings found; looked in: " + ", ".join(CANDIDATES))


BINDINGS_DIR = ensure_on_path()


class BindingsUnavailable(Exception):
    """Raised when the generated bindings cannot be imported in this environment."""


def runtime_version() -> str:
    """Return the protobuf runtime version, or explain precisely what is missing.

    The bundled *_pb2.py are generated code; they import google.protobuf at load time. A bare
    ModuleNotFoundError from inside concept_pb2 tells a user nothing actionable, so translate it.
    """
    try:
        import google.protobuf as _protobuf          # noqa: F401
        return getattr(_protobuf, "__version__", "unknown")
    except ModuleNotFoundError as exc:
        raise BindingsUnavailable(
            "the protobuf Python runtime is not installed. The bundled *_pb2.py files are\n"
            "generated code and need it at import time (they are not self-contained).\n"
            "\n"
            "  fix:   python3 -m pip install protobuf\n"
            "\n"
            "If that is refused ('externally-managed-environment', common on macOS system or\n"
            "Homebrew Python), use a virtual environment instead:\n"
            "\n"
            "  python3 -m venv .venv && source .venv/bin/activate\n"
            "  pip install protobuf numpy\n"
            "\n"
            "Note: the browser test cell (web/index.html) needs neither of these -- it is pure\n"
            "JavaScript and runs from file:// with no Python at all.\n"
            f"(original error: {exc})") from exc


def doctor() -> int:
    """Report what this environment can run, so failures are diagnosable remotely."""
    import shutil
    import subprocess
    import sys as _sys

    rows = []

    def check(label, needed_for, fn):
        try:
            detail = fn()
            ok = True
        except Exception as exc:                       # noqa: BLE001 - report anything missing
            detail, ok = str(exc).splitlines()[0], False
        rows.append((label, needed_for, ok, detail))

    check("python", "everything", lambda: _sys.version.split()[0])

    def _numpy():
        import numpy as np                             # noqa: F401
        return np.__version__
    check("numpy", "python kernel (xctb_physics)", _numpy)

    def _protobuf():
        return runtime_version()
    check("protobuf runtime", "events / session / CLI demo", _protobuf)

    def _node():
        out = subprocess.run(["node", "--version"], capture_output=True, text=True,
                             check=True).stdout.strip()
        return out
    check("node (optional)", "parity + shader static tests only", _node)

    web_ok = os.path.isfile(os.path.join(_HERE, "web", "index.html"))
    rows.append(("web test cell", "browser gameplay",
                 web_ok, "web/index.html found" if web_ok else "web/index.html MISSING"))

    print("xc-testbed preflight")
    blocking = 0
    for label, needed_for, ok, detail in rows:
        mark = "ok  " if ok else "MISS"
        if not ok and "optional" not in needed_for and "browser" not in needed_for:
            blocking += 1
        print(f"  [{mark}] {label:<20} {detail}")
        print(f"         needed for: {needed_for}")

    if web_ok:
        print("\nBrowser gameplay needs nothing installed: open web/index.html directly.")
    return 1 if blocking else 0
