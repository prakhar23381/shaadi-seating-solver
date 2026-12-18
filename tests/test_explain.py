"""'Why here?' and 'why not there?' explanations."""
from conftest import make_instance

from shaadi.explain import why_here, why_not
from shaadi.generator import GenConfig, generate
from shaadi.model import Plan, Provenance, Relation
from shaadi.solve import SolverParams, solve

TINY = SolverParams(budget_warmth=5, budget_social=5, budget_rest=5)
FAST = SolverParams(budget_warmth=2, budget_social=2, budget_rest=1, lns_iters_social=30, lns_iters_rest=10)


def test_why_here_covers_hard_rules_warmth_company_and_comfort(small):
    r = solve(small, TINY)
    w = why_here(small, r.plan, "nani")
    assert w.zone == "W"
    terms = [x.term for x in w.reasons]
    assert "warmth" in terms and "company" in terms and "comfort" in terms
    warm = next(x for x in w.reasons if x.term == "warmth")
    assert "tier 1" in warm.text and "aged 84" in warm.text and "must sit somewhere warm" in warm.text
    assert any("Kept apart from Sunita Sharma" in x.text for x in w.reasons)

    d = why_here(small, r.plan, "dada")
    assert any(x.term == "hard" and "wheelchair" in x.text for x in d.reasons)
    assert any(x.term == "hard" and "Must sit with Lata Verma" in x.text for x in d.reasons)


def test_why_here_cites_where_a_rule_came_from():
    inst = make_instance(
        guests=[{"id": "a", "name": "Asha"}, {"id": "b", "name": "Bela"}],
        zones=[{"id": "T1", "capacity": 4, "indoor": True}],
        relations=[Relation(a="a", b="b", kind="prefer", weight=4,
                            source=Provenance(channel="sheet", row=7, text="sit with Bela"))])
    r = solve(inst, TINY)
    w = why_here(inst, r.plan, "a")
    c = next(x for x in w.reasons if x.term == "company" and "Bela" in x.text)
    assert c.points == 4
    assert c.source == 'from guest sheet row 7: "sit with Bela"'


def test_declined_guest_has_no_seat(small):
    r = solve(small, TINY)
    inst = small.model_copy(update={"guests": [g.model_copy(update={"rsvp": "declined"}) if g.id == "x" else g
                                               for g in small.guests]})
    assert "has no seat" in why_here(inst, Plan(assignment={k: v for k, v in r.assignment.items() if k != "x"}),
                                     "x").summary


def test_why_not_reports_hard_reasons(small):
    r = solve(small, TINY)
    n = why_not(small, r.plan, "nani", "C")
    assert not n.possible and "not warm" in n.summary
    d = why_not(small, r.plan, "dada", "C")
    assert not d.possible and any("wheelchair" in h for h in d.hard_reasons)
    assert not why_not(small, r.plan, "nani", "NOPE").possible


def test_why_not_names_the_first_term_that_gets_worse():
    inst = generate(2026, GenConfig(guests=100))
    r = solve(inst, FAST)
    seen = set()
    for g in sorted(r.assignment)[:25]:
        for z in sorted({z.id for z in inst.venue.zones})[:5]:
            wn = why_not(inst, r.plan, g, z)
            if wn.possible and wn.worse_term:
                seen.add(wn.worse_term)
                assert wn.deltas[wn.worse_term] < 0
                # nothing more important got better
                order = list(wn.deltas)
                assert all(wn.deltas[k] <= 0 for k in order[: order.index(wn.worse_term)])
                assert wn.summary.startswith("Putting ")
    assert seen, "expected at least one counterfactual with a cost"


def test_explanations_are_deterministic(small):
    r = solve(small, TINY)
    assert why_here(small, r.plan, "rohan") == why_here(small, r.plan, "rohan")
    assert why_not(small, r.plan, "rohan", "C") == why_not(small, r.plan, "rohan", "C")
