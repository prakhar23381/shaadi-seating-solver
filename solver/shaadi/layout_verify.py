"""Independent check of a venue layout: every rule the layout solver promises, measured on the placed tables alone.

It reads only the venue (zone positions and sizes, heaters, landmarks) and the layout settings. It shares the exact
geometry primitives (geometry.py, the specification) and the warmth rule (warmth.py) with the solver, never its
candidate lattices or its model.
"""
from __future__ import annotations

from pydantic import BaseModel, Field

from .geometry import (Circle, Rect, Shape, apart, blocks_view, contains, inside, rect_at, seg_clear, stage_frame,
                       stage_of)
from .layout import HEATER_CLEAR, HEATER_RADIUS, HEATER_SPACING, SIGHT_SAMPLES, Needs, compute_needs
from .model import Instance, Zone
from .rules import isqrt_dist
from .warmth import zone_warmth


class LayoutReport(BaseModel):
    ok: bool
    problems: list[str] = Field(default_factory=list)


def _footprint(z: Zone, chair: int) -> Shape:
    if z.h == 0:
        return Circle(2 * z.x, 2 * z.y, z.w + 2 * chair)
    w, h = (z.w, z.h) if z.rot == 0 else (z.h, z.w)
    return rect_at(z.x, z.y, w, h, grow=chair)


def verify_layout(inst: Instance, symmetric: bool = True, needs: Needs | None = None) -> LayoutReport:
    spec, v = inst.layout, inst.venue
    if spec is None:
        return LayoutReport(ok=False, problems=["no layout settings"])
    out: list[str] = []
    room = Rect(0, 0, 2 * v.width, 2 * v.depth)
    frame = stage_frame(v, spec.stage_facing)
    stage = stage_of(v)
    if frame is None or stage is None:
        return LayoutReport(ok=False, problems=["no stage"])
    zones = sorted(v.zones, key=lambda z: z.id)
    shapes = {z.id: _footprint(z, spec.chair_depth) for z in zones}
    if any(z.w <= 0 for z in zones):
        out.append("a table has no size")

    # 1. Inside the room, an aisle apart, clear of the stage floor, counters, washrooms, blocked spots and walkways.
    walks = [(2 * l.x, 2 * l.y, 2 * frame.ox, 2 * frame.oy) for l in v.landmarks if l.kind == "entrance"]
    for z in zones:
        s = shapes[z.id]
        if not inside(s, room, 2 * spec.wall_gap):
            out.append(f"{z.id} is closer than {spec.wall_gap} dm to a wall")
        for lm in v.landmarks:
            gap = spec.stage_gap if lm is stage else spec.landmark_gap
            if not apart(s, rect_at(lm.x, lm.y, lm.w, lm.h), 2 * gap):
                out.append(f"{z.id} is within {gap} dm of the {lm.kind}")
        for a in v.areas:
            if a.kind == "blocked" and not apart(s, rect_at(a.x, a.y, a.w, a.h), spec.aisle):
                out.append(f"{z.id} stands on or next to a blocked area")
        for w in walks:
            if not seg_clear(s, w, spec.walkway):
                out.append(f"{z.id} is in the walkway from an entrance to the stage")
    for i, a in enumerate(zones):
        for b in zones[i + 1:]:
            if not apart(shapes[a.id], shapes[b.id], 2 * spec.aisle):
                out.append(f"{a.id} and {b.id} are closer than an aisle ({spec.aisle} dm)")

    # 2. Every table has a clear line to some point of the stage front (blockers: tables strictly nearer the stage).
    hw = frame.half_width
    targets = [(2 * frame.ox + (2 * (abs(k) * hw // 10) * (1 if k >= 0 else -1)) * frame.ux,
                2 * frame.oy + (2 * (abs(k) * hw // 10) * (1 if k >= 0 else -1)) * frame.uy) for k in SIGHT_SAMPLES]
    depth = {z.id: frame.to_local(z.x, z.y)[1] for z in zones}
    for q in zones:
        seen = False
        for t in targets:
            if not any(blocks_view((2 * q.x, 2 * q.y), t, (2 * p.x, 2 * p.y), max(p.w, p.h) + 2 * spec.sightline_margin)
                       for p in zones if depth[p.id] < depth[q.id]):
                seen = True
                break
        if not seen:
            out.append(f"{q.id} cannot see any part of the stage")

    # 3. Mirror symmetry about the stage's centre line.
    if symmetric:
        at = {(z.x, z.y): z for z in zones}
        for z in zones:
            mz = at.get(frame.mirror(z.x, z.y))
            if mz is None or (mz.capacity, mz.w, mz.h, mz.rot) != (z.capacity, z.w, z.h, z.rot):
                out.append(f"{z.id} has no mirror twin across the stage's centre line")

    # 4. Seats, step-free seats, stock, flags.
    needs = needs or compute_needs(inst)
    if 2 * sum(z.capacity for z in zones) < needs.seat_half:
        out.append(f"{sum(z.capacity for z in zones)} seats, {needs.seat_half / 2:g} needed")
    for t in spec.table_types:
        n = sum(1 for z in zones if z.capacity == t.seats and z.w == t.w and z.h == (t.h if t.shape == "rect" else 0))
        if t.available is not None and n > t.available:
            out.append(f"{n} {t.name or t.id} tables used, {t.available} available")
    for z in zones:
        acc = any(isqrt_dist(z, l) <= spec.accessible_within for l in v.landmarks if l.kind == "entrance")
        indoor = any(contains(rect_at(a.x, a.y, a.w, a.h), 2 * z.x, 2 * z.y) for a in v.areas if a.kind == "indoor")
        if acc != z.accessible or indoor != z.indoor:
            out.append(f"{z.id}'s step-free or indoor flag doesn't match where it stands")
    if needs.wheel_half and 2 * sum(z.capacity for z in zones if z.accessible) < needs.wheel_half:
        out.append("not enough step-free seats for wheelchair users")

    # 5. Heaters: in the room, clear of chairs and each other, and enough warm seats for the most vulnerable.
    if spec.heaters_available is not None:
        if len(v.heaters) > spec.heaters_available:
            out.append(f"{len(v.heaters)} heaters placed, {spec.heaters_available} available")
        hs = sorted(v.heaters, key=lambda h: h.id)
        for i, h in enumerate(hs):
            c = Circle(2 * h.x, 2 * h.y, 2 * HEATER_RADIUS)
            if not inside(c, room, 2 * spec.wall_gap):
                out.append(f"heater {h.id} is too close to a wall")
            if any(not apart(c, s, 2 * HEATER_CLEAR) for s in shapes.values()):
                out.append(f"heater {h.id} is in the way of a chair")
            for g in hs[i + 1:]:
                if (g.x - h.x) ** 2 + (g.y - h.y) ** 2 < HEATER_SPACING ** 2:
                    out.append(f"heaters {h.id} and {g.id} stand too close together")
        warmth = zone_warmth(v)
        warm_half = sum(2 * z.capacity for z in zones if warmth[z.id] >= inst.settings.warm_threshold)
        if warm_half < needs.crit_half:
            out.append(f"{warm_half / 2:g} warm seats, the most vulnerable need {needs.crit_half / 2:g}")
    return LayoutReport(ok=not out, problems=out)
