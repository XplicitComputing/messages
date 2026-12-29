"""Player and camera model: first person, third person, and planet-scale global views.

The player lives in `SiteField` local coordinates (east, up, north) [m] and walks on the
terrain surface; the camera is a pure function of (mode, player, site), so switching modes
never moves the player. First person puts the eye 1.7 m above ground looking along the
heading; third person stands behind the player at equipment-viewing distance and looks at
the player; global frames the whole planet from 2.2 radii out. Movement is terrain-following:
`up` always tracks `height(east, north)`, and wading/swimming (terrain below sea level)
slows the player -- water is traversable, just slower, matching the dig rule that water
gates equipment rather than movement.
"""
from __future__ import annotations

import math
import sys
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "bindings" / "python"))

EYE_HEIGHT_M = 1.7                       # [m] first-person eye above the surface
THIRD_PERSON_DISTANCE_M = 6.0            # [m] behind the player in third person
WALK_SPEED_M_S = 3.0                     # [m/s] on land
WATER_SPEED_FACTOR = 0.4                 # wading/swimming speed multiplier
GLOBAL_CAMERA_MULTIPLE = 2.2             # camera distance as a multiple of planet radius


class CameraMode(Enum):
    FIRST_PERSON = "first"
    THIRD_PERSON = "third"
    GLOBAL = "global"


@dataclass
class PlayerState:
    east_m: float = 0.0                  # [m] local site coordinates
    north_m: float = 0.0                 # [m]
    heading_rad: float = 0.0             # [rad] 0 = +east, increasing toward +north
    up_m: float = 0.0                    # [m] derived from terrain; kept for rendering

    def forward(self) -> np.ndarray:
        return np.array([math.cos(self.heading_rad), math.sin(self.heading_rad)])


def move_player(player: PlayerState, site, keys: set[str], dt_s: float) -> PlayerState:
    """Advance one step. `keys` uses w/a/s/d (forward/left/back/right) and q/e to turn.

    Returns a new state; the input is not mutated. Speed drops in water (terrain below
    sea level), and `up_m` always follows the terrain surface after moving.
    """
    if dt_s < 0:
        raise ValueError(f"dt cannot be negative: {dt_s}")
    heading = player.heading_rad + (math.radians(90.0) * dt_s if "e" in keys else 0.0) \
        - (math.radians(90.0) * dt_s if "q" in keys else 0.0)
    forward = np.array([math.cos(heading), math.sin(heading)])
    right = np.array([-forward[1], forward[0]])
    step = np.zeros(2)
    if "w" in keys:
        step += forward
    if "s" in keys:
        step -= forward
    if "d" in keys:
        step += right
    if "a" in keys:
        step -= right
    east, north = player.east_m, player.north_m
    if np.linalg.norm(step) > 0:
        speed = WALK_SPEED_M_S * (WATER_SPEED_FACTOR if site.water_depth(east, north) > 0.5 else 1.0)
        step /= np.linalg.norm(step)
        east += float(step[0]) * speed * dt_s
        north += float(step[1]) * speed * dt_s
    return PlayerState(east_m=east, north_m=north, heading_rad=heading,
                       up_m=float(site.height(east, north)))


@dataclass(frozen=True)
class CameraPose:
    mode: CameraMode
    position: tuple[float, float, float]   # local (east, up, north) [m]; global uses world coords
    target: tuple[float, float, float]
    distance_m: float                      # camera-to-target distance [m]


