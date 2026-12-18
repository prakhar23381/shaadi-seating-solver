"""Venue layout: tables and heaters placed by the layout solver, checked by the independent layout verifier."""
import pytest
from hypothesis import HealthCheck, given, settings, strategies as st

from shaadi.canonical import instance_hash
from shaadi.events import EventLog
from shaadi.generator import GenConfig, generate
from shaadi.geometry import Circle, Rect, apart, blocks_view, rect_at, seg_clear, stage_frame
from shaadi.layout import apply_layout
from shaadi.layout_verify import verify_layout
from shaadi.model import Area, Instance, Landmark, LayoutSpec, TableType, Venue, Wind, Zone
from shaadi.preprocess import prepare
from shaadi.rules import isqrt_dist

ROUND5 = TableType(id="r5", name="round 5 ft", w=15, seats=8)
ROUND6 = TableType(id="r6", name="round 6 ft", w=18, seats=10)
LONG = TableType(id="l8", name="long 8 ft", shape="rect", w=24, h=8, seats=8, kind="long_table")


def lawn(guests: int = 120, seed: int = 4, width: int = 340, depth: int = 260, heaters: int | None = 6,
         types=(ROUND5, ROUND6), wind: str = "N", **spec) -> Instance:
    inst = generate(seed, GenConfig(guests=guests))
    cx = width // 2
    lms = [Landmark(kind="stage", x=cx, y=30, w=110, h=40), Landmark(kind="dj", x=width - 30, y=25, w=30, h=30),
           Landmark(kind="washroom", x=8, y=depth // 2, w=16, h=40),
           Landmark(kind="washroom", x=width - 8, y=depth // 2, w=16, h=40),
           Landmark(kind="counter_veg", x=60, y=depth - 10, w=60, h=14),
           Landmark(kind="counter_nonveg", x=width - 60, y=depth - 10, w=60, h=14),
           Landmark(kind="entrance", x=cx, y=depth - 2, w=40, h=4)]
    venue = Venue(width=width, depth=depth, landmarks=lms, wind=Wind(direction=wind, strength=1))
    return inst.model_copy(update={"venue": venue, "layout": LayoutSpec(table_types=list(types),
                                                                         heaters_available=heaters, **spec)})


def rotate(inst: Instance) -> Instance:
    """The same room turned a quarter turn clockwise: (x, y) -> (depth - y, x)."""
    v = inst.venue
    D = v.depth
    turn = {"N": "E", "E": "S", "S": "W", "W": "N"}
    lms = [l.model_copy(update={"x": D - l.y, "y": l.x, "w": l.h, "h": l.w}) for l in v.landmarks]
    areas = [a.model_copy(update={"x": D - a.y, "y": a.x, "w": a.h, "h": a.w}) for a in v.areas]
    nv = v.model_copy(update={"width": v.depth, "depth": v.width, "landmarks": lms, "areas": areas,
                              "wind": v.wind.model_copy(update={"direction": turn[v.wind.direction]})})
    return inst.model_copy(update={"venue": nv})


def mirror(inst: Instance) -> Instance:
    v = inst.venue
    W = v.width
    flip = {"E": "W", "W": "E"}
    lms = [l.model_copy(update={"x": W - l.x}) for l in v.landmarks]
    areas = [a.model_copy(update={"x": W - a.x}) for a in v.areas]
    nv = v.model_copy(update={"landmarks": lms, "areas": areas,
                              "wind": v.wind.model_copy(update={"direction": flip.get(v.wind.direction,
                                                                                     v.wind.direction)})})
    return inst.model_copy(update={"venue": nv})


@pytest.fixture(scope="module")
def laid():
    inst = lawn()
    log = EventLog("t")
    out, res = apply_layout(inst, log)
    return inst, out, res, log


def test_layout_is_valid_symmetric_and_explained(laid):
    inst, out, res, log = laid
    assert res.status == "ok", res.message
    assert res.symmetric
    rep = verify_layout(out, symmetric=True, needs=res.needs)
    assert rep.ok, rep.problems
    assert sum(z.capacity for z in out.venue.zones) * 2 >= res.needs.seat_half
    assert out.venue.heaters and len(out.venue.heaters) <= 6
    kinds = [e.kind for e in log.events]
    assert kinds[0] == "layout.start" and "layout.pick" in kinds and "layout.heaters" in kinds
    assert all(e.phase == "LAYOUT" for e in log.events)


def test_seating_works_on_the_layout(laid):
    _, out, _, _ = laid
    p = prepare(out)
    assert p.ok, p.errors
    assert sum(1 for z in p.zones if p.warm(z)) >= 1


def test_same_input_same_layout(laid):
    inst, out, _, _ = laid
    again, _ = apply_layout(inst)
    assert again.venue.model_dump() == out.venue.model_dump()


def test_landmark_order_does_not_matter(laid):
    inst, out, _, _ = laid
    shuffled = inst.model_copy(update={"venue": inst.venue.model_copy(
        update={"landmarks": list(reversed(inst.venue.landmarks))})})
    again, _ = apply_layout(shuffled)
    assert again.venue.zones == out.venue.zones and again.venue.heaters == out.venue.heaters


def test_turning_the_room_turns_the_layout(laid):
    inst, out, _, _ = laid
    turned, res = apply_layout(rotate(inst))
    assert res.status == "ok"
    D = inst.venue.depth
    want = sorted((D - z.y, z.x, z.capacity, z.w) for z in out.venue.zones)
    got = sorted((z.x, z.y, z.capacity, z.w) for z in turned.venue.zones)
    assert got == want
    assert sorted((h.x, h.y) for h in turned.venue.heaters) == sorted((D - h.y, h.x) for h in out.venue.heaters)


def test_mirroring_the_room_mirrors_the_layout(laid):
    inst, out, _, _ = laid
    flipped, res = apply_layout(mirror(inst))
    W = inst.venue.width
    assert sorted((z.x, z.y, z.capacity) for z in flipped.venue.zones) == \
        sorted((W - z.x, z.y, z.capacity) for z in out.venue.zones)


def test_rectangular_tables_run_parallel_to_the_stage():
    inst = rotate(lawn(guests=80, types=(LONG,), heaters=None))
    out, res = apply_layout(inst)
    assert res.status == "ok", res.message
    assert all(z.h == 8 and z.rot == 90 for z in out.venue.zones)          # stage on the east wall: rows run N-S
    assert verify_layout(out, symmetric=res.symmetric, needs=res.needs).ok


def test_room_too_small_says_how_many_seats_fit():
    out, res = apply_layout(lawn(guests=200, width=200, depth=160, heaters=None))
    assert res.status == "no_room"
    assert res.metrics["max_seats"] * 2 < res.needs.seat_half
    assert "fits at most" in res.message


def test_no_heaters_for_vulnerable_guests_is_reported():
    out, res = apply_layout(lawn(heaters=0))
    assert res.status == "no_warmth"
    assert "heater" in res.message


def test_stock_limits_are_kept():
    few = TableType(id="r6", name="round 6 ft", w=18, seats=10, available=4)
    out, res = apply_layout(lawn(types=(ROUND5, few)))
    assert res.status == "ok"
    assert sum(1 for z in out.venue.zones if z.capacity == 10) <= 4
    assert verify_layout(out, symmetric=res.symmetric, needs=res.needs).ok


def test_blocked_spot_on_one_side_is_respected():
    inst = lawn()
    pillar = Area(kind="blocked", x=90, y=120, w=30, h=30, name="pillar")
    inst = inst.model_copy(update={"venue": inst.venue.model_copy(update={"areas": [pillar]})})
    out, res = apply_layout(inst)
    assert res.status == "ok"
    rep = verify_layout(out, symmetric=res.symmetric, needs=res.needs)
    assert rep.ok, rep.problems


def test_tables_inside_a_hall_are_indoors():
    inst = lawn()
    hall = Area(kind="indoor", x=60, y=130, w=110, h=200, name="hall")
    inst = inst.model_copy(update={"venue": inst.venue.model_copy(update={"areas": [hall]})})
    out, res = apply_layout(inst)
    assert res.status == "ok"
    assert any(z.indoor for z in out.venue.zones)
    assert verify_layout(out, symmetric=res.symmetric, needs=res.needs).ok


def test_verifier_catches_broken_layouts(laid):
    _, out, res, _ = laid
    zs = list(out.venue.zones)
    a, b = zs[0], zs[1]
    squeezed = out.model_copy(update={"venue": out.venue.model_copy(update={"zones": [a, b.model_copy(update={
        "x": a.x + 5, "y": a.y})] + zs[2:]})})
    probs = verify_layout(squeezed, needs=res.needs).problems
    assert any("closer than an aisle" in p for p in probs)
    assert any("mirror twin" in p for p in probs)
    st_ = next(l for l in out.venue.landmarks if l.kind == "stage")
    on_stage = out.model_copy(update={"venue": out.venue.model_copy(update={"zones": [a.model_copy(update={
        "x": st_.x, "y": st_.y + 25})] + zs[1:]})})
    assert any("stage" in p for p in verify_layout(on_stage, needs=res.needs).problems)
    cold = out.model_copy(update={"venue": out.venue.model_copy(update={"heaters": []})})
    assert any("warm seats" in p for p in verify_layout(cold, needs=res.needs).problems)


@settings(max_examples=12, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(width=st.integers(240, 420), depth=st.integers(200, 340), wind=st.sampled_from("NESW"),
       guests=st.integers(30, 130), turns=st.integers(0, 3), aisle=st.integers(8, 14))
def test_random_rooms_pass_the_verifier_or_say_why(width, depth, wind, guests, turns, aisle):
    inst = lawn(guests=guests, width=width, depth=depth, wind=wind, aisle=aisle)
    for _ in range(turns):
        inst = rotate(inst)
    out, res = apply_layout(inst)
    if res.status == "ok":
        rep = verify_layout(out, symmetric=res.symmetric, needs=res.needs)
        assert rep.ok, rep.problems
    elif res.status == "no_room":
        assert res.metrics["max_seats"] * 2 < res.needs.seat_half
    else:
        assert res.status == "no_warmth"


# --- the pieces underneath ---------------------------------------------------------------------------------------

def test_distance_to_a_rectangle_is_to_its_nearest_edge():
    z = Zone(id="z", capacity=8, x=100, y=100)
    assert isqrt_dist(z, Landmark(kind="dj", x=100, y=40)) == 60                    # a point, as before
    assert isqrt_dist(z, Landmark(kind="stage", x=100, y=40, w=100, h=40)) == 40     # to the front edge
    assert isqrt_dist(z, Landmark(kind="stage", x=100, y=100, w=10, h=10)) == 0     # inside


def test_drawing_fields_do_not_change_the_hash():
    inst = generate(3, GenConfig(guests=60))
    h = instance_hash(inst)
    v = inst.venue
    drawn = inst.model_copy(update={"venue": v.model_copy(update={
        "width": 400, "depth": 300, "zones": [z.model_copy(update={"w": 15, "name": "x"}) for z in v.zones]}),
        "layout": LayoutSpec(table_types=[ROUND5])})
    assert instance_hash(drawn) == h
    sized = inst.model_copy(update={"venue": v.model_copy(update={"landmarks": [
        l.model_copy(update={"w": 40}) if l.kind == "stage" else l for l in v.landmarks]})})
    assert instance_hash(sized) != h                                                 # changes distances


def test_geometry_basics():
    assert apart(Circle(0, 0, 10), Circle(30, 0, 10), 10)
    assert not apart(Circle(0, 0, 10), Circle(29, 0, 10), 10)
    assert not apart(Rect(0, 0, 10, 10), Rect(5, 5, 20, 20), 0)
    assert apart(Rect(0, 0, 10, 10), Rect(13, 14, 20, 20), 5)                       # corner gap exactly 5
    assert not apart(Circle(5, 5, 1), Rect(0, 0, 10, 10), 0)                         # circle inside a rectangle
    assert not seg_clear(Rect(0, 0, 10, 10), (-5, 5, 15, 5), 0)                      # passes through
    assert seg_clear(Circle(0, 10, 4), (-20, 0, 20, 0), 6)
    assert not seg_clear(Circle(0, 10, 4), (-20, 0, 20, 0), 7)
    assert blocks_view((0, 100), (0, 0), (0, 50), 10)
    assert not blocks_view((0, 100), (0, 0), (0, 150), 10)                          # behind the viewer
    assert not blocks_view((0, 100), (0, 0), (30, 50), 10)


def test_stage_faces_away_from_its_wall():
    for (x, y, w, h), facing in [((200, 20, 100, 30), "S"), ((200, 280, 100, 30), "N"),
                                 ((15, 150, 30, 100), "E"), ((385, 150, 30, 100), "W")]:
        f = stage_frame(Venue(width=400, depth=300, landmarks=[Landmark(kind="stage", x=x, y=y, w=w, h=h)]))
        assert f is not None and f.facing == facing
        gx, gy = f.to_global(0, 10)
        assert rect_at(x, y, w, h).x0 <= 2 * f.ox <= rect_at(x, y, w, h).x1 or facing in "EW"
        assert f.to_local(gx, gy) == (0, 10)
        assert f.mirror(*f.mirror(gx + 3, gy)) == (gx + 3, gy)
