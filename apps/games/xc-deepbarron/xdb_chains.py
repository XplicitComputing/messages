"""Markov chains and stochastic processes, in the house style: integers decide, floats only report.

A chain here is a set of named states plus one row of transition weights per state. Weights are basis
points summing to exactly 10_000, so sampling draws one uniform integer in [0, 10000) and walks the
row -- no floating point ever decides an outcome, which keeps a seeded run byte-identical and makes
every draw replayable from the record rather than from PRNG internals.

Geometry (the SDF field) says *where* the world is; chains say *what happens next*. The strata chain's
transition matrix is therefore selected by signed distance to the vein body, and weather chains drive
solar transmittance. Sampled outcomes are recorded as declared events of kind "draw" -- non-supply,
so expected_total ignores them and conservation is untouched, but the audit trail explains every
grade and cloud that ever appeared.

Schema carrier: a chain serialises to `Model.markov_matrix` (a SparseMatrix) with state names in
`Model.dofs`. Encoding convention, written into every .xcs that carries one:

    size_hint = [n_states, n_states]; indices are row * n + col; values are basis-point weights
    (exact-integer doubles), each row summing to 10_000. Zero-weight entries are omitted.
"""
from __future__ import annotations

import random
import sys
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "bindings" / "python"))

WEIGHT_TOTAL_BPS = 10_000          # every row of a transition matrix sums to this exactly


class ChainError(Exception):
    """A chain definition or serialisation the world cannot honour."""


@dataclass(frozen=True)
class Chain:
    """One Markov chain: named states and basis-point transition weights, row-major.

    `weights[i][j]` is the probability, in basis points, of moving from states[i] to states[j].
    Construction validates everything a sampler would otherwise have to guess at.
    """

    name: str
    states: tuple[str, ...]
    weights: tuple[tuple[int, ...], ...]
    initial: str = ""

    def __post_init__(self) -> None:
        if not self.name:
            raise ChainError("a chain needs a name")
        if not self.states or len(set(self.states)) != len(self.states):
            raise ChainError(f"{self.name}: states must be non-empty and unique")
        n = len(self.states)
        if len(self.weights) != n or any(len(row) != n for row in self.weights):
            raise ChainError(f"{self.name}: weights must be a {n}x{n} matrix")
        for i, row in enumerate(self.weights):
            for weight in row:
                if not isinstance(weight, int) or not 0 <= weight <= WEIGHT_TOTAL_BPS:
                    raise ChainError(
                        f"{self.name}: weight {weight!r} from {self.states[i]} is not an integer "
                        f"in [0, {WEIGHT_TOTAL_BPS}]")
            if sum(row) != WEIGHT_TOTAL_BPS:
                raise ChainError(
                    f"{self.name}: row for {self.states[i]!r} sums to {sum(row)}, "
                    f"not {WEIGHT_TOTAL_BPS}")
        if self.initial and self.initial not in self.states:
            raise ChainError(f"{self.name}: initial state {self.initial!r} is not a state")

    def row_for(self, state: str) -> tuple[int, ...]:
        try:
            return self.weights[self.states.index(state)]
        except ValueError:
            raise ChainError(f"{self.name}: unknown state {state!r}") from None

    def sample(self, rng: random.Random, current: str) -> str:
        """Draw the next state from `current`'s row. Deterministic given the rng's state."""
        draw = rng.randrange(WEIGHT_TOTAL_BPS)
        cumulative = 0
        for target, weight in zip(self.states, self.row_for(current)):
            cumulative += weight
            if draw < cumulative:
                return target
        raise ChainError(f"{self.name}: draw {draw} fell past the end of a validated row")

    def stationary_distribution(self) -> dict[str, float]:
        """Long-run state frequencies by power iteration. Diagnostics only -- never used to decide."""
        n = len(self.states)
        vector = [1.0 / n] * n
        for _ in range(10_000):
            nxt = [sum(vector[i] * self.weights[i][j] / WEIGHT_TOTAL_BPS for i in range(n))
                   for j in range(n)]
            if max(abs(a - b) for a, b in zip(nxt, vector)) < 1e-14:
                return dict(zip(self.states, nxt))
            vector = nxt
        raise ChainError(f"{self.name}: stationary distribution did not converge")


