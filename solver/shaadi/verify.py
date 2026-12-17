"""Independent checker: never trust the solver.

Given an instance and a plan, it lists every hard-rule violation, recomputes the objective vector from scratch and
reports single moves or swaps that would improve warmth fairness. It uses only the domain definitions in rules.py
and warmth.py, never the solver's or preprocessing's code.

Objective vector (compared lexicographically, larger is better):
  (warm_tier1, warm_tier2, warm_tier3, social, -lonely, -comfort, -tidiness)
"""
from __future__ import annotations

from collections import Counter, defaultdict
from itertools import combinations

from pydantic import BaseModel, Field

from .model import Guest, Instance, Plan
from .rules import half_seats, is_critical, is_elder, nearest, tier, isqrt_dist
from .warmth import zone_warmth

OBJECTIVE_TERMS = ("warm_tier1", "warm_tier2", "warm_tier3", "social", "neg_lonely", "neg_comfort", "neg_tidiness")


class Violation(BaseModel):
    code: str
    message: str
    guests: list[str] = Field(default_factory=list)
    zones: list[str] = Field(default_factory=list)


class Improvement(BaseModel):
    kind: str                                 # "move" or "swap"
    guests: list[str]
    from_zones: list[str]
    to_zones: list[str]
    gain: tuple[int, int, int]                # change in (warm_tier1, warm_tier2, warm_tier3)


class VerifyReport(BaseModel):
    violations: list[Violation] = Field(default_factory=list)
    objective: dict[str, int] = Field(default_factory=dict)
    improvements: list[Improvement] = Field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.violations

    @property
    def vector(self) -> tuple[int, ...]:
        return tuple(self.objective[k] for k in OBJECTIVE_TERMS)


def _seated(inst: Instance) -> dict[str, Guest]:
    out: dict[str, Guest] = {}
    for g in inst.guests:
        if g.seated and g.id not in out:
            out[g.id] = g
    return out


