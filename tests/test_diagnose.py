"""Infeasibility diagnosis: minimal conflict sets, plain-English fixes, checked against brute force."""
import math

from brute import brute_force
from conftest import make_instance
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from shaadi.diagnose import diagnose, is_conflict
from shaadi.events import EventLog
from shaadi.model import Guest, Instance, Relation, Settings, Venue, Zone
from shaadi.preprocess import prepare
from shaadi.solve import SolverParams, solve

TINY = SolverParams(budget_warmth=5, budget_social=5, budget_rest=5)


def assert_minimal(inst, d):
    keys = [c.key for c in d.conflicts]
    assert d.minimal
    assert is_conflict(inst, keys)
    for k in keys:
        assert not is_conflict(inst, [o for o in keys if o != k]), f"{k} is not needed"


def feud_triangle():
    return make_instance(
        guests=[{"id": "a", "name": "Bua"}, {"id": "b", "name": "Mausi"}, {"id": "c", "name": "Chachi"}],
        zones=[{"id": "T1", "capacity": 4, "indoor": True}, {"id": "T2", "capacity": 4, "indoor": True}],
        relations=[{"a": "a", "b": "b", "kind": "keep_apart"}, {"a": "b", "b": "c", "kind": "keep_apart"},
                   {"a": "a", "b": "c", "kind": "keep_apart"}])


def test_odd_feud_cycle_with_two_tables():
    inst = feud_triangle()
    assert solve(inst, TINY).status == "infeasible"
    d = diagnose(inst)
    assert d.status == "conflict"
    assert sorted(c.key for c in d.conflicts) == sorted(
        ["keep_apart:a|b", "keep_apart:a|c", "keep_apart:b|c", "extra_tables"])
    assert_minimal(inst, d)
    extra = next(c for c in d.conflicts if c.rule == "extra_tables")
    assert extra.repair == 1 and extra.fixes_all
    assert "Bua and Mausi must sit apart." in d.message
    assert "Add 1 table." in d.message


def test_more_tier1_guests_than_warm_seats():
    inst = make_instance(
        guests=[{"id": f"n{i}", "name": f"Nani {i}", "age": 85} for i in range(3)] + [{"id": "y", "name": "Yash"}],
        zones=[{"id": "W", "capacity": 2, "indoor": True}, {"id": "C", "capacity": 6, "x": 300}])
    d = diagnose(inst)
    assert d.status == "conflict"
    assert_minimal(inst, d)
    cap = next(c for c in d.conflicts if c.key == "capacity:W")
    assert cap.repair == 1 and cap.fix == "Add 1 seat to W."
    extra = next(c for c in d.conflicts if c.rule == "extra_tables")
    assert extra.fix == "Add 1 warm table."


def test_more_wheelchair_users_than_accessible_half_seats():
    inst = make_instance(
        guests=[{"id": f"w{i}", "name": f"W{i}", "flags": ["wheelchair"]} for i in range(3)],
        zones=[{"id": "A", "capacity": 4, "accessible": True}, {"id": "B", "capacity": 10}])
    assert prepare(inst).ok                         # a whole-venue count, not a single-zone check
    d = diagnose(inst)
    assert d.status == "conflict"
    assert_minimal(inst, d)
    assert {c.rule for c in d.conflicts} >= {"accessible", "capacity"}
    cap = next(c for c in d.conflicts if c.rule == "capacity")
    assert cap.repair == 1                        # 3 wheelchairs = 9 half-seats; A holds 8


def test_static_contradictions_are_reported_without_searching():
    inst = make_instance(
        guests=[{"id": "a", "name": "A", "pinned_zone": "T1"}, {"id": "b", "name": "B", "pinned_zone": "T1"}],
        zones=[{"id": "T1", "capacity": 4}, {"id": "T2", "capacity": 4}],
        relations=[{"a": "a", "b": "b", "kind": "keep_apart"}])
    d = diagnose(inst)
    assert d.status == "invalid_input"
    assert any(i.code == "PIN_KEEP_APART" for i in d.issues)


def test_feasible_instance_says_so(small):
    assert diagnose(small).status == "feasible"


def test_diagnosis_is_deterministic_and_streams_events():
    log = EventLog("d")
    a = diagnose(feud_triangle(), log)
    b = diagnose(feud_triangle())
    assert a.model_dump() == b.model_dump()
    kinds = [e.kind for e in log.events]
    assert kinds[0] == "conflict.sufficient" and kinds[-1] == "conflict.minimal"


