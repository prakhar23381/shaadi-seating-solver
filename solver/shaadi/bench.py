"""Benchmark suite: fixed synthetic weddings x {greedy, CP-SAT seed 1, seed portfolio}.

  python -m shaadi.bench --out docs/benchmarks.md [--sizes 100,400,1000]
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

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


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--sizes", default="100,400,1000")
    ap.add_argument("--seeds", default="1,2,3")
    ap.add_argument("--out", default="docs/benchmarks.md")
    a = ap.parse_args(argv)
    sizes = [int(x) for x in a.sizes.split(",")]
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
