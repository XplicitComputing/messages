#!/usr/bin/env python3
"""End-to-end demo: generate sample data, assess it, verify the result.

    python3 demo.py [output-dir]        default: data/

Asserts the assessment is Complete with the expected damage and life for
the deterministic fixture (regression guard, not a material claim).
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXPECTED_DAMAGE = 2.621752971744555e-06
EXPECTED_LIFE_BLOCKS = 381424.1886162847


def main(argv: list[str]) -> int:
    out = Path(argv[1]) if len(argv) > 1 else HERE / "data"
    subprocess.run([sys.executable, str(HERE / "make_sample_data.py"), str(out)],
                   check=True)
    proc = subprocess.run(
        [sys.executable, str(HERE / "xc-fatigue.py"), "assess",
         str(out / "history.xco"), "--curve", str(out / "sn_curve.xco"),
         "--su", "900MPa", "--json", str(out / "report.json"),
         "--csv", str(out / "spectrum.csv"), "--md", str(out / "report.md"),
         "--out", str(out / "damage.xco")],
        capture_output=True, text=True)
    print(proc.stdout, end="")
    if proc.returncode != 0:
        print(proc.stderr, file=sys.stderr)
        return 1
    payload = json.loads((out / "report.json").read_text())
    res = payload["results"]
    assert payload["status"]["code"] == 21, payload["status"]  # platform Complete
    assert abs(res["damage_per_block"] - EXPECTED_DAMAGE) <= 1e-9 * EXPECTED_DAMAGE
    assert abs(res["life_blocks"] - EXPECTED_LIFE_BLOCKS) <= 1e-9 * EXPECTED_LIFE_BLOCKS
    assert res["unassessable"] == 0
    print(f"demo OK: D={res['damage_per_block']:.6g}/block, "
          f"life={res['life_blocks']:.6g} blocks")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
