"""Plan versions: diffs and the proposed -> accepted lifecycle."""
import pytest

from shaadi.actions import SetHeater, SetRsvp, apply_actions
from shaadi.generator import GenConfig, generate
from shaadi.plans import PlanBook, PlanError, diff
from shaadi.solve import SolverParams, solve

FAST = SolverParams(budget_warmth=2, budget_social=2, budget_rest=1, budget_moves=2,
                    lns_iters_social=30, lns_iters_rest=10, lns_iters_moves=30)


@pytest.fixture(scope="module")
def wedding():
    inst = generate(21, GenConfig(guests=100))
    return inst, solve(inst, FAST)


def test_accept_then_resolve_then_accept(wedding):
    inst, r = wedding
    book = PlanBook()
    v1 = book.propose(inst, r, "initial")
    assert v1.status == "proposed" and book.accepted is None
    book.accept(1)
    assert book.accepted.version == 1

    new, _ = apply_actions(inst, [SetHeater(heater=inst.venue.heaters[0].id, status="failed")])
    r2 = solve(new, FAST, anchor=book.accepted.plan)
    v2 = book.propose(new, r2, f"heater {inst.venue.heaters[0].id} failed")
    assert v2.parent == 1 and v2.diff is not None
    assert v2.diff.summary.startswith(f"{len(v2.diff.moved)} guest")
    assert "0 of the most vulnerable lost warmth" in v2.diff.summary
    book.accept(2)
    assert book.get(1).status == "superseded" and book.accepted.version == 2


def test_only_the_latest_proposal_can_be_accepted(wedding):
    inst, r = wedding
    book = PlanBook()
    book.accept(book.propose(inst, r, "initial").version)
    late = sorted(g.id for g in inst.guests if g.rsvp == "declined")
    a, _ = apply_actions(inst, [SetRsvp(guests=late[:2], rsvp="confirmed")])
    b, _ = apply_actions(a, [SetRsvp(guests=late[2:4], rsvp="confirmed")])
    p1 = book.propose(a, solve(a, FAST, anchor=book.accepted.plan), "2 late RSVPs")
    p2 = book.propose(b, solve(b, FAST, anchor=book.accepted.plan), "4 late RSVPs")
    assert book.get(p1.version).status == "superseded"
    with pytest.raises(PlanError):
        book.accept(p1.version)
    book.accept(p2.version)
    assert set(late[:4]) <= set(book.accepted.assignment)


def test_reject_keeps_the_accepted_plan(wedding):
    inst, r = wedding
    book = PlanBook()
    book.accept(book.propose(inst, r, "initial").version)
    new, _ = apply_actions(inst, [SetHeater(heater=inst.venue.heaters[0].id, status="failed")])
    p = book.propose(new, solve(new, FAST, anchor=book.accepted.plan), "heater failed")
    book.reject(p.version)
    assert book.accepted.version == 1
    with pytest.raises(PlanError):
        book.accept(p.version)


def test_stale_result_is_refused(wedding):
    """A re-solve that finishes after a newer plan was accepted is discarded, never silently applied."""
    inst, r = wedding
    book = PlanBook()
    book.accept(book.propose(inst, r, "initial").version)
    h = inst.venue.heaters[0].id
    new, _ = apply_actions(inst, [SetHeater(heater=h, status="failed")])
    slow = solve(new, FAST, anchor=book.accepted.plan)            # started against v1 ...
    late = sorted(g.id for g in inst.guests if g.rsvp == "declined")[:3]
    other, _ = apply_actions(inst, [SetRsvp(guests=late, rsvp="confirmed")])
    book.accept(book.propose(other, solve(other, FAST, anchor=book.accepted.plan), "late RSVPs").version)
    assert book.accepted.plan_hash != book.get(1).plan_hash      # ... but v2 (new guests) was accepted first
    with pytest.raises(PlanError, match="stale"):
        book.propose(new, slow, "heater failed")
    assert book.accepted.version == 2


def test_rollback_restores_an_older_plan_as_a_new_version(wedding):
    inst, r = wedding
    book = PlanBook()
    book.accept(book.propose(inst, r, "initial").version)
    new, _ = apply_actions(inst, [SetHeater(heater=inst.venue.heaters[0].id, status="failed")])
    book.accept(book.propose(new, solve(new, FAST, anchor=book.accepted.plan), "heater failed").version)
    v3 = book.rollback(1)
    assert v3.version == 3 and v3.status == "accepted" and v3.trigger == "rollback to v1"
    assert v3.assignment == book.get(1).assignment
    assert book.get(2).status == "superseded"
    with pytest.raises(PlanError):
        book.rollback(99)


def test_diff_lists_moves_additions_and_warmth(wedding):
    inst, r = wedding
    late = sorted(g.id for g in inst.guests if g.rsvp == "declined")[:3]
    new, _ = apply_actions(inst, [SetRsvp(guests=late, rsvp="confirmed")])
    r2 = solve(new, FAST, anchor=r.plan)
    d = diff(inst, r.plan, new, r2.plan)
    assert set(d.added) == set(late)
    assert all(m.from_zone != m.to_zone for m in d.moved)
    assert d.lost_warmth.get(1, []) == []
    assert "3 newly seated" in d.summary


def test_proposing_an_infeasible_result_is_refused(wedding):
    inst, r = wedding
    bad = r.model_copy(update={"status": "infeasible"})
    with pytest.raises(PlanError):
        PlanBook().propose(inst, bad, "x")
