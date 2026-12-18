"""Why is there no plan? A minimal set of rules that cannot all hold, in plain English, with concrete fixes.

Preprocessing already explains contradictions you can see without searching (a pin to a closed zone, more guests
than seats, ...). This module handles the rest: conflicts that only show up in combination, such as three cousins
who must all sit apart with two tables left, or more tier-1 guests than warm seats once a heater fails.

Method:
  1. Every relaxable rule gets an enforcement literal: each keep-apart pair, each pin, each tier-1 warm seat, each
     accessibility need, each zone's capacity (relaxing it allows extra seats there), and "no extra tables"
     (relaxing it allows up to K virtual tables).
  2. Solve with all literals assumed. If infeasible, CP-SAT returns a sufficient set of assumptions.
  3. Deletion pass: drop each rule of that set in turn and re-check. A rule stays only if dropping it makes the rest
     feasible. The result is a *minimal* conflict set: every rule in it is needed for the conflict.
  4. For each rule in the set: with every other rule enforced, what is the smallest repair? ("Add 2 seats to T4.")
Every check is single-worker with a fixed seed and a deterministic-time budget, so the answer is reproducible.
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass

from ortools.sat.python import cp_model
from pydantic import BaseModel, Field

from .events import EventLog
from .model import Instance
from .preprocess import Issue, Prepared, prepare

RULE_ORDER = ("keep_apart", "pin", "critical_warm", "accessible", "capacity", "extra_tables")
VIRTUAL = ("+T1", "+T2", "+T3")


class Conflict(BaseModel):
    key: str                             # stable rule id, e.g. "keep_apart:g1|g7", "capacity:T4"
    rule: str
    guests: list[str] = Field(default_factory=list)
    zones: list[str] = Field(default_factory=list)
    text: str
    fix: str
    repair: int | None = None            # seats or tables to add, when the fix is "add"
    fixes_all: bool = False              # true if this change alone makes the whole plan feasible


class Diagnosis(BaseModel):
    status: str                          # "feasible" | "conflict" | "invalid_input" | "unknown"
    issues: list[Issue] = Field(default_factory=list)       # static contradictions from preprocessing
    conflicts: list[Conflict] = Field(default_factory=list)
    minimal: bool = False
    message: str = ""


@dataclass
class _Rule:
    key: str
    rule: str
    lit: cp_model.IntVar
    guests: tuple[str, ...]
    zones: tuple[str, ...]


class _RelaxModel:
    def __init__(self, prep: Prepared):
        self.prep = prep
        s = prep.instance.settings
        self.m = m = cp_model.CpModel()
        cores = prep.cores
        self.real = sorted(prep.zones)
        zcap = {z: 2 * prep.zones[z].capacity for z in self.real}
        total = sum(c.half_seats for c in cores)
        vcap = max([*zcap.values(), *(c.half_seats for c in cores), 2])
        self.virtual = list(VIRTUAL[: max(1, min(len(VIRTUAL), len(cores)))])
        zones = self.real + self.virtual
        self.rules: list[_Rule] = []

        def rule(key, kind, guests=(), zs=()):
            r = _Rule(key, kind, m.NewBoolVar(key), tuple(guests), tuple(zs))
            self.rules.append(r)
            return r.lit

        self.x = {(ci, z): m.NewBoolVar(f"x_{ci}_{z}") for ci in range(len(cores)) for z in zones}
        for ci in range(len(cores)):
            m.AddExactlyOne(self.x[ci, z] for z in zones)

        # capacity: real zones may overflow only if their capacity rule is relaxed
        self.slack = {}
        for z in self.real:
            used = sum(c.half_seats * self.x[ci, z] for ci, c in enumerate(cores))
            sl = m.NewIntVar(0, total, f"slack_{z}")
            self.slack[z] = sl
            m.Add(used <= zcap[z] + sl)
            m.Add(sl == 0).OnlyEnforceIf(rule(f"capacity:{z}", "capacity", zs=(z,)))
        # virtual tables: forbidden unless "no extra tables" is relaxed; used in order (symmetry breaking)
        self.use_v = []
        for v in self.virtual:
            used = sum(c.half_seats * self.x[ci, v] for ci, c in enumerate(cores))
            u = m.NewBoolVar(f"use_{v}")
            for ci in range(len(cores)):
                m.AddImplication(self.x[ci, v], u)
            m.Add(used <= vcap)
            self.use_v.append(u)
        for a, b in zip(self.use_v, self.use_v[1:]):
            m.AddImplication(b, a)
        self.n_virtual = sum(self.use_v)
        no_extra = rule("extra_tables", "extra_tables", zs=tuple(self.virtual))
        for u in self.use_v:
            m.AddImplication(no_extra, u.Not())

        # keep apart (between different blocks; inside one block is a static contradiction)
        cidx = {c.id: i for i, c in enumerate(cores)}
        pairs: dict[tuple[int, int], tuple[str, str]] = {}
        for r in prep.relations:
            if r.kind == "keep_apart":
                a, b = cidx[prep.core_of[r.a]], cidx[prep.core_of[r.b]]
                if a != b:
                    pairs.setdefault((min(a, b), max(a, b)), tuple(sorted((r.a, r.b))))
        for (a, b), gs in sorted(pairs.items()):
            lit = rule(f"keep_apart:{gs[0]}|{gs[1]}", "keep_apart", guests=gs)
            for z in zones:
                m.AddBoolOr([self.x[a, z].Not(), self.x[b, z].Not()]).OnlyEnforceIf(lit)

        for ci, c in enumerate(cores):
            lead = c.members[0]
            if c.pinned_zone is not None and c.pinned_zone in zcap:
                lit = rule(f"pin:{lead}", "pin", guests=(lead,), zs=(c.pinned_zone,))
                m.Add(self.x[ci, c.pinned_zone] == 1).OnlyEnforceIf(lit)
            if c.critical and s.critical_hard:
                who = tuple(g for g in c.members if prep.tiers.get(g) == 1) or (lead,)
                lit = rule(f"critical_warm:{lead}", "critical_warm", guests=who)
                for z in self.real:
                    if not prep.warm(z):
                        m.AddImplication(lit, self.x[ci, z].Not())
            if c.wheelchair:
                who = tuple(g for g in c.members if prep.guests[g].has("wheelchair"))
                lit = rule(f"accessible:{lead}", "accessible", guests=who)
                for z in self.real:
                    if not prep.zones[z].accessible:
                        m.AddImplication(lit, self.x[ci, z].Not())

        rank = {k: i for i, k in enumerate(RULE_ORDER)}
        self.rules.sort(key=lambda r: (rank[r.rule], r.key))
        self.by_index = {r.lit.Index(): r for r in self.rules}

    def check(self, rules: list[_Rule], budget: float, minimise=None) -> tuple[int, cp_model.CpSolver]:
        self.m.ClearAssumptions()
        self.m.AddAssumptions([r.lit for r in rules])
        self.m.ClearObjective()
        if minimise is not None:
            self.m.Minimize(minimise)
        sv = cp_model.CpSolver()
        sv.parameters.num_workers = 1
        sv.parameters.random_seed = 1
        sv.parameters.linearization_level = 0       # same answer on every platform
        sv.parameters.max_deterministic_time = budget
        st = sv.Solve(self.m)
        return st, sv


def diagnose(inst: Instance, log: EventLog | None = None, prep: Prepared | None = None,
             budget: float = 5.0) -> Diagnosis:
    prep = prep or prepare(inst)
    if not prep.ok:
        return Diagnosis(status="invalid_input", issues=prep.issues, minimal=True,
                         message=" ".join(i.message for i in prep.errors))
    if not prep.cores:
        return Diagnosis(status="feasible", issues=prep.issues, message="Nobody to seat.")
    rm = _RelaxModel(prep)
    st, sv = rm.check(rm.rules, budget)
    if st in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return Diagnosis(status="feasible", issues=prep.issues, message="Every rule can hold together.")
    if st != cp_model.INFEASIBLE:
        return Diagnosis(status="unknown", issues=prep.issues,
                         message="Could not decide within the budget; try a larger budget.")

    found = {rm.by_index[i].key for i in sv.sufficient_assumptions_for_infeasibility() if i in rm.by_index}
    core = [r for r in rm.rules if r.key in found] or list(rm.rules)
    if log:
        log.emit("DIAG", "conflict.sufficient", f"No plan: {len(core)} rules can't all hold. Minimising the set.",
                 delta={"rules": len(core)})

    # Deletion pass, in a fixed order. A rule shown to be needed (dropping it makes the rest feasible) stays needed
    # in every smaller conflict, so each rule is checked once.
    minimal = True
    checked: set[str] = set()
    while (r := next((r for r in core if r.key not in checked), None)) is not None:
        checked.add(r.key)
        trial = [o for o in core if o.key != r.key]
        st, sv = rm.check(trial, budget)
        if st == cp_model.INFEASIBLE:
            # still a conflict without this rule: drop it, and shrink further with the solver's own core
            again = {rm.by_index[j].key for j in sv.sufficient_assumptions_for_infeasibility() if j in rm.by_index}
            core = [o for o in trial if o.key in again] or trial
            if log:
                log.emit("DIAG", "conflict.shrunk", f"{len(core)} rules left after dropping one that isn't needed.",
                         delta={"rules": len(core)})
        elif st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            minimal = False                      # undecided: keep the rule, but don't claim minimality

    kinds = {r.rule for r in core}
    conflicts = [_explain(rm, r, budget, kinds) for r in core]
    msg = _message(conflicts)
    if log:
        log.emit("DIAG", "conflict.minimal", msg, guests=sorted({g for c in conflicts for g in c.guests})[:60],
                 zones=sorted({z for c in conflicts for z in c.zones if z not in VIRTUAL}),
                 delta={"rules": len(conflicts)})
    return Diagnosis(status="conflict", issues=prep.issues, conflicts=conflicts, minimal=minimal, message=msg)


def _name(prep: Prepared, g: str) -> str:
    return prep.guests[g].name


def _explain(rm: _RelaxModel, r: _Rule, budget: float, kinds: set[str]) -> Conflict:
    prep = rm.prep
    others = [o for o in rm.rules if o.key != r.key]
    repair = None
    if r.rule == "capacity":
        st, sv = rm.check(others, budget, minimise=rm.slack[r.zones[0]])
        if st in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            repair = math.ceil(sv.value(rm.slack[r.zones[0]]) / 2)
    elif r.rule == "extra_tables":
        st, sv = rm.check(others, budget, minimise=rm.n_virtual)
        if st in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            repair = int(sv.value(rm.n_virtual))
    else:
        st, _ = rm.check(others, budget)
    fixes_all = st in (cp_model.OPTIMAL, cp_model.FEASIBLE)
    names = [_name(prep, g) for g in r.guests]
    if r.rule == "keep_apart":
        text = f"{names[0]} and {names[1]} must sit apart."
        fix = f"Drop the keep-apart rule between {names[0]} and {names[1]}."
    elif r.rule == "pin":
        text = f"{names[0]} is pinned to {r.zones[0]}."
        fix = f"Unpin {names[0]} or pin them elsewhere."
    elif r.rule == "critical_warm":
        text = f"{', '.join(names)} (most vulnerable) must sit in a warm zone."
        fix = f"Let {names[0]} sit in a cooler zone, or add a heater so another zone is warm."
    elif r.rule == "accessible":
        text = f"{', '.join(names)} uses a wheelchair and needs an accessible zone."
        fix = f"Make another zone accessible for {names[0]} (a ramp or a ground-level table)."
    elif r.rule == "capacity":
        cap = prep.zones[r.zones[0]].capacity
        text = f"{r.zones[0]} seats {cap}."
        fix = (f"Add {repair} seat{'s' if repair != 1 else ''} to {r.zones[0]}." if repair
               else f"Add seats to {r.zones[0]}.")
    else:
        text = "No extra tables can be added."
        what = " ".join(w for w, k in (("warm", "critical_warm"), ("accessible", "accessible")) if k in kinds)
        what = f"{what} " if what else ""
        n = repair or 1
        fix = f"Add {n} {what}table{'s' if n != 1 else ''}."
    if not fixes_all:
        fix += " (This resolves this conflict; another one remains.)"
    return Conflict(key=r.key, rule=r.rule, guests=list(r.guests), zones=[z for z in r.zones if z not in VIRTUAL],
                    text=text, fix=fix, repair=repair, fixes_all=fixes_all)


def _message(conflicts: list[Conflict]) -> str:
    groups: dict[str, list[Conflict]] = defaultdict(list)
    for c in conflicts:
        groups[c.rule].append(c)
    lines = []
    for rule in RULE_ORDER:
        cs = groups.get(rule, [])
        if len(cs) > 3:
            lines.append(f"{cs[0].text} (and {len(cs) - 1} more like it)")
        else:
            lines.extend(c.text for c in cs)
    head = f"No seating plan can satisfy these {len(conflicts)} rules together: " + " ".join(lines)
    best = [c for c in conflicts if c.fixes_all]
    def uniq(cs):
        seen = []
        for c in cs:
            if c.fix not in seen:
                seen.append(c.fix)
        return seen[:4]
    if best:
        # prefer "add" fixes (they keep every wish) before "drop a rule" fixes
        best = sorted(best, key=lambda c: (c.repair is None, RULE_ORDER.index(c.rule)))
        head += " Any one of these fixes works: " + " / ".join(uniq(best))
    else:
        head += " Change at least one of them: " + " / ".join(uniq(conflicts))
    return head


def is_conflict(inst: Instance, keys: list[str], budget: float = 5.0, prep: Prepared | None = None) -> bool:
    """Independent re-check for tests: are exactly these rules jointly infeasible?"""
    prep = prep or prepare(inst)
    rm = _RelaxModel(prep)
    rules = [r for r in rm.rules if r.key in set(keys)]
    st, _ = rm.check(rules, budget)
    return st == cp_model.INFEASIBLE


def conflict_keys(diag: Diagnosis) -> list[str]:
    return [c.key for c in diag.conflicts]
