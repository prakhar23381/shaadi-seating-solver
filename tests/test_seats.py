"""Seats within a table: the small exact solve that runs after guests have their tables."""
from itertools import permutations

import json
from pathlib import Path

from shaadi.model import Guest, Instance, Landmark, Relation, Venue, Zone
from shaadi.preprocess import prepare
from shaadi.seats import (EXACT_UP_TO, _costs, _pairs, chair_spots, neighbours, seat_plan, seat_table, table_of)

ROOT = Path(__file__).resolve().parents[1]


def table(guests, relations=(), landmarks=(), cap=8, w=18, h=0, zid="T1") -> Instance:
    z = Zone(id=zid, name="Table 1", capacity=cap, x=100, y=100, w=w, h=h)
    return Instance(guests=list(guests), relations=list(relations),
                    venue=Venue(zones=[z], landmarks=list(landmarks)))


def g(i, **kw):
    return Guest(id=i, name=kw.pop("name", i.upper()), **kw)


def together(a, b):
    return Relation(a=a, b=b, kind="must_together")


def side_by_side(inst, ts, a, b):
    adj = neighbours(inst.venue.zones[0], ts.chairs)
    pa, pb = ts.seat[a] - 1, ts.seat[b] - 1
    return tuple(sorted((pa, pb))) in adj


STAGE_N = Landmark(kind="stage", x=100, y=10, w=60, h=10)
DOOR_S = Landmark(kind="entrance", x=100, y=190, w=20, h=2)
DJ_E = Landmark(kind="dj", x=190, y=100, w=10, h=10)


def test_round_chairs_start_at_the_top_and_go_clockwise():
    z = Zone(id="T", capacity=4, x=0, y=0, w=10)
    (x0, y0), (x1, y1), (x2, y2), (x3, y3) = chair_spots(z, 4)
    assert abs(x0) < 1e-9 and y0 < 0            # north
    assert x1 > 0 and abs(y1) < 1e-9            # east (y grows south, so clockwise on screen)
    assert y2 > 0 and x3 < 0
    assert neighbours(z, 4) == [(0, 1), (0, 3), (1, 2), (2, 3)]


def test_long_table_neighbours_are_along_each_side_not_across():
    z = Zone(id="L", kind="long_table", capacity=7, x=0, y=0, w=24, h=8)
    adj = neighbours(z, 7)
    assert (0, 1) in adj and (3, 4) in adj and (2, 6) in adj and (5, 6) in adj
    assert (0, 3) not in adj and (2, 3) not in adj        # across the table / across the corner


def test_every_guest_gets_one_chair_and_the_plan_is_untouched():
    guests = [g(f"p{i}") for i in range(7)]
    inst = table(guests)
    plan = {x.id: "T1" for x in guests}
    before = dict(plan)
    ts = seat_plan(inst, plan).tables["T1"]
    assert plan == before
    assert sorted(ts.seat) == sorted(plan)
    assert len(set(ts.seat.values())) == 7 and all(1 <= c <= 8 for c in ts.seat.values())


def test_couples_sit_side_by_side_and_a_feud_does_not():
    guests = [g(f"p{i}") for i in range(8)]
    rel = [together("p0", "p5"), together("p2", "p7"), Relation(a="p1", b="p3", kind="prefer", weight=-4),
           Relation(a="p1", b="p6", kind="prefer", weight=3)]
    inst = table(guests, rel)
    ts = seat_plan(inst, {x.id: "T1" for x in guests}).tables["T1"]
    assert side_by_side(inst, ts, "p0", "p5") and side_by_side(inst, ts, "p2", "p7")
    assert not side_by_side(inst, ts, "p1", "p3")
    assert side_by_side(inst, ts, "p1", "p6")
    assert "beside P5 (must sit together)" in ts.why["p0"]


def test_wheelchair_user_sits_nearest_the_entrance_with_room_and_the_carer_beside():
    guests = [g("w", flags=["wheelchair"], age=78), g("c")] + [g(f"p{i}") for i in range(4)]
    inst = table(guests, [together("w", "c")], [DOOR_S, STAGE_N])
    ts = seat_plan(inst, {x.id: "T1" for x in guests}).tables["T1"]
    assert ts.seat["w"] == 5                                   # chair 5 of 8 is due south, toward the door
    assert side_by_side(inst, ts, "w", "c")
    other = [j for j in (3, 5) if j != ts.seat["c"] - 1]       # 0-based chairs beside chair 5
    assert other[0] + 1 not in ts.seat.values()                # the other side is left empty
    assert ts.why["w"][0] == "wheelchair space nearest the entrance"


