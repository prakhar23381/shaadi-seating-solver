"""Exact geometry for venue layouts: integers and fractions only, so every machine gets the same answer.

Shapes are kept in half-decimetres ("h-units"): a rectangle of odd width centred on a whole decimetre still has whole-
number edges. This module is the shared specification that both the layout solver and the layout verifier build on
(like rules.py for seating); the verifier does not use any of the solver's search code.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction

from .model import Landmark, TableType, Venue


@dataclass(frozen=True)
class Rect:
    x0: int
    y0: int
    x1: int
    y1: int


@dataclass(frozen=True)
class Circle:
    cx: int
    cy: int
    r: int


Shape = Rect | Circle


def rect_at(x: int, y: int, w: int, h: int, grow: int = 0) -> Rect:
    """A w x h rectangle centred on (x, y), grown by `grow` on every side. Arguments in decimetres."""
    return Rect(2 * x - w - 2 * grow, 2 * y - h - 2 * grow, 2 * x + w + 2 * grow, 2 * y + h + 2 * grow)


def _gap2_point_rect(px: int, py: int, r: Rect) -> int:
    dx = max(r.x0 - px, 0, px - r.x1)
    dy = max(r.y0 - py, 0, py - r.y1)
    return dx * dx + dy * dy


def apart(a: Shape, b: Shape, gap: int) -> bool:
    """True if the two shapes are at least `gap` h-units apart (0 = may touch, never overlap)."""
    if isinstance(a, Rect) and isinstance(b, Circle):
        a, b = b, a
    if isinstance(a, Circle) and isinstance(b, Circle):
        reach = a.r + b.r + gap
        return (a.cx - b.cx) ** 2 + (a.cy - b.cy) ** 2 >= reach * reach
    if isinstance(a, Circle):
        assert isinstance(b, Rect)
        inside = b.x0 < a.cx < b.x1 and b.y0 < a.cy < b.y1
        return not inside and _gap2_point_rect(a.cx, a.cy, b) >= (a.r + gap) ** 2
    assert isinstance(a, Rect) and isinstance(b, Rect)
    dx = max(b.x0 - a.x1, a.x0 - b.x1)
    dy = max(b.y0 - a.y1, a.y0 - b.y1)
    if dx < 0 and dy < 0:
        return False                                          # overlapping
    return max(dx, 0) ** 2 + max(dy, 0) ** 2 >= gap * gap


def inside(s: Shape, room: Rect, margin: int) -> bool:
    """The shape lies inside the room with at least `margin` h-units to every wall."""
    if isinstance(s, Circle):
        return (s.cx - s.r - margin >= room.x0 and s.cx + s.r + margin <= room.x1
                and s.cy - s.r - margin >= room.y0 and s.cy + s.r + margin <= room.y1)
    return (s.x0 - margin >= room.x0 and s.x1 + margin <= room.x1
            and s.y0 - margin >= room.y0 and s.y1 + margin <= room.y1)


def contains(r: Rect, px: int, py: int) -> bool:
    return r.x0 <= px <= r.x1 and r.y0 <= py <= r.y1


# --- segments (walkways, sightlines) ----------------------------------------------------------------------------------

def seg_point_dist2(ax: int, ay: int, bx: int, by: int, px: int, py: int) -> Fraction:
    """Squared distance from point p to segment ab, exactly."""
    dx, dy = bx - ax, by - ay
    wx, wy = px - ax, py - ay
    L = dx * dx + dy * dy
    if L == 0:
        return Fraction(wx * wx + wy * wy)
    t = wx * dx + wy * dy
    if t <= 0:
        return Fraction(wx * wx + wy * wy)
    if t >= L:
        return Fraction((px - bx) ** 2 + (py - by) ** 2)
    cross = wx * dy - wy * dx
    return Fraction(cross * cross, L)


def _orient(ax: int, ay: int, bx: int, by: int, cx: int, cy: int) -> int:
    v = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
    return (v > 0) - (v < 0)


def _segments_cross(p: tuple[int, int, int, int], q: tuple[int, int, int, int]) -> bool:
    ax, ay, bx, by = p
    cx, cy, dx, dy = q
    o1, o2 = _orient(ax, ay, bx, by, cx, cy), _orient(ax, ay, bx, by, dx, dy)
    o3, o4 = _orient(cx, cy, dx, dy, ax, ay), _orient(cx, cy, dx, dy, bx, by)
    if o1 != o2 and o3 != o4:
        return True

    def on(px, py, qx, qy, rx, ry):          # r on segment pq, given collinear
        return min(px, qx) <= rx <= max(px, qx) and min(py, qy) <= ry <= max(py, qy)
    return ((o1 == 0 and on(ax, ay, bx, by, cx, cy)) or (o2 == 0 and on(ax, ay, bx, by, dx, dy))
            or (o3 == 0 and on(cx, cy, dx, dy, ax, ay)) or (o4 == 0 and on(cx, cy, dx, dy, bx, by)))


def seg_clear(s: Shape, seg: tuple[int, int, int, int], gap: int) -> bool:
    """True if the segment (h-units) stays at least `gap` h-units away from the shape."""
    ax, ay, bx, by = seg
    if isinstance(s, Circle):
        return seg_point_dist2(ax, ay, bx, by, s.cx, s.cy) >= (s.r + gap) ** 2
    if contains(s, ax, ay) or contains(s, bx, by):
        return False
    corners = ((s.x0, s.y0), (s.x1, s.y0), (s.x1, s.y1), (s.x0, s.y1))
    for i in range(4):
        cx, cy = corners[i]
        dx, dy = corners[(i + 1) % 4]
        if _segments_cross(seg, (cx, cy, dx, dy)):
            return False
    g2 = gap * gap
    if any(seg_point_dist2(ax, ay, bx, by, cx, cy) < g2 for cx, cy in corners):
        return False
    return _gap2_point_rect(ax, ay, s) >= g2 and _gap2_point_rect(bx, by, s) >= g2


# --- the stage frame ------------------------------------------------------------------------------------------------

FACING = {"N": (0, -1), "S": (0, 1), "E": (1, 0), "W": (-1, 0)}


@dataclass(frozen=True)
class Frame:
    """Coordinates seen from the stage: u runs along the stage front (left to right as the couple sees it), v runs
    away from the stage into the room. The origin is the middle of the stage's front edge, in whole decimetres."""

    ox: int
    oy: int
    fx: int
    fy: int
    facing: str
    half_width: int              # half the stage's width along its front, decimetres (rounded down)

    @property
    def ux(self) -> int:
        return self.fy

    @property
    def uy(self) -> int:
        return -self.fx

    def to_global(self, u: int, v: int) -> tuple[int, int]:
        return self.ox + u * self.ux + v * self.fx, self.oy + u * self.uy + v * self.fy

    def to_local(self, x: int, y: int) -> tuple[int, int]:
        dx, dy = x - self.ox, y - self.oy
        return dx * self.ux + dy * self.uy, dx * self.fx + dy * self.fy

    def mirror(self, x: int, y: int) -> tuple[int, int]:
        u, v = self.to_local(x, y)
        return self.to_global(-u, v)

    @property
    def along_x(self) -> bool:
        """True if the stage front runs west to east (u is horizontal on the plan)."""
        return self.fx == 0


