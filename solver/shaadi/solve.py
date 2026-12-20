"""The CP-SAT seating model, solved lexicographically and deterministically.

Variables: x[c, z] = 1 if must-together block c sits in zone z (only zones the block may legally use).
Stages, each locked before the next (same order as the verifier's objective vector):
  1. warmth   maximise (warm tier-1, warm tier-2) people: everyone who needs warmth, as one exactly-weighted objective
  2. social   maximise preferences + household pairs seated together
  3. rest     in order: fewest lonely guests, most other guests warm (tier 3), fewest comfort points, fewest
              under-filled zones, then tables in use nearest the stage (so the spare tables are at the back);
              one exactly-weighted objective
A warm seat for a guest who doesn't need one never outranks keeping friends and family together.

Re-solve (an anchor plan is given: late RSVPs, cancellations, heater failure):
  warmth (tier 1, then tier 2) -> moves (fewest anchored guests moved) -> social -> rest
so a change re-warms everyone who needs warmth first, then disturbs as few seated guests as possible.

Determinism: one search worker, a fixed seed, and deterministic-time budgets (never wall-clock budgets) for every
decision. Same pinned build + same input => same plan hash. The reference build is the linux/arm64 container image the
Lambdas run; OR-Tools' native macOS build can search differently (LP floating point), so compare hashes in the image. A wall-clock limit exists only as a safety stop; if it triggers, the result is marked not reproducible.
"""
from __future__ import annotations

import random
import time
from collections import defaultdict
from dataclasses import replace
from itertools import combinations
from typing import Literal

import ortools
from ortools.sat.python import cp_model
from pydantic import BaseModel, Field

from . import __version__
from .canonical import instance_hash, plan_hash
from .events import EventLog
from .greedy import greedy
from .model import Instance, Plan
from .preprocess import Issue, Prepared, prepare
from .rules import comfort_penalty, min_fill_half_seats, spare_cost
from .verify import verify

STAGES = ("warmth", "social", "rest")
RESOLVE_STAGES = ("warmth", "moves", "social", "rest")

Status = Literal["optimal", "feasible", "infeasible", "unknown", "invalid_input"]
_STATUS = {cp_model.OPTIMAL: "optimal", cp_model.FEASIBLE: "feasible", cp_model.INFEASIBLE: "infeasible",
           cp_model.UNKNOWN: "unknown", cp_model.MODEL_INVALID: "invalid_input"}


class SolverParams(BaseModel):
    seed: int = 1
    budget_warmth: float = Field(10.0, gt=0, description="Deterministic time units for the warmth stage.")
    budget_social: float = Field(5.0, gt=0, description="Whole-model search before LNS.")
    budget_rest: float = Field(3.0, gt=0)
    lns_iters_warmth: int = Field(40, ge=0, description="Only used if warmth isn't proven optimal.")
    lns_iters_social: int = Field(300, ge=0, description="Neighbourhood re-solves (a count, not a time).")
    lns_iters_rest: int = Field(150, ge=0)
    budget_moves: float = Field(5.0, gt=0, description="Re-solve only: whole-model search for fewest moves.")
    lns_iters_moves: int = Field(150, ge=0)
    lns_zones: int | None = Field(None, ge=2, description="Zones freed per neighbourhood at the start. None = 3 below 400 blocks, else 4 (measured: 3 is faster at 400 guests for -0.2% social; at 1,000 it costs 11%).")
    lns_step_budget: float = Field(0.2, gt=0)
    lns_patience: int = Field(60, ge=1, description="Stop a stage after this many failed neighbourhoods in a row.")
    wall_clock_safety_s: float = Field(600.0, gt=0, description="Safety stop only; never decides anything.")
    workers: int = Field(1, ge=1, le=16, description="Sub-solvers interleaved deterministically in one thread.")
    lp: bool = Field(True, description="CP-SAT's LP relaxation. It proves the warmth stage optimal in under a second "
                                       "(without it, 400 guests lose a third of tier-2 warmth). Its floating point "
                                       "differs between OR-Tools' macOS and Linux builds, so the reference platform "
                                       "for plan hashes is the pinned linux/arm64 container image (Lambda, or "
                                       "scripts/solve-in-container.sh locally).")
    events: bool = True


