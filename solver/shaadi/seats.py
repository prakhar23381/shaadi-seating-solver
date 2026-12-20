"""Seats within each table: a second, small exact solve after guests have their tables.

The table plan (who sits at which table) is fixed; this only picks each guest's chair, one table at a time, so it never
changes a plan or its hash. Same order as the table plan, need first:

1. Need: a wheelchair user takes the chair nearest the entrance (the chair is removed for the wheelchair), with an
   empty chair on one side when one is spare; people who must sit together sit side by side; a baby sits on a parent's
   lap (no chair of its own, unless settings give babies half-seats).
2. Friends: households and liked pairs side by side; disliked pairs not side by side.
3. Rest: elders on the side of the table that faces the stage; babies and pregnant guests on the side away from the
   DJ, dance floor and bar.

Each stage is solved to optimality, then fixed, then the next stage runs (lexicographic, like the table plan). The
model is built in a fixed order (guests by id) and solved with one worker and a fixed seed, so the same table always
gets the same chairs. (A last stage putting guests in id order wherever everything else tied took seconds per full
table to prove, 28 s for 300 guests, so it was dropped.)

Chairs are numbered as the frontend draws them (web/src/lib/venue.ts chairSpots): round tables from the top (north),
clockwise; rectangular tables along one long side, then the other, and an odd chair at the end.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from ortools.sat.python import cp_model
from pydantic import BaseModel, Field

from .model import Instance, Landmark, Plan, Zone
from .preprocess import Prepared, prepare
from .rules import NOISY, half_seats, tier

LEGACY_TABLE_R = 10.5         # decimetres: tables saved without a size are drawn at this radius
CHAIR_OUT = 3.2               # chair centre beyond the table edge
EXACT_UP_TO = 24              # chairs; longer rows (a mandap row of 60) are filled in order instead
STAGE_BUDGET = 2.0            # deterministic time per stage per table (tables are tiny; this is never reached)


class TableSeats(BaseModel):
    zone: str
    chairs: int                                        # chairs drawn round the table
    seat: dict[str, int] = Field(default_factory=dict)  # guest id -> chair number (1-based)
    lap: dict[str, str] = Field(default_factory=dict)   # baby id -> the guest whose lap it sits on
    why: dict[str, list[str]] = Field(default_factory=dict)
    exact: bool = True                                 # False: too many chairs, filled in order
    score: list[int] = Field(default_factory=list)     # need, friends, rest (lower is better)


class SeatPlan(BaseModel):
    tables: dict[str, TableSeats] = Field(default_factory=dict)

    def seat_of(self, gid: str) -> tuple[str, int | None] | None:
        """(zone, chair number) for a guest; chair None for a baby on a lap."""
        for t in self.tables.values():
            if gid in t.seat:
                return t.zone, t.seat[gid]
            if gid in t.lap:
                return t.zone, None
        return None


# --------------------------------------------------------------------------------------------------------- geometry
def chair_spots(z: Zone, n: int) -> list[tuple[float, float]]:
    """Chair centres in decimetres, in chair-number order. Must match web/src/lib/venue.ts chairSpots."""
    if not (z.w and z.h):
        r = (z.w / 2 if z.w else LEGACY_TABLE_R) + CHAIR_OUT
        return [(z.x + math.cos(i / n * 2 * math.pi - math.pi / 2) * r,
                 z.y + math.sin(i / n * 2 * math.pi - math.pi / 2) * r) for i in range(n)]
    w, h = (z.h, z.w) if z.rot == 90 else (z.w, z.h)
    along = w >= h
    long = w if along else h
    per = n // 2
    out = []
    for side in (-1, 1):
        for i in range(per):
            t = -long / 2 + long * (i + 0.5) / per
            off = side * ((h if along else w) / 2 + CHAIR_OUT)
            out.append((z.x + t, z.y + off) if along else (z.x + off, z.y + t))
    if n % 2:
        out.append((z.x + w / 2 + CHAIR_OUT, z.y) if along else (z.x, z.y + h / 2 + CHAIR_OUT))
    return out


def neighbours(z: Zone, n: int) -> list[tuple[int, int]]:
    """Pairs of chairs side by side (0-based). Round: a ring. Rectangular: along each side, and the end chair next to
    the last chair of each side. Chairs across a table are not side by side."""
    if n < 2:
        return []
    if not (z.w and z.h):
        return sorted({tuple(sorted((i, (i + 1) % n))) for i in range(n)})
    per = n // 2
    out = [(s * per + i, s * per + i + 1) for s in (0, 1) for i in range(per - 1)]
    if n % 2:
        out += [(per - 1, n - 1), (2 * per - 1, n - 1)]
    return out


def _d(p: tuple[float, float], lm: Landmark) -> int:
    """Distance from a chair to the nearest edge of a landmark, in centimetres (rounded, so tiny floating-point
    differences between machines cannot change a ranking)."""
    dx = max(abs(p[0] - lm.x) - lm.w / 2, 0)
    dy = max(abs(p[1] - lm.y) - lm.h / 2, 0)
    return round(math.hypot(dx, dy) * 10)


def _ranks(spots, lms: list[Landmark], far_is_good: bool) -> list[int] | None:
    """Each chair's rank by distance to the nearest of `lms` (0 = best). None if there are no such landmarks."""
    if not lms:
        return None
    d = [min(_d(p, lm) for lm in lms) for p in spots]
    order = sorted(range(len(spots)), key=lambda i: ((-d[i]) if far_is_good else d[i], i))
    rank = [0] * len(spots)
    for r, i in enumerate(order):
        rank[i] = r
    # equal distances share a rank
    for i in range(len(spots)):
        rank[i] = min(rank[j] for j in range(len(spots)) if d[j] == d[i])
    return rank


