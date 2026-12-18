#!/usr/bin/env python3
"""
xc-copilot -- LLM-assisted setup & review of CAE systems over XC-Messages.

Commands:
  brief   SYSTEM.xcs                 print the LLM context (content + references)
  setup   SYSTEM.xcs [--out F]       populate missing fields via the LLM;
                                     ask the user for what it cannot infer
  review  TARGET                     audit a system (*.xcs) or project dir
  demo    [OUTDIR]                   end-to-end verification run

LLM backend (any OpenAI-compatible endpoint; reference: llama.cpp):
  --server-url URL [--model NAME]    use a running server (default http://127.0.0.1:8888)
  --spawn-server MODEL.gguf          start a llama-server for this run
  --offline                          deterministic features only (no LLM)

Runtime parameters (server url, model, api key) may live in a copilot.toml
file instead of the command line: --config PATH, $XCOPILOT_CONFIG,
./copilot.toml or ~/.copilot.toml (first found wins; CLI flags override).

Exit codes mirror platform Status semantics: 0 Complete, 3 Warning, 1 Error.
"""

from __future__ import annotations

import argparse
import atexit
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from xccopilot import LlamaCli  # noqa: E402
from xccopilot import (  # noqa: E402
    Config,
    LLMError,
    LlamaServer,
    OfflineLLM,
    SetupPlan,
    apply_plan,
    build_brief,
    find_config,
    length_unit_name,
    load_system,
    plan_setup,
    render_report,
    review_project,
    review_system,
    save_system,
    spawn_server,
    status_of,
    write_json,
)
import concept_pb2  # generated XC-Messages binding (path set by xccopilot/__init__)  # noqa: E402
from urllib.parse import urlparse  # noqa: E402

UNIT_ALIASES = {"mm": 0, "cm": 1, "m": 2, "km": 3, "in": 4, "ft": 5, "yd": 6, "mi": 7}


def _pre_scan_config(argv: list[str] | None) -> Config:
    """Locate --config PATH anywhere on the command line, before subparsers.

    The config must be known before the parser is built (it supplies the
    flag defaults), so it is read from the raw argv; argparse re-parses it
    harmlessly afterwards.
    """
    explicit = None
    if argv:
        for i, a in enumerate(argv):
            if a == "--config" and i + 1 < len(argv):
                explicit = argv[i + 1]
                break
            if a.startswith("--config="):
                explicit = a.split("=", 1)[1]
                break
    return find_config(explicit)


def _add_config_arg(ap: argparse.ArgumentParser) -> None:
    ap.add_argument("--config", default=None,
                    help="runtime config file (default: $XCOPILOT_CONFIG, "
                         "./copilot.toml, ~/.copilot.toml; first found wins)")


def _add_server_args(ap: argparse.ArgumentParser, cfg: Config) -> None:
    """Server/LLM flags; defaults come from copilot.toml when present."""
    ap.add_argument("--server-url", default=cfg.server_url,
                    help="OpenAI-compatible endpoint (default: %(default)s)")
    ap.add_argument("--model", default=cfg.model, help="model id as loaded by the server")
    ap.add_argument("--api-key", default=cfg.api_key,
                    help="Bearer token for the server (default: copilot.toml "
                         "[server] api_key, else $OPENAI_API_KEY)")
    ap.add_argument("--spawn-server", metavar="MODEL.gguf", default=None,
                    help="start a llama-server with this GGUF for the duration of the run")
    ap.add_argument("--llama-cli", dest="llama_cli", metavar="MODEL.gguf", default=None,
                    help="drive inference through llama-cli directly (no HTTP); "
                         "used automatically when no server is reachable")
    ap.add_argument("--llama-threads", type=int, default=cfg.llama_threads,
                    help="CPU threads for --llama-cli (default: %(default)s; fewer "
                         "threads stretch the wall-clock time a CPU budget allows)")
    ap.add_argument("--offline", action="store_true",
                    help="deterministic features only; never contact an LLM")


def _resolve_llm(args, quiet: bool = False):
    """Build the LLM backend from CLI flags; degrades to offline with a note."""
    if args.offline:
        return OfflineLLM(), None
    proc = None
    if args.spawn_server:
        u = urlparse(args.server_url)
        port = u.port or (443 if u.scheme == "https" else 80)
        if port == 8888:   # spawn beside, not on top of, the default endpoint
            port = 8891
        log_path = os.path.join(HERE, "test_runs", f"spawned_server_{os.getpid()}.log")
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        proc = spawn_server(args.spawn_server, port=port, log_path=log_path)
        atexit.register(proc.terminate)
        args.server_url = f"http://127.0.0.1:{port}"
    llm = LlamaServer(base_url=args.server_url, model=args.model,
                      api_key=args.api_key or os.environ.get("OPENAI_API_KEY"))
    # a spawned server must load the whole model first (minutes on CPU);
    # an external one should already be up
    tries, delay = (120, 5.0) if args.spawn_server else (3, 2.0)
    if not llm.wait_until_ready(tries=tries, delay=delay):
        cli_model = getattr(args, "llama_cli", None)
        if cli_model:
            if not quiet:
                print(f"note: no LLM server at {args.server_url}; using llama-cli "
                      f"with {os.path.basename(cli_model)}", file=sys.stderr)
            threads = getattr(args, "llama_threads", 4)
            return LlamaCli(model_path=cli_model, threads=threads), proc
        if not quiet:
            print(f"note: no LLM server at {args.server_url}; running deterministic-only "
                  f"(pass --spawn-server MODEL.gguf or start llama-server)", file=sys.stderr)
        return OfflineLLM(), proc
    # up-front configuration check: a bad key or model id must fail now, not
    # mid-run after the deterministic work is done (see LlamaServer.verify)
    err = llm.verify()
    if err:
        raise SystemExit(f"error: {err}")
    return llm, proc