class StageStat(BaseModel):
    name: str
    status: str
    value: int | None = None
    bound: float | None = None
    deterministic_time: float = 0.0
    wall_time: float = 0.0
    solutions: int = 0
    lns_accepted: int = 0
    from_greedy: bool = False


class Manifest(BaseModel):
    instance_hash: str
    plan_hash: str | None
    solver: str
    seed: int | None
    params: dict
    ortools_version: str = ortools.__version__
    package_version: str = __version__
    reproducible: bool = True
    anchor_hash: str | None = None          # plan_hash of the plan a re-solve was anchored on


class SolveResult(BaseModel):
    status: Status
    assignment: dict[str, str] = Field(default_factory=dict)
    objective: dict[str, int] = Field(default_factory=dict)       # filled in by the verifier
    # The model's own term values. "Same zone" and "lonely" indicators are only bounded on one side, so these are
    # guaranteed bounds (social never above, loneliness never below the truth), exact only when a stage is proven
    # optimal. Reported scores always come from the verifier.
    solver_objective: dict[str, int] = Field(default_factory=dict)
    stages: list[StageStat] = Field(default_factory=list)
    issues: list[Issue] = Field(default_factory=list)
    manifest: Manifest | None = None

    @property
    def plan(self) -> Plan:
        return Plan(assignment=self.assignment)


def _expr(e):
    """A stage objective with no variables is a plain int; CP-SAT needs an expression."""
    return cp_model.LinearExpr.Sum([]) + e if isinstance(e, int) else e


