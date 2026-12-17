"""Brute-force oracle: try every assignment of a tiny wedding and keep the best valid one."""
from itertools import product

from shaadi.canonical import canonicalize
from shaadi.model import Instance, Plan
from shaadi.verify import OBJECTIVE_TERMS, objective, violations


def brute_force(inst: Instance) -> tuple[int, ...] | None:
    inst = canonicalize(inst)
    seated = sorted({g.id for g in inst.guests if g.seated})
    zones = [z.id for z in inst.venue.zones if z.status == "active"]
    best = None
    for combo in product(zones, repeat=len(seated)):
        plan = Plan(assignment=dict(zip(seated, combo)))
        if violations(inst, plan):
            continue
        o = objective(inst, plan)
        vec = tuple(o[k] for k in OBJECTIVE_TERMS)
        if best is None or vec > best:
            best = vec
    return best
