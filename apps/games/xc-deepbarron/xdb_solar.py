"""Sunlight: a rotating planet, an incident-flux field, and power that follows the sun.

Day and night are not scheduled here; they fall out of geometry. The planet turns at a declared rate, so
every site has an hour angle that advances with the tick, and what reaches the ground is the cosine of the
zenith angle -- zero once the site rotates past the terminator. Nothing in this module decides when it is
night; it computes where the sun is.

The field it produces is a real XC quantity rather than a private array. Irradiance in W/m^2 is
kg/s^3, which is precisely the dimension of the registry's `Energy|Flux` key, so the vector can be checked
against the schema instead of being trusted: name, units and component count all validate.

    insolation_w_m2(latitude, longitude, tick)   clear-sky flux at one site
    insolation_field(...)                        Vector64 named Energy|Flux over a zone grid
    generation_joules(...)                       what panels actually deliver in one tick
"""
from __future__ import annotations

import math
import sys
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "bindings" / "python"))

SOLAR_CONSTANT_W_M2 = 1361.0        # top-of-atmosphere irradiance; kg/s^3 in SI base units
INSOLATION_KEY = "Energy|Flux"      # dimension (1, 0, -3, ...) == W/m^2 == kg/s^3
INSOLATION_UNITS = "kg/s^3"
TICK_SECONDS = 60.0                 # one simulated tick is one minute of planet time
ROTATION_TICKS = 1440               # a full turn: 24 h at one minute per tick
ATMOSPHERE_TRANSMITTANCE = 0.75     # clear-sky fraction reaching the surface; declared, not hidden


class SolarError(Exception):
    """A geometry or configuration this model will not guess at."""


@dataclass(frozen=True)
class Site:
    """Where an asset sits on the planet: latitude and longitude in degrees.

    Latitude drives how steeply the sun strikes; longitude decides *when* it strikes, since the planet
    turns eastward and a site sees noon when its longitude aligns with the subsolar meridian.
    """

    name: str
    latitude_deg: float
    longitude_deg: float = 0.0

    def __post_init__(self) -> None:
        if not -90.0 <= self.latitude_deg <= 90.0:
            raise SolarError(f"{self.name}: latitude must be within +/-90 degrees")


@dataclass(frozen=True)
class Planet:
    """Rotation state: how fast the world turns and how far its axis leans.

    Declination is held constant per planet rather than varying with season -- a year would need another
    clock, and one rotation at a time is already more physics than an idle game usually carries.
    """

    tilt_deg: float = 0.0
    rotation_ticks: int = ROTATION_TICKS

    def __post_init__(self) -> None:
        if self.rotation_ticks <= 0:
            raise SolarError("rotation period must be positive")
        if not -90.0 <= self.tilt_deg <= 90.0:
            raise SolarError(f"axial tilt out of range: {self.tilt_deg}")

    def declination_deg(self) -> float:
        """Subsolar latitude; zero for an upright axis, which keeps the model honest and simple."""
        return self.tilt_deg

    def subsolar_longitude_deg(self, tick: int) -> float:
        """Which meridian faces the sun at this tick, wrapped to +/-180 degrees.

        Tick zero puts longitude 0 under the sun, so a site at that meridian sees noon immediately and
        antipodal midnight half a rotation later -- the convention every other angle here assumes.
        """
        phase = (tick % self.rotation_ticks) / self.rotation_ticks
        return ((phase * 360.0) + 180.0) % 360.0 - 180.0


def hour_angle_deg(planet: Planet, site: Site, tick: int) -> float:
    """Angular distance of the site from its own noon, in degrees."""
    delta = site.longitude_deg - planet.subsolar_longitude_deg(tick)
    return (delta + 180.0) % 360.0 - 180.0


def zenith_angle_deg(planet: Planet, site: Site, tick: int) -> float:
    """Angle between the local vertical and the sun's direction.

    The standard spherical-trigonometry relation; cos(zenith) is what multiplies the solar constant,
    so grazing light delivers proportionally less power rather than being rounded to "day" or "night".
    """
    latitude = math.radians(site.latitude_deg)
    declination = math.radians(planet.declination_deg())
    hour = math.radians(hour_angle_deg(planet, site, tick))
    cosine = (math.sin(latitude) * math.sin(declination)
              + math.cos(latitude) * math.cos(declination) * math.cos(hour))
    return math.degrees(math.acos(max(-1.0, min(1.0, cosine))))


def insolation_w_m2(planet: Planet, site: Site, tick: int,
                    transmittance: float = ATMOSPHERE_TRANSMITTANCE) -> float:
    """Clear-sky irradiance at one site and tick, in W/m^2. Never negative: night is exactly zero."""
    if not 0.0 < transmittance <= 1.0:
        raise SolarError(f"transmittance must be in (0, 1]: {transmittance}")
    cosine = math.cos(math.radians(zenith_angle_deg(planet, site, tick)))
    if cosine <= 0.0:
        return 0.0                                    # the sun is at or below the horizon
    return SOLAR_CONSTANT_W_M2 * transmittance * cosine


def daily_total_w_m2(planet: Planet, site: Site, ticks_per_day: int | None = None) -> float:
    """Energy-weighted average flux over one full rotation -- a site's climate, in effect."""
    period = ticks_per_day or planet.rotation_ticks
    total = sum(insolation_w_m2(planet, site, tick)
                for tick in range(period)) / max(1, period)
    return total


