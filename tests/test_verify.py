from conftest import make_instance

from shaadi.model import Plan
from shaadi.verify import OBJECTIVE_TERMS, verify

GOOD = {"nani": "W", "dada": "W", "dadi": "W", "rohan": "C", "chachi": "C", "x": "C"}


def vcodes(rep):
    return {v.code for v in rep.violations}


def test_good_plan_passes(small):
    rep = verify(small, Plan(assignment=GOOD))
    assert rep.ok, rep.violations
    assert list(rep.objective) == list(OBJECTIVE_TERMS)


def test_objective_by_hand(small):
    o = verify(small, Plan(assignment=GOOD)).objective
    # W is warm (indoor): nani (tier 1), dada + dadi (tier 2). C is cold.
    assert (o["warm_tier1"], o["warm_tier2"], o["warm_tier3"]) == (1, 2, 0)
    # rohan->x prefer +2 together in C; households: sharma = {nani, rohan} split, verma = {dada, dadi} together (+3)
    assert o["social"] == 2 + 3
    # lonely: nani (no tie in W), chachi (no tie in C); rohan-x tied, dada-dadi tied
    assert o["neg_lonely"] == -2
    # tidiness: W uses 2+3+2=7 of 8 half-seats, C uses 6 of 8: both >= 50%
    assert o["neg_tidiness"] == 0


def test_each_hard_rule_is_caught(small):
    cases = {
        "UNASSIGNED": {k: v for k, v in GOOD.items() if k != "x"},
        "SPLIT_TOGETHER": {**GOOD, "dadi": "C"},
        "KEEP_APART_SAME_ZONE": {**GOOD, "chachi": "W", "dadi": "W", "dada": "C"},
        "INACCESSIBLE": {**GOOD, "dada": "C", "dadi": "C", "rohan": "W", "x": "W"},
        "CRITICAL_COLD": {**GOOD, "nani": "C", "chachi": "W"},
        "OVER_CAPACITY": {**GOOD, "rohan": "W"},
        "UNKNOWN_ZONE": {**GOOD, "x": "Z99"},
        "UNKNOWN_GUEST": {**GOOD, "ghost": "C"},
    }
    for code, assignment in cases.items():
        assert code in vcodes(verify(small, Plan(assignment=assignment))), code


def test_pins_declined_and_unavailable_zones(small):
    gs = [g.model_copy(update={"pinned_zone": "W"}) if g.id == "x" else
          g.model_copy(update={"rsvp": "declined"}) if g.id == "chachi" else g for g in small.guests]
    inst = small.model_copy(update={"guests": gs})
    assert {"PIN_IGNORED", "DECLINED_SEATED"} <= vcodes(verify(inst, Plan(assignment=GOOD)))
    zs = [z.model_copy(update={"status": "unavailable"}) if z.id == "C" else z for z in small.venue.zones]
    inst = small.model_copy(update={"venue": small.venue.model_copy(update={"zones": zs})})
    assert "ZONE_UNAVAILABLE" in vcodes(verify(inst, Plan(assignment=GOOD)))


def test_local_optimality_finds_an_improving_move():
    inst = make_instance(
        guests=[{"id": "old", "name": "Old", "age": 70}, {"id": "young", "name": "Young", "age": 20}],
        zones=[{"id": "W", "capacity": 1, "indoor": True}, {"id": "C", "capacity": 1, "x": 500}])
    bad = verify(inst, Plan(assignment={"old": "C", "young": "W"}))
    assert bad.ok and bad.improvements
    assert bad.improvements[0].kind == "swap" and bad.improvements[0].gain == (0, 1, -1)
    good = verify(inst, Plan(assignment={"old": "W", "young": "C"}))
    assert good.ok and not good.improvements


def test_packing_can_force_lower_need_into_warm_seat():
    """One warm seat, a tier-2 couple who must sit together: a tier-3 single legitimately takes it."""
    inst = make_instance(
        guests=[{"id": "a", "name": "A", "age": 70}, {"id": "b", "name": "B", "age": 70},
                {"id": "c", "name": "C", "age": 20}],
        zones=[{"id": "W", "capacity": 1, "indoor": True}, {"id": "C", "capacity": 2, "x": 500}],
        relations=[{"a": "a", "b": "b", "kind": "must_together"}])
    rep = verify(inst, Plan(assignment={"a": "C", "b": "C", "c": "W"}))
    assert rep.ok and not rep.improvements


def test_keep_apart_blocks_a_swap():
    inst = make_instance(
        guests=[{"id": "old", "name": "Old", "age": 70}, {"id": "young", "name": "Young", "age": 20},
                {"id": "foe", "name": "Foe", "age": 40, "pinned_zone": "W"}],
        zones=[{"id": "W", "capacity": 2, "indoor": True}, {"id": "C", "capacity": 2, "x": 500}],
        relations=[{"a": "old", "b": "foe", "kind": "keep_apart"}])
    rep = verify(inst, Plan(assignment={"old": "C", "young": "W", "foe": "W"}))
    assert rep.ok and not rep.improvements
    # Without the pin, swapping Old with Foe is a legal improvement, and the checker finds it.
    free = inst.model_copy(update={"guests": [g.model_copy(update={"pinned_zone": None}) for g in inst.guests]})
    imp = verify(free, Plan(assignment={"old": "C", "young": "W", "foe": "W"})).improvements
    assert [(i.kind, sorted(i.guests)) for i in imp] == [("swap", ["foe", "old"])]