class SeatingModel:
    """Builds the CP-SAT model from a prepared instance."""

    def __init__(self, prep: Prepared, anchor: dict[str, str] | None = None):
        self.prep = prep
        self.anchor = anchor
        inst, s = prep.instance, prep.instance.settings
        self.s = s
        self.m = m = cp_model.CpModel()
        self.cores = prep.cores
        self.cidx = {c.id: i for i, c in enumerate(self.cores)}
        self.zones = sorted(prep.zones)
        zcap = {z: 2 * prep.zones[z].capacity for z in self.zones}
        warm = {z for z in self.zones if prep.warm(z)}
        self.warm_zones = warm

        # --- domains and assignment variables -----------------------------------------------------------------
        self.dom: list[list[str]] = []
        self.x: dict[tuple[int, str], cp_model.IntVar] = {}
        for ci, c in enumerate(self.cores):
            d = [z for z in self.zones if c.half_seats <= zcap[z]
                 and (not c.wheelchair or prep.zones[z].accessible)
                 and (not c.critical or z in warm)
                 and (c.pinned_zone is None or z == c.pinned_zone)]
            self.dom.append(d)
            for z in d:
                self.x[ci, z] = m.NewBoolVar(f"x_{ci}_{z}")
            m.AddExactlyOne(self.x[ci, z] for z in d) if d else m.AddBoolOr([])   # empty domain: infeasible

        # --- capacity -------------------------------------------------------------------------------------------
        self.by_zone: dict[str, list[int]] = defaultdict(list)
        for (ci, z) in self.x:
            self.by_zone[z].append(ci)
        self.used: dict[str, cp_model.LinearExpr] = {}
        for z in self.zones:
            terms = [self.cores[ci].half_seats * self.x[ci, z] for ci in self.by_zone[z]]
            self.used[z] = sum(terms) if terms else 0
            if terms:
                m.Add(self.used[z] <= zcap[z])

        # --- keep apart -----------------------------------------------------------------------------------------
        apart = set()
        for r in prep.relations:
            if r.kind == "keep_apart":
                a, b = self.cidx[prep.core_of[r.a]], self.cidx[prep.core_of[r.b]]
                if a != b:
                    apart.add((min(a, b), max(a, b)))
        for a, b in sorted(apart):
            for z in sorted(set(self.dom[a]) & set(self.dom[b])):
                m.AddBoolOr([self.x[a, z].Not(), self.x[b, z].Not()])

        # --- warmth terms -----------------------------------------------------------------------------------------
        self.warm_expr = []
        for t in range(3):
            self.warm_expr.append(sum(self.cores[ci].tier_counts[t] * v for (ci, z), v in self.x.items()
                                      if z in warm and self.cores[ci].tier_counts[t]))
        self.tier_totals = [sum(c.tier_counts[t] for c in self.cores) for t in range(3)]

        # --- social: net weight per pair of blocks ----------------------------------------------------------------
        guests = prep.guests
        self.social_const = 0
        W: dict[tuple[int, int], int] = defaultdict(int)
        ties: dict[str, set[str]] = defaultdict(set)         # positive ties between guests (for loneliness)

        def add_pair(a: str, b: str, w: int):
            ca, cb = self.cidx[prep.core_of[a]], self.cidx[prep.core_of[b]]
            if ca == cb:
                self.social_const += w
            else:
                W[min(ca, cb), max(ca, cb)] += w

        for r in prep.relations:
            if r.kind == "prefer":
                add_pair(r.a, r.b, r.weight)
                if r.weight > 0:
                    ties[r.a].add(r.b)
                    ties[r.b].add(r.a)
            elif r.kind == "must_together":
                ties[r.a].add(r.b)
                ties[r.b].add(r.a)
        households: dict[str, list[str]] = defaultdict(list)
        for gid in prep.seated:
            if guests[gid].household:
                households[guests[gid].household].append(gid)
        for members in households.values():
            for a, b in combinations(members, 2):
                ties[a].add(b)
                ties[b].add(a)
                if s.household_weight:
                    add_pair(a, b, s.household_weight)
        self.pair_weight = dict(W)

        self.same: dict[tuple[int, int], cp_model.IntVar] = {}

        def together_var(a: int, b: int) -> cp_model.IntVar:
            """1 only if blocks a and b share a zone (an upper bound: the objective pushes it up)."""
            key = (min(a, b), max(a, b))
            if key not in self.same:
                v = m.NewBoolVar(f"same_{key[0]}_{key[1]}")
                da, db = self.dom[key[0]], set(self.dom[key[1]])
                for z in da:
                    if z in db:
                        m.Add(v + self.x[key[0], z] - self.x[key[1], z] <= 1)
                    else:
                        m.Add(v + self.x[key[0], z] <= 1)
                self.same[key] = v
            return self.same[key]

        social_terms = []
        for (a, b), w in sorted(W.items()):
            if w > 0:
                social_terms.append(w * together_var(a, b))
            elif w < 0:
                n = m.NewBoolVar(f"clash_{a}_{b}")
                for z in sorted(set(self.dom[a]) & set(self.dom[b])):
                    m.Add(n >= self.x[a, z] + self.x[b, z] - 1)
                social_terms.append(w * n)
        self.social_expr = sum(social_terms) + self.social_const if social_terms else self.social_const

        # --- loneliness (single-person blocks only: everyone in a bigger block has a partner) ---------------------
        self.lonely_const = 0
        lonely_vars = []
        for ci, c in enumerate(self.cores):
            if len(c.members) != 1 or guests[c.members[0]].has("infant"):
                continue
            g = c.members[0]
            others = sorted({self.cidx[prep.core_of[t]] for t in ties[g] if t in prep.core_of} - {ci})
            if not others:
                self.lonely_const += 1
                continue
            lv = m.NewBoolVar(f"lonely_{ci}")
            m.Add(lv + sum(together_var(ci, o) for o in others) >= 1)
            lonely_vars.append(lv)
        self.lonely_expr = sum(lonely_vars) + self.lonely_const if lonely_vars else self.lonely_const
        self.max_lonely = len(lonely_vars) + self.lonely_const

        # --- comfort --------------------------------------------------------------------------------------------
        lms = inst.venue.landmarks
        self.cost: dict[tuple[int, str], int] = {}
        for (ci, z) in self.x:
            self.cost[ci, z] = sum(comfort_penalty(guests[g], prep.zones[z], lms, s) for g in self.cores[ci].members)
        comfort_terms = [cst * self.x[k] for k, cst in self.cost.items() if cst]
        self.comfort_expr = sum(comfort_terms) if comfort_terms else 0
        self.max_comfort = sum(max((self.cost[ci, z] for z in self.dom[ci]), default=0)
                               for ci in range(len(self.cores)))

        # --- tidiness and spare tables ---------------------------------------------------------------------------
        # occ[z] is only bounded from below (anyone seated there forces it on); minimising spare and tidiness pushes
        # it to its true value.
        tidy_vars = []
        spare_terms = []
        self.max_spare = 0
        for z in self.zones:
            if not self.by_zone[z]:
                continue
            occ = m.NewBoolVar(f"occ_{z}")
            for ci in self.by_zone[z]:
                m.AddImplication(self.x[ci, z], occ)
            cost = spare_cost(prep.zones[z], lms, s)
            if cost:
                spare_terms.append(cost * occ)
                self.max_spare += cost
            need = min_fill_half_seats(prep.zones[z], s)
            if need > 0:
                under = m.NewBoolVar(f"under_{z}")
                m.Add(self.used[z] >= need * occ - need * under)
                tidy_vars.append(under)
        self.tidy_expr = sum(tidy_vars) if tidy_vars else 0
        self.max_tidy = len(tidy_vars)
        self.spare_expr = sum(spare_terms) if spare_terms else 0

        # --- stage objectives (exact lexicographic weights) --------------------------------------------------------
        n2, n3 = self.tier_totals[1], self.tier_totals[2]
        w1 = n2 + 1
        # rest, most important first: (term to maximise, its range)
        rest = [(-self.lonely_expr, self.max_lonely), (self.warm_expr[2], n3), (-self.comfort_expr, self.max_comfort),
                (-self.tidy_expr, self.max_tidy), (-self.spare_expr, self.max_spare)]
        weight, rest_expr = 1, 0
        for term, span in reversed(rest):
            rest_expr = rest_expr + weight * term
            weight *= span + 1
        self.stage_exprs = {k: _expr(e) for k, e in {
            "warmth": w1 * self.warm_expr[0] + self.warm_expr[1],
            "social": self.social_expr,
            "rest": rest_expr,
        }.items()}
        self.stages: tuple[str, ...] = STAGES

        # --- re-solve: moves away from the anchor plan ------------------------------------------------------------
        if anchor is not None:
            self.move_cost: dict[tuple[int, str], int] = {}
            for (ci, z) in self.x:
                self.move_cost[ci, z] = sum(1 for g in self.cores[ci].members if g in anchor and anchor[g] != z)
            move_terms = [cst * self.x[k] for k, cst in sorted(self.move_cost.items()) if cst]
            self.moves_expr = sum(move_terms) if move_terms else 0
            self.stage_exprs["moves"] = _expr(-self.moves_expr)
            self.stages = RESOLVE_STAGES

    def anchor_hint(self) -> dict[int, str]:
        """Each block's cheapest zone relative to the anchor (ties: zone id). A hint only; may break capacity."""
        out = {}
        for ci, d in enumerate(self.dom):
            if d:
                out[ci] = min(d, key=lambda z: (self.move_cost[ci, z], z))
        return out

    # ------------------------------------------------------------------------------------------------------------
    def assignment_of(self, value) -> dict[int, str]:
        return {ci: z for (ci, z), v in self.x.items() if value(v)}

    def guest_assignment(self, core_zone: dict[int, str]) -> dict[str, str]:
        return {g: z for ci, z in core_zone.items() for g in self.cores[ci].members}

    def term_values(self, value) -> dict[str, int]:
        def ev(e):
            return e if isinstance(e, int) else int(value(e))
        return {"warm_tier1": ev(self.warm_expr[0]), "warm_tier2": ev(self.warm_expr[1]),
                "warm_tier3": ev(self.warm_expr[2]), "social": ev(self.social_expr),
                "neg_lonely": -ev(self.lonely_expr), "neg_comfort": -ev(self.comfort_expr),
                "neg_tidiness": -ev(self.tidy_expr), "neg_spare": -ev(self.spare_expr)}


