#!/usr/bin/env python3
"""
xc-forge -- the XC-Messages app factory: describe an app, forge it, gate it,
install it into apps/ where the AHI hyperspace hypervisor discovers it.

The flow conserves the app contract at every transition:

    SPEC -> STAGE (build/<name>) -> GATES -> INSTALL (apps/<category>/<name>)

Any OpenAI-compatible LLM server may enrich generation with creative slots
(tagline, overview, extra unit tests); proposals are validated and gated --
"the model proposes, the blueprint disposes". With no server alive the factory
degrades gracefully to blueprint-only mode (house Status semantics: exit 0
Complete, 3 Warning, anything else Error).

Commands
  new       write an app spec (flags or interactive wizard)
  generate  stage + gate one app from a spec (LLM optional)
  test      re-run the acceptance gates on a staged/installed app
  install   promote a gated app into apps/<category>/<name>/
  demo      end-to-end forge->gate->install->run in test_runs/ (offline-safe)
  doctor    environment report; also runs on bare invocation
"""
import argparse
import shutil
import subprocess
import sys
from pathlib import Path

HOME = Path(__file__).resolve().parent          # the xc-forge app directory
sys.path.insert(0, str(HOME))

from xcforge import contract, forge, gates      # noqa: E402
from xcforge.contract import AppContractError   # noqa: E402
from xcforge.spec import (AppSpec, SpecError, load_spec, save_spec,
                          validate_spec)        # noqa: E402


def _banner(title: str) -> None:
    print(f"== {title}")


# ---------------------------------------------------------------------------
# new: spec authoring (flags first, wizard when a tty is present)
# ---------------------------------------------------------------------------

