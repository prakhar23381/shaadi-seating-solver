"""Greedy baseline: fast, deterministic, always the fallback.

Blocks are placed most-needy first; each takes the best legal zone (warm zones for those who need warmth, most
friends already there, tightest fit). No search, no randomness: ties break on a seeded hash of the block id.
"""
from __future__ import annotations

import hashlib
from collections import defaultdict
from itertools import combinations

from .preprocess import Prepared


def _h(seed: int, key: str) -> str:
    return hashlib.sha256(f"{seed}:{key}".encode()).hexdigest()


def greedy(prep: Prepared, seed: int = 1) -> dict[str, str] | None:
    """Guest id -> zone id, or None if this simple method finds no legal plan."""
    s = prep.instance.settings
    zones = sorted(prep.zones)
    cap = {z: 2 * prep.zones[z].capacity for z in zones}
    warm = {z: prep.warm(z) for z in zones}
    core = {c.id: c for c in prep.cores}

    apart: dict[str, set[str]] = defaultdict(set)
    weight: dict[tuple[str, str], int] = defaultdict(int)
    for r in prep.relations:
        a, b = prep.core_of[r.a], prep.core_of[r.b]
        if a == b:
            continue
        if r.kind == "keep_apart":
            apart[a].add(b)
            apart[b].add(a)
        elif r.kind == "prefer":
            weight[a, b] += r.weight
            weight[b, a] += r.weight
    households: dict[str, list[str]] = defaultdict(list)
    for gid in prep.seated:
        h = prep.guests[gid].household
        if h:
            households[h].append(gid)
    for members in households.values():
        for a, b in combinations(members, 2):
            ca, cb = prep.core_of[a], prep.core_of[b]
            if ca != cb:
                weight[ca, cb] += s.household_weight
                weight[cb, ca] += s.household_weight

    order = sorted(prep.cores, key=lambda c: (c.pinned_zone is None, not c.critical, -c.tier_counts[0],
                                              -c.tier_counts[1], not c.wheelchair, -c.half_seats, _h(seed, c.id)))
    used = {z: 0 for z in zones}
    placed: dict[str, str] = {}
    occupants: dict[str, set[str]] = defaultdict(set)
    for c in order:
        needs_warm = c.tier_counts[0] + c.tier_counts[1] > 0
        best, best_key = None, None
        for z in zones:
            if c.pinned_zone and z != c.pinned_zone:
                continue
            if used[z] + c.half_seats > cap[z] or (c.wheelchair and not prep.zones[z].accessible):
                continue
            if c.critical and not warm[z]:
                continue
            if apart[c.id] & occupants[z]:
                continue
            friends = sum(weight.get((c.id, o), 0) for o in occupants[z])
            warm_pref = (0 if warm[z] else 1) if needs_warm else (1 if warm[z] else 0)
            key = (warm_pref, -friends, cap[z] - used[z] - c.half_seats, z)
            if best_key is None or key < best_key:
                best, best_key = z, key
        if best is None:
            return None
        placed[c.id] = best
        used[best] += c.half_seats
        occupants[best].add(c.id)
    return {g: placed[c.id] for c in prep.cores for g in core[c.id].members}
