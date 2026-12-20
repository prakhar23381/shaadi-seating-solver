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


def tier_reason(g: Guest, s: Settings) -> str:
    """Why a guest is in their tier, in words (same rules as `tier`)."""
    age = g.age if g.age is not None else 30
    why1 = [f for f in ("infant", "pregnant", "health_sensitive") if g.has(f)] + \
        ([f"aged {age}"] if age >= s.tier1_age else [])
    if why1:
        return ", ".join(w.replace("_", "-") for w in why1)
    why2 = [f for f in ("walker", "wheelchair") if g.has(f)] + ([f"aged {age}"] if age >= s.tier2_age else [])
    return ", ".join(why2)


def is_critical(g: Guest, s: Settings) -> bool:
    return s.critical_hard and tier(g, s) == 1


def is_elder(g: Guest, s: Settings) -> bool:
    return tier(g, s) <= 2 and not g.has("infant") and not g.has("pregnant")


def dist2(ax: int, ay: int, bx: int, by: int) -> int:
    return (ax - bx) ** 2 + (ay - by) ** 2


def isqrt_dist(z: Zone, lm: Landmark) -> int:
    """Integer distance (floor) from a zone's centre to the nearest edge of a landmark, exact on every machine.
    Worked in half-decimetres so a rectangle's edges are whole numbers; a point landmark gives the plain distance."""
    from math import isqrt
    dx = max(abs(2 * (z.x - lm.x)) - lm.w, 0)
    dy = max(abs(2 * (z.y - lm.y)) - lm.h, 0)
    return isqrt(dx * dx + dy * dy) // 2


def nearest(z: Zone, landmarks: list[Landmark], kind: str) -> int | None:
    ds = [isqrt_dist(z, lm) for lm in landmarks if lm.kind == kind]
    return min(ds) if ds else None


NOISY = (("dj", "the DJ speakers"), ("dance_floor", "the dance floor"), ("bar", "the bar"))


def _past(d: int, free: int, unit: int) -> int:
    """Points for a distance: one per started `unit` beyond `free` (0 within it)."""
    return -(-(d - free) // unit) if d > free else 0


def comfort_breakdown(g: Guest, z: Zone, landmarks: list[Landmark], s: Settings) -> list[tuple[str, int]]:
    """Itemised comfort cost of seating one guest in one zone: (reason, points). Lower is better.
    Distances score by how far past a free distance they are (one point per started s.stage_unit), so a nearer
    seat is always at least as good: there is no 'close enough' after which distance stops mattering."""
    out: list[tuple[str, int]] = []
    if g.has("vip"):
        d = nearest(z, landmarks, "stage")
        if d is not None and d // s.stage_unit:
            out.append((f"VIP {d / 10:.0f} m from the stage", d // s.stage_unit))
    if is_elder(g, s):
        for kind, what in NOISY:
            if any(isqrt_dist(z, lm) < s.dj_noise_radius for lm in landmarks if lm.kind == kind):
                out.append((f"elder close to {what}", 3))
        w = nearest(z, landmarks, "washroom")
        if w is not None and (p := _past(w, s.washroom_far, s.stage_unit)):
            out.append((f"elder {w / 10:.0f} m from a washroom", p))
    if g.diet in ("veg", "jain"):
        kinds = ["counter_jain"] if g.diet == "jain" else ["counter_veg", "counter_jain"]
        ds = [d for k in kinds if (d := nearest(z, landmarks, k)) is not None]
        if ds and (p := _past(min(ds), s.counter_far, s.stage_unit)):
            out.append((f"{g.diet} guest {min(ds) / 10:.0f} m from their food counter", p))
    return out


def comfort_penalty(g: Guest, z: Zone, landmarks: list[Landmark], s: Settings) -> int:
    """Comfort cost of seating one guest in one zone (lower is better)."""
    return sum(p for _, p in comfort_breakdown(g, z, landmarks, s))


def spare_cost(z: Zone, landmarks: list[Landmark], s: Settings) -> int:
    """Cost of using a table at all, growing with its distance from the stage (0 with no stage): the last tie-break,
    so the tables left empty are the ones at the back, never the ones in front of the couple."""
    d = nearest(z, landmarks, "stage")
    return 0 if d is None else 1 + d // s.stage_unit


def min_fill_half_seats(z: Zone, s: Settings) -> int:
    """An occupied zone using fewer half-seats than this counts against tidiness."""
    return -(-s.min_fill_pct * 2 * z.capacity // 100)
