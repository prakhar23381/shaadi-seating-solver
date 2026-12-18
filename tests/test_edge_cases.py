"""The solver-side rows of the edge-case catalogue (PLAN.md §6.6), one named test each.

Rows covered elsewhere: empty/all-declined and 0 heaters (test_solve), keep-apart inside a block, block bigger than
any zone, over capacity, pins and duplicate ids (test_preprocess), feud cycles and warm shortages (test_diagnose),
plan lifecycle and stale results (test_plans). Input/parser/privacy rows belong to later phases.
"""
import pytest
from conftest import make_instance

from shaadi.actions import SetHeater, SetRsvp, apply_actions
from shaadi.canonical import canonicalize
from shaadi.diagnose import diagnose
from shaadi.generator import GenConfig, generate
from shaadi.model import Plan, Settings, Wind
from shaadi.plans import PlanBook
from shaadi.preprocess import prepare
from shaadi.solve import SolverParams, solve
from shaadi.verify import verify

TINY = SolverParams(budget_warmth=5, budget_social=5, budget_rest=5, budget_moves=5)
FAST = SolverParams(budget_warmth=2, budget_social=2, budget_rest=1, budget_moves=2,
                    lns_iters_social=30, lns_iters_rest=10, lns_iters_moves=30)


def ok(inst, r):
    assert r.status in ("optimal", "feasible"), r.status
    rep = verify(inst, r.plan)
    assert rep.ok, rep.violations
    return rep


# --------------------------------------------------------------------------------------------------------- size
def test_one_guest():
    inst = make_instance([{"id": "a", "name": "A"}], [{"id": "T", "capacity": 1}])
    r = solve(inst, TINY)
    ok(inst, r)
    assert r.assignment == {"a": "T"}


def test_zero_zones_is_refused_with_a_reason():
    inst = make_instance([{"id": "a", "name": "A"}], [])
    r = solve(inst, TINY)
    assert r.status == "invalid_input"
    assert any(i.code == "OVER_CAPACITY" for i in r.issues)


def test_exactly_full_venue():
    inst = make_instance([{"id": f"g{i}", "name": f"G{i}"} for i in range(6)],
                         [{"id": "T1", "capacity": 2}, {"id": "T2", "capacity": 4}])
    r = solve(inst, TINY)
    ok(inst, r)
    assert sorted(list(r.assignment.values()).count(z) for z in ("T1", "T2")) == [2, 4]


# ---------------------------------------------------------------------------------------- households and blocks
def test_household_bigger_than_any_zone_is_split_with_fewest_broken_pairs():
    fam = [{"id": f"s{i}", "name": f"Sharma {i}", "household": "sharma"} for i in range(6)]
    inst = make_instance(fam, [{"id": "T1", "capacity": 4}, {"id": "T2", "capacity": 4}],
                         settings=Settings(min_fill_pct=0))
    r = solve(inst, TINY)
    ok(inst, r)
    counts = sorted(list(r.assignment.values()).count(z) for z in ("T1", "T2"))
    assert counts == [2, 4]                       # 4+2 keeps 7 pairs together; 3+3 would keep only 6


def test_household_of_one_is_fine():
    inst = make_instance([{"id": "a", "name": "A", "household": "solo"}, {"id": "b", "name": "B"}],
                         [{"id": "T", "capacity": 2}])
    ok(inst, solve(inst, TINY))


def test_plus_one_with_unknown_host_is_reported():
    inst = make_instance([{"id": "p", "name": "Guest of Ravi", "plus_one_of": "ravi"}], [{"id": "T", "capacity": 2}])
    prep = prepare(inst)
    assert any(i.code == "PLUS_ONE_UNKNOWN" for i in prep.issues)


# ------------------------------------------------------------------------------------------------ accessibility
def test_wheelchair_user_and_caregiver_sit_together_in_an_accessible_zone():
    inst = make_instance(
        [{"id": "dada", "name": "Dada", "flags": ["wheelchair"]}, {"id": "care", "name": "Carer"},
         {"id": "x", "name": "X"}],
        [{"id": "A", "capacity": 3, "accessible": True}, {"id": "B", "capacity": 4}],
        relations=[{"a": "dada", "b": "care", "kind": "must_together"}])
    r = solve(inst, TINY)
    ok(inst, r)
    assert r.assignment["dada"] == r.assignment["care"] == "A"


def test_wheelchair_half_seats_overflow_one_zone_and_use_another():
    # 3 wheelchairs = 9 half-seats; each accessible zone holds 8
    inst = make_instance([{"id": f"w{i}", "name": f"W{i}", "flags": ["wheelchair"]} for i in range(3)],
                         [{"id": "A1", "capacity": 4, "accessible": True},
                          {"id": "A2", "capacity": 4, "accessible": True}],
                         settings=Settings(min_fill_pct=0))
    r = solve(inst, TINY)
    ok(inst, r)
    assert len(set(r.assignment.values())) == 2