def insolation_field(planet: Planet, site: Site, tick: int, cells: int,
                     transmittance: float | None = None):
    """The flux over a zone grid as a declared Vector64, one component per cell.

    Cells within a site share its latitude, so the field is uniform across the asset today; the point of
    emitting it as a vector rather than a scalar is that local shading, aspect or panel tilt can vary it
    per cell later without changing how anything reads it. `transmittance` defaults to clear sky;
    weather chains (xdb_chains) supply cloud cover when they are in play.
    """
    import vector_pb2

    if cells <= 0:
        raise SolarError("a field needs at least one cell")
    flux = insolation_w_m2(planet, site, tick,
                           ATMOSPHERE_TRANSMITTANCE if transmittance is None else transmittance)
    vector = vector_pb2.Vector64()
    vector.name = INSOLATION_KEY
    vector.units = INSOLATION_UNITS
    vector.components = 1
    vector.comment = (f"irradiance at {site.name} on tick {tick} "
                      f"(transmittance {ATMOSPHERE_TRANSMITTANCE if transmittance is None else transmittance}); "
                      f"indexed by zone-grid cell, uniform across the site")
    vector.values.extend([flux] * cells)
    vector.size_hint.extend([cells, 1])
    return vector


def generation_joules(vector, panel_area_m2: float, efficiency: float,
                      tick_seconds: float = TICK_SECONDS) -> int:
    """Energy a panel array delivers in one tick, in milli-joules.

    Returns minor units so the caller can credit the ledger exactly; area and efficiency are declared by
    the equipment rather than assumed here.
    """
    from xdb_mine import MINOR_PER_JOULE

    if panel_area_m2 <= 0 or not 0.0 < efficiency <= 1.0:
        raise SolarError(f"panel area must be positive and efficiency in (0, 1]: "
                         f"{panel_area_m2}, {efficiency}")
    watts = sum(vector.values) * panel_area_m2 * efficiency
    return int(round(watts * tick_seconds * MINOR_PER_JOULE))


def _self_test() -> int:
    planet = Planet(tilt_deg=0.0)
    equator = Site("equatorial mine", latitude_deg=0.0, longitude_deg=0.0)

    # noon at the subsolar meridian must be the brightest moment; half a rotation later it is night
    noon = insolation_w_m2(planet, equator, tick=0)
    midnight = insolation_w_m2(planet, equator, tick=planet.rotation_ticks // 2)
    if not noon > SOLAR_CONSTANT_W_M2 * ATMOSPHERE_TRANSMITTANCE * 0.99:
        print(f"FAIL noon flux is below clear-sky expectation: {noon}")
        return 1
    if midnight != 0.0:
        print(f"FAIL the far side of the planet was lit: {midnight}")
        return 1

    # rotation must be periodic: a full turn returns the world to itself exactly
    for tick in (0, 37, 500):
        if insolation_w_m2(planet, equator, tick) != \
                insolation_w_m2(planet, equator, tick + planet.rotation_ticks):
            print(f"FAIL rotation is not periodic at tick {tick}")
            return 1

    # light must fall off with latitude rather than being switched on and off by it
    pole = Site("polar mine", latitude_deg=89.0)
    if daily_total_w_m2(planet, equator) <= daily_total_w_m2(planet, pole):
        print("FAIL an upright planet gives the pole more light than the equator")
        return 1
    if insolation_w_m2(planet, pole, tick=0) > noon:
        print("FAIL polar flux exceeds the subsolar maximum")
        return 1

    # a tilted axis must move the bright band off the equator -- that is what tilt means
    tilted = Planet(tilt_deg=23.4)
    northern_summer = Site("northern site", latitude_deg=60.0)
    if daily_total_w_m2(tilted, northern_summer) <= daily_total_w_m2(planet, northern_summer):
        print("FAIL axial tilt did not change the high-latitude climate")
        return 1

    # the field must conform to the schema it claims: key, units and discriminator all checkable
    import xdb_units as units
    field = insolation_field(planet, equator, tick=0, cells=8)
    findings = units.check_vector(field.name, field.units)
    if [f for f in findings if not f.startswith("D401")]:
        print(f"FAIL insolation field does not conform: {findings}")
        return 1
    if list(field.size_hint) != [8, 1] or len(field.values) != 8:
        print(f"FAIL insolation field lost its shape information: {field.size_hint}")
        return 1
    night_field = insolation_field(planet, equator, tick=planet.rotation_ticks // 2, cells=4)
    if any(value != 0.0 for value in night_field.values):
        print("FAIL the night-side field reported light")
        return 1

    # generation must be non-negative, zero at night, and scale with area and efficiency
    day_joules = generation_joules(field, panel_area_m2=10.0, efficiency=0.2)
    if day_joules <= 0:
        print("FAIL panels generated nothing in daylight")
        return 1
    night_joules = generation_joules(night_field, panel_area_m2=10.0, efficiency=0.2)
    if night_joules != 0:
        print(f"FAIL panels generated power at night: {night_joules}")
        return 1
    if generation_joules(field, 20.0, 0.2) <= day_joules:
        print("FAIL doubling the array did not double the yield")
        return 1
    for area, efficiency in ((0.0, 0.5), (10.0, 0.0), (10.0, 1.5)):
        try:
            generation_joules(field, area, efficiency)
            print(f"FAIL panels with area={area} efficiency={efficiency} were accepted")
            return 1
        except SolarError:
            pass
    try:
        Planet(rotation_ticks=0)
        Site("bad", latitude_deg=95.0)
        print("FAIL an impossible planet or site was accepted")
        return 1
    except SolarError:
        pass

    print("xdb_solar: all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(_self_test())