def stage_of(venue: Venue) -> Landmark | None:
    stages = sorted((l for l in venue.landmarks if l.kind == "stage"), key=lambda l: (l.x, l.y, l.w, l.h))
    return stages[0] if stages else None


def auto_facing(venue: Venue, stage: Landmark) -> str:
    """The stage faces away from the wall it is closest to (ties: north wall first, then south, west, east)."""
    r = rect_at(stage.x, stage.y, stage.w, stage.h)
    gaps = [(r.y0, "S"), (2 * venue.depth - r.y1, "N"), (r.x0, "E"), (2 * venue.width - r.x1, "W")]
    return min(gaps, key=lambda g: g[0])[1]


def stage_frame(venue: Venue, facing: str | None = None) -> Frame | None:
    stage = stage_of(venue)
    if stage is None:
        return None
    f = facing or auto_facing(venue, stage)
    fx, fy = FACING[f]
    depth_half = -(-(stage.h if fx == 0 else stage.w) // 2)            # ceil: the front edge, never inside the stage
    width = stage.w if fx == 0 else stage.h
    return Frame(ox=stage.x + fx * depth_half, oy=stage.y + fy * depth_half, fx=fx, fy=fy, facing=f,
                 half_width=width // 2)


# --- tables ---------------------------------------------------------------------------------------------------------

def table_extent(t: TableType, chair_depth: int) -> tuple[int, int]:
    """Half-size of a table with its chairs, in h-units: (along the stage front, away from the stage)."""
    if t.shape == "round":
        return t.w + 2 * chair_depth, t.w + 2 * chair_depth
    return t.w + 2 * chair_depth, t.h + 2 * chair_depth


def table_shape(t: TableType, x: int, y: int, frame: Frame, chair_depth: int) -> Shape:
    """A table with room for its chairs, at (x, y) on the plan. Rectangles run parallel to the stage front."""
    if t.shape == "round":
        return Circle(2 * x, 2 * y, t.w + 2 * chair_depth)
    eu, ev = table_extent(t, chair_depth)
    ex, ey = (eu, ev) if frame.along_x else (ev, eu)
    return Rect(2 * x - ex, 2 * y - ey, 2 * x + ex, 2 * y + ey)


def local_table_shape(t: TableType, u: int, v: int, chair_depth: int) -> Shape:
    """The same footprint in stage coordinates (u, v), where rectangles are always axis-aligned with u."""
    if t.shape == "round":
        return Circle(2 * u, 2 * v, t.w + 2 * chair_depth)
    eu, ev = table_extent(t, chair_depth)
    return Rect(2 * u - eu, 2 * v - ev, 2 * u + eu, 2 * v + ev)


def block_radius(t: TableType, margin: int) -> int:
    """How wide a table and the people sitting at it are, as a circle for sightlines (h-units, generous)."""
    return max(t.w, t.h) + 2 * margin


SIGHT_REACH = 50   # decimetres: a table further than this (about a row and a half) in front is seen over, toward a raised stage


def blocks_view(viewer: tuple[int, int], target: tuple[int, int], blocker: tuple[int, int], radius: int) -> bool:
    """Does a blocker (centre in h-units, radius in h-units) stand on the line from viewer to target? Only blockers
    strictly between the two count: something behind the viewer, or the viewer's own table, never blocks. Only nearby
    tables block: guests look over tables more than SIGHT_REACH away, as they do at any wedding with a raised stage."""
    vx, vy = viewer
    tx, ty = target
    bx, by = blocker
    if (bx - vx) ** 2 + (by - vy) ** 2 > (2 * SIGHT_REACH) ** 2:
        return False
    dx, dy = tx - vx, ty - vy
    t = (bx - vx) * dx + (by - vy) * dy
    if t <= 0 or t >= dx * dx + dy * dy:
        return False
    return seg_point_dist2(vx, vy, tx, ty, bx, by) < radius * radius