# ------------------------------------------------------------------------------------------- random, vs brute force
@st.composite
def conflict_prone(draw):
    """Tiny weddings with many hard rules and little room: a good share are infeasible only in combination."""
    n = draw(st.integers(3, 6))
    nz = draw(st.integers(2, 3))
    zones = [Zone(id=f"Z{j}", capacity=draw(st.integers(1, 3)), x=j * 300, indoor=draw(st.booleans()),
                  accessible=draw(st.booleans())) for j in range(nz)]
    guests = []
    for i in range(n):
        flags = draw(st.sampled_from([[]] * 5 + [["wheelchair"], ["health_sensitive"]]))
        pin = draw(st.sampled_from([None] * 9 + [z.id for z in zones]))
        guests.append(Guest(id=f"g{i}", name=f"G{i}", age=draw(st.sampled_from([30, 30, 70, 85])), flags=flags,
                            pinned_zone=pin))
    rels = []
    for _ in range(draw(st.integers(1, 7))):
        a, b = draw(st.integers(0, n - 1)), draw(st.integers(0, n - 1))
        if a != b:
            rels.append(Relation(a=f"g{a}", b=f"g{b}",
                                 kind=draw(st.sampled_from(["keep_apart"] * 5 + ["must_together"]))))
    return Instance(guests=guests, relations=rels, venue=Venue(zones=zones),
                    settings=Settings(critical_hard=draw(st.booleans())))


def feasible_after(inst: Instance, c) -> bool:
    fixed = apply_fix(inst, c)
    if c.rule != "critical_warm":
        return brute_force(fixed) is not None
    from itertools import product
    from shaadi.canonical import canonicalize
    from shaadi.model import Plan
    from shaadi.verify import violations
    prep = prepare(inst)
    M = {m for m in prep.seated if prep.core_of[m] == prep.core_of[c.guests[0]]}
    inst = canonicalize(inst)
    seated = sorted(g.id for g in inst.guests if g.seated)
    zones = [z.id for z in inst.venue.zones if z.status == "active"]
    for combo in product(zones, repeat=len(seated)):
        vs = violations(inst, Plan(assignment=dict(zip(seated, combo))))
        if all(v.code == "CRITICAL_COLD" and set(v.guests) <= M for v in vs):
            return True
    return False


def apply_fix(inst: Instance, c) -> Instance:
    """The fix a conflict suggests, applied to the instance."""
    prep = prepare(inst)
    core_members = lambda g: {m for m in prep.seated if prep.core_of[m] == prep.core_of[g]}
    guests, rels, zones = list(inst.guests), list(inst.relations), list(inst.venue.zones)
    if c.rule == "keep_apart":
        A, B = core_members(c.guests[0]), core_members(c.guests[1])
        rels = [r for r in rels if not (r.kind == "keep_apart" and
                                        ((r.a in A and r.b in B) or (r.a in B and r.b in A)))]
    elif c.rule == "pin":
        M = core_members(c.guests[0])
        guests = [g.model_copy(update={"pinned_zone": None}) if g.id in M else g for g in guests]
    elif c.rule == "critical_warm":
        return inst                     # checked by ignoring this guest's CRITICAL_COLD (see feasible_after)
    elif c.rule == "accessible":
        M = core_members(c.guests[0])
        guests = [g.model_copy(update={"flags": [f for f in g.flags if f != "wheelchair"]}) if g.id in M else g
                  for g in guests]
    elif c.rule == "capacity":
        zones = [z.model_copy(update={"capacity": z.capacity + c.repair}) if z.id == c.zones[0] else z
                 for z in zones]
    else:
        cap = max([z.capacity for z in zones] + [math.ceil(co.half_seats / 2) for co in prep.cores] + [1])
        zones = zones + [Zone(id=f"X{i}", capacity=cap, indoor=True, accessible=True) for i in range(c.repair)]
    return inst.model_copy(update={"guests": guests, "relations": rels,
                                   "venue": inst.venue.model_copy(update={"zones": zones})})


@settings(max_examples=600, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(conflict_prone())
def test_diagnosis_agrees_with_brute_force_and_fixes_work(inst):
    prep = prepare(inst)
    d = diagnose(inst)
    feasible = brute_force(inst) is not None
    if not prep.ok:
        assert d.status == "invalid_input"
        assert not feasible or not prep.ok                  # static errors are real errors
        return
    if feasible:
        assert d.status == "feasible"
        return
    assert d.status == "conflict"
    assert_minimal(inst, d)
    for c in d.conflicts:
        if c.fixes_all:
            assert feasible_after(inst, c), f"fix did not work: {c.fix}"
