"""Venue layout: where the tables and heaters go, before anyone is seated.

The room, the stage, counters, washrooms, entrances and blocked spots come from the planner; so do the table types they
can rent. The layout is chosen in two exact steps, both CP-SAT with a fixed seed and one worker (deterministic):

1. Tables. Every family of table patterns (grid or staggered rows, several spacings, aisle or table on the centre
   line) gives a set of candidate spots in stage coordinates. A spot is legal for a table type if the table and its
   chairs fit inside the room, keep clear of the stage floor, counters, washrooms and blocked spots, and leave the
   walkway from each entrance to the stage open. The model then picks spots and types:
     hard: no two tables closer than an aisle; mirror symmetry about the stage's centre line; enough seats (with
           spare); enough step-free seats for wheelchair users; no table blocks another table's line to the couple
           (the middle of the stage front); table stock.
           Only tables within about a row and a half (geometry.SIGHT_REACH, 5 m) block a view: guests look over tables further on.
     then, in order: seats close to the couple (straight-line distance to the middle of the stage front, so tables
           gather in front of the stage rather than spreading to the side walls), weighed against blocked views of
           the stage (a blocked line to the couple counts double); fewest tables.
   The best family wins (ties: the earlier family in a fixed order).
2. Heaters (if the planner gives a number to place). Candidate spots on a 50 cm grid between the tables; each heater
   warms tables by the same rule the seating solver uses (warmth.py). Hard: enough warm seats for the most vulnerable
   guests and their must-sit-together blocks, with spare. Then, in order: warm seats for everyone over 65 or with a
   walking aid; as many warm seats as possible for everyone else, with the heaters allowed; the fewest heaters that
   do that; heaters in mirrored pairs; the most warmth landing on seats (so a heater stands among tables rather than
   heating the floor in front of the stage).

All lengths are decimetres; geometry is exact (geometry.py).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Literal

from ortools.sat.python import cp_model
from pydantic import BaseModel, Field

from .events import EventLog
from .geometry import (Circle, Frame, Rect, Shape, apart, block_radius, blocks_view, contains, inside,
                       local_table_shape, rect_at, seg_clear, stage_frame, stage_of, table_extent, table_shape)
from .model import Heater, Instance, LayoutSpec, TableType, Venue, Zone
from .preprocess import prepare
from .rules import isqrt_dist
from .warmth import MAX_WARMTH, heater_heat, wind_exposure

PATTERNS = ("staggered", "grid")
EXTRA_SPACING = (0, 4, 8, 14)          # decimetres added to the tightest pitch
SIGHT_SAMPLES = (0, -4, 4, -8, 8)      # points along the stage front, in tenths of its half-width (0 = the couple)
SIGHT_WEIGHT = (2, 1, 1, 1, 1)         # a blocked view of the couple counts double
HEATER_RADIUS = 3                      # a patio heater's base, decimetres
HEATER_GRID = 5
HEATER_CLEAR = 2                       # from a chair's back to a heater
HEATER_SPACING = 15                    # two heaters at least this far apart
VIEW_COST = 60                         # one blocked point of view = 60 seat-decimetres (8 guests 75 cm further back)
STAGE_BUDGET = 3.0                     # deterministic seconds per solve stage

Status = Literal["ok", "no_room", "no_warmth", "invalid"]


class Needs(BaseModel):
    seat_half: int              # half-seats to provide (with spare)
    guest_half: int             # half-seats the guests actually take
    biggest_block: int          # half-seats of the largest must-sit-together block
    wheel_half: int = 0
    wheel_block: int = 0
    crit_half: int = 0          # warm half-seats needed for the most vulnerable and their blocks (with spare)
    crit_block: int = 0
    crit_wheel_block: int = 0
    vuln_half: int = 0          # warm half-seats wanted for everyone in tiers 1 and 2 (with spare)


class LayoutResult(BaseModel):
    status: Status
    message: str
    venue: Venue | None = None
    family: str = ""
    symmetric: bool = True
    metrics: dict[str, int] = Field(default_factory=dict)
    needs: Needs | None = None


@dataclass
class Cand:
    u: int
    v: int
    x: int
    y: int
    types: list[int]
    accessible: bool
    indoor: bool
    mirror: int = -1


@dataclass(frozen=True)
class Family:
    pattern: str
    pu: int
    pv: int
    shift: int                   # 0: a table on the centre line in the first row; 1: an aisle there

    def label(self) -> str:
        cols = "columns centred on the stage" if self.shift == 0 else "columns offset by half a table"
        return f"{self.pattern} rows {self.pv / 10:g} m apart, tables {self.pu / 10:g} m apart, {cols}"


@dataclass
class Picked:
    family: Family
    index: int
    cands: list[Cand]
    chosen: list[tuple[int, int]]          # (candidate, type)
    score: tuple[int, int, int]
    symmetric: bool


@dataclass
class Site:
    """Everything fixed about the room."""

    venue: Venue
    spec: LayoutSpec
    frame: Frame
    room: Rect
    keepouts: list[tuple[Shape, int]] = field(default_factory=list)       # (shape, gap in h-units)
    walkways: list[tuple[int, int, int, int]] = field(default_factory=list)


def _m(dm: int) -> str:
    return f"{dm / 10:g} m"


def compute_needs(inst: Instance) -> Needs:
    spec = inst.layout
    assert spec is not None
    prep = prepare(inst.model_copy(update={"venue": inst.venue.model_copy(update={"zones": []})}))
    cores = prep.cores
    guest_half = sum(c.half_seats for c in cores)
    crit = [c for c in cores if c.critical]
    vuln = [c for c in cores if c.tier_counts[0] + c.tier_counts[1] > 0]
    wheel = [c for c in cores if c.wheelchair]

    def grow(n: int, pct: int) -> int:
        return -(-n * (100 + pct) // 100)
    return Needs(seat_half=grow(guest_half, spec.seat_slack_pct), guest_half=guest_half,
                 biggest_block=max((c.half_seats for c in cores), default=0),
                 wheel_half=sum(c.half_seats for c in wheel), wheel_block=max((c.half_seats for c in wheel), default=0),
                 crit_half=grow(sum(c.half_seats for c in crit), spec.warm_slack_pct),
                 crit_block=max((c.half_seats for c in crit), default=0),
                 crit_wheel_block=max((c.half_seats for c in crit if c.wheelchair), default=0),
                 vuln_half=grow(sum(c.half_seats for c in vuln), spec.warm_slack_pct))


def make_site(venue: Venue, spec: LayoutSpec) -> Site | str:
    if venue.width <= 0 or venue.depth <= 0:
        return "Give the room's width and depth first."
    frame = stage_frame(venue, spec.stage_facing)
    if frame is None:
        return "Place the stage first: the layout faces it."
    room = Rect(0, 0, 2 * venue.width, 2 * venue.depth)
    stage = stage_of(venue)
    assert stage is not None
    site = Site(venue=venue, spec=spec, frame=frame, room=room)
    for lm in venue.landmarks:
        gap = spec.stage_gap if lm is stage else spec.landmark_gap
        site.keepouts.append((rect_at(lm.x, lm.y, lm.w, lm.h), 2 * gap))
    for a in venue.areas:
        if a.kind == "blocked":
            site.keepouts.append((rect_at(a.x, a.y, a.w, a.h), spec.aisle))
    for lm in sorted(venue.landmarks, key=lambda l: (l.x, l.y)):
        if lm.kind == "entrance":
            site.walkways.append((2 * lm.x, 2 * lm.y, 2 * frame.ox, 2 * frame.oy))
    if not inside(rect_at(frame.ox, frame.oy, 0, 0), room, 0):
        return "The stage's front edge is outside the room."
    return site


def fits(site: Site, shape: Shape) -> bool:
    if not inside(shape, site.room, 2 * site.spec.wall_gap):
        return False
    if any(not apart(shape, k, gap) for k, gap in site.keepouts):
        return False
    return all(seg_clear(shape, w, site.spec.walkway) for w in site.walkways)


def zone_flags(site: Site, x: int, y: int) -> tuple[bool, bool]:
    """(step-free, indoors) for a table centred at (x, y)."""
    probe = Zone(id="probe", capacity=1, x=x, y=y)
    acc = any(isqrt_dist(probe, lm) <= site.spec.accessible_within
              for lm in site.venue.landmarks if lm.kind == "entrance")
    indoor = any(contains(rect_at(a.x, a.y, a.w, a.h), 2 * x, 2 * y) for a in site.venue.areas if a.kind == "indoor")
    return acc, indoor


def _local_bounds(site: Site) -> tuple[int, int]:
    corners = [site.frame.to_local(x, y) for x in (0, site.venue.width) for y in (0, site.venue.depth)]
    return max(abs(u) for u, _ in corners), max(v for _, v in corners)


def families(site: Site, types: list[TableType]) -> list[Family]:
    spec = site.spec
    eu = max(table_extent(t, spec.chair_depth)[0] for t in types)          # h-units, half-size
    ev = max(table_extent(t, spec.chair_depth)[1] for t in types)
    base_pu = -(-(eu + spec.aisle) // 1)                                    # 2*eu/2 + aisle, in dm
    base_pu += base_pu % 2                                                  # even, so half a pitch is whole
    base_pv = ev + spec.aisle
    out: list[Family] = []
    for pattern in PATTERNS:
        for extra in EXTRA_SPACING:
            pu = base_pu + extra + (extra % 2)
            if pattern == "staggered":
                pv = _staggered_pitch(types, spec, pu, base_pv) + extra
            else:
                pv = base_pv + extra
            for shift in (0, 1):
                out.append(Family(pattern, pu, pv, shift))
    return out


def _staggered_pitch(types: list[TableType], spec: LayoutSpec, pu: int, base_pv: int) -> int:
    """The smallest row pitch at which a table half a pitch across and one row back, or two rows back, is an aisle
    away from every other table type."""
    def ok(pv: int) -> bool:
        for a in types:
            for b in types:
                sa = local_table_shape(a, 0, 0, spec.chair_depth)
                if not apart(sa, local_table_shape(b, pu // 2, pv, spec.chair_depth), 2 * spec.aisle):
                    return False
                if not apart(sa, local_table_shape(b, 0, 2 * pv, spec.chair_depth), 2 * spec.aisle):
                    return False
        return True
    for pv in range(1, base_pv + 1):
        if ok(pv):
            return pv
    return base_pv


def candidates(site: Site, fam: Family, types: list[TableType], symmetric: bool) -> list[Cand]:
    spec, frame = site.spec, site.frame
    umax, vmax = _local_bounds(site)
    ev = max(table_extent(t, spec.chair_depth)[1] for t in types)
    v0 = spec.stage_gap + -(-ev // 2)
    out: list[Cand] = []
    index: dict[tuple[int, int], int] = {}
    k = 0
    while v0 + k * fam.pv <= vmax:
        v = v0 + k * fam.pv
        off = ((fam.shift + (k if fam.pattern == "staggered" else 0)) % 2) * (fam.pu // 2)
        j = -((umax + off) // fam.pu) - 1
        while off + j * fam.pu <= umax:
            u = off + j * fam.pu
            j += 1
            if abs(u) > umax:
                continue
            x, y = frame.to_global(u, v)
            ok = [ti for ti, t in enumerate(types) if fits(site, table_shape(t, x, y, frame, spec.chair_depth))]
            if ok:
                acc, indoor = zone_flags(site, x, y)
                index[u, v] = len(out)
                out.append(Cand(u, v, x, y, ok, acc, indoor))
        k += 1
    for i, c in enumerate(out):
        c.mirror = index.get((-c.u, c.v), -1)
    if symmetric:
        for c in out:
            c.types = [t for t in c.types if c.mirror >= 0 and t in out[c.mirror].types]
        out = [c for c in out if c.types]
        index = {(c.u, c.v): i for i, c in enumerate(out)}
        for c in out:
            c.mirror = index[(-c.u, c.v)]
    return out


def sight_targets(frame: Frame) -> list[tuple[int, int]]:
    """Points along the stage front in stage coordinates (h-units), in SIGHT_SAMPLES order."""
    hw = frame.half_width
    return [(2 * (abs(k) * hw // 10) * (1 if k >= 0 else -1), 0) for k in SIGHT_SAMPLES]


def isqrt_dist_uv(u: int, v: int) -> int:
    """Whole decimetres from the middle of the stage front to a spot at (u, v) in stage coordinates."""
    return math.isqrt(u * u + v * v)


def _solver(lp: int = 2) -> cp_model.CpSolver:
    """One worker, fixed seed, CP-SAT's full LP relaxation (linearization level 2). Without the LP, most stages ran
    out of their deterministic budget unproven: 300 guests took 56 s to lay out (more than the API's 29 s) and got a
    worse layout; with it they take about 5 s and most stages are proven optimal. As in the seating solver, the LP's
    floating point makes the linux/arm64 container the reference platform for exact results."""
    sv = cp_model.CpSolver()
    sv.parameters.num_workers = 1
    sv.parameters.random_seed = 1
    sv.parameters.linearization_level = lp
    sv.parameters.max_deterministic_time = STAGE_BUDGET
    sv.parameters.max_time_in_seconds = 30.0
    return sv


def _solve_family(site: Site, cands: list[Cand], types: list[TableType], needs: Needs, symmetric: bool,
                  maximise_seats: bool = False) -> tuple[list[tuple[int, int]], tuple[int, int, int]] | None:
    spec = site.spec
    m = cp_model.CpModel()
    x = {(i, t): m.NewBoolVar(f"x{i}_{t}") for i, c in enumerate(cands) for t in c.types}
    occ = {i: sum(x[i, t] for t in c.types) for i, c in enumerate(cands)}
    for i, c in enumerate(cands):
        m.AddAtMostOne(x[i, t] for t in c.types)
    if symmetric:
        for i, c in enumerate(cands):
            if c.mirror > i:
                for t in c.types:
                    m.Add(x[i, t] == x[c.mirror, t])
    for ti, t in enumerate(types):
        if t.available is not None:
            m.Add(sum(v for (i, tt), v in x.items() if tt == ti) <= t.available)
    seats = sum(2 * types[t].seats * v for (i, t), v in x.items())
    if not maximise_seats:
        m.Add(seats >= needs.seat_half)
    if needs.wheel_half:
        m.Add(sum(2 * types[t].seats * v for (i, t), v in x.items() if cands[i].accessible) >= needs.wheel_half)
        m.Add(sum(v for (i, t), v in x.items() if cands[i].accessible and 2 * types[t].seats >= needs.wheel_block) >= 1)

    # Tables an aisle apart (only near neighbours can clash).
    reach = 2 * max(max(table_extent(t, spec.chair_depth)) for t in types) + 2 * spec.aisle
    shapes = {(i, t): local_table_shape(types[t], c.u, c.v, spec.chair_depth) for (i, t) in x}
    for i, a in enumerate(cands):
        for j in range(i + 1, len(cands)):
            b = cands[j]
            if abs(2 * (a.u - b.u)) >= reach or abs(2 * (a.v - b.v)) >= reach:
                continue
            for ta in a.types:
                for tb in b.types:
                    if not apart(shapes[i, ta], shapes[j, tb], 2 * spec.aisle):
                        m.AddBoolOr([x[i, ta].Not(), x[j, tb].Not()])

    # Sightlines to points along the stage front. Hard: every table has a clear line to at least one of them.
    # Soft: as few blocked lines as possible, a blocked view of the couple (the middle) counting double.
    radius = [block_radius(t, spec.sightline_margin) for t in types]
    blocked_terms = []
    for qi, q in enumerate(cands):
        viewer = (2 * q.u, 2 * q.v)
        clears = []
        for target, weight in zip(sight_targets(site.frame), SIGHT_WEIGHT):
            blockers = [x[pi, t] for pi, p in enumerate(cands) if p.v < q.v for t in p.types
                        if blocks_view(viewer, target, (2 * p.u, 2 * p.v), radius[t])]
            if not blockers:
                clears.append(occ[qi])
                continue
            clear = m.NewBoolVar(f"clear{qi}_{target[0]}")
            m.Add(clear <= occ[qi])
            for b in blockers:
                m.AddImplication(b, clear.Not())
            clears.append(clear)
            blocked_terms.append(weight * (occ[qi] - clear))
        m.Add(sum(clears) >= occ[qi])

    blocked = sum(blocked_terms) if blocked_terms else 0
    # straight-line distance from each spot to the couple (u is across, v back from the stage front)
    to_couple = [isqrt_dist_uv(c.u, c.v) for c in cands]
    distance = sum(types[t].seats * to_couple[i] * v for (i, t), v in x.items())
    count = sum(x.values())
    sv = _solver()
    objectives = [-seats] if maximise_seats else [distance + VIEW_COST * blocked, count]
    values: list[int] = []
    for obj in objectives:
        m.Minimize(obj)
        st = sv.Solve(m)
        if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return None
        val = int(round(sv.ObjectiveValue()))
        values.append(val)
        m.ClearHints()
        for k, var in x.items():
            m.AddHint(var, sv.Value(var))
        m.Add(obj <= val)
    chosen = sorted((i, t) for (i, t), v in x.items() if sv.Value(v))
    if maximise_seats:
        return chosen, (-values[0], 0, 0)
    blocked_val = int(sv.Value(blocked)) if blocked_terms else 0
    return chosen, (values[0], values[1], blocked_val)


def _place_tables(site: Site, types: list[TableType], needs: Needs, log: EventLog | None) -> Picked | None:
    fams = families(site, types)
    for symmetric in ((True, False) if site.spec.symmetric else (False,)):
        best: Picked | None = None
        for fi, fam in enumerate(fams):
            cands = candidates(site, fam, types, symmetric)
            res = _solve_family(site, cands, types, needs, symmetric)
            if res is None:
                if log is not None:
                    log.emit("LAYOUT", "layout.family", f"Tried {fam.label()}: not enough room.",
                             delta={"family": fi, "fits": 0})
                continue
            chosen, score = res
            seats = sum(types[t].seats for _, t in chosen)
            if log is not None:
                part = f"{score[2]} partly blocked views of the stage" if score[2] else "a clear view of the whole stage"
                log.emit("LAYOUT", "layout.family", f"Tried {fam.label()}: {len(chosen)} tables, {seats} seats, "
                         f"{part}.", delta={"family": fi, "fits": 1, "tables": len(chosen), "seats": seats,
                                            "blocked": score[2], "cost": score[0]})
            if best is None or score < best.score:
                best = Picked(fam, fi, cands, chosen, score, symmetric)
        if best is not None:
            return best
        if symmetric and log is not None:
            log.emit("LAYOUT", "layout.asymmetric", "No mirrored layout fits this room (it isn't symmetric about the "
                     "stage). Trying again with tables allowed off the mirror line.")
    return None


def _max_seats(site: Site, types: list[TableType], needs: Needs) -> int:
    best = 0
    for fam in families(site, types):
        cands = candidates(site, fam, types, False)
        res = _solve_family(site, cands, types, needs, False, maximise_seats=True)
        if res is not None:
            best = max(best, sum(types[t].seats for _, t in res[0]))
    return best


def _zones(site: Site, picked: Picked, types: list[TableType]) -> list[Zone]:
    rows = sorted(((picked.cands[i], types[t]) for i, t in picked.chosen), key=lambda ct: (ct[0].v, ct[0].u))
    out = []
    for n, (c, t) in enumerate(rows, start=1):
        rot = 0 if (t.shape == "round" or site.frame.along_x) else 90
        out.append(Zone(id=f"Z{n:02d}", name=f"Table {n}", kind=t.kind, capacity=t.seats, x=c.x, y=c.y,
                        indoor=c.indoor, accessible=c.accessible, w=t.w, h=t.h if t.shape == "rect" else 0, rot=rot))
    return out


def zone_shape(z: Zone, chair_depth: int) -> Shape:
    """A placed table with room for its chairs, from the zone's own size (used for heaters and the verifier)."""
    if z.h == 0:
        return Circle(2 * z.x, 2 * z.y, z.w + 2 * chair_depth)
    ex, ey = (z.w, z.h) if z.rot == 0 else (z.h, z.w)
    return Rect(2 * z.x - ex - 2 * chair_depth, 2 * z.y - ey - 2 * chair_depth,
                2 * z.x + ex + 2 * chair_depth, 2 * z.y + ey + 2 * chair_depth)


def _place_heaters(site: Site, zones: list[Zone], needs: Needs, inst: Instance,
                   log: EventLog | None) -> tuple[list[Heater], dict[str, int]] | str:
    spec, frame = site.spec, site.frame
    s = inst.settings
    n_avail = spec.heaters_available or 0
    venue = site.venue.model_copy(update={"zones": zones, "heaters": []})
    exposure = wind_exposure(venue)
    tables = [zone_shape(z, spec.chair_depth) for z in zones]
    pts: list[tuple[int, int]] = []
    # A grid in stage coordinates: mirror-symmetric about the stage's centre line, whichever way the room is drawn.
    umax, vmax = _local_bounds(site)
    grid = [frame.to_global(u, v) for v in range(HEATER_GRID, vmax + 1, HEATER_GRID)
            for u in range(-(umax // HEATER_GRID) * HEATER_GRID, umax + 1, HEATER_GRID)]
    for x, y in grid:
        c = Circle(2 * x, 2 * y, 2 * HEATER_RADIUS)
        if not inside(c, site.room, 2 * spec.wall_gap):
            continue
        if any(not apart(c, t, 2 * HEATER_CLEAR) for t in tables):
            continue
        if any(not apart(c, k, gap) for k, gap in site.keepouts):
            continue
        if not all(seg_clear(c, w, spec.walkway) for w in site.walkways):
            continue
        if all((z.x - x) ** 2 + (z.y - y) ** 2 > 60 ** 2 for z in zones):
            continue
        pts.append((x, y))
    m = cp_model.CpModel()
    y = [m.NewBoolVar(f"h{i}") for i in range(len(pts))]
    m.Add(sum(y) <= n_avail)
    where = {p: i for i, p in enumerate(pts)}
    for i, (ax, ay) in enumerate(pts):
        for dx in range(-HEATER_SPACING, HEATER_SPACING + 1, HEATER_GRID):
            for dy in range(-HEATER_SPACING, HEATER_SPACING + 1, HEATER_GRID):
                j = where.get((ax + dx, ay + dy))
                if j is not None and j > i and dx * dx + dy * dy < HEATER_SPACING ** 2:
                    m.AddBoolOr([y[i].Not(), y[j].Not()])
    warm: list[cp_model.IntVar | int] = []
    useful = []                      # warmth reaching each table's seats, capped at the scale's top
    for z in zones:
        if z.indoor:
            warm.append(1)
            continue
        coef = [(i, heater_heat(z, Heater(id="probe", x=px, y=py, power=spec.heater_power)))
                for i, (px, py) in enumerate(pts)]
        heat = sum(c * y[i] for i, c in coef if c)
        w = m.NewBoolVar(f"warm_{z.id}")
        m.Add(heat >= (s.warm_threshold + exposure[z.id]) * w)
        warm.append(w)
        if coef:
            hv = m.NewIntVar(0, MAX_WARMTH, f"useful_{z.id}")
            m.Add(hv <= heat - exposure[z.id])
            useful.append(z.capacity * hv)
    warm_seats = sum(2 * z.capacity * w for z, w in zip(zones, warm))
    if needs.crit_half:
        m.Add(warm_seats >= needs.crit_half)
        m.Add(sum(w for z, w in zip(zones, warm) if 2 * z.capacity >= needs.crit_block) >= 1)
    if needs.crit_wheel_block:
        m.Add(sum(w for z, w in zip(zones, warm) if z.accessible and 2 * z.capacity >= needs.crit_wheel_block) >= 1)
    covered = m.NewIntVar(0, max(needs.vuln_half, 0), "covered")
    m.Add(covered <= warm_seats)
    asym = []
    for i, (px, py) in enumerate(pts):
        j = where.get(frame.mirror(px, py), -1)
        if j == i:
            continue
        a = m.NewBoolVar(f"asym{i}")
        m.Add(a >= y[i] - (y[j] if j >= 0 else 0))
        asym.append(a)
    sv = _solver()
    values = []
    def lin(e):
        return cp_model.LinearExpr.Sum([]) + e if isinstance(e, int) else e
    for obj in map(lin, (-covered, -warm_seats, sum(y), sum(asym), -sum(useful))):
        m.Minimize(obj)
        st = sv.Solve(m)
        if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return (f"{n_avail} heater{'s' if n_avail != 1 else ''} can't warm enough seats for the most vulnerable "
                    f"guests ({needs.crit_half / 2:g} seats with their families). Allow more heaters.")
        values.append(int(round(sv.ObjectiveValue())))
        m.ClearHints()
        for v in y:
            m.AddHint(v, sv.Value(v))
        m.Add(obj <= values[-1])
    chosen = [pts[i] for i, v in enumerate(y) if sv.Value(v)]
    chosen.sort(key=lambda p: (frame.to_local(*p)[1], frame.to_local(*p)[0]))
    heaters = [Heater(id=f"H{n}", x=px, y=py, power=spec.heater_power) for n, (px, py) in enumerate(chosen, 1)]
    ws = int(sv.Value(warm_seats)) if not isinstance(warm_seats, int) else warm_seats
    return heaters, {"heaters": len(heaters), "warm_seats": ws // 2, "covered_seats": -values[0] // 2,
                     "heater_spots": len(pts)}


def plan_layout(inst: Instance, log: EventLog | None = None) -> LayoutResult:
    spec = inst.layout
    if spec is None:
        return LayoutResult(status="invalid", message="No layout settings given (table types and spacing).")
    site = make_site(inst.venue, spec)
    if isinstance(site, str):
        return LayoutResult(status="invalid", message=site)
    types = sorted(spec.table_types, key=lambda t: (t.shape, t.w, t.h, t.seats, t.id))
    needs = compute_needs(inst)
    if needs.biggest_block > 2 * max(t.seats for t in types):
        return LayoutResult(status="invalid", needs=needs,
                            message=f"A group that must sit together needs {needs.biggest_block / 2:g} seats; the "
                                    f"biggest table seats {max(t.seats for t in types)}. Add a bigger table type.")
    f = site.frame
    side = {"S": "north", "N": "south", "E": "west", "W": "east"}[f.facing]
    if log is not None:
        log.emit("LAYOUT", "layout.start",
                 f"Room {_m(inst.venue.width)} × {_m(inst.venue.depth)}, stage on the {side} side. The guests need "
                 f"{needs.guest_half / 2:g} seats; planning {needs.seat_half / 2:g} with {spec.seat_slack_pct}% spare.",
                 delta={"seats_needed": needs.seat_half // 2})
    picked = _place_tables(site, types, needs, log)
    if picked is None:
        most = _max_seats(site, types, needs)
        msg = (f"This room fits at most {most} seats with these spacing rules; the guests need {needs.seat_half / 2:g}."
               f" Narrow the aisles, shrink the clear floor in front of the stage, or use bigger tables.")
        if log is not None:
            log.emit("LAYOUT", "layout.no_room", msg, delta={"max_seats": most})
        return LayoutResult(status="no_room", message=msg, needs=needs, metrics={"max_seats": most})
    zones = _zones(site, picked, types)
    seats = sum(z.capacity for z in zones)
    by_type: dict[str, int] = {}
    for _, t in picked.chosen:
        by_type[types[t].name or types[t].id] = by_type.get(types[t].name or types[t].id, 0) + 1
    mix = ", ".join(f"{n} × {name}" for name, n in sorted(by_type.items()))
    views = ("every table sees the whole stage" if picked.score[2] == 0 else
             f"every table sees the stage, with {picked.score[2]} points of blocked view")
    metrics = {"tables": len(zones), "seats": seats, "blocked_views": picked.score[2], "families": len(families(
        site, types)), "family": picked.index}
    msg = f"Picked {picked.family.label()}: {len(zones)} tables ({mix}), {seats} seats; {views}."
    if log is not None:
        log.emit("LAYOUT", "layout.pick", msg, zones=[z.id for z in zones],
                 delta={"tables": len(zones), "seats": seats, "blocked": picked.score[2], "family": picked.index})
    venue = inst.venue.model_copy(update={"zones": zones})
    status: Status = "ok"
    if spec.heaters_available is not None:
        placed = _place_heaters(site, zones, needs, inst, log)
        if isinstance(placed, str):
            status, msg = "no_warmth", placed
            venue = venue.model_copy(update={"heaters": []})
            if log is not None:
                log.emit("LAYOUT", "layout.no_warmth", placed)
        else:
            heaters, hm = placed
            metrics.update(hm)
            venue = venue.model_copy(update={"heaters": heaters})
            if log is not None:
                log.emit("LAYOUT", "layout.heaters",
                         f"{len(heaters)} heater{'s make' if len(heaters) != 1 else ' makes'} {hm['warm_seats']} seats warm, "
                         f"enough for the {needs.crit_half / 2:g} seats the most vulnerable guests and their families "
                         f"need" + (f", and {hm['covered_seats']} of the {needs.vuln_half / 2:g} wanted for everyone "
                                    f"over 65" if needs.vuln_half > needs.crit_half else "") + ".",
                         delta={"heaters": len(heaters), "warm_seats": hm["warm_seats"]})
    return LayoutResult(status=status, message=msg, venue=venue, family=picked.family.label(),
                        symmetric=picked.symmetric, metrics=metrics, needs=needs)


def apply_layout(inst: Instance, log: EventLog | None = None) -> tuple[Instance, LayoutResult]:
    res = plan_layout(inst, log)
    if res.venue is None:
        return inst, res
    return inst.model_copy(update={"venue": res.venue}), res


def layout_report(inst: Instance, run_id: str = "layout") -> tuple[Instance, dict]:
    """Lay out the venue and check the result independently: the shared body of the HTTP API and the local dev API.
    Returns the laid-out instance (unchanged if no layout was possible) and a JSON-ready report."""
    from .layout_verify import verify_layout          # the verifier imports this module
    log = EventLog(run_id=run_id)
    out, res = apply_layout(inst, log)
    check = verify_layout(out, symmetric=res.symmetric, needs=res.needs) if res.venue is not None else None
    return out, {"status": res.status, "message": res.message, "metrics": res.metrics, "symmetric": res.symmetric,
                 "venue": out.venue.model_dump(mode="json"), "events": [e.model_dump(mode="json") for e in log.events],
                 "check": check.model_dump() if check else None}