def camera_pose(mode: CameraMode, player: PlayerState, site, radius_m: float = 3.0e6) -> CameraPose:
    """Camera for a mode, as a pure function of the player and site.

    FIRST_PERSON: eye at terrain + EYE_HEIGHT_M, looking along the heading.
    THIRD_PERSON: behind the player by THIRD_PERSON_DISTANCE_M, looking at the player --
    equipment at the player's feet stays in full frame. GLOBAL: planet-centred world
    coordinates, camera on the anchor axis at GLOBAL_CAMERA_MULTIPLE x radius, target the
    planet centre (the site is a dot; that is the point of the view).
    """
    ground = float(site.height(player.east_m, player.north_m))
    if mode is CameraMode.FIRST_PERSON:
        fwd = np.array([math.cos(player.heading_rad), math.sin(player.heading_rad)])
        position = (player.east_m, ground + EYE_HEIGHT_M, player.north_m)
        target = (player.east_m + 10.0 * float(fwd[0]), ground + EYE_HEIGHT_M,
                  player.north_m + 10.0 * float(fwd[1]))
        return CameraPose(mode, position, target, 10.0)
    if mode is CameraMode.THIRD_PERSON:
        fwd = np.array([math.cos(player.heading_rad), math.sin(player.heading_rad)])
        position = (player.east_m - THIRD_PERSON_DISTANCE_M * float(fwd[0]), ground + 2.5,
                    player.north_m - THIRD_PERSON_DISTANCE_M * float(fwd[1]))
        return CameraPose(mode, position,
                          (player.east_m, ground + EYE_HEIGHT_M, player.north_m),
                          THIRD_PERSON_DISTANCE_M)
    if mode is CameraMode.GLOBAL:
        anchor = np.asarray(site.anchor_dir, dtype=np.float64)
        distance = GLOBAL_CAMERA_MULTIPLE * radius_m
        return CameraPose(mode, tuple(float(v) for v in anchor * distance), (0.0, 0.0, 0.0),
                          distance)
    raise ValueError(f"unknown camera mode {mode!r}")


def _self_test() -> int:
    from xdb_planet import SiteField
    site = SiteField()
    player = PlayerState(up_m=float(site.height(0.0, 0.0)))
    first = camera_pose(CameraMode.FIRST_PERSON, player, site)
    if abs(first.position[1] - (float(site.height(0.0, 0.0)) + EYE_HEIGHT_M)) > 1e-9:
        print(f"FAIL first-person eye height wrong: {first}")
        return 1
    third = camera_pose(CameraMode.THIRD_PERSON, player, site)
    if abs(third.distance_m - THIRD_PERSON_DISTANCE_M) > 1e-9 or \
            third.target[0] != player.east_m:
        print(f"FAIL third-person pose wrong: {third}")
        return 1
    glob = camera_pose(CameraMode.GLOBAL, player, site)
    if abs(glob.distance_m - GLOBAL_CAMERA_MULTIPLE * 3.0e6) > 1e-6 or glob.target != (0.0, 0.0, 0.0):
        print(f"FAIL global pose wrong: {glob}")
        return 1
    moved = move_player(player, site, {"w"}, 1.0)
    if abs(moved.east_m - WALK_SPEED_M_S) > 1e-9 or moved.north_m != 0.0:
        print(f"FAIL forward movement wrong: {moved}")
        return 1
    if abs(moved.up_m - float(site.height(moved.east_m, moved.north_m))) > 1e-9:
        print("FAIL player did not follow the terrain surface")
        return 1
    turned = move_player(player, site, {"e"}, 1.0)
    if abs(turned.heading_rad - math.radians(90.0)) > 1e-9:
        print(f"FAIL turning wrong: {turned}")
        return 1
    # water slows movement but does not block it
    wet = None
    for e in range(-4000, 4001, 250):
        for n in range(-4000, 4001, 250):
            if site.water_depth(float(e), float(n)) > 0.5:
                wet = PlayerState(east_m=float(e), north_m=float(n),
                                  up_m=float(site.height(float(e), float(n))))
                break
        if wet is not None:
            break
    if wet is None:
        print("FAIL no water to test swimming speed against")
        return 1
    swam = move_player(wet, site, {"w"}, 1.0)
    travelled = math.hypot(swam.east_m - wet.east_m, swam.north_m - wet.north_m)
    if abs(travelled - WALK_SPEED_M_S * WATER_SPEED_FACTOR) > 1e-9:
        print(f"FAIL water speed wrong: travelled {travelled} m in 1 s")
        return 1
    # switching modes never moves the player
    for mode in CameraMode:
        camera_pose(mode, player, site)
    if (player.east_m, player.north_m) != (0.0, 0.0):
        print("FAIL a camera switch moved the player")
        return 1
    print("xdb_camera: all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(_self_test())