def _ask(prompt: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    answer = input(f"  {prompt}{suffix}: ").strip()
    return answer or default


def cmd_new(args) -> int:
    name = args.name or (_ask("app name (xc-<lowercase>)") if sys.stdin.isatty() else "")
    category = args.category or (_ask("category folder under apps/") if sys.stdin.isatty() else "")
    tagline = args.tagline or (_ask("tagline (one line)") if sys.stdin.isatty() else "")
    overview = args.overview or (
        _ask("overview paragraph (blank to end)", "") if sys.stdin.isatty() else "")

    commands = []
    for item in args.command or []:
        cmd_name, _, help_text = item.partition("=")
        commands.append({"name": cmd_name.strip(), "help": help_text.strip()})

    spec = AppSpec(name=name.strip(), category=category.strip(),
                   package=(args.package or "").strip(), tagline=tagline.strip(),
                   overview=overview, commands=commands)
    try:
        validate_spec(spec)
    except SpecError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    out = Path(args.out) if args.out else HOME / "specs" / f"{spec.name}.toml"
    path = save_spec(spec, out)
    try:
        shown = path.relative_to(HOME)      # tidy inside the factory home ...
    except ValueError:
        shown = path                        # ... absolute when it lives elsewhere
    _banner(f"spec written: {shown}")
    print(f"next: python3 xc-forge.py generate {path}")
    return 0


# ---------------------------------------------------------------------------
# generate / test / install: the conserved flow's three doors
# ---------------------------------------------------------------------------

def _llm_flags(ap: argparse.ArgumentParser) -> None:
    ap.add_argument("--server-url", default=None,
                    help="OpenAI-compatible endpoint "
                         "(default: the house server at 127.0.0.1:8888)")
    ap.add_argument("--model", default=None, help="pin a loaded model id")
    ap.add_argument("--api-key", default=None,
                    help="Bearer token (else $OPENAI_API_KEY)")
    ap.add_argument("--no-llm", action="store_true",
                    help="skip the LLM pass entirely (blueprint-only)")


def cmd_generate(args) -> int:
    try:
        spec = load_spec(args.spec)
    except SpecError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    out = Path(args.out) if args.out else HOME / "build" / spec.name
    _banner(f"forging {spec.name} (category '{spec.category}') -> {out}")
    try:
        summary = forge.generate_app(
            spec, out, server_url=args.server_url, model=args.model,
            api_key=args.api_key, no_llm=args.no_llm)
    except AppContractError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    manifest = summary["manifest"]
    note = manifest["llm"].get("note", "")
    if note:
        print(f"  llm: {note}")
    for reason in manifest["slots"]["rejected"]:
        print(f"  slot rejected: {reason}")   # advisory only, never fatal
    adopted = manifest["slots"]["adopted"]
    if adopted:
        print(f"  slots adopted: {', '.join(adopted)}")
    _banner("acceptance gates")
    print(gates.format_results(summary["results"]))
    print(f"staged app: {summary['app_dir']} ({len(summary['written'])} files)")
    if summary["exit_code"] == 0:
        print(f"next: python3 xc-forge.py install {out}")
    return summary["exit_code"]


def cmd_test(args) -> int:
    app_dir = Path(args.app_dir)
    if not app_dir.is_dir():
        print(f"error: no such directory: {app_dir}", file=sys.stderr)
        return 1
    manifest = gates.read_manifest(app_dir)
    name = package = None
    if manifest:
        info = manifest["spec"]
        name, package = info["name"], info["package"]
    _banner(f"gating {app_dir}")
    results = gates.run_gates(app_dir, name=name, package=package,
                              skip_unittests=args.skip_tests)
    print(gates.format_results(results))
    return gates.exit_status(results)


def cmd_install(args) -> int:
    _banner(f"installing {args.app_dir}")
    try:
        summary = forge.install_app(args.app_dir, apps_root=args.apps_root,
                                    replace=args.replace)
    except AppContractError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    target = summary["target"]
    app_id = f"{summary['category']}/{summary['name']}"
    _banner("acceptance gates (post-install verification)")
    print(gates.format_results(summary["results"]))
    print(f"installed: {app_id} -> {target}")
    print("the hypervisor discovers it on next launch:")
    print("  python3 <messages>/apps/xc-hypervisor.py")
    return summary["exit_code"]


# ---------------------------------------------------------------------------
# demo: the whole flow, offline-safe, inside test_runs/
# ---------------------------------------------------------------------------

def cmd_demo(args) -> int:
    run_root = HOME / "test_runs" / "demo"
    shutil.rmtree(run_root, ignore_errors=True)
    (run_root / "build").mkdir(parents=True)

    # the shipped example spec; xc-thermo.toml never existed under this name
    spec_path = HOME / "data" / "spec_examples" / "my-thermo-stats-app.toml"
    try:
        spec = load_spec(spec_path)
    except SpecError as exc:
        if "tomllib" in str(exc):     # Python < 3.11: the example's twin values
            print("note: tomllib unavailable; using built-in demo spec")
            spec = AppSpec(
                name="xc-thermo-stats", category="analysis",
                tagline="thermophysical field reduction over XC-Messages",
                overview=("**xc-thermo-stats** reduces thermophysical Vector64 fields "
                          "carried in the open XC-Messages schema."),
                commands=[{"name": "profile",
                           "help": "radial profile reduction (example stub)"}])
        else:
            print(f"error: {exc}", file=sys.stderr)
            return 1

    _banner(f"[1/4] generate + gate ({spec.name})")
    staged = run_root / "build" / spec.name
    try:
        summary = forge.generate_app(spec, staged,
                                     server_url=args.server_url,
                                     api_key=args.api_key,
                                     no_llm=args.no_llm)
    except AppContractError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    note = summary["manifest"]["llm"].get("note", "")
    if note:
        print(f"  llm: {note}")
    print(gates.format_results(summary["results"]))
    if summary["exit_code"] != gates.COMPLETE and summary["exit_code"] != gates.WARNING:
        return 1
    if summary["exit_code"] == gates.ERROR:
        return summary["exit_code"]

    _banner("[2/4] install into a sandbox apps-root")
    apps_root = run_root / "apps-root"
    try:
        installed = forge.install_app(staged, apps_root=apps_root)
    except AppContractError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    target = installed["target"]
    app_id = f"{installed['category']}/{installed['name']}"
    print(f"  promoted -> {app_id} ({target})")

    _banner("[3/4] hypervisor discovery echo (deck rules mirrored)")
    found = False
    for entry in sorted(apps_root.iterdir()):
        if not entry.is_dir():
            continue
        groups = [entry] if contract.is_app_dir(entry) else \
            sorted(d for d in entry.iterdir() if contract.is_app_dir(d))
        cat = "root" if contract.is_app_dir(entry) else entry.name
        for app_dir in groups:
            title, tagline = contract.parse_readme_title_tagline(
                (app_dir / "README.md").read_text(encoding="utf-8",
                                                  errors="replace"))
            entry_script = contract.resolve_entry_script(app_dir)
            print(f"  card: [{cat}] '{title}' -- {tagline[:70]}")
            print(f"        launch: python3 {entry_script}")
            found = found or app_id == f"{cat}/{app_dir.name}"
    if not found:
        print("  error: installed app did not reappear in discovery", file=sys.stderr)
        return 1

    _banner("[4/4] run the installed app (real XC-Messages round trip)")
    try:
        import google.protobuf  # noqa: F401
        have_pb = True
    except ImportError:
        have_pb = False
    steps = [[sys.executable, "make_sample_data.py"]]
    if have_pb:
        steps += [[sys.executable, f"{spec.name}.py", "info", "data/sample.xco"],
                  [sys.executable, f"{spec.name}.py", "stats", "data/sample.xco"]]
    else:
        print("  protobuf absent: message-I/O steps skipped (pure-python gates still ran)")
    worst = gates.COMPLETE
    for step in steps:
        p = subprocess.run(step, cwd=str(target), capture_output=True, text=True,
                           timeout=120)
        for line in (p.stdout + p.stderr).strip().splitlines():
            print(f"  | {line}")
        if p.returncode not in (0, worst):
            worst = max(worst, p.returncode) if p.returncode else worst
    print("DEMO PASSED" if worst == gates.COMPLETE else f"DEMO finished with status {worst}")
    return 0 if worst <= gates.WARNING else 1


# ---------------------------------------------------------------------------
# doctor: environment report (also the bare-invocation behavior)
# ---------------------------------------------------------------------------

def cmd_doctor(_args) -> int:
    _banner("xc-forge doctor")
    rows = forge.doctor_report()
    hard = {"python >= 3.10", "vendored schema/bindings"}
    soft = {"protobuf runtime", "apps-root"}
    code = gates.COMPLETE
    for check, ok, detail in rows:
        mark = "OK     " if ok else ("WARN   " if check in soft else "MISSING")
        print(f"  [{mark}] {check}: {detail}")
        if not ok and check in hard:
            code = gates.ERROR
        elif not ok and check in soft:
            code = max(code, gates.WARNING)
    return code


# ---------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="xc-forge",
        description="the XC-Messages app factory: spec -> stage -> gates -> apps/",
        epilog="bare invocation runs the doctor report; every command is "
               "documented in README.md")
    sub = ap.add_subparsers(dest="command")

    p_new = sub.add_parser("new", help="write an app spec (flags or wizard)")
    p_new.add_argument("--name"); p_new.add_argument("--category")
    p_new.add_argument("--tagline"); p_new.add_argument("--overview")
    p_new.add_argument("--package",
                       help="override the derived package identifier")
    p_new.add_argument("--command", action="append", metavar="NAME=HELP",
                       help="extra stub command (repeatable)")
    p_new.add_argument("--out", help="spec path (default specs/<name>.toml)")
    p_new.set_defaults(func=cmd_new)

    p_gen = sub.add_parser("generate", help="stage + gate one app from a spec")
    p_gen.add_argument("spec")
    p_gen.add_argument("--out", help="staging dir (default build/<name>)")
    _llm_flags(p_gen)
    p_gen.set_defaults(func=cmd_generate)

    p_test = sub.add_parser("test", help="re-run acceptance gates on an app dir")
    p_test.add_argument("app_dir")
    p_test.add_argument("--skip-tests", action="store_true",
                        help="skip the unittests gate (warns, never silent)")
    p_test.set_defaults(func=cmd_test)

    p_inst = sub.add_parser("install", help="promote a gated app into apps/")
    p_inst.add_argument("app_dir")
    p_inst.add_argument("--apps-root",
                        help="apps/ tree (default: $XC_APPS_ROOT or auto-detect)")
    p_inst.add_argument("--replace", action="store_true",
                        help="overwrite an existing app of the same id")
    p_inst.set_defaults(func=cmd_install)

    p_demo = sub.add_parser("demo", help="end-to-end run inside test_runs/")
    _llm_flags(p_demo)
    p_demo.set_defaults(func=cmd_demo)

    p_doc = sub.add_parser("doctor", help="environment report")
    p_doc.set_defaults(func=cmd_doctor)

    args = ap.parse_args(argv)
    if not getattr(args, "command", None):
        return cmd_doctor(args)          # bare invocation: the doctor speaks
    try:
        return args.func(args)
    except (AppContractError, SpecError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