class _Progress(cp_model.CpSolverSolutionCallback):
    """Turns every improving solution into a MOVE event: who moved where, and why."""

    def __init__(self, sm: SeatingModel, stage: str, log: EventLog | None, prev: dict[int, str] | None):
        super().__init__()
        self.sm, self.stage, self.log, self.prev = sm, stage, log, prev
        self.count = 0

    def on_solution_callback(self):
        self.count += 1
        if self.log is None:
            return
        cur = self.sm.assignment_of(self.boolean_value)
        value = round(self.objective_value)
        if self.prev is None:
            n = sum(len(self.sm.cores[ci].members) for ci in cur)
            self.log.emit("MOVE", "first_plan", f"First complete plan: all {n} guests seated.",
                          delta={f"{self.stage}_value": value}, moves=self.sm.guest_assignment(cur))
        else:
            moved = sorted(ci for ci in cur if self.prev.get(ci) != cur[ci])
            if moved:
                self.log.emit("MOVE", f"{self.stage}.improved", self._describe(moved, cur, value),
                              guests=[g for ci in moved for g in self.sm.cores[ci].members][:60],
                              zones=sorted({cur[ci] for ci in moved}), delta={f"{self.stage}_value": value},
                              moves={g: cur[ci] for ci in moved for g in self.sm.cores[ci].members})
        self.prev = cur

    def _reason(self, ci: int, old: str, new: str, cur: dict[int, str]) -> str:
        sm = self.sm
        c = sm.cores[ci]
        wo, wn = old in sm.warm_zones, new in sm.warm_zones
        if wn != wo:
            top = next((t + 1 for t in range(3) if c.tier_counts[t]), 3)
            return f"{'+' if wn else '−'}warmth, tier {top}"
        def friends(z):
            return sum(w for (a, b), w in sm.pair_weight.items()
                       if (a == ci and cur.get(b) == z) or (b == ci and cur.get(a) == z))
        dn, do = friends(new), friends(old)
        if dn != do:
            return f"{'+' if dn > do else '−'}social {dn - do:+d}"
        dc = sm.cost.get((ci, old), 0) - sm.cost.get((ci, new), 0)
        return f"comfort {dc:+d}" if dc else "makes room"

    def _describe(self, moved, cur, value) -> str:
        sm = self.sm
        names = sm.prep.guests
        parts = []
        for ci in moved[:3]:
            c = sm.cores[ci]
            who = names[c.members[0]].name + (f" +{len(c.members) - 1}" if len(c.members) > 1 else "")
            parts.append(f"{who} {self.prev[ci]}→{cur[ci]} ({self._reason(ci, self.prev[ci], cur[ci], cur)})")
        more = f", and {len(moved) - 3} more" if len(moved) > 3 else ""
        return f"{self.stage.capitalize()}: better plan ({value}). " + "; ".join(parts) + more + "."


