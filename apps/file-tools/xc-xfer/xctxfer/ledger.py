"""
xctxfer.ledger -- what a conversion kept, inferred, and dropped.

Interchange is lossy by construction: STL has no node identity, OBJ has no
units, VTU has no length unit at all. A converter that performs those losses
silently is not a tool an engineer can trust with a certification case; one that
reports them is. This module makes the accounting explicit and puts it in the
same envelope xc-ledger already ingests via ``record --gate``, so an interchange
step becomes auditable evidence rather than an untracked transformation.

Four kinds of statement appear, and conflating them would launder inference into
fact -- or bury a real loss under noise:

    PRESERVED  read from the file, written back unchanged
    INFERRED   derived here because the source could not express it
               (welded nodes, connected-component regions)
    DROPPED    present in the source, unrepresentable in the target
    ABSENT     the source format never defined it at all (STL has no regions),
               so omitting it loses nothing and must not raise a warning

The distinction between INFERRED and ABSENT is what keeps exit status 3 meaningful.
If every STL read were flagged for inventing region ids, the warning would fire on
something unavoidable and engineers would learn to ignore it; reserving Warning for
genuine inference or loss means it always says something worth stopping for.

Determinism is a feature: ``as_dict()`` carries no timestamp unless one is
supplied, so identical inputs yield byte-identical ledgers and therefore
reproducible gate evidence. Pass ``stamp=`` only when provenance of *when*
matters more than reproducibility.

Status codes follow the platform convention used across the deck:
0 Complete, 3 Warning, anything else Error. A ledger whose worst entry is an
inference or a drop reports 3 -- the conversion succeeded, but the result is not
equivalent to the source, and downstream gates are entitled to know that.
"""

from __future__ import annotations

import json

#: platform status codes (0 Complete, 3 Warning, else Error)
STATUS_COMPLETE = 0
STATUS_WARNING = 3
STATUS_ERROR = 1

PRESERVED = "preserved"
INFERRED = "inferred"
DROPPED = "dropped"
ABSENT = "absent"

#: kinds that mean the result is *not* equivalent to the source, and so warrant
#: a Warning exit status. ABSENT deliberately does not: nothing was lost.
LOSSY_KINDS = (INFERRED, DROPPED)


class Entry:
    """One fidelity statement about a conversion."""

    __slots__ = ("kind", "subject", "detail")

    def __init__(self, kind: str, subject: str, detail: str):
        if kind not in (PRESERVED, INFERRED, DROPPED, ABSENT):
            raise ValueError(f"unknown ledger kind {kind!r}")
        self.kind = kind
        self.subject = subject      # what the statement is about ("nodes", "regions")
        self.detail = detail        # plain-language account, no jargon without gloss

    def as_dict(self) -> dict:
        return {"kind": self.kind, "subject": self.subject, "detail": self.detail}

    def __repr__(self) -> str:                      # for readable test output
        return f"<{self.kind} {self.subject}: {self.detail}>"


class Ledger:
    """The fidelity record of one conversion, in the xc-ledger gate envelope."""

    def __init__(self, tool: str, version: str):
        self.tool = tool
        self.version = version
        self.entries: list[Entry] = []
        self.inputs: dict[str, object] = {}

    # -- recording ---------------------------------------------------------- #

    def preserved(self, subject: str, detail: str) -> "Ledger":
        self.entries.append(Entry(PRESERVED, subject, detail))
        return self

    def inferred(self, subject: str, detail: str) -> "Ledger":
        self.entries.append(Entry(INFERRED, subject, detail))
        return self

    def dropped(self, subject: str, detail: str) -> "Ledger":
        self.entries.append(Entry(DROPPED, subject, detail))
        return self

    def absent(self, subject: str, detail: str) -> "Ledger":
        """Record a concept the source format does not define (never warns)."""
        self.entries.append(Entry(ABSENT, subject, detail))
        return self

    # -- reporting ---------------------------------------------------------- #

    @property
    def status_code(self) -> int:
        """3 when something was inferred or dropped, else 0 (Complete).

        ABSENT entries never warn: a format that has no regions has not lost any.
        """
        return STATUS_WARNING if any(e.kind in LOSSY_KINDS for e in self.entries) \
            else STATUS_COMPLETE

    @property
    def status_name(self) -> str:
        return "Warning" if self.status_code == STATUS_WARNING else "Complete"

    def counts(self) -> dict[str, int]:
        out = {PRESERVED: 0, INFERRED: 0, DROPPED: 0, ABSENT: 0}
        for e in self.entries:
            out[e.kind] += 1
        return out

    def as_dict(self, stamp: str | None = None) -> dict:
        """The gate envelope. Keys match what xc-ledger's ``record --gate`` reads."""
        doc = {
            "tool": self.tool,
            "version": self.version,
            "status": {"code": self.status_code, "name": self.status_name},
            "inputs": dict(self.inputs),
            "fidelity": {"counts": self.counts(), "entries": [e.as_dict() for e in self.entries]},
        }
        if stamp is not None:
            doc["timestamp"] = stamp
        return doc

    def write_json(self, path: str, stamp: str | None = None) -> None:
        with open(path, "w") as fout:
            json.dump(self.as_dict(stamp=stamp), fout, indent=2, sort_keys=True)
            fout.write("\n")

    def report(self) -> list[str]:
        """Human-readable lines for terminal output."""
        return [f"  [{e.kind:9s}] {e.subject}: {e.detail}" for e in self.entries]
