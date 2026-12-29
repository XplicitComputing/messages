#!/usr/bin/env python3
"""
demo.py -- xc-copilot end-to-end verification.

Writes a self-contained fixture set (geometries + partial/complete systems +
a two-system digital twin + a deliberately broken project), then runs the
whole pipeline against it and verifies known outcomes:

  offline (always):
    brief   exact geometry census values (nodes, cells, regions, SI bounds)
    setup   deterministic gap list; placeholder policy (aligned arrays, NaN)
    review  complete system -> exit 0; twin project -> exit 0 (couplings
            resolve by meta.name); broken project -> exit 1 with every
            expected check id present
  LLM (when a server is reachable or spawned):
    setup   the model proposes fills from the brief; every fill must pass
            the catalog/plausibility gate and land in an aligned array
    review  semantic findings are advisory (capped at warning)

Exit code: 0 when every check passes, 1 otherwise.
"""

from __future__ import annotations

import argparse
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "bindings", "python"))

import concept_pb2   # generated XC-Messages binding (see bindings/python)  # noqa: E402

import make_sample_data as msd  # noqa: E402
from xccopilot import (LlamaCli, OfflineLLM, LlamaServer, apply_plan, build_brief,  # noqa: E402
                       load_system, plan_setup, review_project,
                       review_system, save_system, spawn_server, status_of)
from xccopilot.llm import DEFAULT_SERVER_URL  # noqa: E402
from xccopilot.schema_doc import plausibility  # noqa: E402

N_PASS = N_FAIL = 0


def check(name, ok, detail="") -> bool:
    global N_PASS, N_FAIL
    if ok:
        N_PASS += 1
        print(f"[PASS] {name}")
    else:
        N_FAIL += 1
        print(f"[FAIL] {name}: {detail}")
    return bool(ok)