# ------------------------------------------------------------------------------------------------------- warmth
def test_everyone_equal_need_breaks_ties_deterministically():
    inst = make_instance([{"id": f"g{i}", "name": f"G{i}"} for i in range(6)],
                         [{"id": "W", "capacity": 3, "indoor": True}, {"id": "C", "capacity": 3, "x": 300}])
    a = solve(inst, TINY)
    b = solve(canonicalize(inst.model_copy(update={"guests": list(reversed(inst.guests))})), TINY)
    assert a.manifest.plan_hash == b.manifest.plan_hash


def test_all_heaters_fail():
    inst = generate(3, GenConfig(guests=80, warm_seat_pct=60))
    inst = inst.model_copy(update={"settings": inst.settings.model_copy(update={"critical_hard": False})})
    r = solve(inst, FAST)
    failed, _ = apply_actions(inst, [SetHeater(heater=h.id, status="failed") for h in inst.venue.heaters])
    prep = prepare(failed)
    assert all(failed.venue.zones[i].indoor for i, z in enumerate(failed.venue.zones)
               if z.id in prep.zones and prep.warm(z.id) and not z.sheltered)   # no heaters: only indoor is warm
    r2 = solve(failed, FAST, anchor=r.plan)
    rep = ok(failed, r2)
    assert not rep.improvements                              # no single move or swap warms anyone more needy
    assert r2.objective["warm_tier1"] >= solve(failed, FAST).objective["warm_tier1"]


def test_all_heaters_fail_with_critical_hard_gives_a_conflict_or_a_warm_plan():
    inst = generate(3, GenConfig(guests=80, warm_seat_pct=25))
    failed, _ = apply_actions(inst, [SetHeater(heater=h.id, status="failed") for h in inst.venue.heaters])
    r = solve(failed, FAST)
    if r.status in ("optimal", "feasible"):
        ok(failed, r)
    else:
        d = diagnose(failed)
        assert d.status in ("conflict", "invalid_input")
        assert d.message


def test_wind_flip_and_moved_heater_change_warmth_and_resolve_cleanly():
    inst = generate(6, GenConfig(guests=80))
    r = solve(inst, FAST)
    flipped = inst.model_copy(update={"venue": inst.venue.model_copy(update={"wind": Wind(direction="S", strength=3)})})
    ok(flipped, solve(flipped, FAST, anchor=r.plan))
    h = inst.venue.heaters[0]
    for dx in (60, 400):
        moved = inst.model_copy(update={"venue": inst.venue.model_copy(update={
            "heaters": [h.model_copy(update={"x": h.x + dx})] + inst.venue.heaters[1:]})})
        r2 = solve(moved, FAST, anchor=r.plan)
        if r2.status == "invalid_input":     # e.g. a must-be-warm guest lost their only warm zone: said up front
            assert any(i.severity == "error" for i in r2.issues)
        else:
            ok(moved, r2)


# -------------------------------------------------------------------------------------------------- preferences
def test_wants_to_sit_with_self_is_dropped():
    inst = make_instance([{"id": "a", "name": "A"}], [{"id": "T", "capacity": 2}],
                         relations=[{"a": "a", "b": "a", "kind": "prefer", "weight": 3}])
    assert any(i.code == "REL_SELF" for i in prepare(inst).issues)
    ok(inst, solve(inst, TINY))


def test_like_versus_dislike_hard_rule_wins():
    inst = make_instance([{"id": "a", "name": "A"}, {"id": "b", "name": "B"}],
                         [{"id": "T1", "capacity": 2}, {"id": "T2", "capacity": 2}],
                         relations=[{"a": "a", "b": "b", "kind": "prefer", "weight": 5},
                                    {"a": "b", "b": "a", "kind": "keep_apart"}])
    r = solve(inst, TINY)
    ok(inst, r)
    assert r.assignment["a"] != r.assignment["b"]


def test_preference_cycle_is_fine():
    inst = make_instance([{"id": c, "name": c.upper()} for c in "abc"], [{"id": "T", "capacity": 3}],
                         relations=[{"a": "a", "b": "b", "kind": "prefer", "weight": 3},
                                    {"a": "b", "b": "c", "kind": "prefer", "weight": 3},
                                    {"a": "c", "b": "a", "kind": "prefer", "weight": 3}])
    r = solve(inst, TINY)
    ok(inst, r)
    assert len(set(r.assignment.values())) == 1


def test_everyone_wants_the_brides_table():
    guests = [{"id": "bride", "name": "Bride", "pinned_zone": "B"}] + \
        [{"id": f"g{i}", "name": f"G{i}"} for i in range(9)]
    rels = [{"a": f"g{i}", "b": "bride", "kind": "prefer", "weight": 5} for i in range(9)]
    inst = make_instance(guests, [{"id": "B", "capacity": 4}, {"id": "T1", "capacity": 4},
                                  {"id": "T2", "capacity": 4}], relations=rels)
    r = solve(inst, TINY)
    ok(inst, r)
    assert list(r.assignment.values()).count("B") == 4


