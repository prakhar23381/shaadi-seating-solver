"""Why is a guest seated where they are? And why not somewhere else?

`why_here` breaks a guest's seat down by objective term, in the same order the solver decides: hard rules, warmth,
company, comfort. Every relationship cites where it came from (sheet row, tag, note, rule builder).

`why_not` answers a counterfactual: force the guest (with their must-together block) into another zone, re-solve
just the two zones involved, and report the first term in priority order that gets worse ("Dadaji (91) would lose
his warm seat"). Everything outside those two zones is held fixed, so the answer is local, exact for those zones,
and deterministic.
"""
from __future__ import annotations

from ortools.sat.python import cp_model
from pydantic import BaseModel, Field

from .model import Instance, Plan, Relation
from .preprocess import Prepared, prepare
from .rules import comfort_breakdown, tier_reason
from .solve import STAGES, SeatingModel, SolverParams, _evaluate, _solver, _subset
from .verify import OBJECTIVE_TERMS

TIER_NAME = {1: "most vulnerable (tier 1)", 2: "elder or limited mobility (tier 2)", 3: "everyone else (tier 3)"}


class Reason(BaseModel):
    term: str            # "hard", "warmth", "company", "comfort", "tidiness"
    text: str
    points: int | None = None
    source: str | None = None        # provenance of the rule, if any


class WhyHere(BaseModel):
    guest: str
    name: str
    zone: str
    reasons: list[Reason] = Field(default_factory=list)
    summary: str = ""


class WhyNot(BaseModel):
    guest: str
    name: str
    zone: str                         # current zone
    target: str
    possible: bool
    hard_reasons: list[str] = Field(default_factory=list)
    worse_term: str | None = None     # first objective term (priority order) that gets worse
    deltas: dict[str, int] = Field(default_factory=dict)       # term -> after - before, for the two zones
    affected: list[str] = Field(default_factory=list)          # guests who'd move or lose something
    summary: str = ""


def _src(r: Relation) -> str | None:
    if r.source is None:
        return None
    s = r.source
    where = {"sheet": f"guest sheet row {s.row}" if s.row else "guest sheet", "tag": "a tag",
             "note": "a note", "rule_builder": "the rule builder", "rsvp_text": "an RSVP message",
             "ai_suggest": "an AI suggestion you confirmed", "generator": "demo data", "api": "the API"}[s.channel]
    return f"from {where}" + (f': "{s.text}"' if s.text else "")


def _ties(prep: Prepared, g: str) -> list[tuple[str, int, str, Relation | None]]:
    """(other guest, weight, kind, relation) for every positive or negative tie of g."""
    out = []
    for r in prep.relations:
        if g not in (r.a, r.b):
            continue
        o = r.b if r.a == g else r.a
        if r.kind == "prefer":
            out.append((o, r.weight, "prefer", r))
        elif r.kind == "must_together":
            out.append((o, 0, "must_together", r))
        elif r.kind == "keep_apart":
            out.append((o, 0, "keep_apart", r))
    hh = prep.guests[g].household
    w = prep.instance.settings.household_weight
    if hh:
        for o in prep.seated:
            if o != g and prep.guests[o].household == hh:
                out.append((o, w, "household", None))
    return sorted(out, key=lambda t: (t[2], t[0]))