def objective(inst: Instance, plan: Plan) -> dict[str, int]:
    """Objective terms for a plan. Guests without a valid zone simply earn nothing."""
    s = inst.settings
    guests = _seated(inst)
    zones = {z.id: z for z in inst.venue.zones}
    warmth = zone_warmth(inst.venue)
    at = {gid: zid for gid, zid in plan.assignment.items() if gid in guests and zid in zones}

    warm = [0, 0, 0]
    for gid, zid in at.items():
        if warmth[zid] >= s.warm_threshold:
            warm[tier(guests[gid], s) - 1] += 1

    # Social: directed preferences + household pairs together.
    social = 0
    ties: dict[str, set[str]] = defaultdict(set)          # positive ties, both directions
    for r in inst.relations:
        if r.a not in guests or r.b not in guests or r.a == r.b:
            continue
        if r.kind == "must_together" or (r.kind == "prefer" and r.weight > 0):
            ties[r.a].add(r.b)
            ties[r.b].add(r.a)
        if r.kind == "prefer" and r.a in at and r.b in at and at[r.a] == at[r.b]:
            social += r.weight
    by_household: dict[str, list[str]] = defaultdict(list)
    for gid, g in guests.items():
        if g.household:
            by_household[g.household].append(gid)
    for members in by_household.values():
        for a, b in combinations(members, 2):
            ties[a].add(b)
            ties[b].add(a)
        per_zone = Counter(at[m] for m in members if m in at)
        social += s.household_weight * sum(k * (k - 1) // 2 for k in per_zone.values())

    # Lonely: a guest with no positive tie to anyone in their zone (infants don't count).
    occupants: dict[str, set[str]] = defaultdict(set)
    for gid, zid in at.items():
        occupants[zid].add(gid)
    lonely = sum(1 for gid, zid in at.items()
                 if not guests[gid].has("infant") and not (ties[gid] & occupants[zid]))

    # Comfort penalties.
    lms = inst.venue.landmarks
    comfort = 0
    for gid, zid in at.items():
        g, z = guests[gid], zones[zid]
        if g.has("vip"):
            d = nearest(z, lms, "stage")
            if d is not None:
                comfort += d // s.stage_unit
        if is_elder(g, s):
            dj = [isqrt_dist(z, lm) for lm in lms if lm.kind == "dj"]
            if any(d < s.dj_noise_radius for d in dj):
                comfort += 3
            w = nearest(z, lms, "washroom")
            if w is not None and w > s.washroom_far:
                comfort += 1
        if g.diet in ("veg", "jain"):
            kinds = ["counter_jain"] if g.diet == "jain" else ["counter_veg", "counter_jain"]
            ds = [d for k in kinds if (d := nearest(z, lms, k)) is not None]
            if ds and min(ds) > s.counter_far:
                comfort += 1

    # Tidiness: occupied zones below the minimum fill.
    used: Counter[str] = Counter()
    for gid, zid in at.items():
        used[zid] += half_seats(guests[gid], s)
    tidy = sum(1 for zid in occupants
               if used[zid] * 100 < s.min_fill_pct * 2 * zones[zid].capacity)

    return dict(zip(OBJECTIVE_TERMS, (warm[0], warm[1], warm[2], social, -lonely, -comfort, -tidy)))


def violations(inst: Instance, plan: Plan) -> list[Violation]:
    s = inst.settings
    guests = _seated(inst)
    all_ids = {g.id for g in inst.guests}
    zones = {z.id: z for z in inst.venue.zones}
    warmth = zone_warmth(inst.venue)
    out: list[Violation] = []

    def v(code, msg, gs=(), zs=()):
        out.append(Violation(code=code, message=msg, guests=list(gs), zones=list(zs)))

    for gid, zid in sorted(plan.assignment.items()):
        if gid not in all_ids:
            v("UNKNOWN_GUEST", f"Plan seats {gid}, who is not on the guest list.", [gid])
        elif gid not in guests:
            v("DECLINED_SEATED", f"Plan seats {gid}, who declined.", [gid])
        if zid not in zones:
            v("UNKNOWN_ZONE", f"Plan uses zone {zid}, which does not exist.", [gid], [zid])
        elif zones[zid].status != "active":
            v("ZONE_UNAVAILABLE", f"Plan uses zone {zid}, which is unavailable.", [gid], [zid])
    at = {gid: zid for gid, zid in plan.assignment.items() if gid in guests and zid in zones}

    for gid in sorted(guests):
        if gid not in plan.assignment:
            v("UNASSIGNED", f"{guests[gid].name} has no seat.", [gid])

    used: Counter[str] = Counter()
    for gid, zid in at.items():
        used[zid] += half_seats(guests[gid], s)
    for zid in sorted(used):
        if used[zid] > 2 * zones[zid].capacity:
            v("OVER_CAPACITY", f"{zid} holds {used[zid] / 2:g} seats' worth of guests; capacity {zones[zid].capacity}.",
              zs=[zid])

    for r in inst.relations:
        if r.a not in at or r.b not in at or r.a == r.b:
            continue
        if r.kind == "must_together" and at[r.a] != at[r.b]:
            v("SPLIT_TOGETHER", f"{guests[r.a].name} and {guests[r.b].name} must sit together.", [r.a, r.b],
              [at[r.a], at[r.b]])
        if r.kind == "keep_apart" and at[r.a] == at[r.b]:
            v("KEEP_APART_SAME_ZONE", f"{guests[r.a].name} and {guests[r.b].name} must be kept apart.", [r.a, r.b],
              [at[r.a]])

    for gid, zid in sorted(at.items()):
        g = guests[gid]
        if g.has("wheelchair") and not zones[zid].accessible:
            v("INACCESSIBLE", f"{g.name} uses a wheelchair but {zid} is not accessible.", [gid], [zid])
        if g.pinned_zone and g.pinned_zone != zid:
            v("PIN_IGNORED", f"{g.name} is pinned to {g.pinned_zone} but sits at {zid}.", [gid], [zid])
        if is_critical(g, s) and warmth[zid] < s.warm_threshold:
            v("CRITICAL_COLD", f"{g.name} must be warm but {zid} has warmth {warmth[zid]}.", [gid], [zid])
    return out


def _cores(inst: Instance, guests: dict[str, Guest]) -> list[list[str]]:
    """Must-together groups, computed independently of preprocessing."""
    adj: dict[str, set[str]] = defaultdict(set)
    for r in inst.relations:
        if r.kind == "must_together" and r.a in guests and r.b in guests and r.a != r.b:
            adj[r.a].add(r.b)
            adj[r.b].add(r.a)
    seen: set[str] = set()
    groups = []
    for gid in sorted(guests):
        if gid in seen:
            continue
        stack, comp = [gid], []
        seen.add(gid)
        while stack:
            x = stack.pop()
            comp.append(x)
            for y in sorted(adj[x]):
                if y not in seen:
                    seen.add(y)
                    stack.append(y)
        groups.append(sorted(comp))
    return groups


def improvements(inst: Instance, plan: Plan, limit: int = 20) -> list[Improvement]:
    """Single moves or swaps of whole must-together groups that keep every hard rule and improve the warmth vector.
    Only meaningful for a plan without violations."""
    s = inst.settings
    guests = _seated(inst)
    zones = {z.id: z for z in inst.venue.zones if z.status == "active"}
    warmth = zone_warmth(inst.venue)
    at = plan.assignment
    warm = {zid: warmth[zid] >= s.warm_threshold for zid in zones}
    apart: dict[str, set[str]] = defaultdict(set)
    for r in inst.relations:
        if r.kind == "keep_apart" and r.a in guests and r.b in guests:
            apart[r.a].add(r.b)
            apart[r.b].add(r.a)

    groups = [g for g in _cores(inst, guests) if all(m in at for m in g)]
    occ: dict[str, set[str]] = defaultdict(set)
    used: Counter[str] = Counter()
    for gid, zid in at.items():
        if gid in guests:
            occ[zid].add(gid)
            used[zid] += half_seats(guests[gid], s)

    info = []
    for mem in groups:
        z = at[mem[0]]
        info.append({
            "mem": mem, "zone": z, "half": sum(half_seats(guests[m], s) for m in mem),
            "tiers": tuple(sum(1 for m in mem if tier(guests[m], s) == k) for k in (1, 2, 3)),
            "wheel": any(guests[m].has("wheelchair") for m in mem),
            "crit": any(is_critical(guests[m], s) for m in mem),
            "pinned": any(guests[m].pinned_zone for m in mem),
            "apart": set().union(*(apart[m] for m in mem)),
        })

    def fits(c, z, leaving=frozenset(), freed=0):
        zone = zones[z]
        if used[z] - freed + c["half"] > 2 * zone.capacity:
            return False
        if c["wheel"] and not zone.accessible:
            return False
        if c["crit"] and not warm[z]:
            return False
        return not (c["apart"] & (occ[z] - leaving))

    def gain(c, z_from, z_to):
        d = int(warm[z_to]) - int(warm[z_from])
        return tuple(n * d for n in c["tiers"])

    out: list[Improvement] = []
    for c in info:
        if c["pinned"] or c["zone"] not in zones:
            continue
        for z in sorted(zones):
            if z == c["zone"] or warm[z] == warm[c["zone"]]:
                continue
            g = gain(c, c["zone"], z)
            if g > (0, 0, 0) and fits(c, z):
                out.append(Improvement(kind="move", guests=c["mem"], from_zones=[c["zone"]], to_zones=[z], gain=g))
                if len(out) >= limit:
                    return out
    movable = [c for c in info if not c["pinned"] and c["zone"] in zones]
    for c, d in combinations(movable, 2):
        zc, zd = c["zone"], d["zone"]
        if zc == zd or warm[zc] == warm[zd]:
            continue
        gc, gd = gain(c, zc, zd), gain(d, zd, zc)
        total = tuple(a + b for a, b in zip(gc, gd))
        if total <= (0, 0, 0):
            continue
        if fits(c, zd, frozenset(d["mem"]), d["half"]) and fits(d, zc, frozenset(c["mem"]), c["half"]):
            out.append(Improvement(kind="swap", guests=c["mem"] + d["mem"], from_zones=[zc, zd], to_zones=[zd, zc],
                                   gain=total))
            if len(out) >= limit:
                return out
    return out


def verify(inst: Instance, plan: Plan, check_local: bool = True) -> VerifyReport:
    vs = violations(inst, plan)
    rep = VerifyReport(violations=vs, objective=objective(inst, plan))
    if check_local and not vs:
        rep.improvements = improvements(inst, plan)
    return rep
