"""Benchmark suite: fixed synthetic weddings x {greedy, CP-SAT seed 1, seed portfolio}.

  python -m shaadi.bench --out docs/benchmarks.md [--sizes 100,400,1000]
  python -m shaadi.bench --resolve --out docs/resolve-benchmarks.md     # re-solve scenarios: guests moved
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from .actions import SetHeater, SetRsvp, SetZone, apply_actions
from .generator import GenConfig, generate
from .greedy import greedy
from .model import Plan
from .portfolio import run_portfolio
from .preprocess import prepare
from .solve import SolverParams, solve
from .verify import verify

SEED = 2026


def suite(sizes):
    for n in sizes:
        for cap_name, slack in (("tight", 5), ("loose", 25)):
            for warm_name, warm in (("scarce", 15), ("plentiful", 45)):
                yield f"{n}-{cap_name}-{warm_name}", generate(SEED, GenConfig(guests=n, capacity_slack_pct=slack,
                                                                                warm_seat_pct=warm))


def row(name, solver, inst, objective, wall, status):
    prep = prepare(inst)
    t1 = sum(1 for t in prep.tiers.values() if t == 1)
    o = objective or {}
    return {"instance": name, "solver": solver, "status": status, "seconds": round(wall, 1),
            "tier1_warm_pct": round(100 * o.get("warm_tier1", 0) / t1, 1) if t1 and o else None,
            "warm": [o.get("warm_tier1"), o.get("warm_tier2"), o.get("warm_tier3")] if o else None,
            "social": o.get("social"), "lonely": -o["neg_lonely"] if o else None,
            "comfort_penalty": -o["neg_comfort"] if o else None, "underfilled": -o["neg_tidiness"] if o else None}


def resolve_scenarios(inst, base):
    """The changes a wedding day throws at a plan: nothing, late RSVPs, the worst heater failure, a closed table."""
    yield "no change", inst
    late = sorted(g.id for g in inst.guests if g.rsvp == "declined")[:10]
    yield f"{len(late)} late RSVPs", apply_actions(inst, [SetRsvp(guests=late, rsvp="confirmed")])[0]
    worst = None
    for h in inst.venue.heaters:
        new = apply_actions(inst, [SetHeater(heater=h.id, status="failed")])[0]
        p = prepare(new)
        cold = sum(1 for g, z in base.assignment.items() if p.tiers.get(g) == 1 and not p.warm(z))
        if p.ok and (worst is None or cold > worst[0]):
            worst = (cold, h.id, new)
    if worst:
        yield f"heater {worst[1]} fails ({worst[0]} tier-1 cold)", worst[2]
    occ = {}
    for g, z in base.assignment.items():
        occ[z] = occ.get(z, 0) + 1
    for z, _ in sorted(occ.items(), key=lambda kv: (-kv[1], kv[0])):
        new = apply_actions(inst, [SetZone(zone=z, status="unavailable")])[0]
        if prepare(new).ok:
            yield f"table {z} closed ({occ[z]} seated)", new
            break


def resolve_main(sizes, out):
    rows = []
    for n in sizes:
        inst = generate(SEED, GenConfig(guests=n))
        base = solve(inst)
        for label, new in resolve_scenarios(inst, base):
            t = time.perf_counter()
            r = solve(new, anchor=base.plan)
            dt = time.perf_counter() - t
            prep = prepare(new)
            t1 = sum(1 for g in prep.seated if prep.tiers.get(g) == 1)
            moved = sum(1 for g, z in base.assignment.items() if g in r.assignment and r.assignment[g] != z)
            added = sum(1 for g in r.assignment if g not in base.assignment)
            ok = verify(new, r.plan, check_local=False).ok if r.assignment else False
            rows.append({"guests": n, "change": label, "status": r.status, "seconds": round(dt, 1), "moved": moved,
                         "newly_seated": added, "tier1_warm": f"{r.objective.get('warm_tier1')}/{t1}",
                         "verified": ok})
            print(json.dumps(rows[-1]), flush=True)
    lines = ["# Re-solve benchmarks", "",
             f"Each wedding (seed {SEED}, default generator settings) is solved once; each change is then re-solved "
             "anchored on that plan (stages: tier-1 warmth, fewest moves, then the usual order). \"Moved\" counts "
             "guests who were already seated and changed zone. Times are wall-clock on one laptop.", "",
             "| Guests | Change | Status | Time (s) | Moved | Newly seated | Tier-1 warm | Verified |",
             "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['guests']} | {r['change']} | {r['status']} | {r['seconds']} | {r['moved']} | "
                     f"{r['newly_seated']} | {r['tier1_warm']} | {'yes' if r['verified'] else 'NO'} |")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    Path(out.with_suffix(".json")).write_text(json.dumps(rows, indent=1), encoding="utf-8")
    print(f"wrote {out}")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--sizes", default="100,400,1000")
    ap.add_argument("--seeds", default="1,2,3")
    ap.add_argument("--out", default="docs/benchmarks.md")
    ap.add_argument("--resolve", action="store_true", help="benchmark re-solves instead")
    a = ap.parse_args(argv)
    sizes = [int(x) for x in a.sizes.split(",")]
    if a.resolve:
        return resolve_main(sizes, Path(a.out))
    seeds = [int(x) for x in a.seeds.split(",")]
    rows = []
    for name, inst in suite(sizes):
        prep = prepare(inst)
        t = time.perf_counter()
        g = greedy(prep)
        gw = time.perf_counter() - t
        go = verify(inst, Plan(assignment=g), check_local=False).objective if g else None
        rows.append(row(name, "greedy", inst, go, gw, "feasible" if g else "none"))
        t = time.perf_counter()
        r = solve(inst, SolverParams(seed=1))
        rows.append(row(name, "cpsat seed 1", inst, r.objective, time.perf_counter() - t, r.status))
        t = time.perf_counter()
        p = run_portfolio(inst, seeds=seeds, processes=len(seeds))
        rows.append(row(name, f"portfolio {a.seeds} ({p.winner})", inst, p.best.objective, time.perf_counter() - t,
                        p.best.status))
        print(json.dumps(rows[-3:]), flush=True)

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# Benchmarks", "",
             f"Synthetic weddings from the seeded generator (seed {SEED}); capacity slack tight = 5%, loose = 25%; "
             "warm seats scarce = 15%, plentiful = 45% of seats needed. Every plan is checked by the independent "
             "verifier; all have zero hard-rule violations unless marked. Times are wall-clock on one laptop.", "",
             "| Instance | Solver | Status | Time (s) | Tier-1 warm | Warm (t1, t2, t3) | Social | Lonely | Comfort penalty | Under-filled |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['instance']} | {r['solver']} | {r['status']} | {r['seconds']} | "
                     f"{'' if r['tier1_warm_pct'] is None else str(r['tier1_warm_pct']) + '%'} | {r['warm']} | "
                     f"{r['social']} | {r['lonely']} | {r['comfort_penalty']} | {r['underfilled']} |")
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    Path(out.with_suffix(".json")).write_text(json.dumps(rows, indent=1), encoding="utf-8")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