# -- serialisation: Model.markov_matrix ----------------------------------------------------------- #

def to_markov_matrix(chain: Chain):
    """Encode a chain as a SparseMatrix under the convention in the module docstring."""
    import vector_pb2

    n = len(chain.states)
    matrix = vector_pb2.SparseMatrix()
    matrix.name = chain.name
    matrix.size_hint.extend([n, n])
    for i, row in enumerate(chain.weights):
        for j, weight in enumerate(row):
            if weight:
                matrix.indices.append(i * n + j)
                # basis points are small integers: exactly representable as doubles
                matrix.values.append(float(weight))
    bounds = matrix.bounds
    bounds.dims = 2
    bounds.min.extend([0.0, 0.0])
    bounds.max.extend([float(n - 1), float(n - 1)])
    bounds.is_set = True
    return matrix


def from_markov_matrix(matrix, states: tuple[str, ...] | None = None) -> Chain:
    """Decode a SparseMatrix back into a chain, refusing anything that does not conform.

    `states` normally comes from Model.dofs; without it the states are named by index. Every weight
    must be an exact integer in basis points and every row must sum to 10_000 -- a matrix that fails
    either is reported, never normalised into compliance.
    """
    hint = list(matrix.size_hint)
    if len(hint) != 2 or hint[0] != hint[1] or hint[0] <= 0:
        raise ChainError(f"{matrix.name}: size_hint {hint} is not a square [n, n]")
    n = hint[0]
    if len(matrix.indices) != len(matrix.values):
        raise ChainError(f"{matrix.name}: indices and values disagree in length")
    weights = [[0] * n for _ in range(n)]
    seen: set[int] = set()
    for index, value in zip(matrix.indices, matrix.values):
        if not 0 <= index < n * n:
            raise ChainError(f"{matrix.name}: index {index} outside a {n}x{n} matrix")
        if index in seen:
            raise ChainError(f"{matrix.name}: duplicate index {index}")
        seen.add(index)
        if value != int(value) or not 0 <= value <= WEIGHT_TOTAL_BPS:
            raise ChainError(
                f"{matrix.name}: weight {value} at index {index} is not an integer "
                f"in [0, {WEIGHT_TOTAL_BPS}] basis points")
        weights[index // n][index % n] = int(value)
    names = tuple(states) if states else tuple(str(i) for i in range(n))
    if len(names) != n:
        raise ChainError(f"{matrix.name}: {len(names)} state names for a {n}x{n} matrix")
    # the schema carries no initial-state slot, so by convention the first dof is the start state
    return Chain(name=matrix.name, states=names,
                 weights=tuple(tuple(row) for row in weights), initial=names[0])


def record_draw(ledger, chain_name: str, from_state: str, to_state: str) -> None:
    """Record one sampled transition as a declared event of kind "draw".

    Draws move no totals -- expected_total only counts supply and mint kinds -- but they travel in the
    same ordered event stream as everything else, so a re-read replays exactly what was sampled.
    """
    from xdb_tally import Event

    ledger.events.append(Event(ledger.tick, chain_name, from_state, 0, to_state,
                               signed=True, kind="draw"))


# -- the strata model: ore grade as a function of where the face is -------------------------------- #

STRATA_STATES = ("barren", "low-grade", "rich-vein", "faulted")

# Transition matrices by signed distance to the vein body. Inside the vein the chain favours rich
# rock; far outside it decays to barren. Rows are in STRATA_STATES order.
_STRATA_FIELD = (
    (7000, 2000, 0,    1000),
    (4000, 4500, 500,  1000),
    (3000, 4000, 1500, 1500),
    (6000, 2000, 0,    2000),
)
_STRATA_APPROACH = (
    (5000, 3500, 1000, 500),
    (2500, 4000, 3000, 500),
    (1500, 3000, 4500, 1000),
    (4000, 3000, 2000, 1000),
)
_STRATA_IN_VEIN = (
    (2500, 3500, 3500, 500),
    (1500, 3000, 5000, 500),
    (800,  2000, 7000, 200),
    (2000, 3000, 4000, 1000),
)

# What a grade means in the ledger: how much mass one dig brings up, and what share of it smelts
# into product. Grade only -- mineral species are a later layer over these same states.
MASS_RANGE_G = {"barren": (300, 600), "low-grade": (800, 1_200),
                "rich-vein": (1_400, 2_000), "faulted": (150, 350)}
GRADE_BPS = {"barren": 4_000, "low-grade": 8_200, "rich-vein": 9_500, "faulted": 3_000}

APPROACH_DISTANCE_M = 3.0          # within this of the vein surface, the chain starts to notice it


def strata_chain(distance_m: float) -> Chain:
    """The transition matrix that applies at a signed distance from the vein body (m)."""
    if distance_m < 0.0:
        return Chain("strata.in_vein", STRATA_STATES, _STRATA_IN_VEIN, initial="barren")
    if distance_m < APPROACH_DISTANCE_M:
        return Chain("strata.approach", STRATA_STATES, _STRATA_APPROACH, initial="barren")
    return Chain("strata.field", STRATA_STATES, _STRATA_FIELD, initial="barren")


def mass_range_g(state: str) -> tuple[int, int]:
    try:
        return MASS_RANGE_G[state]
    except KeyError:
        raise ChainError(f"no mass range for strata state {state!r}") from None


def grade_bps(state: str) -> int:
    try:
        return GRADE_BPS[state]
    except KeyError:
        raise ChainError(f"no smelt yield for strata state {state!r}") from None


# -- the weather model: cloud cover as a persistent process ---------------------------------------- #

WEATHER_STATES = ("clear", "overcast", "storm")
TRANSMITTANCE = {"clear": 0.75, "overcast": 0.35, "storm": 0.08}

# Persistence is the point: a storm that lasts several ticks stresses storage in a way independent
# draws never would. The polar site's matrix is stormier and stickier than the equatorial one.
_WEATHER_ALPHA = (
    (8000, 1500, 500),
    (4500, 4000, 1500),
    (2000, 3000, 5000),
)
_WEATHER_BETA = (
    (6000, 2500, 1500),
    (3500, 4000, 2500),
    (1500, 3000, 5500),
)


def weather_chain(site_name: str) -> Chain:
    """The cloud-cover chain for one site; unknown sites get the equatorial matrix."""
    if site_name == "beta":
        return Chain("weather.beta", WEATHER_STATES, _WEATHER_BETA, initial="clear")
    return Chain("weather.alpha", WEATHER_STATES, _WEATHER_ALPHA, initial="clear")


def transmittance(state: str) -> float:
    try:
        return TRANSMITTANCE[state]
    except KeyError:
        raise ChainError(f"no transmittance for weather state {state!r}") from None


def chain_registry() -> dict[str, Chain]:
    """Every chain definition a world can run, keyed by name -- what build_system exports."""
    chains = [strata_chain(-1.0), strata_chain(1.5), strata_chain(10.0),
              weather_chain("alpha"), weather_chain("beta")]
    return {chain.name: chain for chain in chains}


def _self_test() -> int:
    # construction validates: bad row sums, non-square matrices and duplicate states are refused
    good = Chain("two", ("a", "b"), ((9000, 1000), (5000, 5000)), initial="a")
    for bad in (
        lambda: Chain("bad-sum", ("a", "b"), ((9000, 999), (5000, 5000))),
        lambda: Chain("ragged", ("a", "b"), ((10000,), (5000, 5000))),
        lambda: Chain("dup", ("a", "a"), ((10000, 0), (0, 10000))),
        lambda: Chain("float", ("a", "b"), ((9000.5, 1000), (5000, 5000))),
    ):
        try:
            bad()
            print("FAIL an invalid chain was accepted")
            return 1
        except ChainError:
            pass

    # sampling is deterministic given the rng, and lands near the known stationary distribution
    first = random.Random(42)
    second = random.Random(42)
    seq_a = [good.sample(first, "a") for _ in range(200)]
    seq_b = [good.sample(second, "a") for _ in range(200)]
    if seq_a != seq_b:
        print("FAIL identical seeds sampled different sequences")
        return 1
    rng = random.Random(7)
    state, counts = "a", {"a": 0, "b": 0}
    for _ in range(20_000):
        state = good.sample(rng, state)
        counts[state] += 1
    # stationary p(b) = 1000 / (1000 + 5000) = 1/6; a seeded run must land close, not exactly
    if abs(counts["b"] / 20_000 - 1 / 6) > 0.02:
        print(f"FAIL sampling drifted from the stationary distribution: {counts}")
        return 1
    stationary = good.stationary_distribution()
    if abs(stationary["b"] - 1 / 6) > 1e-9:
        print(f"FAIL power iteration disagrees with the closed form: {stationary}")
        return 1

    # SparseMatrix round trip is lossless, and non-conforming matrices are refused on load
    matrix = to_markov_matrix(good)
    if list(matrix.size_hint) != [2, 2] or len(matrix.indices) != len(matrix.values):
        print("FAIL encoded matrix lost its shape")
        return 1
    restored = from_markov_matrix(matrix, states=good.states)
    if restored != good:
        print(f"FAIL chain did not survive the SparseMatrix round trip: {restored}")
        return 1
    import vector_pb2
    broken = vector_pb2.SparseMatrix()
    broken.name = "broken"
    broken.size_hint.extend([2, 2])
    broken.indices.extend([0, 1])
    broken.values.extend([9000.5, 1000.0])          # non-integral weight
    try:
        from_markov_matrix(broken)
        print("FAIL a fractional basis-point weight was accepted")
        return 1
    except ChainError:
        pass
    short = vector_pb2.SparseMatrix()
    short.name = "short"
    short.size_hint.extend([2, 2])
    short.indices.extend([0, 1])
    short.values.extend([9000.0, 1000.0])           # row b sums to zero
    try:
        from_markov_matrix(short)
        print("FAIL a matrix with an empty row was accepted")
        return 1
    except ChainError:
        pass

    # strata bands: inside the vein is rich-biased, far outside it decays to barren
    if strata_chain(-0.5).name != "strata.in_vein" or strata_chain(1.5).name != "strata.approach" \
            or strata_chain(10.0).name != "strata.field":
        print("FAIL distance bands select the wrong matrix")
        return 1
    if not (grade_bps("rich-vein") > grade_bps("low-grade") > grade_bps("barren")):
        print("FAIL grade yields are not ordered by richness")
        return 1
    midpoint = lambda bounds: (bounds[0] + bounds[1]) / 2          # noqa: E731
    if not (midpoint(mass_range_g("faulted")) < midpoint(mass_range_g("barren"))
            < midpoint(mass_range_g("low-grade")) < midpoint(mass_range_g("rich-vein"))):
        print("FAIL mass ranges are not ordered by grade")
        return 1

    # weather: the polar site is stormier, and transmittance is strictly ordered by cloud cover
    if weather_chain("beta").weights[2][2] <= weather_chain("alpha").weights[2][2]:
        print("FAIL the polar storm state should be stickier than the equatorial one")
        return 1
    if not (transmittance("clear") > transmittance("overcast") > transmittance("storm")):
        print("FAIL transmittance is not ordered by cloud cover")
        return 1

    # draws are recorded but move no totals: expected_total must ignore them entirely
    from xdb_tally import Quantity, Tally
    ledger = Tally()
    ledger.declare(Quantity("Mass", "kg", 1_000), accounts=("ground",))
    ledger.fund("Mass", "ground", 10.0)
    record_draw(ledger, "strata.field", "barren", "low-grade")
    if ledger.expected_total("Mass") != ledger.total("Mass"):
        print("FAIL a draw changed the expected total")
        return 1
    if not any(event.kind == "draw" for event in ledger.events):
        print("FAIL the draw was not recorded")
        return 1

    # the registry exports every definition exactly once, by name
    registry = chain_registry()
    if set(registry) != {"strata.in_vein", "strata.approach", "strata.field",
                         "weather.alpha", "weather.beta"}:
        print(f"FAIL chain registry is incomplete: {sorted(registry)}")
        return 1
    print("xdb_chains: all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(_self_test())
