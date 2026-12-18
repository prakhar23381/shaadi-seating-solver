"""Command line: generate weddings, preprocess them, verify plans.

  python -m shaadi gen --seed 7 --guests 400 -o wedding.json
  python -m shaadi layout wedding.json -o laid_out.json --events runs/layout.jsonl
  python -m shaadi prep wedding.json --events runs/prep.jsonl
  python -m shaadi solve wedding.json -o plan.json --events runs/solve.jsonl
  python -m shaadi solve changed.json -o plan2.json --anchor plan.json --anchor-instance wedding.json
  python -m shaadi diagnose wedding.json
  python -m shaadi why wedding.json plan.json g0042 [--not Z07]
  python -m shaadi verify wedding.json plan.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .canonical import instance_hash
from .diagnose import diagnose
from .explain import why_here, why_not
from .plans import diff
from .events import EventLog, JsonlSink
from .generator import GenConfig, generate
from .model import Instance, Plan
from .portfolio import run_portfolio
from .preprocess import prepare
from .verify import verify


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="shaadi")
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("gen", help="generate a synthetic wedding")
    g.add_argument("--seed", type=int, default=1)
    g.add_argument("--guests", type=int, default=400)
    g.add_argument("--slack", type=int, default=15, help="extra capacity, percent")
    g.add_argument("--warm", type=int, default=35, help="warm seats as a percent of seats needed")
    g.add_argument("-o", "--out", required=True)
    lo = sub.add_parser("layout", help="place tables and heaters in the room (needs the instance's layout settings)")
    lo.add_argument("instance")
    lo.add_argument("-o", "--out", required=True, help="the instance with the placed tables and heaters")
    lo.add_argument("--events", help="write layout events to this JSONL file")
    p = sub.add_parser("prep", help="preprocess an instance and print its issues")
    p.add_argument("instance")
    p.add_argument("--events", help="write decision events to this JSONL file")
    so = sub.add_parser("solve", help="solve an instance (seed portfolio + greedy) and write the plan")
    so.add_argument("instance")
    so.add_argument("-o", "--out", required=True, help="plan JSON (assignment + objective + manifest)")
    so.add_argument("--events", help="write the decision log to this JSONL file")
    so.add_argument("--seeds", default="1", help="comma-separated seeds, e.g. 1,2,3")
    so.add_argument("--processes", type=int, default=0, help="run seeds in parallel processes")
    so.add_argument("--anchor", help="last accepted plan: re-solve with the fewest moves")
    so.add_argument("--anchor-instance", help="the instance the anchor plan was made for (for the diff)")
    d = sub.add_parser("diagnose", help="explain why no plan exists (minimal conflict set + fixes)")
    d.add_argument("instance")
    d.add_argument("--events", help="write diagnosis events to this JSONL file")
    w = sub.add_parser("why", help="why is a guest seated where they are (or why not elsewhere)")
    w.add_argument("instance")
    w.add_argument("plan")
    w.add_argument("guest")
    w.add_argument("--not", dest="target", help="explain why the guest is not at this zone")
    v = sub.add_parser("verify", help="check a plan against an instance")
    v.add_argument("instance")
    v.add_argument("plan")
    a = ap.parse_args(argv)

    if a.cmd == "gen":
        inst = generate(a.seed, GenConfig(guests=a.guests, capacity_slack_pct=a.slack, warm_seat_pct=a.warm))
        Path(a.out).write_text(inst.model_dump_json(indent=1), encoding="utf-8")
        print(f"{a.out}: {len(inst.guests)} guests, {len(inst.venue.zones)} zones, hash {instance_hash(inst)[:16]}")
        return 0

    inst = Instance.model_validate_json(Path(a.instance).read_text(encoding="utf-8"))
    if a.cmd == "layout":
        from .layout import apply_layout
        from .layout_verify import verify_layout
        sink = JsonlSink(a.events) if a.events else None
        log = EventLog(run_id=f"layout-{instance_hash(inst)[:12]}", sinks=[sink] if sink else [])
        out, res = apply_layout(inst, log)
        for e in log.events:
            if e.kind != "layout.family":
                print(e.message)
        if res.venue is None:
            return 2
        rep = verify_layout(out, symmetric=res.symmetric, needs=res.needs)
        print("layout check: " + ("OK" if rep.ok else "; ".join(rep.problems)))
        Path(a.out).write_text(out.model_dump_json(indent=1), encoding="utf-8")
        return 0 if res.status == "ok" and rep.ok else 2

    if a.cmd == "prep":
        sink = JsonlSink(a.events) if a.events else None
        log = EventLog(run_id=f"prep-{instance_hash(inst)[:12]}", sinks=[sink] if sink else [])
        prep = prepare(inst, log)
        for e in log.events:
            if e.kind != "core.formed":
                print(f"{e.phase:7} {e.message}")
        for i in prep.issues:
            print(f"{i.severity.upper():7} {i.code}: {i.message}")
        print(f"{len(prep.seated)} seated, {len(prep.cores)} blocks, {len(prep.zones)} zones; "
              f"{'OK' if prep.ok else 'NOT SOLVABLE AS GIVEN'}")
        return 0 if prep.ok else 2

    if a.cmd == "solve":
        sink = JsonlSink(a.events) if a.events else None
        log = EventLog(run_id=f"solve-{instance_hash(inst)[:12]}", sinks=[sink] if sink else [])
        seeds = [int(x) for x in a.seeds.split(",") if x.strip()]
        anchor = Plan.model_validate(json.loads(Path(a.anchor).read_text(encoding="utf-8"))) if a.anchor else None
        res = run_portfolio(inst, seeds=seeds, log=log, processes=a.processes, anchor=anchor)
        best = res.best
        if best.status not in ("optimal", "feasible"):
            dg = diagnose(inst, log)
            print(dg.message)
            if a.events:
                print(f"{len(log.events)} events in {a.events}")
            return 2
        Path(a.out).write_text(json.dumps({"assignment": best.assignment, "objective": best.objective,
                                           "status": best.status, "winner": res.winner,
                                           "manifest": best.manifest.model_dump() if best.manifest else None,
                                           "candidates": [c.model_dump() for c in res.candidates]},
                                          indent=1, ensure_ascii=False), encoding="utf-8")
        print(f"{best.status}, winner {res.winner or '-'}, objective {list(best.objective.values())}")
        if anchor is not None:
            old = (Instance.model_validate_json(Path(a.anchor_instance).read_text(encoding="utf-8"))
                   if a.anchor_instance else inst)
            print(diff(old, anchor, inst, best.plan).summary)
        print(f"plan {a.out}" + (f", {len(log.events)} events in {a.events}" if a.events else ""))
        return 0 if best.status in ("optimal", "feasible") else 2

    if a.cmd == "diagnose":
        sink = JsonlSink(a.events) if a.events else None
        log = EventLog(run_id=f"diag-{instance_hash(inst)[:12]}", sinks=[sink] if sink else [])
        dg = diagnose(inst, log)
        print(dg.message)
        for c in dg.conflicts:
            print(f"  - {c.text}  Fix: {c.fix}")
        return 0 if dg.status == "feasible" else 2

    plan = Plan.model_validate(json.loads(Path(a.plan).read_text(encoding="utf-8")))
    if a.cmd == "why":
        if a.target:
            wn = why_not(inst, plan, a.guest, a.target)
            print(wn.summary)
            return 0
        wh = why_here(inst, plan, a.guest)
        print(wh.summary)
        for r in wh.reasons:
            pts = f" [{r.points:+d}]" if r.points else ""
            print(f"  {r.term:8} {r.text}{pts}" + (f"  ({r.source})" if r.source else ""))
        return 0
    rep = verify(inst, plan)
    print(json.dumps({"ok": rep.ok, "objective": rep.objective, "violations": [x.model_dump() for x in rep.violations],
                      "improvements": len(rep.improvements)}, indent=1, ensure_ascii=False))
    return 0 if rep.ok else 1


if __name__ == "__main__":
    sys.exit(main())