def _unit_arg(value: str | None) -> int | None:
    if value is None:
        return None
    v = value.strip().lower()
    if v in UNIT_ALIASES:
        return UNIT_ALIASES[v]
    if v.isdigit() and 0 <= int(v) <= 7:
        return int(v)
    raise SystemExit(f"error: --length-units accepts mm cm m km in ft yd mi or 0-7, got '{value}'")


# --------------------------------------------------------------------------- #
#  brief                                                                       #
# --------------------------------------------------------------------------- #

def _base_dir_for(sys_msg: concept_pb2.System, path: str) -> str:
    """Reference resolution anchor: explicit meta.directory wins; otherwise
    the system file's own directory (a *.xcs is a self-contained case)."""
    return sys_msg.meta.directory or os.path.dirname(os.path.abspath(path))


def cmd_brief(args) -> int:
    sys_msg = load_system(args.system)
    brief = build_brief(sys_msg, base_dir=_base_dir_for(sys_msg, args.system),
                        length_units=_unit_arg(args.length_units))
    if args.json:
        print(brief.to_prompt())
    else:
        import json
        print(json.dumps(brief.to_dict(), indent=2, ensure_ascii=False))
    return 0


# --------------------------------------------------------------------------- #
#  setup                                                                       #
# --------------------------------------------------------------------------- #

def _ask_user(question: dict) -> float | str | bool | None:
    """Interactive answer loop for one question (3 attempts, then give up)."""
    units = question.get("units", "")
    path = question["field"]
    kind = path.split(".")[1] if "." in path else ""
    for attempt in range(3):
        try:
            raw = input(f"  ? [{path}] {question['question']}"
                        f"{f' ({units})' if units and units != '-' else ''}"
                        f"{' [attempt ' + str(attempt + 1) + '/3]' if attempt else ''}: ").strip()
        except EOFError:
            return None
        if not raw or raw.lower() in ("skip", "todo"):
            return None
        if kind == "double":
            try:
                return float(raw)
            except ValueError:
                print("    not a number; try again (SI units)")
        elif kind == "bool":
            if raw.lower() in ("true", "t", "yes", "y", "1"):
                return True
            if raw.lower() in ("false", "f", "no", "n", "0"):
                return False
            print("    expected true/false; try again")
        elif kind == "string":
            return raw
        else:
            try:
                return int(raw)
            except ValueError:
                print("    not an integer; try again")
    return None


def cmd_setup(args) -> int:
    sys_msg = load_system(args.system)
    llm, _proc = _resolve_llm(args)
    brief = build_brief(sys_msg, base_dir=_base_dir_for(sys_msg, args.system),
                        length_units=_unit_arg(args.length_units))

    plan: SetupPlan = plan_setup(brief, llm, user_brief=args.brief or "")

    answers: dict = {}
    todos: list[str] = []
    if args.interactive and plan.questions:
        print(f"\nthe model needs {len(plan.questions)} value(s) it cannot infer:\n")
        for q in plan.questions:
            ans = _ask_user(q)
            if ans is None:
                todos.append(f"{q['field']}: {q['question']} ({q.get('units', 'SI')})")
            else:
                answers[q["field"]] = ans
    else:
        for q in plan.questions:
            todos.append(f"{q['field']}: {q['question']} ({q.get('units', 'SI')})")

    out_sys, log = apply_plan(sys_msg, plan, answers)

    out_path = args.out or os.path.splitext(args.system)[0] + ".completed.xcs"
    save_system(out_sys, out_path)
    # the setup record travels with the file it completed (override: --json-out)
    json_path = args.json_out or os.path.splitext(out_path)[0] + ".json"
    write_json(json_path, {
        "system": brief.name, "system_file": out_path,
        "llm_used": plan.llm_used, "fills": plan.fills, "questions": plan.questions,
        "answers": answers, "todos": todos, "log": log, "notes": plan.notes,
    })

    extra = [f"system: {brief.name}",
             f"llm used: {'yes' if plan.llm_used else 'no (deterministic gap list)'}",
             f"wrote: {out_path}",
             f"wrote: {json_path}"]
    if log:
        extra.append("changes applied:")
        extra += [f"  - {line}" for line in log]
    if plan.notes:
        extra.append("model notes:")
        extra += [f"  - {n}" for n in plan.notes]
    if todos:
        extra.append(f"unresolved ({len(todos)}) -- supply these to complete the definition:")
        extra += [f"  TODO {t}" for t in todos]

    # findings view: unresolved items are warnings, not errors (setup is advisory)
    from xccopilot.review import Finding
    findings = [Finding("S1-unresolved", "warning", t) for t in todos]
    print("\n" + render_report(f"setup report -- {brief.name}", findings,
                              extra_lines=extra))
    return status_of(findings)


