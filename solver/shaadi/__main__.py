"""Command line: generate weddings, preprocess them, verify plans.

  python -m shaadi gen --seed 7 --guests 400 -o wedding.json
  python -m shaadi prep wedding.json --events runs/prep.jsonl
  python -m shaadi verify wedding.json plan.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .canonical import instance_hash
from .events import EventLog, JsonlSink
from .generator import GenConfig, generate
from .model import Instance, Plan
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
    p = sub.add_parser("prep", help="preprocess an instance and print its issues")
    p.add_argument("instance")
    p.add_argument("--events", help="write decision events to this JSONL file")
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

    plan = Plan.model_validate_json(Path(a.plan).read_text(encoding="utf-8"))
    rep = verify(inst, plan)
    print(json.dumps({"ok": rep.ok, "objective": rep.objective, "violations": [x.model_dump() for x in rep.violations],
                      "improvements": len(rep.improvements)}, indent=1, ensure_ascii=False))
    return 0 if rep.ok else 1


if __name__ == "__main__":
    sys.exit(main())