def _solver(params: SolverParams, budget: float, workers: int | None = None) -> cp_model.CpSolver:
    sv = cp_model.CpSolver()
    p = sv.parameters
    # Interleaved search runs several sub-solvers (including LNS) in one thread, in a fixed order: deterministic.
    w = params.workers if workers is None else workers
    p.num_workers = w
    p.interleave_search = w > 1
    p.random_seed = params.seed
    p.linearization_level = 1 if params.lp else 0
    p.max_deterministic_time = budget
    p.max_time_in_seconds = params.wall_clock_safety_s
    return sv


def _neighbourhood(sm: SeatingModel, current: dict[int, str], rng: random.Random, k: int, it: int) -> list[str]:
    """Zones to free. Even iterations follow friendships out of a random zone; odd ones are purely random."""
    zones = sm.zones
    z0 = zones[rng.randrange(len(zones))]
    chosen = [z0]
    if it % 2 == 0:
        here = {ci for ci, z in current.items() if z == z0}
        linked: dict[str, int] = defaultdict(int)
        for (a, b), w in sm.pair_weight.items():
            if w > 0 and (a in here) != (b in here):
                other = current[b] if a in here else current[a]
                linked[other] += w
        for z, _ in sorted(linked.items(), key=lambda kv: (-kv[1], kv[0])):
            if len(chosen) >= k:
                break
            if z not in chosen:
                chosen.append(z)
    rest = [z for z in zones if z not in chosen]
    rng.shuffle(rest)
    chosen += rest[: max(0, k - len(chosen))]
    return sorted(chosen)




