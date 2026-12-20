"""Re-solve: fewest moves after a change, most vulnerable re-warmed first."""
import pytest
from brute import brute_force, brute_resolve
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from strategies import tiny_instances

from shaadi.actions import SetHeater, SetRsvp, apply_actions
from shaadi.generator import GenConfig, generate
from shaadi.model import Plan
from shaadi.portfolio import run_portfolio
from shaadi.preprocess import prepare
from shaadi.solve import SolverParams, solve
from shaadi.verify import verify

TINY = SolverParams(budget_warmth=5, budget_social=5, budget_rest=5, budget_moves=5)
FAST = SolverParams(budget_warmth=2, budget_social=2, budget_rest=1, budget_moves=2,
                    lns_iters_social=30, lns_iters_rest=10, lns_iters_moves=30)


def moved(a: dict[str, str], b: dict[str, str]) -> int:
    return sum(1 for g, z in a.items() if g in b and b[g] != z)


def test_no_change_moves_nobody(small):
    r = solve(small, TINY)
    r2 = solve(small, TINY, anchor=r.plan)
    assert moved(r.assignment, r2.assignment) == 0
    assert r2.manifest.plan_hash == r.manifest.plan_hash
    assert r2.manifest.anchor_hash == r.manifest.plan_hash
    assert [s.name for s in r2.stages] == ["warmth", "moves", "social", "rest"]


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_no_change_moves_nobody_on_generated_weddings(seed):
    inst = generate(seed, GenConfig(guests=120))
    r = solve(inst, FAST)
    r2 = solve(inst, FAST, anchor=r.plan)
    assert moved(r.assignment, r2.assignment) == 0


def test_late_rsvps_move_few_guests():
    inst = generate(11, GenConfig(guests=150, capacity_slack_pct=15))
    r = solve(inst, FAST)
    late = sorted(g.id for g in inst.guests if g.rsvp == "declined")[:10]
    new, _ = apply_actions(inst, [SetRsvp(guests=late, rsvp="confirmed")])
    r2 = solve(new, FAST, anchor=r.plan)
    assert r2.status in ("optimal", "feasible")
    assert verify(new, r2.plan, check_local=False).ok
    assert set(late) <= set(r2.assignment)
    assert moved(r.assignment, r2.assignment) <= 10


@pytest.mark.slow
def test_ten_late_rsvps_into_400_guests_move_at_most_25():
    inst = generate(2026, GenConfig(guests=400))
    r = solve(inst)
    late = sorted(g.id for g in inst.guests if g.rsvp == "declined")[:10]
    assert len(late) == 10
    new, _ = apply_actions(inst, [SetRsvp(guests=late, rsvp="confirmed")])
    r2 = solve(new, anchor=r.plan)
    assert verify(new, r2.plan, check_local=False).ok
    assert moved(r.assignment, r2.assignment) <= 25


@pytest.mark.parametrize("seed", [4, 5])
def test_heater_failure_rewarms_every_tier1_guest_who_can_be_warm(seed):
    inst = generate(seed, GenConfig(guests=120, warm_seat_pct=40))
    inst = inst.model_copy(update={"settings": inst.settings.model_copy(update={"critical_hard": False})})
    r = solve(inst, FAST)
    for h in inst.venue.heaters:
        new, _ = apply_actions(inst, [SetHeater(heater=h.id, status="failed")])
        r2 = solve(new, FAST, anchor=r.plan)
        fresh = solve(new, FAST)                     # tier-1 warmth is the first stage of a fresh solve too
        assert r2.objective["warm_tier1"] >= fresh.objective["warm_tier1"]


@settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much])
@given(tiny_instances(max_guests=5, max_zones=3), st.data())
def test_resolve_matches_brute_force_on_warmth_then_moves(inst, data):
    r = solve(inst, TINY)
    if r.status not in ("optimal", "feasible"):
        return
    # one change: a heater fails, or a guest declines / confirms
    choice = data.draw(st.sampled_from(["heater", "rsvp"]))
    if choice == "heater" and inst.venue.heaters:
        h = data.draw(st.sampled_from([h.id for h in inst.venue.heaters]))
        new, _ = apply_actions(inst, [SetHeater(heater=h, status="failed")])
    else:
        g = data.draw(st.sampled_from([g.id for g in inst.guests]))
        new, _ = apply_actions(inst, [SetRsvp(guests=[g], rsvp=data.draw(st.sampled_from(["declined", "confirmed"])))])
    r2 = solve(new, TINY, anchor=r.plan)
    best = brute_resolve(new, r.assignment)
    if best is None:
        assert r2.status not in ("optimal", "feasible")
        return
    if not prepare(new).ok:
        return
    assert r2.status in ("optimal", "feasible")
    assert verify(new, r2.plan, check_local=False).ok
    got = (r2.objective["warm_tier1"], r2.objective["warm_tier2"], -moved(r.assignment, r2.assignment))
    assert got == best


def test_resolve_is_deterministic():
    inst = generate(8, GenConfig(guests=100))
    r = solve(inst, FAST)
    new, _ = apply_actions(inst, [SetHeater(heater=inst.venue.heaters[0].id, status="failed")])
    a = solve(new, FAST, anchor=r.plan)
    b = solve(new, FAST, anchor=r.plan)
    assert a.manifest.plan_hash == b.manifest.plan_hash


def test_portfolio_resolve_prefers_fewer_moves_over_lower_priority_warmth():
    inst = generate(9, GenConfig(guests=100))
    r = solve(inst, FAST)
    new, _ = apply_actions(inst, [SetHeater(heater=inst.venue.heaters[0].id, status="failed")])
    res = run_portfolio(new, seeds=[1, 2], base=FAST, anchor=r.plan)
    assert all(c.moves is not None for c in res.candidates if c.vector)
    best = res.best
    best_moves = moved(r.assignment, best.assignment)
    for c in res.candidates:
        if (c.vector and not c.violations and c.vector[0] == best.objective["warm_tier1"]
                and c.vector[1] == best.objective["warm_tier2"]):
            assert best_moves <= c.moves


def test_confirm_decline_confirm_returns_to_the_same_plan(small):
    r = solve(small, TINY)
    declined, _ = apply_actions(small, [SetRsvp(guests=["x"], rsvp="declined")])
    back, _ = apply_actions(declined, [SetRsvp(guests=["x"], rsvp="confirmed")])
    r2 = solve(back, TINY, anchor=r.plan)
    assert r2.assignment == r.assignment


def test_brute_force_oracle_agrees_with_fresh_solve(small):
    # sanity: the re-solve oracle's first term equals the plain oracle's
    assert brute_resolve(small, {})[0] == brute_force(small)[0]
