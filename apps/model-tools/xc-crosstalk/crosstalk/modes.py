"""Sampling-mode vocabulary for Coupling.sampling_mode (concept.proto field 9).

The proto comment enumerates eight names for a uint32 range of 0-8:
    default, 1:1, nearest, distance, least-square, projected, view-factor, immersed
The published coupling documentation additionally lists `contact` (gap ~ 0),
which is the only plausible occupant of value 8. Both vocabularies are kept
here; value 8 and anything above it raise finding I810 because the two sources
disagree about what the number means.
"""
from __future__ import annotations

PROTO_MODES: dict[int, str] = {
    0: "default",
    1: "1:1",
    2: "nearest",
    3: "distance",
    4: "least-square",
    5: "projected",
    6: "view-factor",
    7: "immersed",
}
DOCS_ONLY_MODES: dict[int, str] = {8: "contact"}   # documented, not in proto comment

DIM_NAMES: dict[int, str] = {
    0: "node-group",
    1: "edge-loop",
    2: "face-surface",
    3: "cell-volume",
}

_ALIASES: dict[str, int] = {}
for _v, _name in {**PROTO_MODES, **DOCS_ONLY_MODES}.items():
    _ALIASES[_name.lower()] = _v
_ALIASES.update({
    "one-to-one": 1, "1to1": 1, "identity": 1,
    "view_factor": 6, "viewfactor": 6, "radiative": 6,
    "least_square": 4, "least-squares": 4, "l2": 4,
    "inverse-square": 3, "1/r^2": 3, "1/r²": 3,
})

# Per-mode expectations used by the rule engine and the guided editor.
#   dims:      zone dimensionalities the mode is designed for (others -> I802)
#   gap_class: how much interface separation the mode tolerates
#   pk_families: base property-key families that pair naturally with the mode
MODE_GUIDANCE: dict[int, dict] = {
    0: {"dims": {0, 1, 2, 3}, "gap_class": "any",
        "description": "Server picks a mapping at solve time; least predictable.",
        "pk_families": []},
    1: {"dims": {0, 1, 2, 3}, "gap_class": "zero",
        "description": "Element-for-element transfer. Requires equal element counts, "
                       "matching dimensionality, coincident geometry.",
        "pk_families": ["Pressure", "Displacement", "Temperature"]},
    2: {"dims": {0, 1, 2, 3}, "gap_class": "any",
        "description": "Each target element takes the nearest source value. Robust to "
                       "gaps and mesh mismatch; no conservation guarantee.",
        "pk_families": ["Temperature", "Pressure", "Velocity"]},
    3: {"dims": {0, 1, 2}, "gap_class": "small",
        "description": "Inverse-square (1/r^2) distance weighting. Needs real separation; "
                       "coincident zones make weights singular.",
        "pk_families": ["Temperature", "Pressure"]},
    4: {"dims": {0, 1, 2, 3}, "gap_class": "any",
        "description": "Least-squares fit of source data onto target. Needs enough source "
                       "samples; very unbalanced counts degrade the fit.",
        "pk_families": ["Displacement", "Velocity", "Temperature"]},
    5: {"dims": {2}, "gap_class": "small",
        "description": "Project along surface normals. Surface zones only; footprints must "
                       "overlap and face each other.",
        "pk_families": ["Pressure", "HeatFlux"]},
    6: {"dims": {2}, "gap_class": "any",
        "description": "Radiative view-factor exchange between surfaces. Needs surface zones, "
                       "unobstructed lines of sight; area ratio drives flux scaling.",
        "pk_families": ["Temperature", "HeatFlux"]},
    7: {"dims": {2, 3}, "gap_class": "any",
        "description": "Immersed / embedded boundary. A surface zone inside a volume mesh (or "
                       "volume-to-volume overlap); two bare surfaces are not an immersed pair.",
        "pk_families": ["Velocity", "Pressure", "Displacement"]},
    8: {"dims": {2, 3}, "gap_class": "zero",
        "description": "Contact (documentation vocabulary only). Gap must be ~0 within "
                       "tolerance; value 8 is not named in the proto comment.",
        "pk_families": ["Pressure", "Displacement"]},
}


def mode_name(value: int) -> str:
    return PROTO_MODES.get(value) or DOCS_ONLY_MODES.get(value) or f"unknown({value})"


def parse_mode(value: str | int) -> int:
    """Accept a uint32, a name ('view-factor'), or an alias ('1/r^2')."""
    if isinstance(value, int):
        return value
    text = str(value).strip()
    if text.isdigit():
        return int(text)
    key = text.lower().replace("_", "-")
    if key in _ALIASES:
        return _ALIASES[key]
    raise ValueError(f"unknown sampling mode: {value!r} "
                     f"(try: {', '.join(sorted(set(PROTO_MODES.values()) | set(DOCS_ONLY_MODES.values())))})")


def is_documented(value: int) -> bool:
    return value in PROTO_MODES or value in DOCS_ONLY_MODES
