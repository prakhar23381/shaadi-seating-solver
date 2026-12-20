"""Seed portfolio: several single-worker CP-SAT runs with different fixed seeds, plus the greedy baseline.

Each run is deterministic on its own; the winner is the best *verified* objective vector, ties going to the lowest
seed and greedy last. So the result never depends on which run finishes first, and runs can execute in parallel
(processes locally, a Step Functions Map state on AWS).
"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor

from pydantic import BaseModel, Field

from .canonical import instance_hash, plan_hash
from .events import EventLog
from .greedy import greedy
from .model import Instance, Plan
from .preprocess import prepare
from .solve import Manifest, SolveResult, SolverParams, solve
from .verify import verify


class Candidate(BaseModel):
    solver: str
    seed: int | None
    status: str
    vector: list[int] | None = None
    violations: int = 0
    deterministic_time: float = 0.0
    wall_time: float = 0.0
    moves: int | None = None            # re-solves only: anchored guests moved


class PortfolioResult(BaseModel):
    best: SolveResult
    candidates: list[Candidate] = Field(default_factory=list)
    winner: str = ""


def _run_seed(args) -> SolveResult:
    inst_json, params_json, anchor_json = args
    anchor = Plan.model_validate_json(anchor_json) if anchor_json else None
    return solve(Instance.model_validate_json(inst_json), SolverParams.model_validate_json(params_json),
                 anchor=anchor)


def _moves(anchor: Plan | None, assignment: dict[str, str]) -> int:
    if anchor is None:
        return 0
    return sum(1 for g, z in anchor.assignment.items() if g in assignment and assignment[g] != z)


def _rank_vector(vector: list[int], moves: int, anchored: bool) -> list[int]:
    """Re-solves rank by (tier-1 warmth, tier-2 warmth, fewest moves, the rest), the same order the solver uses."""
    return [vector[0], vector[1], -moves, *vector[2:]] if anchored else list(vector)


def _rank(c: Candidate, order: int) -> tuple:
    """Smaller sorts first: verified before unverified, then best vector, then fixed order (seed, greedy last)."""
    ok = c.vector is not None and c.violations == 0
    key = _rank_vector(c.vector, c.moves or 0, c.moves is not None) if c.vector else []
    return (not ok, [-v for v in key], order)


def run_portfolio(inst: Instance, seeds: list[int] = (1, 2, 3), base: SolverParams | None = None,
                  log: EventLog | None = None, processes: int = 0, anchor: Plan | None = None) -> PortfolioResult:
    base = base or SolverParams()
    prep = prepare(inst, log)
    ih = instance_hash(prep.instance)
    if not prep.ok:
        r = SolveResult(status="invalid_input", issues=prep.issues,
                        manifest=Manifest(instance_hash=ih, plan_hash=None, solver="portfolio", seed=None,
                                          params={"seeds": list(seeds), **base.model_dump(exclude={"events"})}))
        return PortfolioResult(best=r)

    params = [base.model_copy(update={"seed": sd, "events": False}) for sd in seeds]
    if processes and len(seeds) > 1:
        with ProcessPoolExecutor(max_workers=processes) as ex:
            aj = anchor.model_dump_json() if anchor is not None else None
            results = list(ex.map(_run_seed, [(prep.instance.model_dump_json(), p.model_dump_json(), aj)
                                              for p in params]))
    else:
        # The first seed streams its decisions; the rest run quietly.
        results = []
        for i, p in enumerate(params):
            p = p.model_copy(update={"events": i == 0})
            results.append(solve(prep.instance, p, log if i == 0 else None, prep=prep, anchor=anchor))

    g = greedy(prep, seed=base.seed)
    return pick(prep, list(zip(seeds, results)), g, base.seed, log=log, anchor=anchor)


def greedy_result(prep, g: dict[str, str] | None, seed: int, anchor: Plan | None = None) -> SolveResult:
    ih = instance_hash(prep.instance)
    return SolveResult(status="feasible" if g is not None else "unknown", assignment=g or {}, issues=prep.issues,
                       manifest=Manifest(instance_hash=ih, plan_hash=plan_hash(g) if g else None, solver="greedy",
                                         seed=seed, params={},
                                         anchor_hash=plan_hash(anchor.assignment) if anchor is not None else None))


def pick(prep, seeded: list[tuple[int, SolveResult]], greedy_assignment: dict[str, str] | None, greedy_seed: int,
         log: EventLog | None = None, anchor: Plan | None = None) -> PortfolioResult:
    """Verify every candidate independently and pick the best: the same code locally and in the Step Functions
    'Pick best' state, so both choose the same plan."""
    entries: list[tuple[Candidate, SolveResult, int]] = []
    for sd, r in seeded:
        c = Candidate(solver="cpsat", seed=sd, status=r.status,
                      deterministic_time=round(sum(s.deterministic_time for s in r.stages), 3),
                      wall_time=round(sum(s.wall_time for s in r.stages), 3))
        if r.assignment:
            rep = verify(prep.instance, Plan(assignment=r.assignment), check_local=False)
            c.vector, c.violations = list(rep.vector), len(rep.violations)
            r.objective = rep.objective
            if anchor is not None:
                c.moves = _moves(anchor, r.assignment)
        entries.append((c, r, sd))                  # ties: lowest seed wins, whatever the list order

    gr = greedy_result(prep, greedy_assignment, greedy_seed, anchor)
    gc = Candidate(solver="greedy", seed=None, status=gr.status)
    if greedy_assignment is not None:
        rep = verify(prep.instance, Plan(assignment=greedy_assignment), check_local=False)
        gc.vector, gc.violations = list(rep.vector), len(rep.violations)
        gr.objective = rep.objective
        if anchor is not None:
            gc.moves = _moves(anchor, greedy_assignment)
    entries.append((gc, gr, 10 ** 9))            # greedy always last on ties
    seeds = [sd for sd, _ in seeded]

    if log is not None:
        for c, _, _ in entries:
            label = f"seed {c.seed}" if c.solver == "cpsat" else "greedy"
            log.emit("RUN", "candidate", f"{label}: {c.status}" + (f", objective {c.vector}" if c.vector else "")
                     + (f", {c.moves} moved" if c.moves is not None else "")
                     + (f", {c.violations} violations" if c.violations else ""),
                     delta={"violations": c.violations})

    c, best, _ = min(entries, key=lambda e: _rank(e[0], e[2]))
    if c.vector is None or c.violations:
        status = "infeasible" if any(e[1].status == "infeasible" for e in entries) else "unknown"
        best = SolveResult(status=status, issues=prep.issues, stages=entries[0][1].stages,
                           manifest=entries[0][1].manifest)
        return PortfolioResult(best=best, candidates=[e[0] for e in entries], winner="")
    winner = f"seed {c.seed}" if c.solver == "cpsat" else "greedy"
    if log is not None:
        log.emit("VERIFY", "winner", f"Winner: {winner}. Independent checker: 0 violations, objective {c.vector}.")
    best.manifest.params = {**best.manifest.params, "portfolio_seeds": list(seeds)}
    return PortfolioResult(best=best, candidates=[e[0] for e in entries], winner=winner)
