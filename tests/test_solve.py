"""The solver against an independent oracle: brute force on tiny weddings, the verifier everywhere."""
import random

import pytest
from brute import brute_force
from conftest import make_instance
from hypothesis import HealthCheck, given, settings
from strategies import tiny_instances

from shaadi.canonical import plan_hash
from shaadi.events import EventLog
from shaadi.generator import GenConfig, generate
from shaadi.greedy import greedy
from shaadi.model import Plan
from shaadi.portfolio import run_portfolio
from shaadi.preprocess import prepare
from shaadi.solve import SolverParams, solve
from shaadi.verify import OBJECTIVE_TERMS, verify

TINY = SolverParams(budget_warmth=5, budget_social=5, budget_rest=5)
FAST = SolverParams(budget_warmth=2, budget_social=2, budget_rest=1, lns_iters_social=30, lns_iters_rest=10,
                    lns_iters_warmth=10)
HYP = settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.too_slow])


def vec(objective: dict) -> tuple:
    return tuple(objective[k] for k in OBJECTIVE_TERMS)


# --- correctness against brute force -----------------------------------------------------------------------------

@HYP
@given(tiny_instances())
def test_matches_brute_force_on_tiny_weddings(inst):
    r = solve(inst, TINY)
    best = brute_force(inst)
    if best is None:
        assert r.status in ("infeasible", "invalid_input"), r.status
        return
    assert r.status == "optimal", (r.status, r.stages)
    rep = verify(inst, r.plan)
    assert rep.ok, rep.violations
    assert rep.vector == best
    assert vec(r.objective) == best


@settings(max_examples=150, deadline=None)
@given(tiny_instances())
def test_solver_values_are_safe_bounds(inst):
    r = solve(inst, TINY)
    if r.status not in ("optimal", "feasible") or not r.solver_objective:     # no seated guests: no model
        return
    m, t = r.solver_objective, r.objective
    for k in ("warm_tier1", "warm_tier2", "warm_tier3", "neg_comfort"):
        assert m[k] == t[k], k
    for k in ("social", "neg_lonely", "neg_tidiness"):
        assert m[k] <= t[k], k


@settings(max_examples=150, deadline=None)
@given(tiny_instances())
def test_greedy_is_always_legal_when_it_answers(inst):
    prep = prepare(inst)
    if not prep.ok:
        return
    g = greedy(prep)
    if g is not None:
        assert verify(inst, Plan(assignment=g), check_local=False).ok


# --- metamorphic: no need to know the answer -----------------------------------------------------------------------

def _optimal(inst):
    r = solve(inst, TINY)
    return r if r.status == "optimal" else None


@settings(max_examples=120, deadline=None)
@given(tiny_instances())
def test_renaming_ids_keeps_the_optimal_objective(inst):
    r = _optimal(inst)
    if r is None:
        return
    ren = {g.id: f"q{len(inst.guests) - i:02d}" for i, g in enumerate(inst.guests)}
    renamed = inst.model_copy(update={
        "guests": [g.model_copy(update={"id": ren[g.id]}) for g in inst.guests],
        "relations": [x.model_copy(update={"a": ren[x.a], "b": ren[x.b]}) for x in inst.relations]})
    r2 = _optimal(renamed)
    assert r2 is not None and vec(r2.objective) == vec(r.objective)


@settings(max_examples=120, deadline=None)
@given(tiny_instances())
def test_more_room_or_fewer_feuds_never_hurts(inst):
    r = _optimal(inst)
    if r is None:
        return
    base = vec(r.objective)
    bigger = inst.model_copy(update={"venue": inst.venue.model_copy(update={
        "zones": [z.model_copy(update={"capacity": z.capacity + 1}) for z in inst.venue.zones]})})
    rb = _optimal(bigger)
    assert rb is not None and vec(rb.objective)[:4] >= base[:4]
    calmer = inst.model_copy(update={"relations": [x for x in inst.relations if x.kind != "keep_apart"]})
    rc = _optimal(calmer)
    assert rc is not None and vec(rc.objective)[:4] >= base[:4]
    # An extra zone inside the venue (same spot as an existing one, so wind bands don't shift): never worse.
    extra = inst.model_copy(update={"venue": inst.venue.model_copy(update={
        "zones": inst.venue.zones + [inst.venue.zones[0].model_copy(update={"id": "ZZ"})]})})
    re_ = _optimal(extra)
    assert re_ is not None and vec(re_.objective) >= base


