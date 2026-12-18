#!/usr/bin/env python3
"""xc-ledger -- provenance and credibility evidence for XC-Messages runs.

    xc-ledger.py record  <artifacts...> [--out ledger.json] [--cfg xc-ledger.cfg]
    xc-ledger.py verify  <ledger.json> [<artifacts...>]

`record` digests every artifact, reads the systems it describes, lifts quantities
of interest out of their Rule messages, and reports what evidence is missing.
`verify` re-digests and names exactly what drifted -- byte-level (the file changed)
or model-level (the engineering changed), which are very different conversations.

Exit codes follow platform Status semantics as every AHI app reports them:
0 Complete (green in the deck), 3 Warning, anything else Error. The JSON keeps
the full enumeration, where a clean run is recorded as Complete (21).
Configuration uses the platform's flat *.cfg dialect (key=value, no sections);
command-line flags always win over file values.
"""

from __future__ import annotations

import argparse
import glob
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))       # xcl lives beside this script

from xcl import cfg as cfgmod                                   # noqa: E402
from xcl import dossier, gates, identity, ledger                # noqa: E402
from xcl.schema import SchemaError                              # noqa: E402

APP_DIR = Path(__file__).resolve().parent           # the app directory, for doctor probes
XC_EXTENSIONS = (".xcs", ".xcg", ".xco")


def exit_code(status: int) -> int:
    """Map a platform Status to the process exit code the deck expects.

    The report keeps the full enumeration -- Complete is 21 inside the JSON -- but
    xc-hypervisor reads green as 0, exactly as xc-modelqa does at its line 131. A
    tool that reported 21 on success would render red in every deck it appeared in.
    """
    return 0 if status == 21 else (3 if status == 3 else 1)


def expand(patterns) -> list[Path]:
    """Turn arguments and glob patterns into a de-duplicated file list."""
    out: dict[str, Path] = {}
    for pat in patterns:
        matches = [Path(m) for m in glob.glob(pat)] if any(c in pat for c in "*?[") else [Path(pat)]
        for p in matches:
            if p.is_file() and p.suffix.lower() in XC_EXTENSIONS:
                out[str(p.resolve())] = p
    return list(out.values())


def load_cfg(path: str | None) -> cfgmod.Config | None:
    """Read a *.cfg file, reporting dialect violations without stopping the run."""
    if not path:
        return None
    p = Path(path)
    if not p.is_file():
        print(f"warning: config file not found: {path}", file=sys.stderr)
        return None
    conf = cfgmod.load(p)
    for f in conf.findings:
        print(f"[{f.code}] line {f.line}: {f.message}")
    return conf


