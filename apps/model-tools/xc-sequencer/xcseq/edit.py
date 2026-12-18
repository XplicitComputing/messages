"""
xcseq.edit -- surgical mutation of a Messages::System.

Every operation here writes into the *live* protobuf message and touches only the fields it
is asked to touch. That is the app's conservation law made operational: an untouched command
still serializes byte-for-byte after an edit elsewhere (asserted by the tests), so editing one
branch of a 96-node pipeline cannot disturb the other ninety-five.

Paths address nodes structurally -- 'script[0].sequence[3].before[1]' -- because Command.id is
valid only within one server session and cannot anchor an edit across saves (model.py).
"""
from __future__ import annotations

import re


class EditError(Exception):
    """An edit could not be applied: bad path, unknown slot, or a refused mutation."""


_TOKEN = re.compile(r"([a-z_]+)(?:\[(\d+)\])?")


class Ref:
    """Where a Command lives: the repeated container holding it and its index.

    Holding the container (not just the message) is what makes insert, remove and reorder
    possible without rebuilding the System around the edit.
    """

    __slots__ = ("container", "index", "command")

    def __init__(self, container, index: int, command):
        self.container, self.index, self.command = container, index, command

    @property
    def path_hint(self) -> str:
        return f"[{self.index}]"


def resolve(system, path: str) -> Ref:
    """Resolve a structural path to the repeated field holding that Command.

    Grammar (mirroring project.py's node paths):
      script[N] (. sequence | before | after)* with command nesting .before[k] / .after[k]
    Script.before/after are singular sub-solvers, so they carry their own `.sequence[j]`.
    """
    tokens = [m.groups() for m in _TOKEN.finditer(path)]
    if not tokens or tokens[0][0] != "script":
        raise EditError(f"path must start with script[N]: {path!r}")

    si = int(tokens[0][1]) if tokens[0][1] is not None else 0
    if si >= len(system.script):
        raise EditError(f"{path!r}: no script[{si}] (system has {len(system.script)})")
    current = system.script[si]

    container, index = None, -1
    for name, idx in tokens[1:]:
        if name == "sequence":
            j = int(idx) if idx is not None else 0
            if j >= len(current.sequence):
                raise EditError(f"{path!r}: no sequence[{j}] (has {len(current.sequence)})")
            container, index = current.sequence, j
            current = container[j]
        elif name in ("before", "after"):
            if idx is not None:                      # command-level nesting: before[k]/after[k]
                holder = getattr(current, name)
                k = int(idx)
                if k >= len(holder):
                    raise EditError(f"{path!r}: no {name}[{k}] (has {len(holder)})")
                container, index = holder, k
                current = holder[k]
            else:                                    # script-level sub-solver (singular)
                if not current.HasField(name):
                    raise EditError(f"{path!r}: script has no {name} sequence")
                current = getattr(current, name)
        else:
            raise EditError(f"{path!r}: unknown segment {name!r}")

    if container is None or index < 0:
        raise EditError(f"{path!r}: does not address a Command")
    return Ref(container, index, current)


# --------------------------------------------------------------------------- #
#  insertion helpers                                                           #
# --------------------------------------------------------------------------- #

def _insert(container, pos: int, message) -> None:
    """Insert `message` at `pos`, preserving every sibling exactly.

    protobuf's repeated container has no insert(), so siblings are copied out and back in.
    CopyFrom carries unknown fields forward (protobuf >= 3.5), which is what keeps foreign
    or newer-schema data intact through an edit -- the tests assert this on a real system.
    """
    items = [container[i] for i in range(len(container))]
    pos = max(0, min(pos, len(items)))
    del container[:]
    for m in items[:pos]:
        container.add().CopyFrom(m)
    container.add().CopyFrom(message)
    for m in items[pos:]:
        container.add().CopyFrom(m)


def _append(container, message):
    """Append without disturbing existing siblings (the cheapest safe edit)."""
    return container.add().CopyFrom(message)


def new_command(algorithm: str):
    """A fresh Command bound to an algorithm by name.

    Only the name is asserted. With ~200 algorithms referenced by lowercase-underscore name and
    more added every few weeks, argument types belong to the server's own registry; inventing
    them here would fabricate structure the schema does not carry.
    """
    import concept_pb2
    cmd = concept_pb2.Command()
    cmd.function.name = algorithm
    return cmd


