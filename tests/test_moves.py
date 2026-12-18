"""Replaying the `moves` in a run's events rebuilds the plan, so the live floor plan can follow a solve."""
from shaadi.events import EventLog
from shaadi.generator import GenConfig, generate
from shaadi.solve import SolverParams, solve


def test_replayed_moves_rebuild_the_plan():
    inst = generate(11, GenConfig(guests=60))
    log = EventLog(run_id="t")
    res = solve(inst, SolverParams(), log)
    seat: dict[str, str] = {}
    for e in log.events:
        seat.update(e.moves)
    assert seat == res.assignment
    first = next(e for e in log.events if e.kind == "first_plan")
    assert len(first.moves) == len(res.assignment)