def _subset(prep: Prepared, core_ids: set[str], zone_ids: set[str]) -> Prepared:
    """The same problem restricted to some blocks and zones. Everything outside is held fixed, and the objective
    splits exactly into an outside part (unchanged) and this part, so improving this part improves the whole."""
    members = {g for c in prep.cores if c.id in core_ids for g in c.members}
    return replace(prep, cores=[c for c in prep.cores if c.id in core_ids],
                   core_of={g: prep.core_of[g] for g in members}, seated=sorted(members),
                   relations=[r for r in prep.relations if r.a in members and r.b in members],
                   zones={z: prep.zones[z] for z in sorted(zone_ids)})


def _evaluate(sm: SeatingModel, assign: dict[int, str]) -> dict[str, int] | None:
    """Exact stage values of a fixed assignment: with every block pinned, maximising social and rest together
    drives each indicator variable to its true value."""
    sm.m.ClearAssumptions()
    sm.m.AddAssumptions([sm.x[ci, z] for ci, z in sorted(assign.items())])
    sm.m.ClearHints()
    sm.m.Maximize(sm.stage_exprs["social"] + sm.stage_exprs["rest"])
    sv = cp_model.CpSolver()
    sv.parameters.num_workers = 1
    sv.parameters.linearization_level = 0          # x is fixed: the LP can't change the answer, only cost time
    st = sv.Solve(sm.m)
    sm.m.ClearAssumptions()
    if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None
    out = {k: int(sv.value(e)) for k, e in sm.stage_exprs.items()}
    out["_terms"] = sm.term_values(sv.value)
    return out