def aligned(sys_msg: concept_pb2.System) -> bool:
    """Every Variables array in the message is name/value/description aligned."""
    for scr in sys_msg.script:
        v = scr.variables
        for kind in ("double", "string", "bool", "int"):
            n = len(getattr(v, f"{kind}_names"))
            if not (n == len(getattr(v, f"{kind}_values"))
                    == len(getattr(v, f"{kind}_descriptions"))):
                return False
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("outdir", nargs="?", default=os.path.join(HERE, "test_runs", "demo_out"))
    ap.add_argument("--server-url", default=DEFAULT_SERVER_URL)
    ap.add_argument("--model", default=None)
    ap.add_argument("--api-key", default=None,
                    help="Bearer token for the server (default: $OPENAI_API_KEY)")
    ap.add_argument("--spawn-server", metavar="MODEL.gguf", default=None)
    ap.add_argument("--llama-cli", dest="llama_cli", metavar="MODEL.gguf", default=None,
                    help="drive inference through llama-cli directly (no HTTP)")
    ap.add_argument("--llama-threads", type=int, default=4)
    ap.add_argument("--offline", action="store_true")
    args = ap.parse_args()

    outdir = os.path.abspath(args.outdir)
    fx = os.path.join(outdir, "fixtures")
    os.makedirs(fx, exist_ok=True)

    # ---------------------------------------------------------------------- #
    print("== fixtures ==")
    msd.write_quad_grid(os.path.join(fx, "flat_plate.xcg"), "flat_plate",
                        nx=10, ny=4, extent=(1.0, 0.4),
                        region_fn=lambda i, j: msd._plate_regions(i, j, 10, 4),
                        length_units=2)
    msd.write_partial_system(os.path.join(fx, "partial.xcs"))
    msd.write_complete_system(os.path.join(fx, "complete.xcs"))
    msd.write_twin_project(os.path.join(fx, "twin"))
    msd.write_broken_project(os.path.join(fx, "broken"))
    check("fixtures.written", os.path.isfile(os.path.join(fx, "partial.xcs"))
          and os.path.isfile(os.path.join(fx, "complete.xcs")))

    # ---------------------------------------------------------------------- #
    print("\n== brief: content + references ==")
    sys_msg = load_system(os.path.join(fx, "partial.xcs"))
    b = build_brief(sys_msg, base_dir=fx)
    g = b.geometry[0]
    check("brief.nodes", g.n_nodes == 55, str(g.n_nodes))
    check("brief.cells", g.element_counts.get("QUAD4") == 40, str(g.element_counts))
    check("brief.regions", g.region_ids == [0, 1, 2, 3], str(g.region_ids))
    check("brief.bounds_si",
          g.bounds_si is not None and math.isclose(g.bounds_si[1][0], 1.0)
          and math.isclose(g.bounds_si[1][1], 0.4), str(g.bounds_si))
    check("brief.units", b.length_units == 2 and g.length_units == 2,
          f"{b.length_units}/{g.length_units}")

    # ---------------------------------------------------------------------- #
    print("\n== setup: offline gap list + placeholder policy ==")
    plan = plan_setup(b, OfflineLLM())
    qfields = {q["field"] for q in plan.questions}
    check("setup.gaps", qfields == {"variables.double.U_inf", "variables.double.L_plate",
                                    "model.incompressible_flow.dofs"}, str(qfields))
    out, log = apply_plan(sys_msg, plan)
    save_system(out, os.path.join(fx, "partial_completed.xcs"))
    v = out.script[0].variables
    check("setup.aligned", aligned(out), f"{list(v.double_names)}/{list(v.double_values)}")
    check("setup.nan_placeholders", all(math.isnan(x) for x in v.double_values),
          str(list(v.double_values)))

    # engineer answers complete the definition; review must then pass
    answers = {"variables.double.U_inf": "10.0", "variables.double.L_plate": "1.0",
               "model.incompressible_flow.dofs": ["u", "v", "p"]}
    done, _ = apply_plan(sys_msg, plan, answers)
    f, _ = review_system(done, base_dir=fx)
    check("setup.completed_reviews_clean", status_of(f) == 0,
          str([(x.check, x.severity) for x in f]))

    # ---------------------------------------------------------------------- #
    print("\n== review: deterministic gates ==")
    sys_c = load_system(os.path.join(fx, "complete.xcs"))
    f, _ = review_system(sys_c, base_dir=fx)
    check("review.complete_exit0", status_of(f) == 0,
          str([(x.check, x.severity) for x in f]))

    findings, _ = review_project(os.path.join(fx, "twin"))
    check("review.twin_exit0", all(status_of(v) == 0 for v in findings.values()),
          str({k: [x.check for x in v] for k, v in findings.items()}))

    findings_b, _ = review_project(os.path.join(fx, "broken"))
    codes = {x.check for v in findings_b.values() for x in v}
    expected = {"D2-missing-reference", "D3-unit-mismatch", "D5-duplicate-names",
                "D5-non-finite", "D7-dangling-coupling"}
    check("review.broken_exit1", all(status_of(v) == 1 for v in findings_b.values())
          and expected <= codes, f"missing={sorted(expected - codes)}")

    # ---------------------------------------------------------------------- #
    print("\n== LLM pass ==")
    llm = OfflineLLM()
    proc = None
    if not args.offline:
        if args.llama_cli:
            llm = LlamaCli(model_path=args.llama_cli, threads=args.llama_threads)
        else:
            if args.spawn_server:
                from urllib.parse import urlparse
                u = urlparse(args.server_url)
                port = u.port or (443 if u.scheme == "https" else 80)
                if port == 8888:   # spawn beside, not on top of, the default endpoint
                    port = 8891
                log_path = os.path.join(outdir, f"spawned_server_{os.getpid()}.log")
                proc = spawn_server(args.spawn_server, port=port, log_path=log_path)
                args.server_url = f"http://127.0.0.1:{port}"
            llm = LlamaServer(base_url=args.server_url, model=args.model,
                              api_key=args.api_key or os.environ.get("OPENAI_API_KEY"))
            if not llm.wait_until_ready(tries=3, delay=2.0):
                print("  note: no LLM server reachable; skipping LLM checks (offline mode)")
            else:
                err = llm.verify()   # up-front: bad key / model id -> skip with a reason
                if err:
                    print(f"  note: {err}; skipping LLM checks (offline mode)")
                    llm = OfflineLLM()

    if isinstance(llm, OfflineLLM):
        check("llm.skipped", True, "no server; deterministic verification only")
    else:
        try:
            # setup with a natural-language brief: the model should be able to
            # infer air properties and the freestream velocity from context
            user_brief = ("Air at sea level (15 C) flowing over the plate. "
                          "Freestream velocity is 10 m/s. The plate is 1 m long.")
            plan_llm = plan_setup(b, llm, user_brief=user_brief)
            check("llm.setup_used", plan_llm.llm_used, str(plan_llm.notes))
            bad_fills = [p for p, val in plan_llm.fills.items()
                         if (p.startswith("variables.double.") or p.startswith("physical_constants."))
                         and not plausibility(p.split(".")[-1], float(val))[0]]
            check("llm.setup_fills_plausible", not bad_fills, str(bad_fills))
            out_llm, log_llm = apply_plan(sys_msg, plan_llm)
            save_system(out_llm, os.path.join(fx, "partial_completed_llm.xcs"))
            check("llm.setup_aligned", aligned(out_llm), str(log_llm))
            filled = {p.split(".")[-1] for p in plan_llm.fills if p.startswith("variables.double.")}
            asked = {q["field"] for q in plan_llm.questions}
            print(f"  model filled: {sorted(filled) or '(none)'}; "
                  f"asked about: {sorted(asked) or '(none)'}")
            if plan_llm.notes:
                for n in plan_llm.notes:
                    print(f"  note: {n}")

            # review with the semantic pass: findings are advisory (no errors)
            f_llm, summary = review_system(sys_c, base_dir=fx, llm=llm)
            errs = [x for x in f_llm if x.severity == "error"]
            check("llm.review_no_errors", not errs, str([x.to_dict() for x in errs]))
            check("llm.review_summary", bool(summary), repr(summary))
            print(f"  LLM summary: {summary}")
        finally:
            if proc is not None:
                proc.terminate()

    # ---------------------------------------------------------------------- #
    print(f"\n{N_PASS} passed, {N_FAIL} failed")
    return 1 if N_FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
