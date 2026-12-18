"""
xcmeshqa.report -- JSON provenance reports for xc-meshqa runs.

Status codes follow the XC platform convention (common/status.h, inspired by
ANSI Z535.5 / OSHA 1910.145): zero means unset; a run that finishes cleanly
is reported as Complete (21). xc-meshqa additionally uses Warning (3) for
meshes that load and measure but fail criteria or soft topology checks, and
Error (1) for hard defects (out-of-range indices, degenerate or inverted
elements). The CLI exit code mirrors the Status code, so scripts can gate on
it: 0 = clean, 3 = warnings, 1 = errors.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os

# subset of the platform Status enumeration used by this tool (common/status.h)
STATUS_NAMES = {
    0: "Undefined", 1: "Error", 2: "Danger", 3: "Warning", 4: "Caution",
    5: "Alert", 6: "Notice", 7: "Disabled", 8: "Abort", 9: "Skipped",
    10: "Incomplete", 11: "Stopped", 12: "NoConvergence", 13: "Modified",
    14: "Initializing", 15: "Ready", 16: "Queued", 17: "Preparing",
    18: "Busy", 19: "Executing", 20: "Finishing", 21: "Complete", 22: "Correct",
}

TOOL_NAME = "xc-meshqa"


def file_digest(path: str) -> dict:
    """Size and SHA-1 of a file (provenance; the messages repo's own unit
    tests pin serialized content by SHA-1, so this matches house style)."""
    h = hashlib.sha1()
    size = 0
    with open(path, "rb") as fin:
        for chunk in iter(lambda: fin.read(1 << 20), b""):
            h.update(chunk)
            size += len(chunk)
    return {"path": os.path.abspath(path), "size_bytes": size, "sha1": h.hexdigest()}


def make_report(status_code: int, inputs: list[str], sections: dict,
                tool_version: str = "0.1.0") -> dict:
    """Assemble a report payload.

    status_code : platform Status code (see STATUS_NAMES)
    inputs      : file paths to record digests for
    sections    : free-form result sections (mesh, topology_audit, quality, ...)
    """
    return {
        "tool": TOOL_NAME,
        "version": tool_version,
        "status": {"code": int(status_code), "name": STATUS_NAMES.get(int(status_code), "Undefined")},
        "timestamp": datetime.datetime.now().isoformat(timespec="seconds"),
        "inputs": [file_digest(p) for p in inputs if os.path.isfile(p)],
        **sections,
    }


def write_report(path: str, payload: dict) -> None:
    with open(path, "w") as fout:
        json.dump(payload, fout, indent=2)
        fout.write("\n")