@settings(max_examples=120, deadline=None)
@given(tiny_instances(max_weight=2))
def test_doubling_soft_weights_doubles_social(inst):
    r = _optimal(inst)
    if r is None:
        return
    doubled = inst.model_copy(update={
        "relations": [x.model_copy(update={"weight": 2 * x.weight}) if x.kind == "prefer" else x
                      for x in inst.relations],
        "settings": inst.settings.model_copy(update={"household_weight": 2 * inst.settings.household_weight})})
    r2 = _optimal(doubled)
    assert r2 is not None
    warm = ("warm_tier1", "warm_tier2", "warm_tier3")
    assert [r2.objective[k] for k in warm] == [r.objective[k] for k in warm]
    assert r2.objective["social"] == 2 * r.objective["social"]


# --- determinism -------------------------------------------------------------------------------------------------

def test_same_wedding_same_plan_every_time():
    inst = generate(21, GenConfig(guests=150))
    hashes = {solve(inst, FAST).manifest.plan_hash for _ in range(3)}
    assert len(hashes) == 1


def test_shuffled_input_gives_the_same_plan():
    inst = generate(22, GenConfig(guests=120))
    rng = random.Random(0)
    gs, rs = list(inst.guests), list(inst.relations)
    rng.shuffle(gs)
    rng.shuffle(rs)
    shuffled = inst.model_copy(update={"guests": gs, "relations": rs})
    assert solve(inst, FAST).manifest.plan_hash == solve(shuffled, FAST).manifest.plan_hash


def test_different_seeds_can_differ_but_each_is_stable():
    inst = generate(23, GenConfig(guests=120))
    a = [solve(inst, FAST.model_copy(update={"seed": s})).manifest.plan_hash for s in (1, 2, 1, 2)]
    assert a[0] == a[2] and a[1] == a[3]


@pytest.mark.slow
def test_determinism_20_runs_400_guests():
    inst = generate(7, GenConfig(guests=400))
    hashes = {solve(inst).manifest.plan_hash for _ in range(20)}
    assert len(hashes) == 1


# --- larger weddings: always legal, better than greedy ----------------------------------------------------------

@pytest.mark.parametrize("seed", range(4))
def test_generated_weddings_solve_cleanly_and_beat_greedy(seed):
    inst = generate(seed, GenConfig(guests=150))
    r = solve(inst, FAST)
    assert r.status in ("optimal", "feasible")
    rep = verify(inst, r.plan, check_local=True)
    assert rep.ok, rep.violations[:3]
    assert not rep.improvements, rep.improvements[:2]         # warmth fairness can't be improved by a move/swap
    g = greedy(prepare(inst))
    if g is not None:
        assert rep.vector >= verify(inst, Plan(assignment=g), check_local=False).vector


# --- edge cases --------------------------------------------------------------------------------------------------

def test_empty_and_all_declined():
    empty = make_instance(guests=[], zones=[{"id": "Z", "capacity": 2}])
    r = solve(empty, TINY)
    assert r.status == "optimal" and r.assignment == {} and r.manifest.plan_hash == plan_hash({})
    declined = make_instance(guests=[{"id": "a", "name": "A", "rsvp": "declined"}], zones=[{"id": "Z", "capacity": 2}])
    assert solve(declined, TINY).assignment == {}


def test_no_one_needs_warmth_and_no_heaters():
    inst = make_instance(guests=[{"id": "a", "name": "A", "age": 30}, {"id": "b", "name": "B", "age": 40}],
                         zones=[{"id": "Z", "capacity": 2}])
    r = solve(inst, TINY)
    assert r.status == "optimal" and r.assignment == {"a": "Z", "b": "Z"}