def why_here(inst: Instance, plan: Plan, guest: str, prep: Prepared | None = None) -> WhyHere:
    prep = prep or prepare(inst)
    if guest not in prep.guests:
        raise KeyError(f"unknown guest {guest}")
    gd = prep.guests[guest]
    z = plan.assignment.get(guest)
    if z is None:
        return WhyHere(guest=guest, name=gd.name, zone="", summary=f"{gd.name} has no seat in this plan "
                       f"({'declined' if gd.rsvp == 'declined' else 'not seated'}).")
    at = plan.assignment
    s = prep.instance.settings
    names = {k: v.name for k, v in prep.guests.items()}
    reasons: list[Reason] = []

    # hard rules
    if gd.pinned_zone:
        reasons.append(Reason(term="hard", text=f"Pinned to {gd.pinned_zone}."))
    if gd.has("wheelchair"):
        reasons.append(Reason(term="hard", text=f"Uses a wheelchair: {z} is accessible."))
    for o, _, kind, r in _ties(prep, guest):
        if kind == "must_together" and o in at:
            reasons.append(Reason(term="hard", text=f"Must sit with {names[o]}.", source=_src(r) if r else None))
        elif kind == "keep_apart" and o in at:
            reasons.append(Reason(term="hard", text=f"Kept apart from {names[o]} (at {at[o]}).",
                                  source=_src(r) if r else None))

    # warmth
    tier = prep.tiers.get(guest, 3)
    warm = prep.warm(z)
    why_tier = tier_reason(gd, s)
    wtxt = (f"{z} warmth {prep.warmth[z]}/3 ({'warm' if warm else 'cool'}); {gd.name} is {TIER_NAME[tier]}"
            + (f": {why_tier}." if why_tier else "."))
    if tier == 1 and s.critical_hard:
        wtxt += " Tier-1 guests must sit somewhere warm."
    reasons.append(Reason(term="warmth", text=wtxt, points=1 if warm else 0))

    # company
    merged: dict[str, list] = {}
    for o, w, kind, r in _ties(prep, guest):
        if kind in ("keep_apart", "must_together") or o not in at:
            continue
        e = merged.setdefault(o, [0, [], None])
        e[0] += w
        e[1].append("household" if kind == "household" else f"{w:+d}")
        e[2] = e[2] or r
    with_here, elsewhere = [], []
    for o, (w, kinds, r) in sorted(merged.items(), key=lambda kv: (-kv[1][0], kv[0])):
        label = f"{names[o]} ({', '.join(kinds)})"
        (with_here if at[o] == z else elsewhere).append((label, w, r))
    for label, w, r in with_here:
        reasons.append(Reason(term="company", text=f"Sits with {label}.", points=w, source=_src(r) if r else None))
    if elsewhere:
        reasons.append(Reason(term="company", text="Not with " + ", ".join(l for l, w, _ in elsewhere if w > 0)
                              + " (higher priorities or space won).", points=0)
                       if any(w > 0 for _, w, _ in elsewhere) else
                       Reason(term="company", text="Away from " + ", ".join(l for l, _, _ in elsewhere) + ".",
                              points=0))
    ties_here = [o for o, w, kind, _ in _ties(prep, guest) if at.get(o) == z and (w > 0 or kind == "must_together")]
    if not ties_here and not gd.has("infant"):
        reasons.append(Reason(term="company", text="Has no familiar face here: nobody they know could fit.",
                              points=-1))

    # comfort
    items = comfort_breakdown(gd, prep.zones[z], prep.instance.venue.landmarks, s) if z in prep.zones else []
    for txt, p in items:
        reasons.append(Reason(term="comfort", text=txt[0].upper() + txt[1:] + ".", points=-p))
    if not items:
        reasons.append(Reason(term="comfort", text="No comfort penalty here.", points=0))

    first = next((r for r in reasons if r.term == "hard"), None)
    lead = first.text if first else wtxt
    friends = len(with_here)
    summary = f"{gd.name} is at {z}. {lead} " + (f"Sits with {friends} {'person' if friends == 1 else 'people'} they know." if friends else
                                                    "No one they know is at this table.")
    return WhyHere(guest=guest, name=gd.name, zone=z, reasons=reasons, summary=summary.strip())


