"""xc-testbed session isolation: play a clone, never the live server's files.

Requirement: the game launches a session *separate* from the live xcompute-server session,
built from the exact files that define that system and its subsystems, served through the
user's local xcompute-client. Two properties make that safe:

  1. isolation -- the snapshot is a copy; mutating it (or the game) cannot touch the source;
  2. provenance -- every file is content-hashed, so "the exact files" is verifiable later.

File retrieval is behind a Provider interface: an offline local provider for tests and
development, and a client-backed provider whose RPC surface must be confirmed against
xcompute-client before it can be wired up (see ClientProvider below).
"""
from __future__ import annotations
import hashlib
import json
import os
import shutil
import tempfile
from typing import Callable, Dict, Iterable, List, Optional

MANIFEST = "manifest.json"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


class Provider:
    """Source of XC files. Implementations must not be mutated by snapshotting."""
    name = "abstract"
    def fetch(self, filename: str) -> bytes:
        raise NotImplementedError
    def exists(self, filename: str) -> bool:
        try:
            self.fetch(filename); return True
        except (KeyError, FileNotFoundError):
            return False


class LocalProvider(Provider):
    """Offline provider over a directory; used by tests and for local play."""
    def __init__(self, root: str, name: Optional[str] = None):
        self.root = os.path.abspath(root)
        self.name = name or f"local:{os.path.basename(self.root)}"

    def fetch(self, filename: str) -> bytes:
        path = os.path.join(self.root, filename)
        if not os.path.isfile(path):
            raise FileNotFoundError(filename)
        with open(path, "rb") as fh:
            return fh.read()


class ClientProvider(Provider):
    """Placeholder for the xcompute-client backed provider.

    Deliberately unimplemented: the RPC surface (endpoint, auth, method names) has not been
    confirmed, and guessing it here would produce code that looks finished but is not. The
    contract is fixed -- fetch(name) -> bytes -- so wiring it up touches only this class.
    """
    name = "xcompute-client"
    def __init__(self, endpoint: str):
        self.endpoint = endpoint

    def fetch(self, filename: str) -> bytes:
        raise NotImplementedError(
            "xcompute-client RPC surface unconfirmed; supply an endpoint adapter or use "
            "LocalProvider for offline sessions")


class SessionSnapshot:
    """Immutable, content-hashed copy of the files defining a system and its subsystems."""

    def __init__(self, workspace: str, provider: Provider):
        self.workspace = os.path.abspath(workspace)
        self.provider  = provider
        self.hashes: Dict[str, str] = {}

    # -- construction ---------------------------------------------------------
    def capture(self, filenames: Iterable[str]) -> "SessionSnapshot":
        os.makedirs(self.workspace, exist_ok=True)
        for name in sorted(set(filenames)):
            data = self.provider.fetch(name)                 # read-only access to source
            dest = os.path.join(self.workspace, os.path.basename(name))
            with open(dest, "wb") as fh:
                fh.write(data)
            os.chmod(dest, 0o444)                            # snapshot is read-only
            self.hashes[os.path.basename(name)] = sha256_bytes(data)
        self._write_manifest()
        return self

    def _write_manifest(self):
        manifest = {"provider": self.provider.name,
                    "files": dict(sorted(self.hashes.items()))}
        with open(os.path.join(self.workspace, MANIFEST), "w") as fh:
            json.dump(manifest, fh, indent=2, sort_keys=True)

    # -- verification ---------------------------------------------------------
    def verify(self) -> List[str]:
        """Return names whose on-disk content no longer matches the manifest."""
        bad = []
        for name, digest in self.hashes.items():
            path = os.path.join(self.workspace, name)
            if not os.path.isfile(path) or sha256_file(path) != digest:
                bad.append(name)
        return bad

    def resolve_children(self, system, resolver: Callable[[str], Optional[object]],
                         depth: int = 0, _seen=None) -> List[str]:
        """Walk System.children + referenced_files to collect the full file closure.

        `resolver` maps a subsystem name to its System message (in production this is an
        xcompute-client lookup). Cycles are tolerated via `_seen`.
        """
        _seen = _seen or set()
        files: List[str] = list(system.referenced_files)
        for child in system.children:
            if child in _seen:
                continue
            _seen.add(child)
            sub = resolver(child)
            if sub is not None and depth < 8:                 # bounded recursion guard
                files.extend(self.resolve_children(sub, resolver, depth + 1, _seen))
        return sorted(set(files))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        shutil.rmtree(self.workspace, ignore_errors=True)     # scratch workspace only


