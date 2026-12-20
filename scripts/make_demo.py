"""Build the demo wedding the website replays: a measured lawn, the layout solver's tables and heaters, then the
seating solve, recorded as one decision log.

    .venv/bin/python scripts/make_demo.py

Writes web/public/demo/instance.json (guests, measured venue with the placed tables, layout settings), plan.json,
seats.json (each guest's chair) and run.jsonl, from shaadi.demo (the same wedding the live sandbox starts from).
"""
from __future__ import annotations

import json
from pathlib import Path

from shaadi.demo import demo_instance
from shaadi.events import EventLog, JsonlSink
from shaadi.layout_verify import verify_layout
from shaadi.portfolio import run_portfolio
from shaadi.seats import seat_plan
from shaadi.verify import verify

DEMO = Path(__file__).resolve().parent.parent / "web" / "public" / "demo"


def main() -> None:
    run = DEMO / "run.jsonl"
    run.unlink(missing_ok=True)                       # the sink appends; start clean
    sink = JsonlSink(run)
    log = EventLog(run_id="demo", sinks=[sink])
    inst = demo_instance(log)
    check = verify_layout(inst)
    assert check.ok, check.problems
    out = run_portfolio(inst, seeds=[1], log=log)
    sink.close()
    best = out.best
    assert best.status in ("optimal", "feasible"), best.status
    assert verify(inst, best.plan).ok
    (DEMO / "instance.json").write_text(inst.model_dump_json(), encoding="utf-8")
    (DEMO / "plan.json").write_text(json.dumps({"assignment": best.assignment, "objective": best.objective,
                                                "status": best.status}, indent=1, ensure_ascii=False),
                                    encoding="utf-8")
    write_seats(inst, best.assignment)
    print(next(e.message for e in log.events if e.kind == "layout.pick"))
    print(f"{best.status}; {len(log.events)} events; objective {best.objective}")


def write_seats(inst, assignment) -> None:
    (DEMO / "seats.json").write_text(seat_plan(inst, assignment).model_dump_json(), encoding="utf-8")


if __name__ == "__main__":
    main()
