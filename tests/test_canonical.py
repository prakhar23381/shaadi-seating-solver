import random

from shaadi.canonical import canonicalize, instance_hash, plan_hash
from shaadi.generator import GenConfig, generate


def shuffled(inst, seed):
    rng = random.Random(seed)
    gs, rs, zs, hs = list(inst.guests), list(inst.relations), list(inst.venue.zones), list(inst.venue.heaters)
    for xs in (gs, rs, zs, hs):
        rng.shuffle(xs)
    # also flip the order of symmetric pairs
    rs = [r.model_copy(update={"a": r.b, "b": r.a}) if r.kind != "prefer" and rng.random() < 0.5 else r for r in rs]
    return inst.model_copy(update={"guests": gs, "relations": rs,
                                   "venue": inst.venue.model_copy(update={"zones": zs, "heaters": hs})})


def test_shuffled_input_has_the_same_hash():
    inst = generate(3, GenConfig(guests=150))
    h = instance_hash(inst)
    for seed in range(5):
        assert instance_hash(shuffled(inst, seed)) == h


def test_names_and_notes_do_not_change_the_hash(small):
    renamed = small.model_copy(update={"guests": [g.model_copy(update={"name": g.name + " ji", "notes": "x"})
                                                  for g in small.guests]})
    assert instance_hash(renamed) == instance_hash(small)


def test_decision_fields_change_the_hash(small):
    older = small.model_copy(update={"guests": [g.model_copy(update={"age": 90}) if g.id == "rohan" else g
                                                for g in small.guests]})
    assert instance_hash(older) != instance_hash(small)


def test_duplicate_relations_are_merged(small):
    doubled = small.model_copy(update={"relations": small.relations + small.relations})
    assert len(canonicalize(doubled).relations) == len(small.relations)
    assert instance_hash(doubled) == instance_hash(small)


def test_plan_hash_ignores_key_order():
    assert plan_hash({"a": "Z1", "b": "Z2"}) == plan_hash({"b": "Z2", "a": "Z1"})