# --------------------------------------------------------------------------- #
#  review                                                                      #
# --------------------------------------------------------------------------- #

def cmd_review(args) -> int:
    llm, _proc = _resolve_llm(args)
    target = args.target
    is_project = os.path.isdir(target) or args.project
    base_dir = args.project if args.project else (target if os.path.isdir(target) else os.path.dirname(os.path.abspath(target)))

    if is_project:
        findings_by_sys, summaries = review_project(base_dir, llm=llm,
                                                    length_units=_unit_arg(args.length_units))
        all_findings: list = []
        for name in sorted(findings_by_sys):
            print(render_report(f"review -- {name}", findings_by_sys[name],
                                summary=summaries.get(name, "")))
            print()
            all_findings += findings_by_sys[name]
        status = status_of(all_findings)
    else:
        sys_msg = load_system(target)
        findings, summary = review_system(sys_msg, base_dir=base_dir, llm=llm,
                                          length_units=_unit_arg(args.length_units))
        print(render_report(f"review -- {sys_msg.meta.name or target}", findings,
                            summary=summary))
        status = status_of(findings)

    if args.json:
        payload = {"target": target, "status": status,
                   "findings": [f.to_dict() for f in all_findings] if is_project else
                             [f.to_dict() for f in findings]}
        write_json(args.json, payload)
        print(f"wrote: {args.json}")
    return status


# --------------------------------------------------------------------------- #
#  main                                                                        #
# --------------------------------------------------------------------------- #

def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    cfg = _pre_scan_config(argv)   # copilot.toml supplies the flag defaults
    ap = argparse.ArgumentParser(prog="xc-copilot", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    _add_config_arg(ap)
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("brief", help="print the LLM context for a system")
    p.add_argument("system")
    p.add_argument("--length-units", default=None, help="mm cm m km in ft yd mi or 0-7")
    p.add_argument("--json", action="store_true", help="compact prompt form")
    _add_config_arg(p)
    p.set_defaults(func=cmd_brief)

    p = sub.add_parser("setup", help="populate a partial system definition")
    p.add_argument("system")
    p.add_argument("--brief", default=None, help="natural-language context from the engineer")
    p.add_argument("--out", default=None, help="output *.xcs (default: <input>.completed.xcs)")
    p.add_argument("--interactive", action="store_true",
                   help="ask the user for values the model cannot infer")
    p.add_argument("--length-units", default=None, help="mm cm m km in ft yd mi or 0-7")
    p.add_argument("--json-out", default=None,
                   help="setup record JSON elsewhere (default: alongside the output *.xcs)")
    _add_server_args(p, cfg)
    _add_config_arg(p)
    p.set_defaults(func=cmd_setup)

    p = sub.add_parser("review", help="audit a system file or project directory")
    p.add_argument("target", help="*.xcs file or project directory")
    p.add_argument("--project", default=None, help="project dir for cross-system resolution")
    p.add_argument("--length-units", default=None, help="mm cm m km in ft yd mi or 0-7")
    p.add_argument("--json", default=None, metavar="OUT.json", help="write findings as JSON")
    _add_server_args(p, cfg)
    _add_config_arg(p)
    p.set_defaults(func=cmd_review)

    p = sub.add_parser("demo", help="end-to-end verification (delegates to demo.py)")
    p.add_argument("outdir", nargs="?", default=None)
    _add_server_args(p, cfg)
    _add_config_arg(p)
    p.set_defaults(func=lambda a: _run_demo(a))

    args = ap.parse_args(argv)
    return args.func(args)


def _run_demo(args) -> int:
    import runpy
    sys.argv = ["demo.py", *( [args.outdir] if args.outdir else [] )]
    if not args.offline:
        sys.argv += ["--server-url", args.server_url]
        if args.model:
            sys.argv += ["--model", args.model]
        if args.api_key:   # env fallback is inherited by the in-process demo
            sys.argv += ["--api-key", args.api_key]
        if args.spawn_server:
            sys.argv += ["--spawn-server", args.spawn_server]
    else:
        sys.argv += ["--offline"]
    runpy.run_path(os.path.join(HERE, "demo.py"), run_name="__main__")
    return 0


if __name__ == "__main__":
    sys.exit(main())