def test_baby_sits_on_a_parents_lap_on_the_quiet_side():
    guests = [g("mum", household="H", age=29), g("dad", household="H", age=31),
              g("baby", household="H", flags=["infant"], age=0)] + [g(f"p{i}") for i in range(5)]
    inst = table(guests, [together("mum", "baby")], [DJ_E])
    ts = seat_plan(inst, {x.id: "T1" for x in guests}).tables["T1"]
    assert ts.lap == {"baby": "mum"} and "baby" not in ts.seat
    assert ts.why["baby"] == ["on MUM's lap"]
    x, _ = chair_spots(inst.venue.zones[0], ts.chairs)[ts.seat["mum"] - 1]
    assert x < 100                                             # the DJ is east; mum sits on the west side
    assert side_by_side(inst, ts, "mum", "dad")                # same household


def test_elders_face_the_stage_across_the_table():
    guests = [g("nani", age=84), g("nana", age=86)] + [g(f"p{i}") for i in range(6)]
    inst = table(guests, [], [STAGE_N])
    ts = seat_plan(inst, {x.id: "T1" for x in guests}).tables["T1"]
    spots = chair_spots(inst.venue.zones[0], ts.chairs)
    for e in ("nani", "nana"):
        assert spots[ts.seat[e] - 1][1] > 100                  # south side: the stage is in front of them
        assert "faces the stage" in ts.why[e]


def test_same_answer_whatever_order_the_guests_come_in():
    guests = [g("w", flags=["wheelchair"]), g("a", household="H"), g("b", household="H"), g("c", age=70),
              g("d"), g("e", household="H")]
    rel = [together("a", "d")]
    one = seat_plan(table(guests, rel, [DOOR_S, STAGE_N]), {x.id: "T1" for x in guests})
    two = seat_plan(table(list(reversed(guests)), list(reversed(rel)), [DOOR_S, STAGE_N]),
                    {x.id: "T1" for x in reversed(guests)})
    assert one == two


def test_small_tables_are_optimal_need_then_friends_then_rest():
    """Brute force every seating of a 6-chair table and compare the best (need, friends, rest) with the solver's."""
    guests = [g("w", flags=["wheelchair"], age=70), g("c", household="H"), g("a", household="H", age=81),
              g("b"), g("d", flags=["pregnant"])]
    rel = [together("w", "c"), Relation(a="b", b="d", kind="prefer", weight=2),
           Relation(a="a", b="b", kind="prefer", weight=-3)]
    inst = table(guests, rel, [DOOR_S, STAGE_N, DJ_E], cap=6)
    prep = prepare(inst)
    plan = {x.id: "T1" for x in guests}
    t = table_of(prep, plan, "T1")
    must, want = _pairs(t, prep)
    need_c, rest_c, _, _ = _costs(t, prep, inst.venue.landmarks)
    adj = set(t.adj)

    def nb(p, q):
        return tuple(sorted((p, q))) in adj

    def score(pos):
        big = 1 + sum(max(c) for c in need_c.values())
        need = sum(need_c[x][pos[x]] for x in t.sitting)
        need += big * (len(t.sitting) + 1) * sum(not nb(pos[a], pos[b]) for a, b in must)
        taken = set(pos.values())
        for x in t.sitting:
            if prep.guests[x].has("wheelchair") and len(t.sitting) < t.n:
                beside = [j for j in range(t.n) if nb(pos[x], j)]
                need += big * all(j in taken for j in beside)
        friends = -sum(w for (a, b), w in want.items() if nb(pos[a], pos[b]))
        rest = sum(rest_c[x][pos[x]] for x in t.sitting)
        return need, friends, rest

    best = min(score(dict(zip(t.sitting, p))) for p in permutations(range(t.n), len(t.sitting)))
    ts = seat_table(prep, plan, "T1")
    assert tuple(ts.score) == best
    assert score({x: c - 1 for x, c in ts.seat.items()}) == best


def test_long_rows_are_filled_in_order_with_wheelchairs_at_the_entrance_end():
    n = EXACT_UP_TO + 6
    guests = [g(f"p{i:02d}") for i in range(n - 1)] + [g("w", flags=["wheelchair"])]
    inst = table(guests, [], [Landmark(kind="entrance", x=230, y=100)], cap=n, w=200, h=8)
    ts = seat_plan(inst, {x.id: "T1" for x in guests}).tables["T1"]
    assert not ts.exact
    assert len(set(ts.seat.values())) == n
    spots = chair_spots(inst.venue.zones[0], ts.chairs)
    assert spots[ts.seat["w"] - 1][0] == max(p[0] for p in spots)   # the end nearest the door


def test_demo_wedding_seats_everyone_quickly():
    inst = Instance.model_validate(json.loads((ROOT / "web/public/demo/instance.json").read_text()))
    plan = json.loads((ROOT / "web/public/demo/plan.json").read_text())["assignment"]
    sp = seat_plan(inst, plan)
    placed = {x for t in sp.tables.values() for x in (*t.seat, *t.lap)}
    assert placed == set(plan)
    assert all(t.exact for t in sp.tables.values())
    for t in sp.tables.values():
        assert len(set(t.seat.values())) == len(t.seat)