# ----------------------------------------------------------------------------------------------------- identity
def test_two_guests_with_the_same_name_are_different_people():
    inst = make_instance([{"id": "a", "name": "Priya Sharma"}, {"id": "b", "name": "Priya Sharma"}],
                         [{"id": "T1", "capacity": 1}, {"id": "T2", "capacity": 1}])
    r = solve(inst, TINY)
    ok(inst, r)
    assert r.assignment["a"] != r.assignment["b"]


def test_unicode_emoji_and_quotes_in_names_do_not_change_the_plan():
    base = [{"id": "a", "name": "A"}, {"id": "b", "name": "B"}, {"id": "c", "name": "C"}]
    fancy = [{"id": "a", "name": "सुनीता शर्मा"}, {"id": "b", "name": "Bunty 🎉 \"Jr\""},
             {"id": "c", "name": "O'Brien, Ma'am"}]
    zones = [{"id": "T1", "capacity": 2, "indoor": True}, {"id": "T2", "capacity": 2}]
    rels = [{"a": "a", "b": "b", "kind": "prefer", "weight": 2}]
    r1 = solve(make_instance(base, zones, rels), TINY)
    r2 = solve(make_instance(fancy, zones, rels), TINY)
    assert r1.assignment == r2.assignment


# ------------------------------------------------------------------------------------------------ RSVP dynamics
def test_maybe_guests_are_seated():
    inst = make_instance([{"id": "a", "name": "A", "rsvp": "maybe"}, {"id": "b", "name": "B", "rsvp": "pending"}],
                         [{"id": "T", "capacity": 2}])
    r = solve(inst, TINY)
    ok(inst, r)
    assert set(r.assignment) == {"a", "b"}


def test_burst_of_20_late_rsvps_gives_one_acceptable_proposal():
    inst = generate(31, GenConfig(guests=150))
    r = solve(inst, FAST)
    book = PlanBook()
    book.accept(book.propose(inst, r, "initial").version)
    late = sorted(g.id for g in inst.guests if g.rsvp == "declined")[:20]
    cur = inst
    for i in range(0, len(late), 5):              # four batches arrive while solving
        cur, _ = apply_actions(cur, [SetRsvp(guests=late[i:i + 5], rsvp="confirmed")])
        book.propose(cur, solve(cur, FAST, anchor=book.accepted.plan), f"late RSVPs batch {i // 5 + 1}")
    proposals = [p for p in book.versions if p.status == "proposed"]
    assert len(proposals) == 1 and proposals[0] is book.versions[-1]
    book.accept(proposals[0].version)
    assert set(late) <= set(book.accepted.assignment)


# ------------------------------------------------------------------------------------------------ solver limits
def test_budget_ends_with_an_incumbent_and_reports_the_gap():
    inst = generate(2026, GenConfig(guests=400))
    r = solve(inst, SolverParams(budget_warmth=0.5, budget_social=0.2, budget_rest=0.2, lns_iters_social=5,
                                 lns_iters_rest=0, lns_iters_warmth=0))
    ok(inst, r)
    assert r.status == "feasible"
    assert any(s.bound is not None and s.value is not None and s.bound >= s.value for s in r.stages)


def test_no_incumbent_falls_back_to_greedy():
    inst = generate(2026, GenConfig(guests=400))
    r = solve(inst, SolverParams(budget_warmth=1e-4, budget_social=1e-4, budget_rest=1e-4,
                                 lns_iters_warmth=0, lns_iters_social=0, lns_iters_rest=0))
    ok(inst, r)
    assert r.stages[0].from_greedy or r.stages[0].solutions > 0


def test_wall_clock_safety_stop_marks_the_plan_not_reproducible():
    inst = generate(2026, GenConfig(guests=400))
    r = solve(inst, SolverParams(wall_clock_safety_s=0.05, lns_iters_social=0, lns_iters_rest=0,
                                 lns_iters_warmth=0))
    assert r.manifest.reproducible is False
    if r.assignment:
        assert verify(inst, Plan(assignment=r.assignment), check_local=False).ok


@pytest.mark.slow
def test_1500_guests():
    inst = generate(2026, GenConfig(guests=1500))
    r = solve(inst)
    rep = verify(inst, r.plan, check_local=False)
    assert rep.ok


def test_negative_objective_is_rounded_not_truncated():
    """Regression: CP-SAT reported -0.9999999999999998 for a social score of -1; int() made it 0 and the lock
    'social >= 0' made the next stage infeasible."""
    inst = make_instance(
        [{"id": f"g{i}", "name": f"G{i}", "age": 4, **({"household": "h1"} if i in (1, 2) else {})} for i in range(6)],
        [{"id": "Z0", "capacity": 2}, {"id": "Z1", "capacity": 4, "x": 70}],
        relations=[{"a": "g0", "b": "g1", "kind": "must_together"},
                   {"a": "g0", "b": "g1", "kind": "prefer", "weight": -1},
                   {"a": "g0", "b": "g1", "kind": "prefer", "weight": -3}],
        settings=Settings(critical_hard=False, min_fill_pct=0))
    r = solve(inst, TINY)
    ok(inst, r)
    assert r.objective["social"] == -1
