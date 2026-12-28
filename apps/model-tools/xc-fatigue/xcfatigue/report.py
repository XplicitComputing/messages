"""Report writers: JSON envelope, CSV spectrum, Markdown summary.

The JSON envelope mirrors the house format (xc-fieldlab / xc-converge):
tool, version, status {code, name}, timestamp, inputs with digests, then
free-form result sections. Status codes follow the platform enumeration
(common/status.h): 21 Complete, 3 Warning, 1 Error -- distinct from the
process exit codes (0/3/1), which the CLI maps onto these.
"""
from __future__ import annotations

import csv
import datetime
import hashlib
import json
import os
from pathlib import Path

TOOL_NAME = "xc-fatigue"
STATUS_NAMES = {0: "Undefined", 1: "Error", 3: "Warning", 21: "Complete"}
# Process exit code -> platform status code.
EXIT_TO_STATUS = {0: 21, 3: 3, 1: 1}


def file_digest(path: str) -> dict:
    """Size and SHA-1 of a file (house style; xc-ledger joins gates on
    (basename, size_bytes), so both must be present)."""
    h = hashlib.sha1()
    size = 0
    with open(path, "rb") as fin:
        for chunk in iter(lambda: fin.read(1 << 20), b""):
            h.update(chunk)
            size += len(chunk)
    return {"path": os.path.abspath(path), "size_bytes": size, "sha1": h.hexdigest()}


def make_report(status_code: int, inputs: list[str], sections: dict,
                tool_version: str = "0.1.0") -> dict:
    return {
        "tool": TOOL_NAME,
        "version": tool_version,
        "status": {"code": int(status_code),
                   "name": STATUS_NAMES.get(int(status_code), "Undefined")},
        "timestamp": datetime.datetime.now().isoformat(timespec="seconds"),
        "inputs": [file_digest(p) for p in inputs],
        **sections,
    }


def write_json(path: str, payload: dict) -> None:
    with open(path, "w") as fout:
        json.dump(payload, fout, indent=2)
        fout.write("\n")


def write_csv_spectrum(path: str, rows: list[dict]) -> None:
    fields = ["range_Pa", "mean_Pa", "count", "sa_eq_Pa", "N_fail", "damage"]
    with open(path, "w", newline="") as fout:
        writer = csv.DictWriter(fout, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: ("" if row.get(k) is None else row[k]) for k in fields})


def write_markdown(path: str, payload: dict) -> None:
    res = payload.get("results", {})
    lines = [
        f"# {TOOL_NAME} -- fatigue assessment",
        "",
        f"- Status: **{payload['status']['name']}** (code {payload['status']['code']})",
        f"- Timestamp: {payload['timestamp']}",
        f"- Damage per block: {res.get('damage_per_block')}",
        f"- Life (blocks): {res.get('life_blocks')}",
        f"- Mean-stress method: {res.get('method')}",
        f"- Unassessable cycles: {res.get('unassessable', 0)}",
        "",
    ]
    Path(path).write_text("\n".join(lines) + "\n")
