from conftest import make_instance

from shaadi.events import EventLog
from shaadi.model import Settings
from shaadi.preprocess import prepare


def codes(prep):
    return {i.code for i in prep.issues}


def test_cores_tiers_and_half_seats(small):
    p = prepare(small)
    assert p.ok
    core = p.cores[[c.id for c in p.cores].index(p.core_of["dada"])]
    assert core.members == ("dada", "dadi")
    assert core.half_seats == 3 + 2                    # wheelchair 3 half-seats, adult 2
    assert core.wheelchair and not core.critical
    assert p.tiers["nani"] == 1 and p.tiers["dada"] == 2 and p.tiers["rohan"] == 3
    assert p.core_of["rohan"] != p.core_of["x"]       # a preference is not a must-together


def test_events_for_blocks_tiers_and_warmth(small):
    log = EventLog("t")
    prepare(small, log)
    kinds = [e.kind for e in log.events]
    assert "core.formed" in kinds and "tiers" in kinds and "summary" in kinds
    assert [e.seq for e in log.events] == list(range(1, len(log.events) + 1))


def test_keep_apart_inside_core_is_an_error(small):
    bad = small.model_copy(update={"relations": small.relations + [
        small.relations[0].model_copy(update={"kind": "keep_apart"})]})
    p = prepare(bad)
    assert "KEEP_APART_IN_CORE" in codes(p) and not p.ok


def test_core_bigger_than_every_zone():
    inst = make_instance(
        guests=[{"id": f"g{i}", "name": f"G{i}"} for i in range(5)],
        zones=[{"id": "Z", "capacity": 4}],
        relations=[{"a": f"g{i}", "b": f"g{i + 1}", "kind": "must_together"} for i in range(4)])
    p = prepare(inst)
    assert {"CORE_TOO_BIG", "OVER_CAPACITY"} <= codes(p)


def test_over_capacity_says_how_many_seats_to_add():
    inst = make_instance(guests=[{"id": f"g{i}", "name": f"G{i}"} for i in range(7)], zones=[{"id": "Z", "capacity": 4}])
    msg = next(i.message for i in prepare(inst).issues if i.code == "OVER_CAPACITY")
    assert "add 3 more seats" in msg


def test_wheelchair_needs_an_accessible_zone():
    inst = make_instance(guests=[{"id": "a", "name": "A", "flags": ["wheelchair"]}], zones=[{"id": "Z", "capacity": 4}])
    assert "NO_ACCESSIBLE_ZONE" in codes(prepare(inst))


def test_pins_checked_before_solving(small):
    gs = [g.model_copy(update={"pinned_zone": "C"}) if g.id in ("nani", "dada") else g for g in small.guests]
    p = prepare(small.model_copy(update={"guests": gs}))
    assert {"PIN_COLD_CRITICAL", "PIN_INACCESSIBLE"} <= codes(p)
    gs = [g.model_copy(update={"pinned_zone": "W" if g.id == "dada" else "C"}) if g.id in ("dada", "dadi") else g
          for g in small.guests]
    assert "PIN_SPLIT_CORE" in codes(prepare(small.model_copy(update={"guests": gs})))
    gs = [g.model_copy(update={"pinned_zone": "NOPE"}) if g.id == "x" else g for g in small.guests]
    assert "PIN_BAD_ZONE" in codes(prepare(small.model_copy(update={"guests": gs})))
    gs = [g.model_copy(update={"pinned_zone": "W"}) if g.id in ("nani", "chachi") else g for g in small.guests]
    assert "PIN_KEEP_APART" in codes(prepare(small.model_copy(update={"guests": gs})))


def test_no_warm_zone_when_someone_must_be_warm():
    inst = make_instance(guests=[{"id": "n", "name": "Nani", "age": 85}], zones=[{"id": "Z", "capacity": 4}])
    assert "NO_WARM_ZONE" in codes(prepare(inst))
    soft = inst.model_copy(update={"settings": Settings(critical_hard=False)})
    assert prepare(soft).ok


def test_bad_relations_are_dropped_with_warnings(small):
    rels = small.relations + [
        small.relations[2].model_copy(update={"b": "ghost"}),
        small.relations[2].model_copy(update={"b": "rohan"}),
    ]
    p = prepare(small.model_copy(update={"relations": rels}))
    assert {"REL_UNKNOWN_GUEST", "REL_SELF"} <= codes(p) and p.ok
    assert len(p.relations) == 3


def test_declined_guests_are_not_seated_and_their_rules_vanish(small):
    gs = [g.model_copy(update={"rsvp": "declined"}) if g.id == "chachi" else g for g in small.guests]
    p = prepare(small.model_copy(update={"guests": gs}))
    assert "chachi" not in p.seated
    assert all(r.kind != "keep_apart" for r in p.relations)


def test_duplicate_guest_ids(small):
    p = prepare(small.model_copy(update={"guests": small.guests + [small.guests[0]]}))
    assert "DUPLICATE_ID" in codes(p)


def test_must_be_warm_and_wheelchair_needs_a_zone_that_is_both():
    inst = make_instance(guests=[{"id": "n", "name": "Nani", "age": 85, "flags": ["wheelchair"]}],
                         zones=[{"id": "W", "capacity": 4, "indoor": True}, {"id": "A", "capacity": 4, "accessible": True}])
    assert "NO_WARM_ACCESSIBLE_ZONE" in codes(prepare(inst))
