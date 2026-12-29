#!/usr/bin/env python3
"""Tamper check: a kilogram that appears from nowhere must stop the run, not decorate it.

The economy's whole claim is conservation, so the test that matters is the negative one -- take a
ledger that audits clean, add mass nobody declared, and require both a finding and exit code 1.
Exits 0 when tampering is caught, 1 when it slips through.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))
sys.path.insert(0, str(APP / "bindings" / "python"))

spec = importlib.util.spec_from_file_location("xdb_deepbarron", APP / "xc-deepbarron.py")
xdb = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(xdb)

ledger = xdb.new_tally()
xdb.simulate(ledger, 6, seed=4)
before = ledger.exit_code()
if before != 0:
    print(f"FAIL a freshly simulated world does not audit clean (exit {before})")
    sys.exit(1)

ledger.balances[("Mass", "ground")] += 1_000          # one kilogram from nowhere
findings = ledger.audit()
after = ledger.exit_code()
print(f"clean exit {before} -> tampered exit {after}; findings: {[str(f) for f in findings]}")

if after != 1:
    print("FAIL a fabricated kilogram did not produce an error exit")
    sys.exit(1)
if not any(f.code == "T201" for f in findings):
    print("FAIL the breach was not reported as T201")
    sys.exit(1)

# removing mass is creation wearing a minus sign, and must be caught the same way
ledger.balances[("Mass", "ground")] -= 2_000
if ledger.exit_code() != 1:
    print("FAIL a vanished kilogram was not reported")
    sys.exit(1)

# collateral forgery: a credit mint with no lock behind it must fail the collateral audit
# even though plain conservation (supply was declared) passes.
import xdb_mint
from xdb_tally import Quantity, Tally

collateral = Tally()
collateral.declare(Quantity("Mass", "kg", 1_000), accounts=("product", xdb_mint.ESCROW_ACCOUNT))
collateral.declare(Quantity("Credit", "[ ]", 100), accounts=("bank",))
collateral.fund("Mass", "product", 10.0)
xdb_mint.lock_collateral(collateral, 1_000)
xdb_mint.mint_collateralized(collateral, "bank", 250.0)
if xdb_mint.audit_collateral(collateral):
    print("FAIL a properly backed mint failed the collateral audit")
    sys.exit(1)
collateral.mint("Credit", "bank", 10.0, "admin declaration")   # forged: no lock note
findings = xdb_mint.audit_collateral(collateral)
print(f"forged mint -> collateral findings: {[str(f) for f in findings]}")
if not any(f.code == "T301" for f in findings):
    print("FAIL a forged credit mint passed the collateral audit")
    sys.exit(1)

print("tamper_check: all checks passed")
sys.exit(0)