"""Zone warmth from heaters and wind, in integer arithmetic (0 = cold .. 3 = warm as indoors).

warmth = 3 if indoor, else clamp(sum(heater power x falloff(distance)) - wind exposure, 0, 3)
"""
from __future__ import annotations

from .model import Heater, Venue, Zone

# (max squared distance in dm^2, heat per unit of heater power). Patio heaters warm about 2 m well, 6 m a little.
FALLOFF: tuple[tuple[int, int], ...] = ((20 ** 2, 3), (40 ** 2, 2), (60 ** 2, 1))
MAX_WARMTH = 3


def heater_heat(z: Zone, h: Heater) -> int:
    if h.status != "on":
        return 0
    d2 = (z.x - h.x) ** 2 + (z.y - h.y) ** 2
    for limit, heat in FALLOFF:
        if d2 <= limit:
            return h.power * heat
    return 0


def _upwind(z: Zone, direction: str) -> int:
    """Larger = further upwind (more exposed). y grows south, x grows east."""
    return {"N": -z.y, "S": z.y, "E": z.x, "W": -z.x}[direction]


def wind_exposure(venue: Venue) -> dict[str, int]:
    """Zones in the upwind third get the full wind strength, the middle third half, the rest none."""
    strength = venue.wind.strength
    out = {z.id: 0 for z in venue.zones}
    if strength == 0 or not venue.zones:
        return out
    us = {z.id: _upwind(z, venue.wind.direction) for z in venue.zones}
    lo, hi = min(us.values()), max(us.values())
    span = hi - lo + 1
    for z in venue.zones:
        if z.indoor or z.sheltered:
            continue
        band = (us[z.id] - lo) * 3 // span          # 0, 1, 2 (2 = most upwind)
        out[z.id] = strength if band == 2 else (strength // 2 if band == 1 else 0)
    return out


def zone_warmth(venue: Venue) -> dict[str, int]:
    exposure = wind_exposure(venue)
    out: dict[str, int] = {}
    for z in venue.zones:
        if z.indoor:
            out[z.id] = MAX_WARMTH
            continue
        heat = sum(heater_heat(z, h) for h in venue.heaters)
        out[z.id] = max(0, min(MAX_WARMTH, heat - exposure[z.id]))
    return out


def failed_heater_impact(venue: Venue) -> dict[str, list[tuple[str, int, int]]]:
    """For each failed heater: the zones that are colder because of it, as (zone, warmth if on, warmth now)."""
    now = zone_warmth(venue)
    impact: dict[str, list[tuple[str, int, int]]] = {}
    for h in venue.heaters:
        if h.status != "failed":
            continue
        fixed = venue.model_copy(update={"heaters": [x.model_copy(update={"status": "on"}) if x.id == h.id else x
                                                     for x in venue.heaters]})
        before = zone_warmth(fixed)
        impact[h.id] = [(zid, before[zid], now[zid]) for zid in sorted(now) if before[zid] > now[zid]]
    return impact