def _turn(z: Zone, spots, lms: list[Landmark]) -> list[int] | None:
    """How far each chair's guest must turn to look at the nearest of `lms`, from 0 (it is straight ahead, across
    the table) to 4 (it is right behind them). None if there are no such landmarks."""
    if not lms:
        return None

    def near(lm: Landmark):            # the landmark's nearest point to the table
        return (min(max(z.x, lm.x - lm.w / 2), lm.x + lm.w / 2), min(max(z.y, lm.y - lm.h / 2), lm.y + lm.h / 2))
    tx, ty = min((near(lm) for lm in lms), key=lambda p: (math.hypot(p[0] - z.x, p[1] - z.y), p))
    lx, ly = tx - z.x, ty - z.y
    ll = math.hypot(lx, ly)
    out = []
    for px, py in spots:
        cx, cy = px - z.x, py - z.y
        cc = math.hypot(cx, cy)
        cos = (cx * lx + cy * ly) / (cc * ll) if cc and ll else 0.0
        out.append(round(2 * (1 + round(cos, 6))))
    return out


# ------------------------------------------------------------------------------------------------------------ model
@dataclass
class _Table:
    zone: Zone
    sitting: list[str]                     # guests who get a chair, sorted
    babies: list[str]
    n: int                                 # chairs
    spots: list[tuple[float, float]]
    adj: list[tuple[int, int]]
    lap: dict[str, str] = field(default_factory=dict)


def _laps(babies: list[str], sitting: list[str], prep: Prepared) -> dict[str, str]:
    """Each baby's lap: a must-sit-together partner first, then someone in the same household, then anyone at the
    table in the same must-sit-together group; the oldest such adult wins, ties by id."""
    g = prep.guests
    out = {}
    for b in babies:
        partners = {r.b if r.a == b else r.a for r in prep.relations
                    if r.kind == "must_together" and b in (r.a, r.b)}
        core = prep.core_of.get(b)

        def rank(a: str):
            age = g[a].age if g[a].age is not None else 30
            return (0 if a in partners else 1 if g[b].household and g[a].household == g[b].household
                    else 2 if prep.core_of.get(a) == core else 3, -age, a)
        if sitting:
            out[b] = min(sitting, key=rank)
    return out


def _pairs(t: _Table, prep: Prepared) -> tuple[list[tuple[str, str]], dict[tuple[str, str], int]]:
    """Pairs that must sit side by side, and the weight of having each other pair side by side (+ good, - bad)."""
    at = set(t.sitting)
    lap_of = t.lap

    def chair(x: str) -> str | None:
        return x if x in at else lap_of.get(x)
    must: set[tuple[str, str]] = set()
    want: dict[tuple[str, str], int] = {}
    hw = prep.instance.settings.household_weight
    for r in prep.relations:
        a, b = chair(r.a), chair(r.b)
        if not a or not b or a == b:
            continue
        k = tuple(sorted((a, b)))
        if r.kind == "must_together":
            must.add(k)
        elif r.kind == "prefer":
            want[k] = want.get(k, 0) + r.weight
    by_house: dict[str, list[str]] = {}
    for x in t.sitting:
        h = prep.guests[x].household
        if h:
            by_house.setdefault(h, []).append(x)
    for mem in by_house.values():
        for i, a in enumerate(mem):
            for b in mem[i + 1:]:
                k = tuple(sorted((a, b)))
                if k not in must:
                    want[k] = want.get(k, 0) + hw
    return sorted(must), {k: v for k, v in sorted(want.items()) if v and k not in must}


