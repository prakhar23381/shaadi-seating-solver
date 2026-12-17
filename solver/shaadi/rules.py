"""The domain rules every part of the system agrees on: seats per guest, need tiers, distances.

The solver model and the verifier both build on these definitions (they are the specification); the verifier does not
share any of the solver's modelling code.
"""
from __future__ import annotations

from .model import Guest, Landmark, Settings, Zone


def half_seats(g: Guest, s: Settings) -> int:
    if g.has("infant"):
        return s.half_seats_infant
    if g.has("wheelchair"):
        return s.half_seats_wheelchair
    return s.half_seats_adult


def tier(g: Guest, s: Settings) -> int:
    """Need tier for warmth: 1 = most vulnerable."""
    age = g.age if g.age is not None else 30
    if g.has("infant") or g.has("pregnant") or g.has("health_sensitive") or age >= s.tier1_age:
        return 1
    if g.has("walker") or g.has("wheelchair") or age >= s.tier2_age:
        return 2
    return 3


def is_critical(g: Guest, s: Settings) -> bool:
    return s.critical_hard and tier(g, s) == 1


def is_elder(g: Guest, s: Settings) -> bool:
    return tier(g, s) <= 2 and not g.has("infant") and not g.has("pregnant")


def dist2(ax: int, ay: int, bx: int, by: int) -> int:
    return (ax - bx) ** 2 + (ay - by) ** 2


def isqrt_dist(z: Zone, lm: Landmark) -> int:
    """Integer distance (floor), exact on every machine."""
    from math import isqrt
    return isqrt(dist2(z.x, z.y, lm.x, lm.y))


def nearest(z: Zone, landmarks: list[Landmark], kind: str) -> int | None:
    ds = [isqrt_dist(z, lm) for lm in landmarks if lm.kind == kind]
    return min(ds) if ds else None