def _lns(sm: SeatingModel, name: str, current: dict[int, str], iters: int, params: SolverParams,
         ev: EventLog | None) -> tuple[dict[int, str], int]:
    """Deterministic Large Neighbourhood Search on small sub-models: free a few zones, re-solve just those exactly,
    keep strict improvements of this stage without letting earlier stages drop. An iteration count (never time),
    a seeded RNG and single-worker sub-solves make it repeatable."""
    order = sm.stages
    rng = random.Random(params.seed * 7919 + order.index(name) + 1)
    earlier = order[: order.index(name)]
    base_k = params.lns_zones or (3 if len(sm.cores) < 400 else 4)
    k = min(base_k, len(sm.zones))
    fails = accepted = streak = 0
    for it in range(iters):
        if streak >= params.lns_patience:
            break
        free_zones = set(_neighbourhood(sm, current, rng, k, it))
        free = sorted(ci for ci, z in current.items() if z in free_zones)
        improved = False
        if free:
            sub = SeatingModel(_subset(sm.prep, {sm.cores[ci].id for ci in free}, free_zones), sm.anchor)
            cur = {sub.cidx[sm.cores[ci].id]: current[ci] for ci in free}
            vals = _evaluate(sub, cur)
            if vals is not None:
                for e in earlier:
                    sub.m.Add(sub.stage_exprs[e] >= vals[e])
                sub.m.Add(sub.stage_exprs[name] >= vals[name] + 1)
                sub.m.Maximize(sub.stage_exprs[name])
                sub.m.ClearHints()
                for (ci, z), v in sub.x.items():
                    sub.m.AddHint(v, 1 if cur.get(ci) == z else 0)
                sv = _solver(params, params.lns_step_budget, workers=1)
                st = sv.Solve(sub.m)
                if st in (cp_model.OPTIMAL, cp_model.FEASIBLE):
                    new = sub.assignment_of(sv.boolean_value)
                    moved = []
                    for sci, z in new.items():
                        gci = sm.cidx[sub.cores[sci].id]
                        if current[gci] != z:
                            moved.append(gci)
                            current[gci] = z
                    gain = round(sv.objective_value) - vals[name]
                    if ev:
                        ev.emit("LNS", f"{name}.improved", f"Re-seated {', '.join(sorted(free_zones))}: {name} "
                                f"+{gain} ({sum(len(sm.cores[c].members) for c in moved)} guests moved).",
                                guests=[g for ci in sorted(moved) for g in sm.cores[ci].members][:60],
                                zones=sorted(free_zones), delta={f"{name}_gain": gain},
                                moves={g: current[ci] for ci in moved for g in sm.cores[ci].members})
                    improved = True
                    accepted += 1
        if improved:
            fails = streak = 0
        else:
            fails += 1
            streak += 1
            if fails >= 8 and k < min(len(sm.zones), 2 * base_k):
                k += 1
                fails = 0
    return current, accepted


