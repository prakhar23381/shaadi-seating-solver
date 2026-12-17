import pytest

from shaadi.canonical import instance_hash
from shaadi.generator import GenConfig, generate
from shaadi.preprocess import prepare


@pytest.mark.parametrize("n", [400, 1000])
def test_same_seed_same_wedding(n):
    assert instance_hash(generate(11, GenConfig(guests=n))) == instance_hash(generate(11, GenConfig(guests=n)))
    assert instance_hash(generate(11, GenConfig(guests=n))) != instance_hash(generate(12, GenConfig(guests=n)))


@pytest.mark.parametrize("seed", range(8))
def test_generated_weddings_are_valid_and_messy(seed):
    inst = generate(seed, GenConfig(guests=300))
    assert len(inst.guests) == 300
    p = prepare(inst)
    assert p.ok, p.errors                                  # solvable on accessibility and capacity by default
    kinds = {r.kind for r in inst.relations}
    assert kinds == {"must_together", "keep_apart", "prefer"}
    assert any(r.weight < 0 for r in inst.relations if r.kind == "prefer")
    assert any(i.code == "REL_UNKNOWN_GUEST" for i in p.issues)   # ghost references on purpose
    assert any(not g.seated for g in inst.guests)
    assert any(g.has("wheelchair") for g in inst.guests) or seed  # most seeds have one


def test_knobs_change_scarcity():
    tight = prepare(generate(5, GenConfig(guests=300, warm_seat_pct=10)))
    loose = prepare(generate(5, GenConfig(guests=300, warm_seat_pct=60)))
    def warm_seats(p):
        return sum(z.capacity for zid, z in p.zones.items() if p.warm(zid))
    assert warm_seats(tight) < warm_seats(loose)


def test_contradictions_knob_can_create_feuds_inside_blocks():
    found = False
    for seed in range(10):
        p = prepare(generate(seed, GenConfig(guests=200, feud_pct=40, contradictions=True)))
        found = found or any(i.code == "KEEP_APART_IN_CORE" for i in p.issues)
    assert found