def _costs(t: _Table, prep: Prepared, lms: list[Landmark]) -> tuple[dict, dict, dict, dict]:
    """Per guest, per chair: the need cost (wheelchair far from the entrance) and the rest cost (elders' view of
    the stage, quiet for babies and pregnant guests)."""
    s = prep.instance.settings
    access = _ranks(t.spots, [l for l in lms if l.kind == "entrance"], far_is_good=False)
    view = _turn(t.zone, t.spots, [l for l in lms if l.kind == "stage"])
    quiet = _turn(t.zone, t.spots, [l for l in lms if l.kind in {k for k, _ in NOISY}])
    # the same measure: a chair whose back is to the speakers is on the noisy side of the table
    holding = {p for p in t.lap.values()}
    need, rest, view_c, quiet_c = {}, {}, {}, {}
    for x in t.sitting:
        g = prep.guests[x]
        need[x] = [access[i] if (g.has("wheelchair") and access) else 0 for i in range(t.n)]
        r = [0] * t.n
        old = tier(g, s) <= 2 and not g.has("infant") and not g.has("pregnant")
        if view and (old or g.has("vip")):
            r = [a + b for a, b in zip(r, view)]
            view_c[x] = view
        if quiet and (g.has("pregnant") or g.has("infant") or x in holding):
            r = [a + b for a, b in zip(r, quiet)]
            quiet_c[x] = quiet
        rest[x] = r
    return need, rest, view_c, quiet_c


def _solve_table(t: _Table, prep: Prepared, lms: list[Landmark]) -> TableSeats:
    m = cp_model.CpModel()
    G, n = t.sitting, t.n
    x = {(g, i): m.new_bool_var(f"x_{g}_{i}") for g in G for i in range(n)}
    for g in G:
        m.add_exactly_one(x[g, i] for i in range(n))
    for i in range(n):
        m.add_at_most_one(x[g, i] for g in G)
    nb: dict[int, list[int]] = {i: [] for i in range(n)}
    for a, b in t.adj:
        nb[a].append(b)
        nb[b].append(a)

    def side_by_side(a: str, b: str, exact: bool):
        """A bool that is 1 if a and b sit side by side. With exact=False it is only bounded from above (enough
        when the objective wants it to be 1)."""
        v = m.new_bool_var(f"adj_{a}_{b}")
        terms = []
        for i in range(n):
            if not nb[i]:
                continue
            y = m.new_bool_var("")
            m.add_implication(y, x[a, i])
            m.add_bool_or([x[b, j] for j in nb[i]]).only_enforce_if(y)
            terms.append(y)
            if exact:
                for j in nb[i]:
                    m.add_bool_or([x[a, i].Not(), x[b, j].Not(), v])
        if terms:
            m.add(v <= sum(terms))
        else:
            m.add(v == 0)
        return v

    must, want = _pairs(t, prep)
    need_c, rest_c, view_c, quiet_c = _costs(t, prep, lms)
    apart_terms = [m.new_bool_var("") for _ in must]
    for (a, b), miss in zip(must, apart_terms):
        m.add(side_by_side(a, b, exact=False) + miss >= 1)
    wheel = [g for g in G if prep.guests[g].has("wheelchair")]
    cramped = []
    if wheel and len(G) < n:                       # room to leave a chair empty beside a wheelchair user
        occ = [sum(x[o, j] for o in G) for j in range(n)]
        for g in wheel:
            c = m.new_bool_var(f"cramped_{g}")
            for i in range(n):                  # cramped if every chair beside them is taken
                if nb[i]:
                    m.add(c >= x[g, i] + sum(occ[j] for j in nb[i]) - len(nb[i]))
            cramped.append(c)
    # need: wheelchair at the entrance side (each rank is worth more than everything below it), together, room
    big = 1 + sum(max(c) for c in need_c.values())
    need = (sum(need_c[g][i] * x[g, i] for g in G for i in range(n) if need_c[g][i])
            + big * (len(G) + 1) * sum(apart_terms) + big * sum(cramped))
    friends = []
    for (a, b), w in want.items():
        friends.append(-w * side_by_side(a, b, exact=w < 0))
    friends = sum(friends)
    rest = sum(rest_c[g][i] * x[g, i] for g in G for i in range(n) if rest_c[g][i])

    sv = cp_model.CpSolver()
    sv.parameters.num_workers = 1
    sv.parameters.random_seed = 1
    sv.parameters.max_deterministic_time = STAGE_BUDGET
    score = []
    for obj in (need, friends, rest):
        obj = cp_model.LinearExpr.Sum([]) + obj if isinstance(obj, int) else obj
        m.minimize(obj)
        st = sv.solve(m)
        if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            raise RuntimeError(f"seats at {t.zone.id}: {sv.status_name(st)}")
        val = round(sv.objective_value)
        if st == cp_model.OPTIMAL:
            m.add(obj == val)
        else:
            m.add(obj <= val)
        score.append(val)
    seat = {g: next(i for i in range(n) if sv.value(x[g, i])) + 1 for g in G}
    return _result(t, prep, seat, must, want, need_c, view_c, quiet_c, score, exact=True)


