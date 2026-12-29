"""
xcforge.forge -- the orchestration: SPEC -> STAGE -> GATES -> INSTALL.

The flow conserves the app contract across every transition:

  * generate_app() stages a blueprint-rendered tree (LLM slots advisory),
    runs the acceptance pipeline, and rolls back LLM test proposals that
    turn the suite red -- the model proposes, the gates dispose;
  * install_app() promotes a staged app into apps/<category>/<name>/ only
    with its manifest ticket in hand and green gates at both doors (before
    staging leaves, after landing), rolling back on any post-install red.

Nothing enters the hypervisor's apps/ tree unverified; nothing verified is
lost in transit -- the manifest ledger records every stage transition.
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

from . import blueprint, gates
from .contract import AppContractError
from .llm import (DEFAULT_SERVER_URL, OfflineLLM, OpenAICompatLLM,
                  propose_slots)
from .spec import AppSpec

FORGE_HOME = Path(__file__).resolve().parents[1]   # the xc-forge app directory


def resolve_apps_root(explicit: str | os.PathLike | None = None) -> Path | None:
    """Locate the apps/ tree (house resolution order, as in the hypervisor deck).

    explicit flag > $XC_APPS_ROOT > walk up from cwd and this app's location
    for an ancestor holding apps/xc-hypervisor.py (or being an apps/ dir that
    holds it). None when nothing matches -- callers guide the user.
    """
    if explicit:
        return Path(explicit).resolve()
    env = os.environ.get("XC_APPS_ROOT")
    if env:
        return Path(env).resolve()
    for start in (Path.cwd().resolve(), FORGE_HOME):
        for ancestor in (start, *start.parents):
            deck = ancestor / "apps" / "xc-hypervisor.py"
            if deck.is_file():
                return ancestor / "apps"
            if ancestor.name == "apps" and (ancestor / "xc-hypervisor.py").is_file():
                return ancestor
    return None


def make_llm(server_url: str | None = None, model: str | None = None,
             api_key: str | None = None, no_llm: bool = False):
    """Build the LLM client per house rules; returns (client, note).

    A bad key or unpinned-but-absent model fails up front with an actionable
    message (xc-copilot precedent); a merely *missing* server degrades to
    OfflineLLM so blueprint-only generation always works.
    """
    if no_llm:
        return OfflineLLM(), "offline mode requested (--no-llm)"
    url = server_url or DEFAULT_SERVER_URL
    client = OpenAICompatLLM(url, model=model, api_key=api_key)
    problem = client.verify()          # auth/model configuration: fail up front
    if problem:
        # an auth wall at the default endpoint with no key anywhere is equivalent
        # to 'no usable server for me': degrade like one. A *rejected* key or a
        # wrong model id -- things the user explicitly configured -- still fails.
        bare_auth_wall = client.api_key is None and "requires a Bearer token" in problem
        if not bare_auth_wall:
            raise AppContractError(problem)
        return OfflineLLM(), f"{problem}; blueprint-only mode"
    if not client.health():
        return OfflineLLM(), f"no LLM server at {url}; blueprint-only mode"
    note = f"LLM at {client.base_url}"
    if client.model:
        note += f", model {client.model}"
    return client, note


def _get(results: list[gates.GateResult], name: str) -> gates.GateResult:
    return next(r for r in results if r.name == name)


def generate_app(spec: AppSpec, out_dir, *, server_url: str | None = None,
                 model: str | None = None, api_key: str | None = None,
                 no_llm: bool = False) -> dict:
    """Stage + gate one app; returns {app_dir, results, exit_code, manifest}.

    Adopted prose slots ride into the working spec copy (the blueprint reads
    only specs); adopted test proposals land in tests/test_proposals.py and
    survive only if the suite stays green with them present.
    """
    out = Path(out_dir)
    client, note = make_llm(server_url=server_url, model=model,
                            api_key=api_key, no_llm=no_llm)

    proposal = {"mode": "offline", "slots": {}, "rejected": []}
    if not isinstance(client, OfflineLLM):
        proposal = propose_slots(client, spec)

    slots = proposal["slots"]
    work = AppSpec(name=spec.name, category=spec.category,
                   package=spec.package,
                   tagline=slots.get("tagline", spec.tagline),
                   overview=slots.get("overview", spec.overview),
                   commands=list(spec.commands))

    extra_tests = slots.get("extra_tests") or []
    written = blueprint.render(work, out, extra_tests=extra_tests)

    manifest = gates.new_manifest(work, llm_info={
        "mode": proposal["mode"],
        "server": getattr(client, "base_url", None),
        "model": getattr(client, "model", None),
        "note": note,
        "rejected": list(proposal["rejected"]),
    })
    manifest["slots"]["adopted"] = sorted(slots)

    results = gates.run_gates(out, name=work.name,
                              package=work.resolved_package())

    # adoption loop: red suite + staged LLM tests -> roll the tests back and
    # re-run that gate; a rejection is advisory (warning), never fatal
    if extra_tests and not _get(results, "unittests").ok:
        proposals_file = out / "tests" / "test_proposals.py"
        if proposals_file.exists():
            proposals_file.unlink()
        results[results.index(_get(results, "unittests"))] = gates.unittests_gate(out)
        manifest["slots"]["rejected"].append(
            "extra_tests: suite red with them present; rolled back")

    gates.record_gates(manifest, results)
    gates.write_manifest(out, manifest)
    return {"app_dir": out, "results": results,
            "exit_code": gates.exit_status(results),
            "manifest": manifest, "written": written}


def install_app(staged_dir, apps_root=None, replace: bool = False) -> dict:
    """Promote a staged app into apps/<category>/<name>/; returns a summary.

    The manifest is the ticket -- no ledger, no install. Gates run at both
    doors (staging may have drifted since generation) and once more after
    landing, in its final home where import resolution differs; any red
    post-install verdict rolls the tree back out entirely.
    """
    staged = Path(staged_dir)
    manifest = gates.read_manifest(staged)
    if manifest is None:
        raise AppContractError(
            f"{staged} carries no forge_manifest.json -- generate it first "
            f"(xc-forge.py generate <spec>); the ledger is the install ticket")
    info = manifest["spec"]
    name, category, package = info["name"], info["category"], info["package"]

    root = resolve_apps_root(apps_root)
    if root is None:
        raise AppContractError(
            "could not locate the apps/ tree (no xc-hypervisor.py ancestor); "
            "pass --apps-root PATH or set XC_APPS_ROOT")

    pre = gates.run_gates(staged, name=name, package=package)
    fails = [r for r in pre if r.status == "fail"]
    if fails:
        raise AppContractError(
            "acceptance gates are red; install refused:\n" + "\n".join(
                f"  {r.name}: {'; '.join(r.details[:3])}" for r in fails))

    target = root / category / name
    if target.exists():
        if not replace:
            raise AppContractError(
                f"{target} already exists (pass --replace to overwrite)")
        shutil.rmtree(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(staged, target)

    post = gates.run_gates(target, name=name, package=package)
    if any(r.status == "fail" for r in post):
        shutil.rmtree(target, ignore_errors=True)   # conservation: no half-apps
        raise AppContractError(
            "post-install verification failed; rolled back:\n" + "\n".join(
                f"  {r.name}: {'; '.join(r.details[:3])}"
                for r in post if r.status == "fail"))

    gates.stamp_install(manifest, root)
    gates.write_manifest(target, manifest)
    return {"target": target, "results": post,
            "exit_code": gates.exit_status(post),
            "category": category, "name": name}


def doctor_report() -> list[tuple[str, bool, str]]:
    """Environment sanity rows (check, ok, detail) for the CLI's doctor view."""
    rows: list[tuple[str, bool, str]] = []
    rows.append(("python >= 3.10", sys.version_info >= (3, 10),
                 f"{sys.version.split()[0]}"))

    vendored_missing = [p for p in (
        "schema/vector.proto", "schema/spatial.proto", "schema/concept.proto",
        "schema/meta.proto", "bindings/python/vector_pb2.py",
        "bindings/build.py") if not (FORGE_HOME / p).is_file()]
    rows.append(("vendored schema/bindings", not vendored_missing,
                 ", ".join(vendored_missing) or "complete"))

    try:
        import google.protobuf as pb
        rows.append(("protobuf runtime", True, getattr(pb, "__version__", "?")))
    except ImportError:
        rows.append(("protobuf runtime", False,
                     "absent -- generated apps degrade to pure-python paths; "
                     "pip install protobuf for message I/O"))

    protoc = shutil.which("protoc")
    rows.append(("protoc (bindings regen)", bool(protoc),
                 protoc or "absent -- vendored bindings still work"))

    root = resolve_apps_root()
    rows.append(("apps-root", root is not None,
                 str(root) if root else
                 "not found; pass --apps-root or set XC_APPS_ROOT"))

    client = OpenAICompatLLM()          # informational probe of the house default
    alive = client.health()
    rows.append((f"LLM server @ {client.base_url}", True,
                 "alive" if alive else
                 "not running -- factory works offline (blueprint-only)"))
    return rows