def cmd_record(args) -> int:
    conf = load_cfg(args.cfg)
    patterns = list(args.artifacts)
    if conf is not None:                                  # cfg supplies defaults, flags win
        patterns += [s for s in (conf.get("inputs"), conf.get("artifacts")) if s]

    paths = expand(patterns or [])
    if not paths:
        print("error: no XC artifacts given (*.xcs, *.xcg, *.xco)", file=sys.stderr)
        return 1

    rec = ledger.build(paths, cfg=conf)

    # Gate reports are other apps' verdicts; they are carried through verbatim and
    # correlated to this record's artifacts by name and size (paths differ per host).
    gate_list = gates.load_all(args.gate)
    if gate_list:
        gates.correlate(gate_list, rec.inputs)
        for orphan in gates.unmatched(gate_list):
            rec.findings.append(ledger.Finding(
                "L303", "note", orphan.tool,
                f"gate report matches no artifact in this record ({orphan.path})"))

    payload = ledger.payload(rec)
    if gate_list:
        payload["gates"] = [
            {"tool": g.tool, "version": g.version, "timestamp": g.timestamp,
             "status": {"code": g.status_code, "name": g.status_name},
             "matched": g.matched, "metrics": g.metrics} for g in gate_list]

    out = Path(args.out or "ledger.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    status = payload["status"]
    print(f"{ledger.TOOL_NAME} {ledger.VERSION} -- {len(paths)} artifact(s), "
          f"{len(rec.systems)} system(s), {len(rec.qois)} QoI(s)")
    for row in rec.inputs:
        print(f"  {row['kind']:8s} {Path(row['path']).name:24s} "
              f"{row['size_bytes']:>7d} B  sha256={row['sha256'][:12]}…")
    for q in rec.qois:
        print(f"  QoI {q['pk']} op={q['op']} value={q['value']} ({q['origin']})")
    for f in rec.findings:
        print(f"  [{f.code}] {f.level}: {f.subject} -- {f.message}")
    print(f"wrote {out}  status={status['code']} {status['name']}")
    return exit_code(status["code"])


def cmd_verify(args) -> int:
    """Re-digest recorded artifacts and report drift, byte-level or model-level."""
    recorded = json.loads(Path(args.ledger).read_text(encoding="utf-8"))
    paths = expand(args.artifacts) if args.artifacts else \
        [Path(row["path"]) for row in recorded.get("inputs", [])]

    drifts, missing = ledger.detect_drift(recorded, paths)

    for key in missing:
        print(f"[L104] error: recorded artifact is gone -- {key}")
    for d in drifts:
        kind = "model changed" if d.model_changed else \
               "file changed, model identical (metadata/session state only)"
        print(f"[L203] warning: {Path(d.path).name} -- {kind}")

    if not drifts and not missing:
        print(f"verified: all {len(paths)} artifact(s) match the record")
        return exit_code(21)
    return exit_code(1 if missing else 3)


def _gates_from(payload: dict, paths) -> list[gates.GateEvidence]:
    """Gate evidence for a dossier: re-read fresh reports when given, else use the record's."""
    if paths:
        return gates.load_all(paths)
    out = []
    for row in payload.get("gates", []):
        status = row.get("status", {}) or {}
        g = gates.GateEvidence(path=row.get("path", ""), tool=row.get("tool", "?"),
                               version=row.get("version", ""), timestamp=row.get("timestamp", ""),
                               status_code=int(status.get("code", 0)),
                               status_name=str(status.get("name", "Undefined")),
                               metrics=row.get("metrics", {}) or {})
        g.matched = list(row.get("matched", []))
        out.append(g)
    return out


def cmd_dossier(args) -> int:
    """Render a recorded ledger as the credibility dossier, in Markdown and/or PDF."""
    payload = json.loads(Path(args.ledger).read_text(encoding="utf-8"))
    gate_list = _gates_from(payload, args.gate)

    written = []
    # Markdown is always produced -- it is the diffable form of record; PDF is added on request.
    if True:
        md_path = Path(args.md or (Path(args.ledger).with_suffix(".md")))
        md_path.write_text(dossier.to_markdown(payload, gate_list), encoding="utf-8")
        written.append(md_path)
    if args.pdf:
        written.append(dossier.to_pdf(payload, gate_list, args.pdf))

    rows = dossier.build_rows(payload, gate_list)
    counts = {level: sum(1 for r in rows if r.status == level)
              for level in (dossier.EVIDENCED, dossier.PARTIAL, dossier.GAP)}
    print(f"dossier from {args.ledger}: " + ", ".join(f"{k}={v}" for k, v in counts.items()))
    for path in written:
        print(f"  wrote {path}")

    # A dossier is only as good as its coverage; gaps are reported, never hidden.
    return exit_code(3 if counts[dossier.GAP] else 21)


def cmd_doctor(args) -> int:
    """Report the environment, because most failures in this app are environmental.

    Every check prints what it found instead of raising, so a single run tells a user --
    or a support thread -- exactly which link in the chain is broken: interpreter,
    protobuf runtime, generated bindings, schema files, and one real artifact parse.
    """
    print(f"python            {sys.version.split()[0]}  ({sys.executable})")

    try:
        import google.protobuf as pb
        print(f"protobuf runtime    {pb.__version__}")
    except ImportError as exc:
        print(f"protobuf runtime    MISSING -- {exc}")
        print("                    fix: python3 -m pip install 'protobuf>=3.20'")
        return 1

    from xcl import schema
    try:
        bindings = schema.bindings_dir()
        print(f"bindings dir        {bindings or 'NOT FOUND'}")
        if bindings is None:
            print("                    fix: run inside a messages checkout, or populate "
                  "apps/evidence/xc-ledger/bindings/python")
            return 1

        for stem in ("concept", "spatial", "vector", "meta"):
            schema.module(stem)
        print("bindings loaded     concept, spatial, vector, meta   OK")

        probe = APP_DIR/"data"/"aero_bench.xcs"
        if probe.is_file():
            system = schema.load(probe).msg
            print(f"sample parse        {probe.name} -> System '{system.meta.name}'  "
                  f"({len(system.models)} model(s), "
                  f"{len(system.physical_constants.data)} constant(s))")
        else:
            print("sample parse        skipped (data/aero_bench.xcs not present)")

        protos = sorted(p.name for p in (APP_DIR/"schema").glob("*.proto"))
        print(f"schema files        {', '.join(protos) or 'NONE'}")

        volatile = identity.annotated_volatile(APP_DIR/"schema")
        print(f"volatile fields     {len(volatile)} derived from schema annotations: "
              f"{', '.join(sorted(volatile))}")
    except SchemaError as exc:
        print(f"bindings            FAILED\n{exc}")
        return 1

    print("\nenvironment OK -- xc-ledger can read and write XC-Messages artifacts here")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="xc-ledger", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="command", required=True)

    r = sub.add_parser("record", help="digest artifacts and assemble a ledger record")
    r.add_argument("artifacts", nargs="*", help="*.xcs / *.xcg / *.xco files or globs")
    r.add_argument("--out", help="ledger JSON path (default ledger.json)")
    r.add_argument("--cfg", help="flat key=value config supplying defaults")
    r.add_argument("--gate", action="append", default=[], metavar="JSON",
                   help="xc-modelqa / xc-meshqa report to attach as evidence (repeatable)")
    r.set_defaults(func=cmd_record)

    v = sub.add_parser("verify", help="re-digest and report drift against a record")
    v.add_argument("ledger", help="previously written ledger JSON")
    v.add_argument("artifacts", nargs="*", help="subset to check (default: all recorded)")
    v.set_defaults(func=cmd_verify)

    d = sub.add_parser("dossier", help="render a record as the credibility dossier")
    d.add_argument("ledger", help="ledger JSON written by `record`")
    d.add_argument("--md", help="Markdown output path (default: alongside the ledger)")
    d.add_argument("--pdf", help="also write a deterministic PDF here")
    d.add_argument("--gate", action="append", default=[], metavar="JSON",
                   help="re-read gate reports instead of using those embedded in the record")
    d.set_defaults(func=cmd_dossier)

    doc = sub.add_parser("doctor", help="report the environment this app runs in")
    doc.set_defaults(func=cmd_doctor)

    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except SchemaError as exc:                       # an environment problem, not a crash
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