def test_invalid_input_is_refused_with_issues():
    inst = make_instance(guests=[{"id": f"g{i}", "name": f"G{i}"} for i in range(3)], zones=[{"id": "Z", "capacity": 2}])
    r = solve(inst, TINY)
    assert r.status == "invalid_input" and any(i.code == "OVER_CAPACITY" for i in r.issues)


def test_infeasible_feud_cycle():
    """Three people who all feud, two zones: impossible, and preprocessing can't see it."""
    inst = make_instance(guests=[{"id": x, "name": x} for x in "abc"],
                         zones=[{"id": "Z1", "capacity": 3}, {"id": "Z2", "capacity": 3}],
                         relations=[{"a": a, "b": b, "kind": "keep_apart"} for a, b in ("ab", "bc", "ac")])
    assert prepare(inst).ok
    assert solve(inst, TINY).status == "infeasible"


def test_small_fixture_puts_nani_and_wheelchair_in_the_warm_zone(small):
    r = solve(small, TINY)
    assert r.status == "optimal"
    assert r.assignment["nani"] == "W" and r.assignment["dada"] == r.assignment["dadi"] == "W"
    assert r.assignment["chachi"] != r.assignment["nani"]


# --- events and portfolio ------------------------------------------------------------------------------------------

def test_events_tell_the_story():
    inst = generate(3, GenConfig(guests=100))
    log = EventLog("t")
    solve(inst, FAST, log)
    kinds = [e.kind for e in log.events]
    assert kinds.index("tiers") < kinds.index("warmth.start") < kinds.index("first_plan")
    assert [k for k in kinds if k.endswith(".locked")] == ["warmth.locked", "social.locked", "rest.locked"]
    assert any(e.phase == "MOVE" and e.kind != "first_plan" and e.guests for e in log.events)


def test_portfolio_picks_best_verified_and_is_order_independent():
    inst = generate(5, GenConfig(guests=100))
    log = EventLog("p")
    res = run_portfolio(inst, seeds=[1, 2, 3], base=FAST, log=log)
    assert res.best.status in ("optimal", "feasible") and res.winner
    vectors = [tuple(c.vector) for c in res.candidates if c.vector and not c.violations]
    assert vec(res.best.objective) == max(vectors)
    again = run_portfolio(inst, seeds=[3, 2, 1], base=FAST)
    assert again.best.objective == res.best.objective
    assert any(e.kind == "winner" for e in log.events)


@pytest.mark.slow
@pytest.mark.parametrize("seed", range(200))
def test_medium_random_weddings_are_sound(seed):
    """200 random medium weddings with varied scarcity: every plan legal, warmth locally fair, repeatable."""
    cfg = GenConfig(guests=40 + (seed * 7) % 80, capacity_slack_pct=(seed * 3) % 30, warm_seat_pct=10 + seed % 40,
                    feud_pct=1 + seed % 5)
    inst = generate(seed, cfg)
    r = solve(inst, FAST)
    if r.status in ("invalid_input", "infeasible"):
        return
    rep = verify(inst, r.plan)
    assert rep.ok, rep.violations[:3]
    assert not rep.improvements, rep.improvements[:2]
    assert solve(inst, FAST).manifest.plan_hash == r.manifest.plan_hash


@pytest.mark.parametrize("seed", range(6))
def test_warmth_never_below_greedy(seed):
    # Regression: on a 1,000-guest wedding the budgeted whole-model search once warmed fewer tier-2 guests than greedy.
    inst = generate(seed, GenConfig(guests=60 + 20 * seed, capacity_slack_pct=25, warm_seat_pct=15))
    prep = prepare(inst)
    g = greedy(prep)
    r = solve(inst, FAST)
    if g is None or r.status in ("invalid_input", "infeasible"):
        return
    gw = verify(inst, Plan(assignment=g), check_local=False).objective
    key = ("warm_tier1", "warm_tier2", "warm_tier3")
    assert tuple(r.objective[k] for k in key) >= tuple(gw[k] for k in key)
