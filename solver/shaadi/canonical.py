"""Canonical form and hash of an instance.

The hash covers only what can change a seating decision, in a fixed order, so the same inputs in any order give the
same hash. Names, notes, phone numbers and provenance are left out: renaming a guest never changes the plan.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from .model import Instance, Relation

SYMMETRIC = {"must_together", "keep_apart"}


def _relation_key(r: Relation) -> tuple:
    a, b = (sorted((r.a, r.b)) if r.kind in SYMMETRIC else (r.a, r.b))
    return (r.kind, a, b, r.weight)


def canonicalize(inst: Instance) -> Instance:
    """Same content, fixed order, duplicate relations removed (the first occurrence's provenance is kept)."""
    seen: dict[tuple, Relation] = {}
    for r in sorted(inst.relations, key=_relation_key):
        k = _relation_key(r)
        if k not in seen:
            a, b = k[1], k[2]
            seen[k] = r.model_copy(update={"a": a, "b": b})
    v = inst.venue
    return inst.model_copy(update={
        "guests": sorted(inst.guests, key=lambda g: g.id),
        "relations": list(seen.values()),
        "venue": v.model_copy(update={
            "zones": sorted(v.zones, key=lambda z: z.id),
            "heaters": sorted(v.heaters, key=lambda h: h.id),
            "landmarks": sorted(v.landmarks, key=lambda l: (l.kind, l.x, l.y)),
        }),
    })


def decision_view(inst: Instance) -> dict[str, Any]:
    c = canonicalize(inst)
    return {
        "schema_version": c.schema_version,
        "guests": [g.model_dump(include={"id", "side", "household", "age", "flags", "diet", "languages", "rsvp",
                                         "plus_one_of", "pinned_zone"}) for g in c.guests],
        "relations": [r.model_dump(include={"a", "b", "kind", "weight"}) for r in c.relations],
        "venue": c.venue.model_dump(exclude={"zones": {"__all__": {"name"}}}),
        "settings": c.settings.model_dump(),
    }


def stable_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def instance_hash(inst: Instance) -> str:
    return hashlib.sha256(stable_json(decision_view(inst)).encode("utf-8")).hexdigest()


def plan_hash(assignment: dict[str, str]) -> str:
    return hashlib.sha256(stable_json(dict(sorted(assignment.items()))).encode("utf-8")).hexdigest()