class Change:
    """A record of one applied edit, for reporting and for the sidecar ledger."""

    __slots__ = ("op", "path", "detail")

    def __init__(self, op: str, path: str, detail: str = ""):
        self.op, self.path, self.detail = op, path, detail

    def __str__(self) -> str:
        return f"{self.op} {self.path}" + (f"  ({self.detail})" if self.detail else "")


# --------------------------------------------------------------------------- #
#  mutations                                                                   #
# --------------------------------------------------------------------------- #

def add_to_sequence(system, algorithm: str, *, script: int = 0, at: int | None = None) -> Change:
    """Append (or insert) an instruction onto a script's spine.

    Appending is the default and the cheapest safe edit -- it never copies existing siblings.
    Insertion mid-sequence reorders execution, so it is available but explicit.
    """
    if not 0 <= script < len(system.script):
        raise EditError(f"no script[{script}] (system has {len(system.script)})")
    sc = system.script[script]
    cmd = new_command(algorithm)

    if at is None:
        _append(sc.sequence, cmd)
        pos = len(sc.sequence) - 1
    else:
        _insert(sc.sequence, at, cmd)
        pos = at
    return Change("add", f"script[{script}].sequence[{pos}]", algorithm)


def nest(system, parent_path: str, algorithm: str, *, slot: str = "before",
         at: int | None = None) -> Change:
    """Compose an instruction under an existing one via `before`/`after`.

    This is how a pipeline becomes recursive or iterative at a high level: the child sequence
    runs once around its parent. `slot` picks which side; `at` inserts rather than appends.
    """
    if slot not in ("before", "after"):
        raise EditError(f"slot must be before/after, got {slot!r}")
    ref = resolve(system, parent_path)
    holder = getattr(ref.command, slot)
    cmd = new_command(algorithm)

    if at is None:
        _append(holder, cmd)
        pos = len(holder) - 1
    else:
        _insert(holder, at, cmd)
        pos = at
    return Change("nest", f"{parent_path}.{slot}[{pos}]", algorithm)


def remove(system, path: str) -> Change:
    """Delete one instruction from its container; siblings are untouched."""
    ref = resolve(system, path)
    name = ref.command.function.name or "<unnamed>"
    del ref.container[ref.index]
    return Change("remove", path, name)


def declare_port(system, path: str, port: str, pk: str) -> Change:
    """Declare a property-key on an instruction's Function (inputs/outputs/constants).

    Declaring is all that 'connecting' means in this schema: dataflow edges are *derived* from
    these declarations, so there is no separate wiring table to keep in sync. Re-declaring an
    existing key is a no-op rather than a duplicate.
    """
    if port not in ("inputs", "outputs", "constants", "to_be_defined"):
        raise EditError(f"port must be inputs/outputs/constants/to_be_defined, got {port!r}")
    fn = resolve(system, path).command.function
    existing = list(getattr(fn, port))
    if pk in existing:
        return Change("declare", f"{path}.{port}", f"{pk} already declared")
    getattr(fn, port).append(pk)
    return Change("declare", f"{path}.{port}", pk)


def rename_command(system, path: str, algorithm: str) -> Change:
    """Swap out the bound algorithm while keeping every binding intact.

    Only `function.name` is touched. Ports, data vectors and region bindings survive because they belong
    to the instruction, not to the algorithm -- which is what makes this a *swap* rather than a rebuild.
    The gates then say whether the new algorithm's ports still resolve.
    """
    if not algorithm:
        raise EditError("rename requires an algorithm name")
    fn = resolve(system, path).command.function
    old = fn.name or "<unnamed>"
    fn.name = algorithm
    return Change("rename", path, f"{old} -> {algorithm}")


def bind_region(system, path: str, region_type: int, region_id: int) -> Change:
    """Attach a Zone to an instruction (concept.proto Command.region_type/region_id).

    Both halves are set together on purpose: modelqa's M105 and our G104 both flag one without
    the other, so the API refuses to create that state.
    """
    cmd = resolve(system, path).command
    if (region_type or region_id) and not (region_type and region_id):
        raise EditError("region binding needs both region_type and region_id")
    cmd.region_type = region_type
    cmd.region_id = region_id
    return Change("bind", path, f"zone {region_type}:{region_id}")