def solve(inst: Instance, params: SolverParams | None = None, log: EventLog | None = None,
          prep: Prepared | None = None, anchor: Plan | None = None) -> SolveResult:
    """Solve from scratch, or (with `anchor`, the last accepted plan) re-solve with the fewest moves."""
    params = params or SolverParams()
    prep = prep or prepare(inst, log)
    ih = instance_hash(prep.instance)
    manifest = Manifest(instance_hash=ih, plan_hash=None, solver="cpsat", seed=params.seed,
                        params=params.model_dump(exclude={"events"}))
    if not prep.ok:
        return SolveResult(status="invalid_input", issues=prep.issues, manifest=manifest)
    if not prep.cores:
        manifest.plan_hash = plan_hash({})
        return SolveResult(status="optimal", issues=prep.issues, manifest=manifest,
                           objective=verify(prep.instance, Plan(), check_local=False).objective)

    amap = None
    if anchor is not None:
        amap = {g: z for g, z in anchor.assignment.items() if g in prep.core_of}
        manifest.anchor_hash = plan_hash(anchor.assignment)
    sm = SeatingModel(prep, amap)
    ev = log if params.events else None
    stages: list[StageStat] = []
    prev: dict[int, str] | None = None
    final_values: dict[str, int] = {}
    reproducible = True
    budgets = {"warmth": params.budget_warmth, "social": params.budget_social, "rest": params.budget_rest,
               "moves": params.budget_moves}
    status: Status = "optimal"

    # Deterministic greedy start: a hint for the warmth stage, and a floor. The solver never returns warmth worse
    # than greedy's, even when the whole-model search runs out of budget on a large wedding.
    start: tuple[dict[int, str], dict] | None = None
    g = greedy(prep, params.seed)
    if g is not None:
        cand = {ci: g[c.members[0]] for ci, c in enumerate(sm.cores)}
        gv = _evaluate(sm, cand)
        if gv is not None:
            start = (cand, gv)

    first = sm.stages[0]
    for name in sm.stages:
        expr = sm.stage_exprs[name]
        sm.m.Maximize(expr)
        sm.m.ClearHints()
        hint = prev if prev is not None else (sm.anchor_hint() if amap is not None else
                                              (start[0] if start else None))
        if hint is not None:
            for (ci, z), v in sm.x.items():
                sm.m.AddHint(v, 1 if hint.get(ci) == z else 0)
        sv = _solver(params, budgets[name])
        cb = _Progress(sm, name, ev, prev)
        if ev:
            ev.emit("STAGE", f"{name}.start", f"Stage {name}: solving.")
        t0 = time.perf_counter()
        st = sv.Solve(sm.m, cb)
        wall = time.perf_counter() - t0
        if wall >= params.wall_clock_safety_s * 0.99:
            reproducible = False
        stat = StageStat(name=name, status=_STATUS.get(st, "unknown"), deterministic_time=sv.deterministic_time,
                         wall_time=round(wall, 3), solutions=cb.count)
        found = st in (cp_model.OPTIMAL, cp_model.FEASIBLE)
        if name == first and start is not None and (
                not found or round(sv.objective_value) < start[1][name]):
            # The whole-model search did worse than greedy within budget: start from greedy and let LNS improve it.
            prev, final_values = dict(start[0]), start[1]["_terms"]
            st = cp_model.FEASIBLE
            stat.status = "feasible"
            stat.from_greedy = True
            found = False
            value_override = start[1][name]
        else:
            value_override = None
        if not found and prev is None:            # nothing found in the first stage
            stages.append(stat)
            manifest.reproducible = reproducible
            return SolveResult(status="infeasible" if st == cp_model.INFEASIBLE else "unknown",
                               stages=stages, issues=prep.issues, manifest=manifest)
        value: int | None = value_override
        if found:
            value = round(sv.objective_value)
            prev = sm.assignment_of(sv.boolean_value)
            final_values = sm.term_values(sv.value)
        # else: the whole-model search found nothing new; the previous plan still satisfies every lock, so LNS
        # continues from it.
        iters = {"warmth": params.lns_iters_warmth, "social": params.lns_iters_social,
                 "rest": params.lns_iters_rest,
                 "moves": params.lns_iters_moves}[name]
        if st != cp_model.OPTIMAL and iters:
            t1 = time.perf_counter()
            prev, stat.lns_accepted = _lns(sm, name, dict(prev), iters, params, ev)
            if stat.lns_accepted or value is None:
                vals = _evaluate(sm, prev)              # exact value of the improved plan, for the lock
                value, final_values = vals[name], vals["_terms"]
                sm.m.Maximize(expr)
            stat.wall_time = round(stat.wall_time + time.perf_counter() - t1, 3)
        stat.value = value
        stat.bound = sv.best_objective_bound if found else None
        stages.append(stat)
        if st != cp_model.OPTIMAL:
            status = "feasible"
        if value is None:                          # neither search improved on the previous stage's plan
            break
        sm.m.Add(expr >= value)                    # lock this stage before the next
        if ev:
            ev.emit("STAGE", f"{name}.locked", _locked_message(name, final_values, stat),
                    delta={k: v for k, v in final_values.items()})

    assignment = sm.guest_assignment(prev)
    manifest.plan_hash = plan_hash(assignment)
    manifest.reproducible = reproducible
    exact = verify(prep.instance, Plan(assignment=assignment), check_local=False).objective
    return SolveResult(status=status, assignment=assignment, objective=exact, solver_objective=final_values,
                       stages=stages, issues=prep.issues, manifest=manifest)


def _locked_message(name: str, v: dict[str, int], st: StageStat) -> str:
    proof = "proven best" if st.status == "optimal" else "best found within budget"
    if name == "moves":
        return f"Fewest moves locked ({proof}): {-st.value} already-seated guests moved."
    if name == "warmth":
        return f"Warmth locked ({proof}): {v['warm_tier1']} tier-1, {v['warm_tier2']} tier-2 guests warm."
    if name == "social":
        return f"Social locked ({proof}): score {v['social']}."
    return (f"Comfort locked ({proof}): {-v['neg_lonely']} guests without a familiar face, {v['warm_tier3']} other "
            f"guests warm, comfort penalty {-v['neg_comfort']}, {-v['neg_tidiness']} under-filled zones.")