def _fill_in_order(t: _Table, prep: Prepared, lms: list[Landmark]) -> TableSeats:
    """Long rows: wheelchair users at the entrance end, then everyone else by group so families stay together."""
    need_c, rest_c, view_c, quiet_c = _costs(t, prep, lms)
    must, want = _pairs(t, prep)
    free = list(range(t.n))
    seat = {}
    for g in sorted(t.sitting, key=lambda g: (not prep.guests[g].has("wheelchair"),
                                               prep.core_of.get(g, g), prep.guests[g].household or "", g)):
        i = min(free, key=lambda i: (need_c[g][i], i)) if prep.guests[g].has("wheelchair") else free[0]
        free.remove(i)
        seat[g] = i + 1
    return _result(t, prep, seat, must, want, need_c, view_c, quiet_c, [], exact=False)


def _result(t, prep, seat, must, want, need_c, view_c, quiet_c, score, exact) -> TableSeats:
    names = prep.guests
    at = {v - 1: g for g, v in seat.items()}
    nb: dict[int, set[int]] = {i: set() for i in range(t.n)}
    for a, b in t.adj:
        nb[a].add(b)
        nb[b].add(a)
    beside = {g: {at[j] for j in nb[seat[g] - 1] if j in at} for g in seat}
    why: dict[str, list[str]] = {}
    for g in seat:
        w = []
        if names[g].has("wheelchair"):
            w.append("wheelchair space nearest the entrance" if need_c[g][seat[g] - 1] == 0
                     else "wheelchair space as near the entrance as the table allows")
        for a, b in must:
            o = b if a == g else a if b == g else None
            if o:
                w.append(f"beside {names[o].name} (must sit together)" if o in beside[g]
                         else f"could not sit right beside {names[o].name}")
        for (a, b), v in want.items():
            o = b if a == g else a if b == g else None
            if o and v > 0 and o in beside[g]:
                w.append(f"beside {names[o].name}")
            if o and v < 0 and o not in beside[g]:
                w.append(f"not beside {names[o].name}")
        i = seat[g] - 1
        if view_c.get(g) and view_c[g][i] <= 1:
            w.append("faces the stage")
        if quiet_c.get(g) and quiet_c[g][i] <= 1:
            w.append("on the side away from the music")
        why[g] = w
    for b, p in t.lap.items():
        why[b] = [f"on {names[p].name}'s lap"]
    return TableSeats(zone=t.zone.id, chairs=t.n, seat=dict(sorted(seat.items())), lap=dict(sorted(t.lap.items())),
                      why=dict(sorted(why.items())), exact=exact, score=score)


def table_of(inst_or_prep, assignment: dict[str, str], zone_id: str) -> _Table | None:
    prep = inst_or_prep if isinstance(inst_or_prep, Prepared) else prepare(inst_or_prep)
    z = next((z for z in prep.instance.venue.zones if z.id == zone_id), None)
    if z is None:
        return None
    s = prep.instance.settings
    here = sorted(g for g, zz in assignment.items() if zz == zone_id and g in prep.guests)
    sitting = [g for g in here if half_seats(prep.guests[g], s) > 0 or not prep.guests[g].has("infant")]
    babies = [g for g in here if g not in sitting]
    n = max(z.capacity, len(sitting))
    t = _Table(zone=z, sitting=sitting, babies=babies, n=n, spots=chair_spots(z, n), adj=neighbours(z, n))
    t.lap = _laps(babies, sitting, prep)
    return t


def seat_table(prep: Prepared, assignment: dict[str, str], zone_id: str) -> TableSeats | None:
    t = table_of(prep, assignment, zone_id)
    if t is None:
        return None
    lms = prep.instance.venue.landmarks
    if not t.sitting:
        return TableSeats(zone=zone_id, chairs=t.n, lap=t.lap)
    return _solve_table(t, prep, lms) if t.n <= EXACT_UP_TO else _fill_in_order(t, prep, lms)


def seat_plan(inst: Instance, plan: Plan | dict[str, str]) -> SeatPlan:
    """Chairs for every guest in a table plan. A pure function of the instance and the plan."""
    assignment = plan.assignment if isinstance(plan, Plan) else plan
    prep = prepare(inst)
    zones = sorted(set(assignment.values()))
    out = SeatPlan()
    for z in zones:
        ts = seat_table(prep, assignment, z)
        if ts is not None:
            out.tables[z] = ts
    return out