def why_not(inst: Instance, plan: Plan, guest: str, target: str, prep: Prepared | None = None,
            budget: float = 2.0) -> WhyNot:
    prep = prep or prepare(inst)
    gd = prep.guests[guest]
    at = dict(plan.assignment)
    cur = at.get(guest, "")
    out = WhyNot(guest=guest, name=gd.name, zone=cur, target=target, possible=False)
    if target == cur:
        out.possible, out.summary = True, f"{gd.name} is already at {target}."
        return out
    names = {k: v.name for k, v in prep.guests.items()}
    core = next(c for c in prep.cores if guest in c.members)
    hard: list[str] = []
    zs = {z.id: z for z in prep.instance.venue.zones}
    if target not in zs:
        hard.append(f"There is no zone {target}.")
    elif target not in prep.zones:
        hard.append(f"{target} is unavailable.")
    else:
        if core.pinned_zone and core.pinned_zone != target:
            hard.append(f"{names[guest]}'s group is pinned to {core.pinned_zone}.")
        if core.wheelchair and not prep.zones[target].accessible:
            hard.append(f"{target} is not wheelchair accessible.")
        if core.critical and prep.instance.settings.critical_hard and not prep.warm(target):
            hard.append(f"{target} is not warm, and {names[guest]}'s group includes a tier-1 guest.")
        if core.half_seats > 2 * prep.zones[target].capacity:
            hard.append(f"{target} seats {prep.zones[target].capacity}; the group needs more.")
        members = set(core.members)
        for r in prep.relations:
            if r.kind == "keep_apart" and (r.a in members) != (r.b in members):
                o = r.b if r.a in members else r.a
                oc = next(c for c in prep.cores if o in c.members)
                if at.get(o) == target and oc.pinned_zone == target:
                    hard.append(f"{names[o]} is pinned to {target} and must be kept apart.")
    if hard:
        out.hard_reasons = hard
        out.summary = f"{gd.name} can't sit at {target}: " + " ".join(hard)
        return out

    # Re-solve the two zones with the group forced into the target.
    zones = {cur, target}
    cores = {c.id for c in prep.cores if any(at.get(g) in zones for g in c.members)} | {core.id}
    sub = SeatingModel(_subset(prep, cores, zones))
    cidx = sub.cidx[core.id]
    before_assign = {sub.cidx[c.id]: at[c.members[0]] for c in sub.cores}
    before = _evaluate(sub, before_assign)
    if (cidx, target) not in sub.x:
        out.hard_reasons = [f"{target} can't take {names[guest]}'s group."]
        out.summary = f"{gd.name} can't sit at {target}: " + out.hard_reasons[0]
        return out
    sub.m.Add(sub.x[cidx, target] == 1)
    params = SolverParams()
    after_assign = None
    for name in STAGES:
        sub.m.Maximize(sub.stage_exprs[name])
        sub.m.ClearHints()
        sv = _solver(params, budget, workers=1)
        st = sv.Solve(sub.m)
        if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            break
        after_assign = sub.assignment_of(sv.boolean_value)
        sub.m.Add(sub.stage_exprs[name] >= round(sv.objective_value))
    if after_assign is None:
        out.hard_reasons = [f"{target} has no room for {names[guest]}'s group without breaking a rule for the "
                            f"guests already there (capacity or keep-apart)."]
        out.summary = f"{gd.name} can't sit at {target}: " + out.hard_reasons[0]
        return out
    after = _evaluate(sub, after_assign)
    bt, ats = before["_terms"], after["_terms"]
    out.possible = True
    out.deltas = {k: ats[k] - bt[k] for k in OBJECTIVE_TERMS}
    worse = next((k for k in OBJECTIVE_TERMS if out.deltas[k] < 0), None)
    better = next((k for k in OBJECTIVE_TERMS if out.deltas[k] > 0), None)
    moved = sorted(g for c in sub.cores for g in c.members
                   if after_assign[sub.cidx[c.id]] != before_assign[sub.cidx[c.id]] and g not in core.members)
    out.affected = moved
    if worse is None:
        out.summary = (f"{gd.name} could sit at {target} at no cost to anyone; the plan picked {cur} by a fixed "
                       f"tie-break.")
        return out
    # Worse in priority order only matters if nothing more important got better first.
    if better is not None and OBJECTIVE_TERMS.index(better) < OBJECTIVE_TERMS.index(worse):
        out.worse_term = None
        out.summary = (f"Moving {gd.name} to {target} would improve {better.replace('_', ' ')} within these two "
                       f"tables, but the whole-plan search did not find it. Re-solve to pick it up.")
        return out
    out.worse_term = worse
    out.summary = f"Putting {gd.name} at {target} " + _cost_text(prep, worse, out.deltas[worse], at, after_assign,
                                                                    sub, before_assign) + "."
    return out


def _cost_text(prep, term, delta, at, after_assign, sub, before_assign) -> str:
    names = {k: v.name for k, v in prep.guests.items()}
    if term.startswith("warm_tier"):
        t = int(term[-1])
        lost = []
        for c in sub.cores:
            b, a = before_assign[sub.cidx[c.id]], after_assign[sub.cidx[c.id]]
            if prep.warm(b) and not prep.warm(a):
                lost += [g for g in c.members if prep.tiers.get(g) == t]
        who = ", ".join(f"{names[g]}" + (f" ({prep.guests[g].age})" if prep.guests[g].age else "")
                        for g in sorted(lost)[:3])
        more = f" and {len(lost) - 3} more" if len(lost) > 3 else ""
        return (f"would mean {-delta} fewer tier-{t} guest(s) in a warm seat"
                + (f" ({who}{more} would sit somewhere cooler)" if who else ""))
    if term == "social":
        return f"would split friends and family: {-delta} fewer points of company at these tables"
    if term == "neg_lonely":
        return f"would leave {-delta} more guest(s) with no familiar face"
    if term == "neg_comfort":
        return f"would cost {-delta} comfort point(s) (noise, distance to washrooms, stage or food)"
    if term == "neg_spare":
        return "would use a table further from the stage while one nearer stays empty"
    return "would leave a table under-filled"