# --------------------------------------------------------------------------- #
#  self-checks                                                                #
# --------------------------------------------------------------------------- #
def _fixture_dir(tmp: str) -> str:
    """Build a small source tree; prefer real repo assets when they exist."""
    src = os.path.join(tmp, "source")
    os.makedirs(src, exist_ok=True)
    candidates = [
        "../../exchange/xc-xfer/data/ref.xcg",
        "../../data-review/xc-fieldlab/data/cube_tet.xcg",
    ]
    copied = []
    for rel in candidates:
        p = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), rel))
        if os.path.isfile(p):
            shutil.copyfile(p, os.path.join(src, os.path.basename(p)))
            copied.append(os.path.basename(p))
    # always include a synthetic file so the test is self-contained
    with open(os.path.join(src, "synthetic.xcg"), "wb") as fh:
        fh.write(b"xc-testbed fixture\x00\x01geometry")
    copied.append("synthetic.xcg")
    return src, copied


def _check_isolation_and_provenance() -> bool:
    with tempfile.TemporaryDirectory() as tmp:
        src, files = _fixture_dir(tmp)
        provider = LocalProvider(src)
        before = {f: sha256_file(os.path.join(src, f)) for f in files}

        ws = os.path.join(tmp, "session")
        with SessionSnapshot(ws, provider) as snap:
            snap.capture(files)
            if snap.verify():
                return False                                  # snapshot must be self-consistent

            # 1. mutating the SOURCE after capture cannot change the snapshot
            with open(os.path.join(src, files[0]), "ab") as fh:
                fh.write(b"tamper-after-capture")
            if snap.verify():
                return False                                  # isolation broken

            # 2. tampering WITH the snapshot must be detected
            target = os.path.join(ws, files[-1])
            os.chmod(target, 0o644)
            with open(target, "ab") as fh:
                fh.write(b"x")
            if not snap.verify():
                return False                                  # tamper went unnoticed

        after = {f: sha256_file(os.path.join(src, f)) for f in files}
        changed = [f for f in files if before[f] != after[f]]
        return changed == [files[0]]                          # only our own test edit differs


def _check_manifest_is_stable() -> bool:
    """Same inputs must produce the same manifest bytes (provenance is comparable)."""
    with tempfile.TemporaryDirectory() as tmp:
        src, files = _fixture_dir(tmp)
        outs = []
        for i in range(2):
            ws = os.path.join(tmp, f"s{i}")
            with SessionSnapshot(ws, LocalProvider(src)) as snap:
                snap.capture(files)
                with open(os.path.join(ws, MANIFEST), "rb") as fh:
                    outs.append(fh.read())
        return outs[0] == outs[1]


def _check_child_closure() -> bool:
    """Subsystem closure must follow System.children and stop on cycles."""
    import xctb_bindings        # noqa: F401  ensures canonical bindings are importable
    import concept_pb2 as xc
    root = xc.System(); root.meta.name = "root"
    root.referenced_files.extend(["root.xcg"])
    root.children.extend(["wing", "wing"])                    # duplicate child on purpose
    wing = xc.System(); wing.meta.name = "wing"
    wing.referenced_files.extend(["wing.xcg", "skin.xco"])
    wing.children.append("root")                               # cycle back to the root

    table = {"wing": wing, "root": root}
    with tempfile.TemporaryDirectory() as tmp:
        snap = SessionSnapshot(os.path.join(tmp, "ws"), LocalProvider(tmp))
        closure = snap.resolve_children(root, lambda n: table.get(n))
    return closure == ["root.xcg", "skin.xco", "wing.xcg"]     # sorted, deduped, cycle-safe


if __name__ == "__main__":
    checks = (("isolation from source + tamper detection", _check_isolation_and_provenance),
              ("manifest stability across captures",       _check_manifest_is_stable),
              ("subsystem closure follows children, cycle-safe", _check_child_closure))
    failed = 0
    for name, fn in checks:
        ok = fn()
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
        failed += not ok
    print("xc-testbed session: " + ("ALL CHECKS PASSED" if not failed else f"{failed} FAILED"))
    raise SystemExit(1 if failed else 0)
